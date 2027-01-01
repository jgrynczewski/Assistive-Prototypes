#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-
"""Plansza KOMPAN - rozmowa z AI na dowolny temat (repo ap-gra: usluga
ap-gra-kompan, docs/kompan.md). Wejscie: kafelek KOMPAN na planszy NOWE.

Ekran jak w grze (gra.NarratedBoard): u gory wypowiedz czytana glosem
narratora, pod nia 2-4 odpowiedzi od AI, na dole Blisko, Inne propozycje, Zmień
temat, WRÓĆ, ZAKOŃCZ.

The skills screen first (ablelab-plany #175): "Co robimy?" - ROZMOWA, WIADOMOŚCI,
WIERSZE, GRY. ROZMOWA is the entry screen: WRÓĆ DO ROZMOWY (z tematem), NOWA
ROZMOWA, NAPISZ LIST (umiejetnosc Listy, ten sam ekran) albo CO O MNIE WIESZ
(wpisy, ktore Kompan zapamietal, po jednym: Dalej, To nieprawda, usuń,
Wystarczy). WIERSZE and GRY open the boards of the tiles Wiersze and Gry
przygodowe; leaving them comes back to the skills screen. WRÓĆ on the entry
screen and on the first screen of WIADOMOŚCI goes back to the skills screen.

Od czasu do czasu, w przerwie w rozmowie, serwer pokazuje przeglad nowych
wpisow (status "przeglad"): ekran jak pytanie, ale bez stalych odpowiedzi i
bez WRÓĆ. Tak samo przekazanie czegos bliskim (status "przekaz"): komu, potem
Wyślij / Popraw / Nie wysyłaj; wysyla serwer. I wiadomosc od kogos czytana w
trakcie rozmowy (status "czytanie").

WIADOMOŚCI (korespondencja, etap 5): przy wejsciu "Masz nową wiadomość. Pisze
Mama." - PRZECZYTAJ / PÓŹNIEJ; na ekranie wejscia przycisk WIADOMOŚCI (n).
Ekrany poczty robi serwer (status "poczta"), plansza pokazuje je jak pytanie;
WRÓĆ - poziom wyzej; ODPOWIEDZ - serwer zaczyna rozmowe, plansza przechodzi
do niej; "koniec" - the screen it was opened from (skills or entry).

AP nie czeka na AI, tylko
mowi "Myślę..." i co sekunde pyta o stan; WRÓĆ nie pyta AI. Inaczej niz tam:
rozmowa nie ma konca. ZAKOŃCZ znaczy "na razie wychodze", a rozmowa czeka na
serwerze, takze po restarcie. Calosc jest zapisana w logu na serwerze
(dane-kompan/rozmowy/<id>/log.jsonl w ap-gra).
"""

import os, sys, logging, time

import wx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gra_client
import kompan_client
from modules import board, gra
from modules.board import build, say, resume

_log = logging.getLogger('gra')

POLL = 1000            # [ms] co ile pytac o stan, gdy AI mysli
MAX_POLL_ERRORS = 10   # tyle nieudanych pytan pod rzad - Kompan przestal dzialac
MIN_FONT = 8
# "Myślę...": the user often went back thinking nothing happens (ablelab-plany #165).
# Scanning (WRÓĆ / ZAKOŃCZ) starts this long after "Myślę..." is shown, and
# "Jeszcze chwila..." is said every STILL_WORKING_EVERY while the AI thinks
THINKING_SCAN_AFTER = 25000  # [ms]
STILL_WORKING_EVERY = 10000  # [ms]
# Answers from the AI stay 2-4 (the server's rule); more places only for fixed
# lists: "Jaka to sprawa?" in Listy (7 topics) and the entry screen (5 buttons)
MAX_OPTIONS = 7

# Stany rozmowy (kompan/rozmowa.py w ap-gra)
MYSLI, PYTANIE, BLAD, LIMIT, PRZEGLAD, PRZEKAZ = 'mysli', 'pytanie', 'blad', 'limit', 'przeglad', 'przekaz'
CZYTANIE = 'czytanie'
# Ekrany WIADOMOŚCI (kompan/skrzynka.py w ap-gra)
POCZTA, KONIEC = 'poczta', 'koniec'

# Plansza otwarta - Notifier (modules/wicero.py) nie oglasza wtedy wiadomosci Kompana
ACTIVE = False

# Stale odpowiedzi w dolnym rzedzie, w kolejnosci z serwera (pole "stale")
FIXED = ['BLISKO', 'INNE', 'ZMIEN']

# The screen the end of WIADOMOŚCI or of a letter goes back to (KompanBoard.home)
SKILLS, ENTRY = 'skills', 'entry'


def error_text(error):
    if error.kind == 'offline':
        return u'Kompan nie jest uruchomiony.'
    return u'Wystąpił błąd Kompana.'


def open_kompan(parent, begin=None, back_on_end=False):
    """Kafelek KOMPAN: sprawdz serwer, pobierz nagrania przyciskow, pokaz
    plansze. parent.stoper jest zatrzymany przez wywolujacego.
    begin - from the "Wiersze" board (modules/wiersze.py): a call starting
    the conversation right away (e.g. kompan_client.poem_start), without the
    entry screen; ZAKOŃCZ goes back to that board.
    back_on_end - the session's end (status "koniec") goes back to that board
    too, not to the entry screen (STWÓRZ GRĘ on the games board, #170)."""

    def load():
        health = kompan_client.health()
        for item in health.get('interface', {}).values():
            item['path'] = kompan_client.audio_file(item.get('audio'))
        for key in ('ostatnia', 'poczta_ogloszenie', 'poczta_przycisk'):
            item = health.get(key)
            if item:
                item['path'] = kompan_client.audio_file(item.get('audio'))
        return health

    def make(health):
        kompan_board = KompanBoard(parent, health, begin, back_on_end)
        kompan_board.Show(True)
        return kompan_board

    def on_success(health):
        global ACTIVE
        if not health.get('ai'):
            # Brak klucza API w .env.kompan na tym komputerze (ap-gra, docs/kompan.md)
            say(u'Kompan nie jest jeszcze włączony.')
            resume(parent)
            return
        active = ACTIVE
        if build(lambda: make(health)) is None:  # failed while being built - taken down
            ACTIVE = active
            on_error(gra_client.GraError('server', 'board'))
            return
        parent.Hide()

    def on_error(e):
        say(error_text(e))
        resume(parent)

    gra.run_in_thread(load, on_success, on_error)


def load_numbers():
    """W watku: health z nagraniami przycisku WIADOMOŚCI i ostatniej rozmowy."""
    health = kompan_client.health()
    for key in ('ostatnia', 'poczta_przycisk'):
        item = health.get(key)
        if item:
            item['path'] = kompan_client.audio_file(item.get('audio'))
    return health


def _label(item):
    """The text of a button from the server (None - no button)."""
    return item and (item.get('text') or item.get('etykieta'))


def prepare(view):
    """W watku: nagrania wypowiedzi i odpowiedzi (dopisuje 'path')."""
    view['path'] = kompan_client.audio_file(view.get('audio'))
    for option in view.get('opcje', []):
        option['path'] = kompan_client.audio_file(option.get('audio'))
    return view


def prepare_notes(data):
    """W watku: nagrania wpisow (dopisuje 'path'); zwraca liste wpisow."""
    for entry in data['wpisy']:
        entry['path'] = kompan_client.audio_file(entry.get('audio'))
    return data['wpisy']


def paragraphs(segments):
    """Segmenty jako osobne akapity."""
    return [((u'' if i == 0 else u'\n\n'),) + tuple(segment[1:]) for i, segment in enumerate(segments)]


#=============================================================================
class KompanBoard(gra.NarratedBoard):

    title = 'AP Kompan'
    maxOptions = MAX_OPTIONS

    def __init__(self, parent, health, begin=None, back_on_end=False):
        global ACTIVE
        # Kompan opened from a board opened in Kompan (WIERSZE): the outer one is still open
        self.wasActive = ACTIVE
        ACTIVE = True
        self.backOnEnd = back_on_end
        self.latest = health.get('ostatnia')
        self.mailNews = health.get('poczta_ogloszenie')    # "Masz nową wiadomość..." albo None
        self.mailButton = health.get('poczta_przycisk')    # "Wiadomości (n)" albo None
        self.mailWaiting = health.get('poczta_czeka', 0)
        # Instancja testowa: "Kompan, wersja testowa" zawsze slyszalne (nie przerywane przez "Myślę...")
        self.testVersion = health.get('test', False)
        self.inMailbox = False   # ekrany WIADOMOŚCI (zapytania do skrzynki, nie do rozmowy)
        self.cid = None          # identyfikator rozmowy na serwerze
        self.shown = None        # (status, tekst, opcje) pokazane na ekranie
        self.numbers = {}        # klucz stalej odpowiedzi -> numer dla serwera
        self.notes = []          # CO O MNIE WIESZ: wpisy z serwera
        self.noteIndex = 0
        self.seq = 0             # rosnie przy kazdym zapytaniu - stare odpowiedzi pomijane
        self.numbersSeq = 0      # grows with every fetch of the numbers: an older answer is dropped
        self.numbersLoading = False  # back from a board: the numbers are still on their way
        self.polling = False
        self.pollErrors = 0
        self.thinkingSince = None  # time.time() when "Myślę..." was shown; None - the AI is not thinking
        # The skills screen only at the entry from the tile (not with begin: from the boards of poems or games)
        self.withSkills = begin is None
        self.home = SKILLS if self.withSkills else ENTRY  # where the end of WIADOMOŚCI goes back to
        self.screen = None       # SKILLS / ENTRY while one of them is shown (WRÓĆ on the entry screen)
        self.mailCanGoBack = False  # WIADOMOŚCI: the server's WRÓĆ (one level up)
        self.away = False        # the board of poems or games opened from the skills screen
        self.opening = False     # WIERSZE / GRY pressed, its board not shown yet (it may fail to load)

        gra.NarratedBoard.__init__(self, parent, health.get('interface', {}),
                                   [('BLISKO', 'blisko'), ('INNE', 'inne_propozycje'),
                                    ('ZMIEN', 'zmien_temat'), ('WROC', 'wroc'),
                                    ('ZAKONCZ', 'zakoncz'), ('KOMPAN', 'kompan'),
                                    ('DO_ROZMOWY', 'wroc_do_rozmowy'), ('NOWA', 'nowa_rozmowa'),
                                    ('LISTY', 'napisz_list'),
                                    ('WYBRALES', 'wybrales'), ('MYSLE', 'mysle'),
                                    ('BLAD', 'blad'), ('LIMIT', 'limit'),
                                    ('BRAK_INTERNETU', 'brak_internetu'), ('BRAK_SRODKOW', 'brak_srodkow'),
                                    ('CO_WIESZ', 'co_o_mnie_wiesz'), ('DALEJ', 'dalej'),
                                    ('USUN', 'usun'), ('WYSTARCZY', 'wystarczy'),
                                    ('PRZYPUSZCZENIE', 'przypuszczenie'),
                                    ('KONIEC_NOTATEK', 'koniec_notatek'),
                                    ('BRAK_NOTATEK', 'brak_notatek'), ('USUNALEM', 'usunalem'),
                                    ('PRZECZYTAJ', 'przeczytaj'), ('POZNIEJ', 'pozniej'),
                                    ('JESZCZE_CHWILA', 'jeszcze_chwila'),
                                    ('UMIEJETNOSCI', 'umiejetnosci'), ('ROZMOWA', 'rozmowa'),
                                    ('WIERSZE', 'wiersze'), ('GRY', 'gry')])
        # Older server (no "Jeszcze chwila..." recording) - milena says it
        self.speech['JESZCZE_CHWILA'] = self.speech.get('JESZCZE_CHWILA') or u'Jeszcze chwila...'
        self.poller = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._poll, self.poller)
        self.stillWorking = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._stillWorking, self.stillWorking)

        # Piec przyciskow w rzedzie: napisy musza sie zmiescic
        bottom = self.bottomButtons()
        width = (self.winWidth - (len(bottom) + 1) * self.xBorder) / len(bottom) - 2 * self.xBorder
        font = self._fittingFont([button['text'] for button in bottom], width)
        for button in bottom:
            self.windows[button['key']].SetFont(font)

        if begin:
            self.setButtons([], ['ZAKONCZ'])
            self.request(begin)
        elif self.mailNews:
            self.showMailNews()
        elif self.testVersion:  # oznaczenie wersji testowej przed pytaniem
            self.showSkills([self._line('KOMPAN', u'Kompan, wersja testowa'),
                             self._line('UMIEJETNOSCI', u'Co robimy?')])
        else:
            self.showSkills()

    def bottomButtons(self):
        return [{'key': 'BLISKO', 'text': u'Blisko'},
                {'key': 'INNE', 'text': u'Inne propozycje'},
                {'key': 'ZMIEN', 'text': u'Zmień temat'},
                {'key': 'WROC', 'text': u'WRÓĆ'},
                {'key': 'ZAKONCZ', 'text': u'ZAKOŃCZ'}]

    #-------------------------------------------------------------------------
    def _fittingFont(self, texts, width, height=None):
        """Najwieksza czcionka (do tej z gry), w ktorej wszystkie napisy maja
        najwyzej width pikseli: przycisk sam napisu nie zawinie.
        height - also at most this tall (more than 4 answers: lower buttons)."""
        dc = wx.ScreenDC()
        size = self.tableFontSize * 2 / 3
        while True:
            font = wx.Font(size, wx.SWISS, wx.NORMAL, wx.BOLD)
            dc.SetFont(font)
            extents = [dc.GetTextExtent(text) for text in texts]
            if size <= MIN_FONT or (max(w for w, h in extents) <= width and
                                    (not height or max(h for w, h in extents) <= height)):
                return font
            size -= 1

    def setButtons(self, options, bottom):
        self.optionLabels = [option[1] for option in options[:len(self.optionWindows)]]
        self.shownOptions = len(self.optionLabels)
        self._setTextShare(self.text.text)
        self._fitOptions()  # fonts before the layout: a button's minimum height is from its font
        gra.NarratedBoard.setButtons(self, options, bottom)

    def setSegments(self, segments):
        # The text decides how much of the screen it needs (more than 4 answers):
        # set before the text, so it is fitted once at the right size
        if self._setTextShare(u''.join(before + text for before, text, path, duration in segments)):
            self._fitOptions()
            self.Layout()
        gra.NarratedBoard.setSegments(self, segments)

    def _setTextShare(self, text):
        """Up to 4 answers: the text has 6 : 4 + 1 of the screen (as in the games).
        More answers: only as much as the text needs at its full size (a short
        question, e.g. "Jaka to sprawa?", leaves the rest to the buttons), at most
        the old share - the scene length limit in ap-gra (engine/screen.py).
        True - the share has changed."""
        shown = getattr(self, 'shownOptions', 0)
        share = 6
        if shown > 4:
            rows = shown + 1
            height = self._usableHeight() - (shown + 3) * self.xBorder
            # Half a line spare: sizer rounding must not make the text smaller
            need = self._textHeight(text) + 2 * self.text.margin + self.text.baseSize
            share = -(-rows * need // max(1, height - need))
            share = max(2, min(share, (6 * rows + 4) // 5))
        # No minimum height for the text: if buttons need more room, the text gets
        # a little smaller (TextPanel), ZAKOŃCZ never leaves the screen
        if share == getattr(self, 'textShare', None):
            return False
        self.textShare = share
        self.vbox.GetItem(self.topPanel).SetProportion(share)
        return True

    def _textHeight(self, text):
        """The height of the text at its full size in the text panel (as TextPanel._fit)."""
        dc = wx.ScreenDC()
        dc.SetFont(self.text._font(self.text.baseSize))
        width = self._usableWidth() - 2 * self.xBorder - 2 * self.text.margin
        lineHeight = int(dc.GetTextExtent(u'ĄŻgj')[1] * 1.1)
        return int(self.text._height(gra.wrap(dc, text, width), lineHeight))

    def _fitOptions(self):
        shown = getattr(self, 'shownOptions', 0)
        width = self._usableWidth() - 4 * self.xBorder
        # The height from the screen, not from GetSize: the first screen is set
        # before the window is maximized (GetSize is still the small default)
        row = (self._usableHeight() - (shown + 3) * self.xBorder) // (self.textShare + shown + 1)
        height = row - 2 * self.xBorder
        for label, b in zip(self.optionLabels, self.optionWindows):
            b.SetFont(self._fittingFont([label], width, height if height > 0 else None))
            b.Refresh()

    def _usableWidth(self):
        """The width of the maximized window (a side dock makes it narrower)."""
        try:
            return wx.GetClientDisplayRect().width
        except Exception:
            return self.winWidth

    def _usableHeight(self):
        """The height of the maximized window: the screen without panels and
        the title bar (wx.DisplaySize is the whole screen)."""
        try:
            height = wx.GetClientDisplayRect().height
            caption = wx.SystemSettings_GetMetric(wx.SYS_CAPTION_Y)
        except Exception:  # an older wx: the whole screen less a safe margin
            return self.winHeight - 80
        return height - (caption if caption > 0 else 40)

    def _bottom(self, canGoBack):
        return (['WROC'] if canGoBack else []) + ['ZAKONCZ']

    def _line(self, key, fallback):
        """Segment tekstu ze stalego przycisku (nagranie albo milena)."""
        text = self.speech.get(key) or fallback
        return (u'', text, self.voicePaths.get(key), self.voiceDurations.get(key))

    def _showThinking(self, canGoBack):
        self.setButtons([], self._bottom(canGoBack))
        self.setSegments([self._line('MYSLE', u'Myślę...')])
        self.startReading()

    def _stopThinking(self):
        self.thinkingSince = None
        self.stillWorking.Stop()

    def _scanWait(self):
        """[ms] until scanning may start on "Myślę..."; 0 - at once."""
        if self.thinkingSince is None:
            return 0
        return max(0, THINKING_SCAN_AFTER - int((time.time() - self.thinkingSince) * 1000))

    def _doneReading(self):
        # "Myślę..." read: scanning only after THINKING_SCAN_AFTER (a press before does nothing)
        wait = self._scanWait()
        if wait > 0:
            self.resetScanning()
            self.later = wx.CallLater(wait, self._scanAfterThinking, self.readId)
            return
        gra.NarratedBoard._doneReading(self)

    def _scanAfterThinking(self, readId):
        if not self or readId != self.readId:
            return
        self.later = None
        gra.NarratedBoard._doneReading(self)

    def _stillWorking(self, event):
        """Every STILL_WORKING_EVERY while the AI thinks: "Jeszcze chwila...".
        While scanning, scanning waits until it is said."""
        if not self or self.busy or self.thinkingSince is None:
            return
        readId = self.readId
        scanning = self.stoper.IsRunning()
        self.stoper.Stop()
        delay = self._speak('JESZCZE_CHWILA')
        if scanning:
            wx.CallLater(int(delay * 1000) + self.optionPause, self._resumeScanning, readId)

    def _resumeScanning(self, readId):
        if not self or readId != self.readId or self.busy or self.thinkingSince is None:
            return
        resume(self)

    def _item(self, key, item):
        """Przycisk z tekstem i nagraniem od serwera."""
        return (key, item['text'] if 'text' in item else item['etykieta'], item.get('path'),
                (item.get('audio') or {}).get('duration'))

    def showSkills(self, segments=None):
        """The skills screen: ROZMOWA, WIADOMOŚCI (when there is mail), WIERSZE,
        GRY. segments - instead of "Co robimy?" (e.g. after WIADOMOŚCI)."""
        self.inMailbox = False
        self.home = self.screen = SKILLS
        options = [self._interfaceOption('ROZMOWA', u'Rozmowa')]
        if self.mailButton:
            options.append(self._item('WIADOMOSCI', self.mailButton))
        options += [self._interfaceOption('WIERSZE', u'Wiersze'),
                    self._interfaceOption('GRY', u'Gry')]
        self.setButtons(options, ['ZAKONCZ'])
        self.setSegments(paragraphs(segments or [self._line('UMIEJETNOSCI', u'Co robimy?')]))
        self.startReading()

    def openBoard(self, opener):
        """WIERSZE / GRY: the board of that tile over this one; its exit shows
        this one again (Show), with the skills screen."""
        self.stopReading()
        # Presses wait until that board is shown (Kompan hidden: Show(False)) or failed to load
        self.opening = self.busy = True
        opener(self, failed=self._openFailed)

    def _openFailed(self, text):
        """The board of poems or games could not be loaded or built: say why,
        then the skills screen read again, scanning from the start."""
        self.opening = False
        board.say_then(text, self._afterOpenFailed)   # busy: presses wait until then

    def _afterOpenFailed(self):
        if not self:
            return
        self.busy = False
        self.showSkills()

    def Hide(self):
        # wx's Hide does not go through the Show below
        return self.Show(False)

    def Show(self, show=True):
        global ACTIVE
        if not show and self.opening:
            # The board of poems or games is shown: not in Kompan while it is open,
            # so new mail is announced there as everywhere else
            self.opening, self.busy, self.away = False, False, True
            ACTIVE = self.wasActive
        result = gra.NarratedBoard.Show(self, show)
        if show and self.away:
            # Back from the board of poems or games: after its onExit (which restarts
            # scanning here) the skills screen at once, the numbers fetched meanwhile
            self.away = False
            ACTIVE = True
            wx.CallAfter(self._backFromBoard)
        return result

    def _backFromBoard(self):
        if not self:
            return
        self.showSkills()
        mailButton = self.mailButton
        self.numbersSeq += 1
        seq = self.numbersSeq
        self.numbersLoading = True

        def on_success(health):
            if not self or seq != self.numbersSeq:
                return  # a newer fetch (WRÓĆ from WIADOMOŚCI, ...) knows better
            self.numbersLoading = False
            self.latest = health.get('ostatnia')
            self.mailButton = health.get('poczta_przycisk')
            self.mailWaiting = health.get('poczta_czeka', 0)
            # Still on the untouched skills screen and WIADOMOŚCI changed: shown again
            if self.screen == SKILLS and self.IsShown() and not (self.busy or self.away) and \
                    _label(self.mailButton) != _label(mailButton):
                self.showSkills()

        def on_error(e):
            if self and seq == self.numbersSeq:
                self.numbersLoading = False  # unknown: what was known stays

        gra.run_in_thread(load_numbers, on_success, on_error)

    def showEntry(self, segments=None, header=True):
        """Ekran wejscia. segments - tekst zamiast "Kompan" (np. po przejrzeniu
        wpisow albo wiadomosci). header=False - straight from ROZMOWA on the
        skills screen: no "Kompan" header, the buttons are read at once
        (ablelab-plany #186); every other way back keeps it."""
        self.inMailbox = False
        self.home = self.screen = ENTRY
        options = []
        if self.latest:
            options.append(self._item('DO_ROZMOWY', self.latest))
        options += [self._interfaceOption('NOWA', u'Nowa rozmowa'),
                    self._interfaceOption('LISTY', u'Napisz list'),
                    self._interfaceOption('CO_WIESZ', u'Co o mnie wiesz')]
        if self.mailButton:
            options.append(self._item('WIADOMOSCI', self.mailButton))
        self.setButtons(options, (['WROC'] if self.withSkills else []) + ['ZAKONCZ'])
        if not segments and header:
            segments = [self._line('KOMPAN', u'Kompan')]
        self.setSegments(paragraphs(segments or []))
        self.startReading()

    def showMailNews(self):
        """Przy wejsciu: "Masz nową wiadomość. Pisze Mama." - PRZECZYTAJ / PÓŹNIEJ."""
        self.screen = None
        self.setButtons([self._interfaceOption('PRZECZYTAJ', u'Przeczytaj'),
                         self._interfaceOption('POZNIEJ', u'Później')], ['ZAKONCZ'])
        segments = [self._item(u'', self.mailNews)]
        if self.testVersion:  # oznaczenie wersji testowej przed wiadomoscia
            segments = paragraphs([self._line('KOMPAN', u'Kompan, wersja testowa')] + segments)
        self.setSegments(segments)
        self.startReading()

    def refresh(self, segments=None, stayOnError=False):
        """Po WIADOMOŚCIACH: liczby i ostatnia rozmowa mogly sie zmienic. Then
        the screen they were opened from (home): skills or entry.
        stayOnError - back from the board of poems or games: when the server does
        not answer, the skills screen with what is known (no network was needed there)."""
        # This fetch holds the screen (busy) until it ends: nothing newer starts
        # meanwhile; an older one from _backFromBoard is dropped by the count.
        # Until it succeeds the numbers are not known (WIADOMOŚCI asks itself)
        self.numbersSeq += 1
        self.numbersLoading = True

        def on_success(health):
            self.busy = False
            if self:
                self.numbersLoading = False
                self.latest = health.get('ostatnia')
                self.mailButton = health.get('poczta_przycisk')
                self.mailWaiting = health.get('poczta_czeka', 0)
                (self.showSkills if self.home == SKILLS else self.showEntry)(segments)

        def on_error(e):
            self.busy = False
            if self:
                if stayOnError:
                    self.showSkills(segments)
                else:
                    board.say_then(error_text(e), self.onExit)

        self.busy = True
        self.stopReading()
        gra.run_in_thread(load_numbers, on_success, on_error)

    def showNote(self, index, before=None):
        """CO O MNIE WIESZ: wpis numer index (od 0); po ostatnim - ekran wejscia.
        before - segmenty przed wpisem (np. "Usunąłem.")."""
        before = before or []
        self.noteIndex = index
        self.screen = None
        if index >= len(self.notes):
            if self.notes:
                end = self._line('KONIEC_NOTATEK', u'To wszystko, co zapamiętałem.')
            else:
                end = self._line('BRAK_NOTATEK', u'Jeszcze nic o Tobie nie zapamiętałem.')
            self.showEntry(before + [end])
            return
        note = self.notes[index]
        segments = before + [(u'', note['tekst'], note.get('path'), (note.get('audio') or {}).get('duration'))]
        if note.get('przypuszczenie'):
            segments.append(self._line('PRZYPUSZCZENIE', u'To moje przypuszczenie.'))
        self.setButtons([self._interfaceOption('DALEJ', u'Dalej'),
                         self._interfaceOption('USUN', u'To nieprawda, usuń'),
                         self._interfaceOption('WYSTARCZY', u'Wystarczy')],
                        ['ZAKONCZ'])
        self.setSegments(paragraphs(segments))
        self.startReading()

    def notesRequest(self, call, index, before=None):
        """call() -> wpisy (w watku), potem showNote(index)."""
        if self.busy:
            return
        self.busy = True
        self.stopReading()

        def on_success(notes):
            self.busy = False
            if self:
                self.notes = notes
                self.showNote(index, before)

        def on_error(e):
            self.busy = False
            if self:
                board.say_then(error_text(e), self.onExit)

        gra.run_in_thread(lambda: prepare_notes(call()), on_success, on_error)

    def apply(self, view):
        """Pokaz stan rozmowy z serwera (albo ekran WIADOMOŚCI)."""
        status = view['status']
        if status != MYSLI:
            self._stopThinking()
        if status == KONIEC and self.backOnEnd:  # e.g. the game was handed off: the games board again
            self.onExit()
            return
        if status == KONIEC:  # koniec WIADOMOŚCI - the screen they were opened from
            self.shown = None
            segments = [(u'', view['tekst'], view.get('path'), (view.get('audio') or {}).get('duration'))] \
                if view.get('tekst') else None
            # Back to the skills screen needs no network: the server not answering keeps Kompan open
            self.refresh(segments, stayOnError=self.home == SKILLS)
            return
        self.inMailbox = status == POCZTA
        if self.inMailbox:
            self.mailCanGoBack = view['mozna_wrocic']
        if not self.inMailbox:
            self.cid = view['id']
        canGoBack = view['mozna_wrocic']
        if self.inMailbox and self.home == SKILLS:
            # Where the server has no way back - only the people and the queue of
            # new ones (skrzynka.can_go_back in ap-gra): WRÓĆ to the skills
            # screen, the screen before WIADOMOŚCI
            canGoBack = True
        if status == MYSLI:
            if self.thinkingSince is None:
                self.thinkingSince = time.time()
                self.stillWorking.Start(STILL_WORKING_EVERY)
            if self.shown != (MYSLI, canGoBack):  # "Myślę..." czytane raz
                self.shown = (MYSLI, canGoBack)
                self._showThinking(canGoBack)
            if not self.poller.IsRunning():
                self.poller.Start(POLL)
            return
        self.poller.Stop()
        # Z opcjami: przy wyborze osob ten sam tekst ma kolejne strony (Inne osoby)
        shown = (status, view['tekst'], tuple(o['tekst'] for o in view['opcje']))
        if shown == self.shown:
            return
        self.shown = shown
        if status in (PYTANIE, PRZEGLAD, PRZEKAZ, CZYTANIE, POCZTA):
            # Rozmowa moze trwac godzinami, a kazde pytanie to nowe nagrania - w
            # pamieci tylko te z biezacego ekranu. Nic teraz nie gra (stopReading)
            self.sounds = {}
            # Stale odpowiedzi tylko te, ktore podal serwer (w przegladzie, przekazaniu, czytaniu i poczcie - zadne)
            fixed = [key for key, item in zip(FIXED, view['stale'])]
            self.numbers = dict((key, item['numer']) for key, item in zip(FIXED, view['stale']))
            options = [('OPCJA%d' % o['numer'], o['tekst'], o.get('path'),
                        (o.get('audio') or {}).get('duration'))
                       for o in view['opcje']]
            self.setButtons(options, fixed + self._bottom(canGoBack))
            self.setSegments([(u'', view['tekst'], view.get('path'),
                               (view.get('audio') or {}).get('duration'))])
        elif status == LIMIT:
            self.setButtons([], ['ZAKONCZ'])
            self.setSegments([self._line('LIMIT', u'Na dziś muszę już kończyć. Wróćmy do tego jutro.')])
        else:  # BLAD
            self.setButtons([], self._bottom(canGoBack))
            if view.get('powod') == 'srodki':  # no credit for the AI: no WRÓĆ (the server gives mozna_wrocic false)
                self.setSegments([self._line('BRAK_SRODKOW', u'Na dziś nie mogę rozmawiać, bo skończyły się środki '
                                                             u'na AI. Wiadomości możesz czytać jak zwykle. '
                                                             u'Dałem znać, żeby to naprawić.')])
            elif view.get('powod') == 'internet':  # starszy serwer nie podaje powodu
                self.setSegments([self._line('BRAK_INTERNETU', u'Nie mam połączenia z internetem. '
                                                               u'Za chwilę spróbuj jeszcze raz: Wróć albo zakończ.')])
            else:
                self.setSegments([self._line('BLAD', u'Coś poszło nie tak. Wróć albo zakończ.')])
        self.startReading()

    #-------------------------------------------------------------------------
    def request(self, call):
        """call() -> stan rozmowy (w watku), potem apply."""
        if self.busy:
            return
        self.busy = True
        self.seq += 1
        seq = self.seq
        self.screen = None
        self.stopReading()
        # stopReading also stops scanning, so the answer must always be shown
        # and read again - even when it is the same screen (e.g. "Przeczytaj
        # jeszcze raz" on a one-part mail). Otherwise apply() skips it, scanning
        # never resumes and no press does anything (AP looks frozen).
        self.shown = None

        def on_success(view):
            self.busy = False
            if self and seq == self.seq:
                self.apply(view)

        def on_error(e):
            self.busy = False
            if not self:
                return
            if e.kind == 'state' and self.inMailbox:  # skrzynka zamknieta (np. restart serwera)
                self.shown = None
                self.refresh(stayOnError=self.home == SKILLS)
            elif e.kind == 'state' and self.cid:  # zapytanie nie pasowalo do stanu - pokaz aktualny
                self.shown = None
                self.request(lambda: kompan_client.state(self.cid))
            else:
                board.say_then(error_text(e), self.onExit)

        gra.run_in_thread(lambda: prepare(call()), on_success, on_error)

    def _poll(self, event):
        """AI mysli - czy jest juz odpowiedz?"""
        if self.polling or self.busy or not self.cid:
            return
        self.polling = True
        seq, cid = self.seq, self.cid

        def on_success(view):
            self.polling = False
            self.pollErrors = 0
            if self and seq == self.seq and view['status'] != MYSLI:
                self.stopReading()
                self.apply(view)

        def on_error(e):
            self.polling = False
            self.pollErrors += 1
            if self and self.pollErrors >= MAX_POLL_ERRORS:
                self.poller.Stop()
                board.say_then(error_text(e), self.onExit)

        gra.run_in_thread(lambda: prepare(kompan_client.state(cid)), on_success, on_error)

    #-------------------------------------------------------------------------
    def _answer(self, key, number):
        cid = self.cid
        self._confirm(key, lambda: self.request(lambda: kompan_client.answer(cid, number)))

    def onSelect(self, key):
        if self.busy:
            return
        cid = self.cid
        if key == 'ZAKONCZ':
            self.poller.Stop()
            if cid:
                # Zapis wyjscia w logu; blad (np. serwer nie dziala) nie zatrzymuje wyjscia
                gra.run_in_thread(lambda: kompan_client.leave(cid), lambda view: None, lambda e: None)
            self.onExit()
        elif key == 'ROZMOWA':
            self._confirm(key, lambda: self.showEntry(header=False))
        elif key == 'WIERSZE':
            from modules import wiersze  # it imports this module
            self._confirm(key, lambda: self.openBoard(wiersze.open_wiersze))
        elif key == 'GRY':
            from modules import przygody  # it imports this module
            self._confirm(key, lambda: self.openBoard(przygody.open_przygody))
        elif key == 'WROC' and self.screen == ENTRY:
            self.showSkills()
        elif key == 'DO_ROZMOWY':
            latest = self.latest['id']
            self._confirm(key, lambda: self.request(lambda: kompan_client.come_back(latest)))
        elif key == 'NOWA':
            self._confirm(key, lambda: self.request(kompan_client.start))
        elif key == 'LISTY':
            self._confirm(key, lambda: self.request(kompan_client.letters_start))
        elif key == 'CO_WIESZ':
            self._confirm(key, lambda: self.notesRequest(kompan_client.notes, 0))
        elif key == 'PRZECZYTAJ':
            self._confirm(key, lambda: self.request(lambda: kompan_client.mailbox_start('nowe')))
        elif key == 'POZNIEJ':
            # Nowe przestaja byc nowe; blad nie zatrzymuje (najwyzej ogloszenie wroci)
            gra.run_in_thread(kompan_client.mailbox_later, lambda result: None, lambda e: None)
            self.showSkills()
        elif key == 'WIADOMOSCI':
            if self.numbersLoading:
                # The numbers not known (still coming, or their fetch failed): the
                # mode asked now; an older fetch landing later is dropped
                self.numbersSeq += 1
                known = self.mailWaiting

                def start():
                    try:
                        waiting = kompan_client.health().get('poczta_czeka', 0)
                    except Exception:  # only the mode was wanted: what was known
                        waiting = known
                    return kompan_client.mailbox_start('nowe' if waiting else 'lista')
            else:
                mode = 'nowe' if self.mailWaiting else 'lista'

                def start():
                    return kompan_client.mailbox_start(mode)
            self._confirm(key, lambda: self.request(start))
        elif key == 'WROC' and self.inMailbox and not self.mailCanGoBack:
            # The server has no way back: the skills screen (home); its mailbox
            # stays as it is, the next WIADOMOŚCI starts it anew. The server not
            # answering keeps Kompan open (only WRÓĆ was pressed)
            self.shown = None
            self.inMailbox = False
            self.refresh(stayOnError=True)
        elif key == 'WROC' and self.inMailbox:
            self.shown = None
            self.request(kompan_client.mailbox_back)
        elif key.startswith('OPCJA') and self.inMailbox:
            number = int(key[len('OPCJA'):])
            self._confirm(key, lambda: self.request(lambda: kompan_client.mailbox_answer(number)))
        elif key == 'DALEJ':
            self.showNote(self.noteIndex + 1)
        elif key == 'USUN' and self.noteIndex < len(self.notes):
            nid, index = self.notes[self.noteIndex]['id'], self.noteIndex
            self._confirm(key, lambda: self.notesRequest(
                lambda: kompan_client.remove_note(nid), index,
                [self._line('USUNALEM', u'Usunąłem.')]))
        elif key == 'WYSTARCZY':
            self.showEntry()
        elif key == 'WROC' and cid:
            self.shown = None
            self.request(lambda: kompan_client.back(cid))
        elif key in self.numbers and cid:
            self._answer(key, self.numbers[key])
        elif key.startswith('OPCJA') and cid:
            self._answer(key, int(key[len('OPCJA'):]))

    def onExit(self):
        """Powrot na plansze NOWE."""
        global ACTIVE
        if not self:
            return
        ACTIVE = self.wasActive
        self.poller.Stop()
        self._stopThinking()
        gra.NarratedBoard.onExit(self)
