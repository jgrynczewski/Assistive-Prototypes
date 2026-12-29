#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-
"""Plansza GRY PRZYGODOWE (kafelek na planszy gier, new_games.py): gry
czytane na glos z serwera ap-gra - wbudowane (Tajemnica zegara, Ostatnia
zwrotka) i stworzone przez uzytkownika z AI (kreator gier,
docs/kreator-gier.md w ap-gra).

Uklad 3 x 5, skanowanie jak na innych planszach (wiersze -> przyciski):
    gra | gra | gra | gra | gra
    gra | gra | gra | gra | gra
    gra | gra | gra | DALEJ | POWRÓT
Gry od najnowszej: tworzone teraz, gry z kreatora, na koncu wbudowane.
STWÓRZ GRĘ - pomysl na gre z Kompanem (umiejetnosc Gry, ap-gra #170) - tylko raz, po
wszystkich grach na ostatniej stronie (decyzja 2026-11-21: na poczatku kazdej
strony zachecal bardziej do tworzenia niz do grania). Gier na strone jest
PER_PAGE; wiecej - DALEJ przechodzi na nastepna strone (z ostatniej na
pierwsza). Lista jest budowana z serwera przy kazdym powrocie na plansze -
nowa gra pojawia sie bez zmiany kodu AP. Gdy jakas gra sie tworzy, plansza
sprawdza co REFRESH ms, czy juz gotowa, i sama podmienia kafelek (bez
przerywania skanowania).

Kafelki: gry wbudowane - ich ikony; gry z kreatora - obrazek z serwera
(pierwsza klatka animacji) z tytulem; gra w trakcie tworzenia i nieudana -
napis, a po wybraniu komunikat glosowy. Tytuly czyta glos narratora.
"""

import os, sys, logging, datetime

import wx
import wx.lib.buttons as bt
from pygame import mixer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gra_client
import kreator_client
import kompan_client
from modules import board, gra, kompan
from modules.board import say, resume

_log = logging.getLogger('gra')

ROWS, COLUMNS = 3, 5
PER_PAGE = ROWS * COLUMNS - 2   # bez DALEJ i POWRÓT; STWÓRZ GRĘ liczy sie jak gra (ostatnia)
FAILED_DAYS = 3                 # nieudana gra widoczna (z komunikatem) tyle dni
REFRESH = 30000                 # [ms] co ile sprawdzac, czy tworzona gra jest gotowa

# Ikony gier wbudowanych, w tej kolejnosci na poczatku listy
BUILTIN = [('sala_pod_zegarem', 'icons/new_games/tajemnica_zegara.png'),
           ('ostatnia_zwrotka', 'icons/new_games/ostatnia_zwrotka.png')]
# Nazwy gier wbudowanych w AP (inne niz tytul scenariusza: "Sala pod zegarem")
# i ich nagrania w AP - czytane przy skanowaniu kafelka zamiast tytulu z serwera
BUILTIN_NAMES = {'sala_pod_zegarem': (u'Tajemnica zegara', 'sounds/tajemnica_zegara.ogg'),
                 'ostatnia_zwrotka': (u'Ostatnia zwrotka', 'sounds/ostatnia_zwrotka.ogg')}


#=============================================================================
def _voice(interface, name, fallback):
    """(tekst, nagranie, dlugosc) stalego przycisku z serwera."""
    item = interface.get(name) or {}
    return (item.get('text') or fallback, item.get('path'), (item.get('audio') or {}).get('duration'))


def _recent(created):
    """Czy nieudana gra jest z ostatnich FAILED_DAYS dni ("2026-11-08T12:00:00")."""
    try:
        when = datetime.datetime.strptime(created[:19], '%Y-%m-%dT%H:%M:%S')
    except (TypeError, ValueError):
        return False
    return datetime.datetime.now() - when < datetime.timedelta(days=FAILED_DAYS)


def _tiles_view(data):
    """Co widac na kafelkach - czy odswiezona lista cos zmienia."""
    return [(tile['key'], tile['kind'], tile['title']) for tile in data['tiles']]


def load_tiles():
    """W watku: kafelki z serwera gry i kreatora, z nagraniami tytulow i
    obrazkami. Serwer gry nie dziala - GraError; kreator nie dziala - bez
    gier w trakcie tworzenia i bez STWÓRZ GRĘ (komunikat po wybraniu)."""
    health = gra_client.health()
    interface = health.get('interface', {})
    for item in interface.values():
        item['path'] = gra_client.audio_file(item.get('audio'))
    try:
        made = kreator_client.games()
        creator = kreator_client.health().get('interface', {})
        for item in creator.values():
            item['path'] = kreator_client.audio_file(item.get('audio'))
    except gra_client.GraError:
        made, creator = [], {}

    games = gra_client.games()
    # Od najnowszej: gry z kreatora maja id z czasem stworzenia (g20261121_185611_...);
    # wbudowane na koncu, w kolejnosci BUILTIN
    order = [gid for gid, icon in BUILTIN]
    made_games = sorted([g for g in games if not g.get('builtin')], key=lambda g: g['id'], reverse=True)
    builtin = sorted([g for g in games if g.get('builtin')],
                     key=lambda g: (order.index(g['id']) if g['id'] in order else len(order), g['id']))
    icons = dict(BUILTIN)
    tiles = []
    # Gry w trakcie tworzenia i nieudane (najnowsze) - na samym poczatku
    ready = set(g['id'] for g in games)
    for task in sorted(made, key=lambda t: t.get('utworzona') or '', reverse=True):
        if task['status'] == 'w_toku' or (task['status'] == 'nieudana' and _recent(task.get('utworzona'))):
            tiles.append({'key': 'TWORZONA:%s' % task['id'], 'kind': task['status'], 'title': task['tytul'],
                          'path': None, 'duration': None})
        elif task['status'] == 'gotowa' and task['gra'] not in ready:
            _log.warning('gra %s gotowa w kreatorze, a nie ma jej na serwerze gry', task['gra'])
    for game in made_games + builtin:
        title_audio = game.get('title_audio')
        tiles.append({'key': 'GRA:%s' % game['id'], 'kind': 'gra', 'title': game['title'], 'info': game,
                      'icon': icons.get(game['id']),
                      'image': None if game.get('builtin') else gra_client.tile_file(game),
                      'path': gra_client.audio_file(title_audio),
                      'duration': (title_audio or {}).get('duration')})
    return {'tiles': tiles, 'interface': interface, 'creator': creator}


class _BuildError(Exception):
    kind = 'build'  # error_text: not "offline" - the general error text


def open_przygody(parent, failed=None):
    """Wejscie z planszy gier. parent.stoper jest zatrzymany przez wywolujacego.
    failed() - called when the board could not be loaded (parent stays)."""

    def on_success(data):
        try:
            AdventuresBoard(parent, data).Show(True)
        except Exception:
            # As when loading failed: the parent goes on (the error is still logged)
            say(gra.error_text(_BuildError()))
            if failed:
                failed()
            resume(parent)
            raise
        parent.Hide()

    def on_error(e):
        say(gra.error_text(e))
        if failed:
            failed()
        resume(parent)

    gra.run_in_thread(load_tiles, on_success, on_error)


#=============================================================================
class AdventuresBoard(board.Board):

    title = 'AP Gry przygodowe'

    def __init__(self, parent, data):
        self.data = data
        self.page = 0
        self.bitmaps = {}        # klucz kafelka -> bitmapa (rozmiar staly)
        self.voicePaths = {}
        self.channel = None
        self.sounds = {}
        self.shownOnce = False
        self.loading = False
        buttons = [{'key': 'POLE%d' % i, 'text': u''} for i in range(ROWS * COLUMNS)]
        board.Board.__init__(self, parent, buttons, rows=ROWS, columns=COLUMNS)
        self.showPage(0)
        self.refresher = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._checkMade, self.refresher)
        self.refresher.Start(REFRESH)

    #-------------------------------------------------------------------------
    def _tileSize(self):
        """Rozmiar obrazka na przycisku: komorka siatki minus marginesy."""
        width = (self.winWidth - (COLUMNS + 1) * self.xBorder) / COLUMNS
        height = (self.winHeight - (ROWS + 1) * self.xBorder - 2 * self.yBorder) / ROWS
        return max(32, int(width * 0.9)), max(32, int(height * 0.85))

    def makeButton(self, parent, button, font):
        b = bt.GenBitmapButton(parent, -1, bitmap=wx.EmptyBitmap(*self._tileSize()), name=button['key'])
        b.SetBackgroundColour(self.backgroundColour)
        b.SetBezelWidth(3)
        b.Bind(self.pressEvent(), self.onPress)
        return b

    def _canvas(self):
        width, height = self._tileSize()
        bitmap = wx.EmptyBitmap(width, height)
        dc = wx.MemoryDC()  # wx 2.8: bez bitmapy w konstruktorze
        dc.SelectObject(bitmap)
        dc.SetBackground(wx.Brush(self.backgroundColour))
        dc.Clear()
        return bitmap, dc, width, height

    def _text(self, dc, text, top, bottom, width, size):
        """Wysrodkowany, zawijany tekst miedzy top a bottom."""
        while True:
            dc.SetFont(wx.Font(size, wx.SWISS, wx.NORMAL, wx.BOLD))
            lines = gra.wrap(dc, text, width * 0.92).split(u'\n')
            lineHeight = dc.GetTextExtent(u'ĄŻgj')[1]
            if lineHeight * len(lines) <= bottom - top or size <= 8:
                break
            size -= 2
        dc.SetTextForeground(self.textColour)
        y = top + (bottom - top - lineHeight * len(lines)) / 2.0
        for line in lines:  # wx 2.8: wspolrzedne calkowite
            dc.DrawText(line, int((width - dc.GetTextExtent(line)[0]) / 2), int(y))
            y += lineHeight

    def _scaled(self, path, width, height):
        image = wx.Image(path)
        if not image.IsOk():
            return None
        scale = min(width / float(image.GetWidth()), height / float(image.GetHeight()))
        return image.Scale(max(1, int(image.GetWidth() * scale)), max(1, int(image.GetHeight() * scale)),
                           wx.IMAGE_QUALITY_HIGH).ConvertToBitmap()

    def _bitmap(self, tile):
        """Bitmapa kafelka (raz na kafelek)."""
        if tile['key'] in self.bitmaps:
            return self.bitmaps[tile['key']]
        bitmap, dc, width, height = self._canvas()
        size = self.tableFontSize * 2 / 3
        picture = None
        if tile.get('icon'):
            picture = self._scaled(self.pathToAP + tile['icon'], width, height)
            if picture:
                dc.DrawBitmap(picture, (width - picture.GetWidth()) // 2, (height - picture.GetHeight()) // 2, True)
        elif tile.get('image'):
            # Gra z kreatora: obrazek nad tytulem
            band = int(height * 0.28)
            picture = self._scaled(tile['image'], width, height - band)
            if picture:
                dc.DrawBitmap(picture, (width - picture.GetWidth()) // 2, 0, True)
                self._text(dc, tile['title'], height - band, height, width, size)
        if picture is None:
            note = {'w_toku': u'(tworzy się)', 'nieudana': u'(nie udało się)'}.get(tile['kind'])
            text = tile['title'] + (u'\n' + note if note else u'')
            self._text(dc, text, 0, height, width, size)
        dc.SelectObject(wx.NullBitmap)
        self.bitmaps[tile['key']] = bitmap
        return bitmap

    #-------------------------------------------------------------------------
    def _items(self):
        """Gry, a po nich (tylko raz, na koncu) STWÓRZ GRĘ - nagranie z
        kreatora; kreator nie dziala - milena."""
        text, path, duration = _voice(self.data['creator'], 'stworz_gre', u'Stwórz grę')
        return self.data['tiles'] + [{'key': 'NOWA', 'kind': 'przycisk', 'title': text.upper(), 'path': path,
                                      'duration': duration}]

    def pages(self):
        return max(1, (len(self._items()) + PER_PAGE - 1) // PER_PAGE)

    def showPage(self, page, keepScanning=False):
        """Kafelki strony: gry strony (na ostatniej po nich STWÓRZ GRĘ), puste
        pola, DALEJ (gdy jest wiecej stron), POWRÓT. keepScanning - skanowanie
        idzie dalej bez zmian (podmiana kafelka, gdy gra sie stworzyla)."""
        self.page = page % self.pages()
        interface = self.data['interface']
        slots = self._items()[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        while len(slots) < ROWS * COLUMNS - 2:
            slots.append({'key': 'PUSTE'})
        if self.pages() > 1:
            text, path, duration = _voice(interface, 'dalej', u'Dalej')
            slots.append({'key': 'DALEJ', 'kind': 'przycisk', 'title': text.upper(), 'path': path,
                          'duration': duration})
        else:
            slots.append({'key': 'PUSTE'})
        slots.append({'key': 'POWROT'})

        self.slots = dict((slot['key'], slot) for slot in slots)
        self.labels = []
        for slot, b in zip(slots, self.buttonWindows):
            key = slot['key']
            if key == 'PUSTE':
                b.SetBitmapLabel(self._file('icons/modules/puste.png'))
            elif key == 'POWROT':
                b.SetBitmapLabel(self._file('icons/back.png'))
            else:
                b.SetBitmapLabel(self._bitmap(slot))
                self.speech[key] = slot['title']
                self.voicePaths[key] = slot.get('path')
                name = BUILTIN_NAMES.get((slot.get('info') or {}).get('id'))
                if name:  # gra wbudowana: nazwa z AP - nagranie AP, bez niego milena
                    sound = self.pathToAP + name[1]
                    self.speech[key] = name[0]
                    self.voicePaths[key] = sound if os.path.exists(sound) else None
            b.SetName(key)
            b.Refresh()
            self.labels.append(key)
        if not keepScanning:
            self.resetScanning()
            self._clearHighlight()
        self.Layout()

    def _file(self, path):
        if path not in self.bitmaps:
            self.bitmaps[path] = wx.BitmapFromImage(wx.Image(self.pathToAP + path))
        return self.bitmaps[path]

    #-------------------------------------------------------------------------
    def refresh(self, automatic=False):
        """Lista gier od nowa (powrot z gry albo z rozmowy) - w tle.
        automatic - sprawdzenie w trakcie tworzenia gry (_checkMade)."""
        if self.loading:
            return
        self.loading = True

        def on_success(data):
            self.loading = False
            if not self:
                return
            # Bez zmian na planszy, gdy: nic nowego; kreator chwilowo nie odpowiada
            # (kafelek tworzonej gry by zniknal); skanowanie idzie po przyciskach -
            # nacisniecie mogloby wybrac inna gre niz przeczytana. Kolejna proba za REFRESH.
            if automatic and (_tiles_view(data) == _tiles_view(self.data)
                              or not data['creator'] or self.flag == 'columns'):
                return
            self.data = data
            self.bitmaps = dict((k, v) for k, v in self.bitmaps.items() if k.startswith('icons/'))
            self.showPage(self.page, keepScanning=automatic)

        def on_error(e):
            self.loading = False  # zostaje stara lista; gra sama powie, gdy serwer nie dziala

        gra.run_in_thread(load_tiles, on_success, on_error)

    def _checkMade(self, event):
        """Co REFRESH ms: serwery pytane tylko, gdy plansza jest widoczna i jakas gra sie tworzy."""
        if self.IsShown() and any(tile['kind'] == 'w_toku' for tile in self.data['tiles']):
            self.refresh(automatic=True)

    def Show(self, show=True):
        result = board.Board.Show(self, show)
        if show and self.shownOnce:
            self.refresh()
        self.shownOnce = self.shownOnce or show
        return result

    def onExit(self):
        self.refresher.Stop()
        board.Board.onExit(self)

    #-------------------------------------------------------------------------
    def _voice(self, name):
        """Kafelek przy skanowaniu: nagranie tytulu glosem narratora; bez
        nagrania - milena (Board)."""
        path = self.voicePaths.get(name)
        if path:
            if path not in self.sounds:
                try:
                    self.sounds[path] = mixer.Sound(path)
                except Exception as e:
                    _log.error('nagranie %s: %r', path, e)
                    self.sounds[path] = None
            if self.sounds[path] is not None:
                if self.channel is not None:
                    self.channel.stop()
                self.channel = self.sounds[path].play()
                return
        board.Board._voice(self, name)

    def _say(self, interface, name, fallback):
        """Komunikat glosem narratora (nagranie kreatora) albo milena."""
        text, path, duration = _voice(interface, name, fallback)
        sound = None
        if path:
            try:
                sound = mixer.Sound(path)
            except Exception as e:
                _log.error('nagranie %s: %r', path, e)
        if sound is not None:
            sound.play()
        else:
            say(text)

    def onSelect(self, key):
        slot = self.slots.get(key) or {}
        if key == 'NOWA':
            self.stoper.Stop()
            # Kompan thinks up the idea with the user; the creator makes the game, and the
            # end of the session comes back here (Show -> refresh: the new game is being made)
            kompan.open_kompan(self, lambda: kompan_client.skill_start('gry'), back_on_end=True)
        elif key == 'DALEJ':
            self.showPage(self.page + 1)
        elif key.startswith('GRA:'):
            info = slot['info']
            self.stoper.Stop()
            gra.open_gra(self, info['id'], None if info.get('builtin') else info)
        elif key.startswith('TWORZONA:'):
            if slot.get('kind') == 'nieudana':
                self._say(self.data['creator'], 'nieudana', u'Nie udało się stworzyć tej gry.')
            else:
                self._say(self.data['creator'], 'w_trakcie', u'Ta gra jeszcze się tworzy.')
