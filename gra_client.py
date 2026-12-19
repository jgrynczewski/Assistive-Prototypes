# -*- coding: utf-8 -*-
"""Klient HTTP serwera gry (repo ap-gra: kontener Docker, port 8766).

API: github.com/jgrynczewski/ap-gra, docs/api.md. Serwer niczego nie
pamieta - stan gry ("state") trzyma klient: zapis w ~/.ap-gra/zapis.json
(po kazdym wyborze), razem z odkrytymi zakonczeniami; kazda gra osobno
(save_file). Gra wybierana parametrem game (domyslnie Tajemnica zegara).

Nagrania narratora (WAV) pobierane z serwera do ~/.ap-gra/nagrania/ -
nazwa pliku zalezy od tekstu i glosu, wiec raz pobrane nie starzeja sie.
Kafelki i klatki animacji gier z kreatora - do ~/.ap-gra/gry/<id>/ (gra
z kreatora sie nie zmienia, wiec tez pobierane raz).

Bledy: GraError(kind)
  'offline' - serwer gry nie odpowiada (kontener nie dziala)
  'state'   - zapis nie pasuje do scenariusza (np. po aktualizacji gry)
  'server'  - inny blad (szczegoly w gra.log)
"""

import os
import json
import logging
import time
import urllib2

import ap_log

BASE_URL = 'http://localhost:8766'
TIMEOUT = 10

AP_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(AP_DIR, 'gra.log')
DATA_DIR = os.path.join(os.path.expanduser('~'), '.ap-gra')
SAVE_FILE = os.path.join(DATA_DIR, 'zapis.json')
AUDIO_DIR = os.path.join(DATA_DIR, 'nagrania')
GAMES_DIR = os.path.join(DATA_DIR, 'gry')

# Its own file (rotated), not passed on to ap.log
_log = ap_log.file_logger('gra', LOG_FILE, '%(asctime)s %(levelname)s %(message)s')


class GraError(Exception):
    def __init__(self, kind, message=''):
        Exception.__init__(self, message)
        self.kind = kind
        self.message = message


def _request(method, path, body=None):
    url = BASE_URL + path
    data = json.dumps(body) if body is not None else None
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
        _log.error('%s %s -> HTTP %s %s req=%s s=%s', method, url, e.code, error, req, ap_log.took(start))
        if e.code == 400:
            raise GraError('state', error)
        raise GraError('server', 'HTTP %s' % e.code)
    except Exception as e:  # URLError, timeout, socket
        _log.error('%s %s -> %r req=%s s=%s', method, url, e, req, ap_log.took(start))
        raise GraError('offline', str(e))


#-----------------------------------------------------------------------------
# Gry na serwerze: identyfikator = nazwa scenariusza (scenariusz/<id>.md w ap-gra)
DEFAULT_GAME = 'sala_pod_zegarem'   # Tajemnica zegara


def _path(path, game):
    return '%s?game=%s' % (path, game or DEFAULT_GAME)


def health(game=None):
    """{"ok", "title", "endings", "recordings", "interface"}"""
    return _request('GET', _path('/v1/health', game))


def games():
    """[{"id", "title", "endings", "builtin", "title_audio", "kafelek", "animacja"}]
    - gry wbudowane i gotowe gry z kreatora."""
    return _request('GET', '/v1/games')['games']


def start(game=None):
    return _request('POST', _path('/v1/start', game), {})


def view(state, game=None):
    """Widok sceny z zapisu (Kontynuuj)."""
    return _request('POST', _path('/v1/view', game), {'state': state})


def choose(state, number, game=None):
    return _request('POST', _path('/v1/choose', game), {'state': state, 'option': number})


#-----------------------------------------------------------------------------
def fetch_file(url, path):
    """Plik z serwera (url - pelny adres) do path, jesli jeszcze go nie ma;
    zwraca path albo None. Wywolywac poza watkiem GUI."""
    if os.path.exists(path):
        return path
    try:
        directory = os.path.dirname(path)
        if not os.path.isdir(directory):
            os.makedirs(directory)
        data = urllib2.urlopen(url, timeout=TIMEOUT).read()
        partial = path + '.part'
        with open(partial, 'wb') as f:
            f.write(data)
        os.rename(partial, path)
        return path
    except Exception as e:
        _log.error('plik %s -> %r', url, e)
        return None


def audio_file(audio, base=None):
    """Lokalna sciezka nagrania ({"url", "duration"} z widoku) albo None.
    base - adres serwera (domyslnie serwer gry; kreator - kreator_client).
    Pobiera, jesli jeszcze go nie ma. Wywolywac poza watkiem GUI."""
    if not audio:
        return None
    name = str(audio['url'].rsplit('/', 1)[-1])  # <skrot>.wav - ASCII; str dla pygame
    return fetch_file((base or BASE_URL) + audio['url'], os.path.join(AUDIO_DIR, name))


def tile_file(game):
    """Kafelek gry z kreatora (wpis z games()) - lokalna sciezka albo None."""
    if not game.get('kafelek'):
        return None
    return fetch_file(BASE_URL + game['kafelek'], os.path.join(GAMES_DIR, str(game['id']), 'kafelek.png'))


def frame_files(game):
    """Klatki animacji gry z kreatora (wpis z games()) - lista lokalnych
    sciezek (pusta, gdy animacji nie ma albo brakuje klatki)."""
    animation = game.get('animacja')
    if not animation:
        return []
    directory = os.path.join(GAMES_DIR, str(game['id']), 'animacja')
    paths = []
    for number in range(int(animation['klatki'])):
        name = '%04d.png' % number
        path = fetch_file(BASE_URL + animation['adres'] + name, os.path.join(directory, name))
        if path is None:
            return []
        paths.append(path)
    return paths


#-----------------------------------------------------------------------------
def save_file(game=None):
    """Zapis osobno dla kazdej gry; Tajemnica zegara - dawny zapis.json."""
    game = game or DEFAULT_GAME
    if game == DEFAULT_GAME:
        return SAVE_FILE
    return os.path.join(DATA_DIR, 'zapis_%s.json' % game)


def load_save(game=None):
    """{"state": {...} | None, "endings": [id, ...]} - pusty, gdy brak zapisu."""
    try:
        with open(save_file(game)) as f:
            save = json.load(f)
        return {'state': save.get('state'), 'endings': list(save.get('endings', []))}
    except (IOError, ValueError):
        return {'state': None, 'endings': []}


def write_save(save, game=None):
    path = save_file(game)
    try:
        if not os.path.isdir(DATA_DIR):
            os.makedirs(DATA_DIR)
        partial = path + '.part'
        with open(partial, 'w') as f:
            json.dump(save, f)
        os.rename(partial, path)
    except (IOError, OSError) as e:
        _log.error('zapis gry: %r', e)
