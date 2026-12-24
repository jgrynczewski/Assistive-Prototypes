# -*- coding: utf-8 -*-
"""Klient HTTP kreatora gier (repo ap-gra: usluga ap-gra-kreator, port 8767;
docs/api.md -> "Kreator gier", docs/kreator-gier.md).

Kazde zapytanie wraca od razu - AI pracuje w tle, a plansza rozmowy pyta
co sekunde o stan (status "mysli" -> "pytanie" / "podsumowanie" / ...).
Nagrania pytan pobiera gra_client.audio_file(audio, BASE_URL).

Bledy: gra_client.GraError(kind) - 'offline' (kreator nie dziala),
'state' (zapytanie nie pasuje do stanu rozmowy, HTTP 409), 'server'.
"""

import json
import logging
import time
import urllib2

import ap_log
import gra_client

BASE_URL = 'http://localhost:8767'
TIMEOUT = 10

_log = logging.getLogger('gra')


def _request(method, path, body=None, base=BASE_URL):
    """base - inny serwer o tych samych zasadach (kompan_client)."""
    url = base + path
    data = json.dumps(body) if body is not None else ('{}' if method == 'POST' else None)
    req = ap_log.request_id()  # the service writes it as req= too (X-Request-ID)
    request = urllib2.Request(url, data, {'Content-Type': 'application/json', 'X-Request-ID': req})
    request.get_method = lambda: method
    start = time.time()
    try:
        response = urllib2.urlopen(request, timeout=TIMEOUT)
        result = json.loads(response.read())
        seconds = ap_log.took(start)
        _log.log(ap_log.request_level(method, seconds), '%s %s -> %s s req=%s', method, url, seconds, req)
        return result
    except urllib2.HTTPError as e:
        try:
            error = json.loads(e.read()).get('error', '')
        except Exception:
            error = ''
        # 409: the request no longer fits the state (e.g. WROC just as the screen changed) - the
        # board shows the current state, nothing is wrong: a warning, not an error in the report
        level = logging.WARNING if e.code == 409 else logging.ERROR
        _log.log(level, '%s %s -> HTTP %s %s req=%s s=%s', method, url, e.code, error, req, ap_log.took(start))
        if e.code == 409:
            raise gra_client.GraError('state', error)
        raise gra_client.GraError('server', 'HTTP %s' % e.code)
    except Exception as e:  # URLError, timeout, socket
        _log.error('%s %s -> %r req=%s s=%s', method, url, e, req, ap_log.took(start))
        raise gra_client.GraError('offline', str(e))


def health():
    """{"ok", "ai", "nagrania", "interface"} - ai: czy jest klucz API."""
    return _request('GET', '/v1/kreator/health')


def start():
    """Nowa rozmowa - stan (zwykle status "mysli")."""
    return _request('POST', '/v1/kreator/rozmowy')


def state(cid):
    return _request('GET', '/v1/kreator/rozmowy/%s' % cid)


def answer(cid, number):
    return _request('POST', '/v1/kreator/rozmowy/%s/odpowiedz' % cid, {'opcja': number})


def back(cid):
    return _request('POST', '/v1/kreator/rozmowy/%s/wroc' % cid)


def stop(cid):
    return _request('POST', '/v1/kreator/rozmowy/%s/przerwij' % cid)


def games():
    """Gry z kreatora: [{"id", "gra", "tytul", "status", "krok", ...}] -
    status w_toku / gotowa / nieudana."""
    return _request('GET', '/v1/kreator/gry')['gry']


def audio_file(audio):
    return gra_client.audio_file(audio, BASE_URL)
