# -*- coding: utf-8 -*-
"""Klient HTTP Kompana (repo ap-gra: usluga ap-gra-kompan, port 8768;
docs/api.md -> "Kompan", docs/kompan.md).

Jak kreator_client: kazde zapytanie wraca od razu - AI pracuje w tle, a plansza
pyta co sekunde o stan (status "mysli" -> "pytanie" / "blad" / "limit").

Bledy: gra_client.GraError(kind) - 'offline' (Kompan nie dziala), 'state'
(zapytanie nie pasuje do stanu rozmowy, HTTP 409), 'server'.
"""

import os

import gra_client
import kreator_client

# Testy bez ruszania danych uzytkownika: AP_KOMPAN_URL=http://localhost:8769
# python ap.py - Kompan testowy (ap-gra: usluga ap-gra-kompan-test)
BASE_URL = os.environ.get('AP_KOMPAN_URL', 'http://localhost:8768')


# A poem for AbleLab Studio: Piper records the whole poem first
STUDIO_TIMEOUT = 60


def _request(method, path, body=None, timeout=kreator_client.TIMEOUT):
    return kreator_client._request(method, path, body, BASE_URL, timeout)


def health():
    """{"ok", "ai", "nagrania", "interface", "ostatnia"} - ai: czy jest klucz
    API; ostatnia: {"id", "tytul", "etykieta", "audio"} albo None."""
    return _request('GET', '/v1/kompan/health')


def start():
    """Nowa rozmowa - stan (zwykle status "mysli")."""
    return _request('POST', '/v1/kompan/rozmowy')


def letters_start():
    """NAPISZ LIST: a session of the "listy" skill - the same screens and
    /rozmowy/{id}/... calls; at the end status "koniec" (entry screen)."""
    return _request('POST', '/v1/kompan/rozmowy', {'umiejetnosc': 'listy'})


def poem_start(poem, goal=None):
    """Board "Wiersze": a conversation about a poem - poem "nowy" (NAPISZ
    WIERSZ) or the id of a saved one (POPRAW Z KOMPANEM); goal "wyslij" -
    WYŚLIJ KOMUŚ (Kompan asks to whom, the poem goes as it is)."""
    body = {'wiersz': poem}
    if goal:
        body['cel'] = goal
    return _request('POST', '/v1/kompan/rozmowy', body)


def skill_start(name):
    """A skill started from its own tile: "gry" - STWÓRZ GRĘ on the games
    board (ap-gra #170). Status "przekaz" when no game can be made now."""
    return _request('POST', '/v1/kompan/rozmowy', {'umiejetnosc': name})


def state(cid):
    return _request('GET', '/v1/kompan/rozmowy/%s' % cid)


def answer(cid, number):
    return _request('POST', '/v1/kompan/rozmowy/%s/odpowiedz' % cid, {'opcja': number})


def back(cid):
    return _request('POST', '/v1/kompan/rozmowy/%s/wroc' % cid)


def come_back(cid):
    """WRÓĆ DO ROZMOWY."""
    return _request('POST', '/v1/kompan/rozmowy/%s/powrot' % cid)


def leave(cid):
    """ZAKOŃCZ - tylko zapis w logu, rozmowa zostaje."""
    return _request('POST', '/v1/kompan/rozmowy/%s/wyjscie' % cid)


def notes():
    """CO O MNIE WIESZ: {"wpisy": [{"id", "tekst", "przypuszczenie", "audio"}]}."""
    return _request('GET', '/v1/kompan/notatki')


def remove_note(nid):
    """To nieprawda, usuń - zwraca liste jak notes()."""
    return _request('POST', '/v1/kompan/notatki/%s/usun' % nid)


def mailbox_start(mode):
    """WIADOMOŚCI: mode 'nowe' (czekajace po kolei) albo 'lista' (osoby).
    Stan jak w rozmowie, status "poczta"; na koniec "koniec"; po ODPOWIEDZ -
    stan nowej rozmowy."""
    return _request('POST', '/v1/kompan/poczta/start', {'tryb': mode})


def mailbox_answer(number):
    return _request('POST', '/v1/kompan/poczta/odpowiedz', {'opcja': number})


def mailbox_back():
    return _request('POST', '/v1/kompan/poczta/wroc')


def mailbox_later():
    """PÓŹNIEJ na ogloszeniu przy wejsciu: nowe przestaja byc nowe."""
    return _request('POST', '/v1/kompan/poczta/pozniej')


def notifications(startup=False):
    """Teksty do przeczytania poza Kompanem (Notifier w modules/wicero.py) -
    jak wicero_client.get_notifications."""
    return _request('POST', '/v1/kompan/powiadomienia', {'startup': startup})['say']


def audio_file(audio):
    return gra_client.audio_file(audio, BASE_URL)


def poems():
    """Board "Wiersze": [{"id", "tytul", "utworzono", "zmieniono", "wersje"}], newest first."""
    return _request('GET', '/v1/kompan/wiersze')['wiersze']


def poem(pid):
    """The whole poem: {"id", "tytul", "tekst", ...}."""
    return _request('GET', '/v1/kompan/wiersze/%s' % pid)


def remove_poem(pid):
    """USUŃ after Tak: the server keeps the file in wiersze/usuniete/; returns
    the list like poems()."""
    return _request('POST', '/v1/kompan/wiersze/%s/usun' % pid)['wiersze']


def poem_for_studio(pid):
    """A poem ready for AbleLab Studio: {"source", "title", "text", "audio"}
    (the narrator's mp3 in base64 or None) - AP sends it to Wicero as it is."""
    return _request('GET', '/v1/kompan/wiersze/%s/studio' % pid, timeout=STUDIO_TIMEOUT)
