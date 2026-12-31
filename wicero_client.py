# -*- coding: utf-8 -*-
"""Klient HTTP API Wicero (Cloud Functions) - ADR-0001 (docs/adr/0001-modul-wicero.md),
model z ADR-0011 w repo wicero (docs/adr/0011-rownowazni-uzytkownicy.md).

Dziala w Pythonie 2.7 (AP) i 3 (testy poza AP). Cala logika (kolejnosc
filmow, teksty do przeczytania, przypomnienia) jest po stronie serwera -
tutaj tylko zapytania i bledy.

AP to urzadzenie konta Wicero - te same kontakty i historia co w aplikacji.
Token urzadzenia: plik .wicero_token w katalogu AP (jedna linia, z ekranu
"Urzadzenia" w aplikacji Wicero albo z panelu admina).

Bledy zglaszane jako WiceroError z polem kind:
  'offline' - brak internetu / serwer nie odpowiada
  'token'   - brak pliku tokenu albo serwer go nie uznal
  'limit'   - AbleLab Studio: limit publikacji (HTTP 429); message - tekst serwera
            do przeczytania ("Dzis juz 3 publikacje. Nastepna jutro.")
  'server'  - inny blad serwera (szczegoly w wicero.log)
"""

import json
import logging
import os
import time

import ap_log

try:  # Python 2.7 (AP)
    import urllib2 as _request
    from urllib import urlencode
except ImportError:  # Python 3 (testy)
    import urllib.request as _request
    from urllib.parse import urlencode

BASE_URL = 'https://europe-central2-wicero-d9a70.cloudfunctions.net/api'
# Pierwsze zapytanie po przerwie budzi funkcje (cold start, 2-5 s)
TIMEOUT = 20
# A poem for AbleLab Studio carries the narrator's mp3 (up to 5 MB)
UPLOAD_TIMEOUT = 120

AP_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(AP_DIR, '.wicero_token')
LOG_FILE = os.path.join(AP_DIR, 'wicero.log')

# Wlasny plik (obracany), nie trafia do ap.log.
# PID - kilka procesow AP pisze do tego samego pliku (T10, BUG 2)
_log = ap_log.file_logger('wicero', LOG_FILE, '%(asctime)s [%(process)d] %(levelname)s %(message)s')


class WiceroError(Exception):
    def __init__(self, kind, message):
        Exception.__init__(self, message)
        self.kind = kind
        self.message = message


def _token():
    try:
        with open(TOKEN_FILE, 'r') as f:
            token = f.read().strip()
    except IOError:
        token = ''
    if not token:
        raise WiceroError('token', 'Brak pliku .wicero_token')
    return token


def _loggable(body):
    """The body for the log: a recording (base64) only as its length."""
    if isinstance(body, dict) and body.get('audio'):
        return dict(body, audio='<%d chars>' % len(body['audio']))
    return body


def _call(method, endpoint, params=None, body=None, timeout=TIMEOUT):
    url = BASE_URL + '/' + endpoint
    if params:
        url += '?' + urlencode(params)
    data = json.dumps(body).encode('utf-8') if body is not None else None
    rid = ap_log.request_id()  # the server writes it as req= too (X-Request-ID)
    headers = {'Authorization': 'Bearer ' + _token(), 'X-Request-ID': rid}
    if data is not None:
        headers['Content-Type'] = 'application/json'

    _log.info('REQUEST %s %s body=%s req=%s', method, url, json.dumps(_loggable(body)), rid)
    req = _request.Request(url, data, headers)
    req.get_method = lambda: method
    start = time.time()
    try:
        response = _request.urlopen(req, timeout=timeout)
        result = json.loads(response.read().decode('utf-8'))
        _log.info('RESPONSE %s %s -> %s req=%s s=%s', method, endpoint, json.dumps(result), rid,
                  ap_log.took(start))
        return result
    except _request.HTTPError as e:
        try:
            error = json.loads(e.read().decode('utf-8')).get('error', '')
        except Exception:
            error = ''
        _log.error('ERROR %s %s -> HTTP %d %s req=%s s=%s', method, endpoint, e.code, json.dumps(error), rid,
                   ap_log.took(start))
        if e.code == 401:
            raise WiceroError('token', 'Nieprawidlowy token')
        if e.code == 429 and error:
            raise WiceroError('limit', error)
        raise WiceroError('server', 'HTTP %d' % e.code)
    except Exception as e:
        # URLError, timeout, SSL - z punktu widzenia uzytkownika: brak polaczenia
        _log.error('ERROR %s %s -> %r req=%s s=%s', method, endpoint, e, rid, ap_log.took(start))
        raise WiceroError('offline', 'Brak polaczenia')


def get_senders():
    """Rozmowy (kafle na planszy nadawcow), posortowane po nazwie:
    [{'conversationId', 'name', 'newCount', 'say',
      'types': [{'type', 'label', 'newCount', 'say'}]}]
    Takze dawne kontakty - historia zostaje (ADR-0011)."""
    return _call('GET', 'v1/conversations', params={'voice': 'pl'})['conversations']


def get_messages(conversation_id, material_type='youtube'):
    """Otrzymane filmy rozmowy w kolejnosci playlisty. Kazdy element:
    {'conversationId', 'messageId', 'videoId', 'url', 'title', 'thumbnailUrl',
     'comment', 'senderName', 'status', 'isNew', 'say'}
    'say' - gotowy tekst dla milena_say na ekranie przed filmem."""
    messages = _call('GET', 'v1/conversations/%s/messages' % conversation_id, params={
        'type': material_type, 'direction': 'in', 'order': 'playlist', 'voice': 'pl',
    })['messages']
    items = []
    for m in messages:
        item = dict(m)
        item.update(m['content'])  # videoId, url, title, thumbnailUrl
        items.append(item)
    return items


def _event(item, event):
    return _call('POST', 'v1/conversations/%s/messages/%s/events'
                 % (item['conversationId'], item['messageId']), body={'event': event})


def mark_opened(item):
    """Wejscie na ekran przed filmem."""
    return _event(item, 'opened')


def mark_viewed(item):
    """Obejrzane 85% filmu."""
    return _event(item, 'viewed')


def get_recipients(exclude=None):
    """Komu mozna przeslac film: rozmowy z aktualnymi kontaktami (aktywne
    konta), bez rozmowy exclude (z niej przyszedl film), posortowane po nazwie."""
    return [c for c in get_senders()
            if c['canSend'] and c['conversationId'] != exclude]


def send_film(conversation_id, film, comment=None):
    """Przeslij film do rozmowy.
    film: {'url': link YouTube} - nowy film, albo
          {'forwardFrom': {'conversationId', 'messageId'}} - przekazanie
          filmu z Wicero (u odbiorcy "przekazany", bez pochodzenia).
    comment - komentarz (AP na razie bez - miejsce na pozniej)."""
    if 'forwardFrom' in film:
        body = {'forwardFrom': film['forwardFrom']}
    else:
        body = {'type': 'youtube', 'url': film['url']}
    body['comment'] = comment
    return _call('POST', 'v1/conversations/%s/messages' % conversation_id, body=body)


def get_notifications(startup=False):
    """Lista tekstow do przeczytania teraz (moze byc pusta) - osobno dla
    kazdego urzadzenia. startup=True przy starcie AP - wymusza przypomnienie
    o nieotwartych."""
    return _call('POST', 'v1/notifications', body={'startup': startup})['say']


# --- AbleLab Studio: the user's poems (ablelab-plany #61, #115) -------------

def my_works():
    """The user's works in AbleLab Studio: [{"workId", "kind", "source",
    "visibility", ...}] - a poem has kind "poem" and source = its id in Kompan."""
    return _call('GET', 'v1/studio/works')['works']


def upload_poem(poem):
    """{"source", "title", "text", "audio"} from Kompan (kompan_client.poem_for_studio):
    a new private work, or new files of the poem's work -> {"workId", ...}."""
    return _call('POST', 'v1/studio/poems', body=poem, timeout=UPLOAD_TIMEOUT)


def publish_work(work_id):
    """The work becomes public; the limit of publications - WiceroError('limit')."""
    return _call('POST', 'v1/studio/works/%s/publish' % work_id, body={})


def withdraw_work(work_id):
    """The work is hidden again (nothing is deleted)."""
    return _call('POST', 'v1/studio/works/%s/withdraw' % work_id, body={})
