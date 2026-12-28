#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-
"""Modul Gra - gra przygodowa czytana na glos (repo ap-gra).

Serwer gry dziala w kontenerze Docker na tym komputerze (port 8766) -
tutaj tylko wyswietlanie, czytanie i skanowanie. Komunikacja:
gra_client.py (katalog AP).

Ekran (GameBoard):
    tekst sceny - wypisywany w takt czytania (nagrania narratora z serwera)
    z prawej    - scenka (modules/scenka.py): zegar z ludzikami, ogrod willi,
                  a w grach z kreatora - ich animacja (klatki z serwera)
    opcje 2-4   - szerokie przyciski jeden pod drugim
    POWTORZ / WYJDZ - w rzedzie pod opcjami
Skanowanie - po przyciskach od gory (jak ekran przed filmem w Wicero),
dopiero po przeczytaniu tekstu; po dwoch pustych przejsciach - uspienie.
Opcje i przyciski czyta glos narratora (nie milena).

NarratedBoard - wspolna czesc z plansza rozmowy z AI (modules/kreator.py):
uklad, czytanie tekstu w takt nagran, skanowanie glosem narratora,
"Twój wybór:".

Zapis gry (gra_client): po kazdej scenie; przy wejsciu, gdy jest zapis -
KONTYNUUJ / NOWA GRA.

Uruchomienie bez ap.py (z katalogu AP): python2.7 modules/gra.py
"""

import os, sys, time, threading, logging

import wx
from pygame import mixer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gra_client
# Film YouTube / Wicero w tle gra dalej w trakcie gry - decyzja uzytkownika
# 2026-11-04 (bez background.pause)
from modules import board, scenka
from modules.board import say, resume

_log = logging.getLogger('gra')

MAX_OPTIONS = 4
LINE_PAUSE = 600            # [ms] przerwa miedzy liniami tekstu (jak miedzy zdaniami w nagraniu)
PARAGRAPH_PAUSE = 1000      # [ms] przed nowym akapitem
TYPE_TICK = 40              # [ms] krok wypisywania tekstu
CHARS_PER_SECOND = 14.0     # tempo wypisywania linii bez nagrania
OPTION_PAUSE = 2000         # [ms] po przeczytaniu przycisku, zanim skanowanie przejdzie dalej
                            # (parametr gameOptionPause w pliku parameters)
CONFIRM_PAUSE = 150         # [ms] miedzy "Twój wybór:" a nazwa opcji
AFTER_CONFIRM = 500         # [ms] po potwierdzeniu, przed nastepna scena


#=============================================================================
def run_in_thread(target, on_success, on_error):
    """target() w watku; wynik / GraError do GUI przez wx.CallAfter."""
    def worker():
        try:
            result = target()
        except gra_client.GraError as e:
            wx.CallAfter(on_error, e)
            return
        except Exception as e:  # blad w kodzie - nie zostawiac AP bez odpowiedzi
            _log.exception('gra')
            wx.CallAfter(on_error, gra_client.GraError('server', repr(e)))
            return
        wx.CallAfter(on_success, result)
    t = threading.Thread(target=worker)
    t.daemon = True
    t.start()


def error_text(error):
    if error.kind == 'offline':
        return u'Gra nie jest uruchomiona.'
    return u'Wystąpił błąd gry.'


def open_gra(parent, game=None, info=None):
    """Wejscie z planszy GRY PRZYGODOWE (modules/przygody.py): sprawdz
    serwer, pobierz nagrania przyciskow (i klatki animacji gry z kreatora -
    info: wpis z gra_client.games()), pokaz gre. Kazda gra ma osobny zapis.
    parent.stoper jest zatrzymany przez wywolujacego."""

    def load():
        health = gra_client.health(game)
        for item in health.get('interface', {}).values():
            item['path'] = gra_client.audio_file(item.get('audio'))
        frames = gra_client.frame_files(info) if info else []
        return health, frames

    def on_success(result):
        health, frames = result
        fps = ((info or {}).get('animacja') or {}).get('fps')
        GameBoard(parent, health, gra_client.load_save(game), game, frames, fps).Show(True)
        parent.Hide()

    def on_error(e):
        say(error_text(e))
        resume(parent)

    run_in_thread(load, on_success, on_error)


def prepare(view):
    """W watku: pobierz nagrania widoku; dopisz 'path' do kazdego 'audio'."""
    for item in view['lines'] + view['options']:
        item['path'] = gra_client.audio_file(item.get('audio'))
    ending = view.get('ending')
    if ending:
        ending['path'] = gra_client.audio_file(ending.get('audio'))
        ending['label_path'] = gra_client.audio_file(ending.get('label_audio'))
    return view


#=============================================================================
def wrap(dc, text, width):
    """Zawijanie wierszy z gory (a nie w trakcie wypisywania - slowa nie
    przeskakuja do nastepnej linii). Spacje -> nowe linie; dlugosc tekstu
    bez zmian, wiec pozycja wypisywania jest ta sama."""
    result = list(text)
    lineStart, lastSpace = 0, -1
    for i, ch in enumerate(text):
        if ch == u'\n':
            lineStart, lastSpace = i + 1, -1
            continue
        if ch == u' ':
            lastSpace = i
        if lastSpace > lineStart and dc.GetTextExtent(text[lineStart:i + 1])[0] > width:
            result[lastSpace] = u'\n'
            lineStart, lastSpace = lastSpace + 1, -1
    return u''.join(result)


class TextPanel(wx.Panel):
    """Tekst sceny rysowany recznie: przerwa miedzy akapitami = pol linii,
    wypisywanie po znaku (show), a gdy tekst sie nie miesci - mniejsza
    czcionka (najwyzej o MIN_SCALE). Caly tekst ma byc widoczny - limit
    dlugosci sceny pilnuje ap-gra (engine/screen.py), to tylko zabezpieczenie."""

    PARAGRAPH_GAP = 0.5
    MIN_SCALE = 0.7

    def __init__(self, parent, size, colour, background, margin):
        wx.Panel.__init__(self, parent, -1)
        self.SetBackgroundStyle(wx.BG_STYLE_CUSTOM)
        self.baseSize = size
        self.colour = colour
        self.background = background
        self.margin = margin
        self.text = u''
        self.wrapped = u''
        self.typed = 0
        self.font = self._font(size)
        self.lineHeight = size
        self.fitLog = None
        self.Bind(wx.EVT_PAINT, self.onPaint)
        self.Bind(wx.EVT_SIZE, self.onSize)

    def _font(self, size):
        return wx.Font(size, wx.SWISS, wx.NORMAL, wx.NORMAL)

    def setText(self, text):
        self.text = text
        self.typed = 0
        self._fit()
        self.Refresh(False)

    def show(self, typed):
        """Pokaz pierwsze `typed` znakow tekstu."""
        self.typed = typed
        self.Refresh(False)

    def _height(self, wrapped, lineHeight):
        return sum(lineHeight * self.PARAGRAPH_GAP if line == u'' else lineHeight
                   for line in wrapped.split(u'\n'))

    def _fit(self):
        width, height = self.GetClientSize()
        width -= 2 * self.margin
        height -= 2 * self.margin
        if width <= 0 or height <= 0:
            self.wrapped = self.text
            self.fitLog = None
            return
        dc = wx.ClientDC(self)
        size = self.baseSize
        while True:
            font = self._font(size)
            dc.SetFont(font)
            wrapped = wrap(dc, self.text, width)
            lineHeight = int(dc.GetTextExtent(u'ĄŻgj')[1] * 1.1)
            fits = self._height(wrapped, lineHeight) <= height
            if fits or size <= self.baseSize * self.MIN_SCALE:
                break
            size -= 1
        if size < self.baseSize:
            # Board name and text length only (no text content). A smaller font
            # is expected (INFO); a warning only when even MIN_SCALE is not
            # enough and the text may be cut off.
            # Logged on the next paint (onPaint), not here: before the window
            # is shown _fit runs at a transient small size and would raise
            # false warnings; a later onSize refits and replaces this entry.
            screen = type(self.GetTopLevelParent()).__name__
            if fits:
                self.fitLog = (logging.INFO,
                               'tekst zmniejszony (%s, %d znakow) - czcionka %d zamiast %d',
                               (screen, len(self.text), size, self.baseSize))
            else:
                self.fitLog = (logging.WARNING,
                               'tekst nie miesci sie nawet w czcionce %d zamiast %d (%s, %d znakow) - moze byc uciety',
                               (size, self.baseSize, screen, len(self.text)))
        else:
            self.fitLog = None
        self.font, self.wrapped, self.lineHeight = font, wrapped, lineHeight

    def onSize(self, event):
        self._fit()
        self.Refresh(False)
        event.Skip()

    def onPaint(self, event):
        if self.fitLog:
            # once per fit, at the size the text is actually drawn
            level, message, args = self.fitLog
            self.fitLog = None
            _log.log(level, message, *args)
        dc = wx.BufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.background))
        dc.Clear()
        dc.SetFont(self.font)
        dc.SetTextForeground(self.colour)
        y = self.margin
        for line in self.wrapped[:self.typed].split(u'\n'):
            if line == u'':
                y += int(self.lineHeight * self.PARAGRAPH_GAP)
            else:
                dc.DrawText(line, self.margin, y)
                y += self.lineHeight


#=============================================================================
class NarratedBoard(board.Board):
    """Plansza z tekstem czytanym przez narratora i opcjami pod nim.

    Podklasa podaje: bottomButtons() - stale przyciski w rzedzie pod opcjami
    (ostatni dochodzi do prawego marginesu), sidePanel(parent) - panel z prawej
    strony tekstu albo None, onSelect(key). interface - przyciski z
    nagraniami ({nazwa: {"text", "audio", "path"}} z serwera), voiceKeys -
    [(klucz przycisku, nazwa w interface)]."""

    columnsOnly = True
    # Places for answers above the fixed buttons; a board may have more (Kompan)
    maxOptions = MAX_OPTIONS

    def __init__(self, parent, interface, voiceKeys):
        self.interface = interface
        self.segments = []       # (przed, tekst, sciezka nagrania, dlugosc [s])
        self.readId = 0          # rosnie przy kazdym czytaniu - stare wywolania sie koncza
        self.later = None
        self.channel = None
        self.sounds = {}
        self.voicePaths = {}     # klucz przycisku -> nagranie
        self.voiceDurations = {} # klucz przycisku -> dlugosc nagrania [s]
        self.voiceDelay = None   # dlugosc wlasnie czytanego przycisku (timerUpdate)
        self.busy = False
        self.side = None

        buttons = [{'key': 'OPCJA%d' % i, 'text': u''} for i in range(1, self.maxOptions + 1)]
        buttons += self.bottomButtons()
        board.Board.__init__(self, parent, buttons, rows=1, columns=len(buttons))
        self.stoper.Stop()  # skanowanie - dopiero po przeczytaniu tekstu

        self.typer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._type, self.typer)

        # Przerwa po przeczytaniu przycisku, zanim skanowanie przejdzie dalej
        # (czas na zastanowienie): parametr gameOptionPause [ms] w pliku parameters
        self.optionPause = getattr(self, 'gameOptionPause', OPTION_PAUSE)

        for key, name in voiceKeys:
            item = self.interface.get(name, {})
            self.voicePaths[key] = item.get('path')
            self.voiceDurations[key] = (item.get('audio') or {}).get('duration')
            self.speech[key] = item.get('text')
        # Starszy serwer (bez nagrania "Twój wybór:") - przeczyta milena
        self.speech['WYBRALES'] = self.speech.get('WYBRALES') or u'Twój wybór'

    def bottomButtons(self):
        return []

    def sidePanel(self, parent):
        return None

    #-------------------------------------------------------------------------
    def createGui(self):
        self.vbox = wx.BoxSizer(wx.VERTICAL)

        self.topPanel = wx.Panel(self, -1)
        self.topPanel.SetBackgroundColour(self.backgroundColour)
        self.text = TextPanel(self.topPanel, self.tableFontSize * 3 / 5, self.textColour,
                              self.backgroundColour, 2 * self.xBorder)
        box = wx.BoxSizer(wx.HORIZONTAL)
        box.Add(self.text, 1, wx.EXPAND)
        # Z prawej scenka - ok. 1/3 szerokosci, rusza sie caly czas
        self.side = self.sidePanel(self.topPanel)
        if self.side is not None:
            self.side.SetMinSize((self.winWidth / 3, -1))
            box.Add(self.side, 0, wx.EXPAND)
        self.topPanel.SetSizer(box)
        # Tekst wyzszy niz opcje razem (6 : 4 + 1) - limit dlugosci sceny w ap-gra
        # (engine/screen.py) jest liczony dla tego ukladu
        self.vbox.Add(self.topPanel, 6, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, self.xBorder)

        font = wx.Font(self.tableFontSize * 2 / 3, wx.SWISS, wx.NORMAL, wx.BOLD)
        self.windows = {}
        self.optionWindows = []
        for button in self.buttons[:self.maxOptions]:
            b = self.makeButton(self, button, font)
            self.windows[button['key']] = b
            self.optionWindows.append(b)
            self.vbox.Add(b, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, self.xBorder)

        # Stale przyciski na cala szerokosc, ostatni dochodzi do prawego
        # marginesu jak w innych planszach - przy sterowaniu przelacznikiem kursor
        # myszy stoi w prawym dolnym rogu i klikniecie musi trafic w przycisk
        # Ktory przycisk jest ostatni, zalezy od ekranu (czesc bywa ukryta) -
        # odstep po prawej ustawia setButtons (_fitBottom)
        bottom = wx.BoxSizer(wx.HORIZONTAL)
        for button in self.buttons[self.maxOptions:]:
            b = self.makeButton(self, button, font)
            self.windows[button['key']] = b
            bottom.Add(b, 1, wx.EXPAND | wx.RIGHT, self.xBorder)
        self.vbox.Add(bottom, 1, wx.EXPAND | wx.ALL, self.xBorder)
        self.bottomSizer = bottom

        self.buttonWindows = []
        self.SetSizer(self.vbox)

    #-------------------------------------------------------------------------
    def setButtons(self, options, bottom):
        """options: [(klucz, napis, nagranie, dlugosc nagrania [s])] - na
        przyciskach opcji, od gory; bottom - klucze stalych przyciskow
        widocznych pod opcjami. Skanowanie: opcje, potem stale przyciski."""
        if len(options) > len(self.optionWindows):
            # Never drop answers silently: the user would not know they exist
            _log.error(u'%s: %d answers, only %d places - not shown: %s', self.__class__.__name__, len(options),
                       len(self.optionWindows), u', '.join(o[1] for o in options[len(self.optionWindows):]))
        keys, windows = [], []
        for i, b in enumerate(self.optionWindows):
            if i < len(options):
                key, label, path, duration = options[i]
                b.SetName(key)  # Board czyta przycisk po nazwie (_voice)
                b.SetLabel(label)
                self.speech[key] = label
                self.voicePaths[key] = path
                self.voiceDurations[key] = duration
                self.vbox.Show(b, True)
                keys.append(key)
                windows.append(b)
            else:
                self.vbox.Show(b, False)
        for button in self.buttons[self.maxOptions:]:
            key = button['key']
            self.windows[key].Show(key in bottom)
            if key in bottom:
                keys.append(key)
                windows.append(self.windows[key])

        self.labels = keys
        self.buttonWindows = windows
        self.numberOfColumns = [len(keys)]
        self.maxColumns = [2 * len(keys)]
        self._fitBottom(bottom)
        self._clearHighlight()
        self.Layout()

    def _fitBottom(self, bottom):
        """Ostatni WIDOCZNY staly przycisk dochodzi do prawego marginesu - tam
        stoi kursor myszy (przelacznik klika w prawym dolnym rogu). Gdy ukryty
        jest ostatni z listy (np. START na ekranie powitalnym), odstep po
        prawej przy poprzednim zostawial pusty pas pod kursorem i klikniecie
        nie trafialo (2026-11-23, ekran powitalny u Radka)."""
        shown = [button['key'] for button in self.buttons[self.maxOptions:] if button['key'] in bottom]
        for button in self.buttons[self.maxOptions:]:
            key = button['key']
            item = self.bottomSizer.GetItem(self.windows[key])
            if item is not None:
                item.SetFlag(wx.EXPAND | (0 if shown and key == shown[-1] else wx.RIGHT))

    def _interfaceOption(self, key, label):
        """Staly przycisk (np. KONTYNUUJ / NOWA GRA) na miejscu opcji."""
        return (key, label, self.voicePaths.get(key), self.voiceDurations.get(key))

    #-------------------------------------------------------------------------
    # Czytanie i wypisywanie tekstu

    def setSegments(self, segments):
        self.segments = segments
        self.text.setText(u''.join(before + text for before, text, path, duration in segments))

    def startReading(self):
        """Tekst od poczatku, w takt nagran; potem skanowanie."""
        self.stopReading()
        self.readId += 1
        self.segment = -1
        self.typed = 0        # ile znakow tekstu juz wypisane
        self.text.show(0)
        self._nextSegment(self.readId)

    def stopReading(self):
        self.readId += 1
        self.stoper.Stop()
        self.typer.Stop()
        if self.later:
            self.later.Stop()
            self.later = None
        self._stopVoice()
        self._clearHighlight()

    def _nextSegment(self, readId):
        if not self or readId != self.readId:
            return
        self.segment += 1
        if self.segment >= len(self.segments):
            self._doneReading()
            return
        before = self.segments[self.segment][0]
        pause = 0 if self.segment == 0 else (PARAGRAPH_PAUSE if before == u'\n\n' else LINE_PAUSE)
        if self.segments[self.segment][2] is None and not self.segments[self.segment][3]:
            pause = 0  # tekst bez czytania (np. "Masz zapisaną grę.") - od razu
        self.later = wx.CallLater(max(pause, 1), self._playSegment, readId)

    def _playSegment(self, readId):
        if not self or readId != self.readId:
            return
        self.later = None
        before, text, path, duration = self.segments[self.segment]
        if path:
            self._play(path)
        if not duration:
            duration = len(text) / CHARS_PER_SECOND if path else 0
        self.segmentStart = time.time()
        self.segmentDuration = duration
        self.segmentFrom = self.typed + len(before)
        self.segmentTo = self.segmentFrom + len(text)
        self.typer.Start(TYPE_TICK)
        self._type(None)

    def _type(self, event):
        if not self or self.segment < 0 or self.segment >= len(self.segments):
            self.typer.Stop()
            return
        elapsed = time.time() - self.segmentStart
        done = self.segmentDuration <= 0 or elapsed >= self.segmentDuration
        if done:
            position = self.segmentTo
        else:
            fraction = elapsed / self.segmentDuration
            position = self.segmentFrom + int((self.segmentTo - self.segmentFrom) * fraction)
        if position != self.typed or done:
            self.typed = position
            self.text.show(position)
        if done:
            self.typer.Stop()
            self._nextSegment(self.readId)

    def _doneReading(self):
        self.resetScanning()
        resume(self)

    #-------------------------------------------------------------------------
    # Dzwiek

    def _sound(self, path):
        if path not in self.sounds:
            try:
                self.sounds[path] = mixer.Sound(path)
            except Exception as e:
                _log.error('nagranie %s: %r', path, e)
                self.sounds[path] = None
        return self.sounds[path]

    def _play(self, path):
        self._stopVoice()
        sound = self._sound(path)
        if sound is None:
            return False
        self.channel = sound.play()
        return True

    def _stopVoice(self):
        if self.channel is not None:
            self.channel.stop()
            self.channel = None

    def _voice(self, name):
        """Przycisk przy skanowaniu - glosem narratora; bez nagrania - milena.
        Zapamietuje dlugosc czytania - timerUpdate czeka, az sie skonczy."""
        self.voiceDelay = self._speak(name)

    def _speak(self, name):
        """Przeczytaj przycisk; zwraca dlugosc czytania [s] (dla mileny - szacunek)."""
        path = self.voicePaths.get(name)
        if path and self._play(path):
            return self.voiceDurations.get(name) or len(self.speech.get(name) or u'') / CHARS_PER_SECOND
        text = self.speech.get(name)
        if text:
            say(text)
            return 0.5 + len(text) / CHARS_PER_SECOND
        return 0

    def timerUpdate(self, event):
        """Jak w Board, ale nastepny krok skanowania dopiero po przeczytaniu
        przycisku i przerwie na zastanowienie (optionPause) - nigdy szybciej
        niz zwykle tempo skanowania (timeGap)."""
        self.voiceDelay = None
        board.Board.timerUpdate(self, event)
        if not self or self.control == 'tracker' or not self.stoper.IsRunning():
            return
        interval = self.timeGap
        if self.voiceDelay:
            interval = max(self.timeGap, int(self.voiceDelay * 1000) + self.optionPause)
        self.stoper.Start(interval)

    #-------------------------------------------------------------------------
    def _confirm(self, key, then):
        """"Twój wybór:" + nazwa wybranego przycisku (podswietlony kolorem wyboru
        przez Board.onPress), potem then(). Naciśniecia w tym czasie - bez skutku."""
        self.busy = True
        self.stoper.Stop()
        self._stopVoice()
        self.readId += 1
        readId = self.readId

        def step(stage):
            if not self or readId != self.readId:
                return
            if stage == 0:
                delay = self._speak('WYBRALES')
                self.later = wx.CallLater(int(delay * 1000) + CONFIRM_PAUSE, step, 1)
            elif stage == 1:
                delay = self._speak(key)
                self.later = wx.CallLater(int(delay * 1000) + AFTER_CONFIRM, step, 2)
            else:
                self.later = None
                self.busy = False
                then()

        step(0)

    def onExit(self):
        if not self:
            return
        self.stopReading()
        if self.side is not None:
            self.side.stop()
        board.Board.onExit(self)


#=============================================================================
class GameBoard(NarratedBoard):

    title = 'AP Gra'

    def __init__(self, parent, health, save, game=None, frames=None, fps=None):
        self.game = game  # None - gra domyslna (Tajemnica zegara)
        self.frames = frames or []  # klatki animacji gry z kreatora (sciezki)
        self.fps = fps
        self.health = health
        self.save = save
        self.view = None

        NarratedBoard.__init__(self, parent, health.get('interface', {}),
                               [('POWTORZ', 'powtorz'), ('WYJDZ', 'wyjdz'),
                                ('KONTYNUUJ', 'kontynuuj'), ('NOWA_GRA', 'nowa_gra'),
                                ('WYBRALES', 'wybrales')])

        self.setSegments([])
        self.setButtons([], repeat=False)  # do czasu pobrania pierwszej sceny
        if self.save.get('state'):
            self.showMenu()
        else:
            self.newGame()

    def bottomButtons(self):
        return [{'key': 'POWTORZ', 'bitmap': 'icons/pilots/musicPilot/10_repeat.png'},
                {'key': 'WYJDZ', 'bitmap': 'icons/back.png'}]

    def sidePanel(self, parent):
        return scenka.Scenka(parent, scenka.sceneFor(self.game, self.frames, self.fps))

    def setButtons(self, options, repeat=True):
        """Skanowanie: opcje, potem POWTORZ (gdy repeat) i WYJDZ."""
        NarratedBoard.setButtons(self, options, ['POWTORZ', 'WYJDZ'] if repeat else ['WYJDZ'])

    #-------------------------------------------------------------------------
    # Ekrany

    def showMenu(self):
        """Jest zapis gry: KONTYNUUJ / NOWA GRA."""
        title = self.health.get('title') or u''
        # Najpierw przyciski (uklad), potem tekst - dopasowanie tekstu do pola
        self.setButtons([self._interfaceOption('KONTYNUUJ', u'Kontynuuj'),
                         self._interfaceOption('NOWA_GRA', u'Nowa gra')],
                        repeat=False)
        self.setSegments([(u'', title, None, 0), (u'\n\n', u'Masz zapisaną grę.', None, 0)])
        self.startReading()

    def newGame(self):
        if not self:  # okno zamkniete w trakcie komunikatu
            return
        self.save['state'] = None
        self.load(lambda: gra_client.start(self.game))

    def load(self, request):
        """request() -> widok (w watku), potem pokaz scene."""
        if self.busy:
            return
        self.busy = True
        self.stopReading()

        def on_success(view):
            self.busy = False
            if self:
                self.showView(view)

        def on_error(e):
            self.busy = False
            if not self:
                return
            if e.kind == 'state':  # zapis nie pasuje do nowej wersji gry
                self.save['state'] = None
                gra_client.write_save(self.save, self.game)
                board.say_then(u'Zapis gry nie pasuje do nowej wersji. Zaczynamy od początku.',
                               self.newGame)
            else:
                board.say_then(error_text(e), self.onExit)

        run_in_thread(lambda: prepare(request()), on_success, on_error)

    def showView(self, view):
        self.view = view
        ending = view.get('ending')

        if ending:
            self.save['state'] = None
            if ending['id'] not in self.save['endings']:
                self.save['endings'].append(ending['id'])
        else:
            self.save['state'] = view['state']
        gra_client.write_save(self.save, self.game)

        segments = [(line['before'], line['text'], line.get('path'),
                     (line.get('audio') or {}).get('duration'))
                    for line in view['lines']]
        if ending:
            found = len(self.save['endings'])
            segments += [
                (u'\n\n', ending['title'], ending.get('path'),
                 (ending.get('audio') or {}).get('duration')),
                (u'\n', ending['label'], ending.get('label_path'),
                 (ending.get('label_audio') or {}).get('duration')),
                (u'\n', u'Odkryte zakończenia: %d z %d.' % (found, ending['total']), None, 0),
            ]
            options = [self._interfaceOption('NOWA_GRA', u'Nowa gra')]
        else:
            options = [('OPCJA%d' % o['number'], o['text'], o.get('path'),
                        (o.get('audio') or {}).get('duration'))
                       for o in view['options']]
        self.setButtons(options)  # najpierw uklad, potem dopasowanie tekstu
        self.setSegments(segments)
        self.startReading()

    #-------------------------------------------------------------------------
    def onSelect(self, key):
        if self.busy:
            return
        if key == 'POWTORZ':
            self.startReading()
        elif key == 'WYJDZ':
            self.onExit()
        elif key == 'KONTYNUUJ':
            state = self.save['state']
            self._confirm(key, lambda: self.load(lambda: gra_client.view(state, self.game)))
        elif key == 'NOWA_GRA':
            self._confirm(key, self.newGame)
        elif key.startswith('OPCJA'):
            state = self.view['state']
            number = int(key[len('OPCJA'):])
            self._confirm(key, lambda: self.load(lambda: gra_client.choose(state, number, self.game)))


#=============================================================================
class _Standalone(wx.Frame):
    """Rodzic zastepujacy nowe.py przy samodzielnym uruchomieniu.
    Powrot do rodzica (Show / stoper.Start) konczy program."""

    control = 'switch'
    timeGap = 1000

    def __init__(self):
        wx.Frame.__init__(self, None, -1, 'AP Gra (test)')
        self.stoper = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda event: self.Destroy(), self.stoper)

    def Show(self, show=True):
        if show:
            wx.CallAfter(self.Destroy)
        return True


if __name__ == '__main__':
    # Test modulu bez ap.py / nowe.py - uruchamiac z katalogu AP:
    #     python2.7 modules/gra.py
    app = wx.App(False)
    open_gra(_Standalone())
    app.MainLoop()
