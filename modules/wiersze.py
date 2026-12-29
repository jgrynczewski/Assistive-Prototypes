#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-
"""Board WIERSZE - the poems written with Kompan (repo ap-gra:
docs/kompan.md -> Wiersze; ablelab-plany #60, #81). Entry: the tile on the
NOWE board; its name comes from a local setting (poems.tile_label).

The screen is Kompan's (gra.NarratedBoard): text at the top, up to 4
options under it, a row of fixed buttons at the bottom.
- List: NAPISZ WIERSZ first, then the poems newest first; INNE WIERSZE -
  the next page (from the last one back to the first).
- A poem: PRZECZYTAJ (in parts with DALEJ), WYŚLIJ KOMUŚ, POPRAW Z
  KOMPANEM, USUŃ (after "Usunąć wiersz ...?" - TAK / NIE); WRÓĆ - the list.
- NAPISZ WIERSZ, POPRAW Z KOMPANEM and WYŚLIJ KOMUŚ open a Kompan
  conversation about the poem (modules/kompan.py); ZAKOŃCZ there comes back
  here, and the list is loaded again.
The poems have no recordings: titles and texts are read by milena.
"""

import os, sys, logging

import wx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kompan_client
import poems
from modules import board, gra, kompan
from modules.board import say, resume

_log = logging.getLogger('gra')

MIN_FONT = 8
# Duration of a segment read by milena (no recording): the reading waits for
# milena to finish, not for a guessed time (_playSegment)
SPOKEN = -1

LIST, POEM, READING, CONFIRM = 'list', 'poem', 'reading', 'confirm'


def load():
    """In a thread: the list of poems and the recordings of Kompan's buttons."""
    health = kompan_client.health()
    for item in health.get('interface', {}).values():
        item['path'] = kompan_client.audio_file(item.get('audio'))
    return health, kompan_client.poems()


class _BuildError(Exception):
    kind = 'build'  # error_text: not "offline" - the general error text


def open_wiersze(parent, failed=None):
    """The tile on the NOWE board. parent.stoper is stopped by the caller.
    failed() - called when the board could not be loaded (parent stays)."""

    def on_success(result):
        health, items = result
        try:
            PoemsBoard(parent, health, items).Show(True)
        except Exception:
            # As when loading failed: the parent goes on (the error is still logged)
            say(kompan.error_text(_BuildError()))
            if failed:
                failed()
            resume(parent)
            raise
        parent.Hide()

    def on_error(e):
        say(kompan.error_text(e))
        if failed:
            failed()
        resume(parent)

    gra.run_in_thread(load, on_success, on_error)


def spoken(text, before=u''):
    """A segment read by milena."""
    return (before, text, None, SPOKEN)


#=============================================================================
class PoemsBoard(gra.NarratedBoard):

    title = 'AP Wiersze'

    def __init__(self, parent, health, items):
        self.tileLabel = poems.tile_label()
        self.items = items       # poems from the server, newest first
        self.page = 0
        self.poem = None         # the chosen poem (entry of the list)
        self.parts = []          # PRZECZYTAJ: the poem's text in parts
        self.part = 0
        self.screen = None
        self.shownOnce = False
        gra.NarratedBoard.__init__(self, parent, health.get('interface', {}),
                                   [('WROC', 'wroc'), ('ZAKONCZ', 'zakoncz'),
                                    ('WYBRALES', 'wybrales'), ('DALEJ', 'dalej'),
                                    ('PRZECZYTAJ', 'przeczytaj')])
        # Fixed buttons without a recording - milena reads their label
        for button in self.bottomButtons():
            self.speech[button['key']] = self.speech.get(button['key']) or button['text']
        self.showList()

    def bottomButtons(self):
        return [{'key': 'INNE', 'text': u'Inne wiersze'},
                {'key': 'WROC', 'text': u'WRÓĆ'},
                {'key': 'ZAKONCZ', 'text': u'ZAKOŃCZ'}]

    #-------------------------------------------------------------------------
    def _fittingFont(self, texts, width):
        """As in kompan.KompanBoard: the largest font (up to the game's) in
        which the label fits - a long title does not wrap on the button."""
        dc = wx.ScreenDC()
        size = self.tableFontSize * 2 / 3
        while True:
            font = wx.Font(size, wx.SWISS, wx.NORMAL, wx.BOLD)
            dc.SetFont(font)
            if size <= MIN_FONT or max(dc.GetTextExtent(text)[0] for text in texts) <= width:
                return font
            size -= 1

    def setButtons(self, options, bottom):
        gra.NarratedBoard.setButtons(self, options, bottom)
        width = self.winWidth - 4 * self.xBorder
        for option, b in zip(options, self.optionWindows):
            b.SetFont(self._fittingFont([option[1]], width))
            b.Refresh()

    def _option(self, key, label):
        """An option read by milena (no recording)."""
        return (key, label, None, None)

    #-------------------------------------------------------------------------
    def _playSegment(self, readId):
        """A segment without a recording (SPOKEN): the whole text at once,
        milena reads it, then the next segment (or scanning)."""
        if not self or readId != self.readId:
            return
        before, text, path, duration = self.segments[self.segment]
        if path or duration != SPOKEN:
            gra.NarratedBoard._playSegment(self, readId)
            return
        self.later = None
        self.typed += len(before) + len(text)
        self.text.show(self.typed)
        board.say_then(text, lambda: self._nextSegment(readId))

    #-------------------------------------------------------------------------
    def showList(self, before=None):
        """The poems of the current page; before - segments first (e.g. "Usunąłem wiersz.")."""
        self.screen = LIST
        self.poem = None
        pages = poems.pages(self.items)
        self.page = self.page % len(pages)
        options = []
        for item in pages[self.page]:
            if item == poems.NEW:
                options.append(self._option('NOWY', u'Napisz wiersz'))
            else:
                options.append(self._option('WIERSZ:%s' % item['id'], item['tytul']))
        self.setButtons(options, (['INNE'] if len(pages) > 1 else []) + ['ZAKONCZ'])
        if not self.items:
            text = u'Nie ma jeszcze zapisanych wierszy.'
        elif len(pages) > 1:
            text = u'%s, strona %d z %d.' % (self.tileLabel.capitalize(), self.page + 1, len(pages))
        else:
            text = self.tileLabel.capitalize()
        segments = list(before or []) + [spoken(text, u'\n\n' if before else u'')]
        self.setSegments(segments)
        self.startReading()

    def showPoem(self):
        """The chosen poem: its title and what to do with it."""
        self.screen = POEM
        self.setButtons([self._interfaceOption('PRZECZYTAJ', u'Przeczytaj'),
                         self._option('WYSLIJ', u'Wyślij komuś'),
                         self._option('POPRAW', u'Popraw z Kompanem'),
                         self._option('USUN', u'Usuń')], ['WROC', 'ZAKONCZ'])
        self.setSegments([spoken(u'Wiersz „%s”.' % self.poem['tytul'])])
        self.startReading()

    def showPart(self, index):
        """PRZECZYTAJ: part `index` of the poem; DALEJ - the next one."""
        self.screen = READING
        self.part = index
        options = []
        if index + 1 < len(self.parts):
            options.append(self._interfaceOption('DALEJ', u'Dalej'))
        self.setButtons(options, ['WROC', 'ZAKONCZ'])
        segments = [spoken(self.poem['tytul'])] if index == 0 else []
        segments.append(spoken(self.parts[index], u'\n\n' if segments else u''))
        self.setSegments(segments)
        self.startReading()

    def showConfirm(self):
        """USUŃ: "Usunąć wiersz ...?" - TAK / NIE."""
        self.screen = CONFIRM
        self.setButtons([self._option('TAK', u'Tak'), self._option('NIE', u'Nie')], ['ZAKONCZ'])
        self.setSegments([spoken(u'Usunąć wiersz „%s”?' % self.poem['tytul'])])
        self.startReading()

    #-------------------------------------------------------------------------
    def _request(self, call, on_success):
        """call() in a thread, then on_success(result); an error - a message
        and back to the NOWE board (as in Kompan)."""
        if self.busy:
            return
        self.busy = True
        self.stopReading()

        def success(result):
            self.busy = False
            if self:
                on_success(result)

        def error(e):
            self.busy = False
            if self:
                board.say_then(kompan.error_text(e), self.onExit)

        gra.run_in_thread(call, success, error)

    def reload(self, before=None):
        """The list again from the server (after Kompan: a poem may be new or changed)."""
        def shown(items):
            self.items = items
            self.page = 0
            self.showList(before)
        self._request(kompan_client.poems, shown)

    def readPoem(self):
        pid = self.poem['id']

        def shown(poem):
            self.poem = poem
            self.parts = poems.parts(poem.get('tekst'))
            self.showPart(0)
        self._request(lambda: kompan_client.poem(pid), shown)

    def removePoem(self):
        pid = self.poem['id']

        def shown(items):
            self.items = items
            self.showList([spoken(u'Usunąłem wiersz.')])
        self._request(lambda: kompan_client.remove_poem(pid), shown)

    def toKompan(self, begin):
        """A Kompan conversation; its ZAKOŃCZ comes back here (Show)."""
        self.stopReading()
        kompan.open_kompan(self, begin)

    def Show(self, show=True):
        result = gra.NarratedBoard.Show(self, show)
        if show and self.shownOnce:
            # Back from Kompan: after its onExit (which restarts scanning here)
            wx.CallAfter(lambda: self and self.reload())
        self.shownOnce = self.shownOnce or show
        return result

    #-------------------------------------------------------------------------
    def onSelect(self, key):
        if self.busy:
            return
        if key == 'ZAKONCZ':
            self.onExit()
        elif key == 'INNE':
            self.page += 1
            self.showList()
        elif key == 'NOWY':
            self._confirm(key, lambda: self.toKompan(lambda: kompan_client.poem_start('nowy')))
        elif key.startswith('WIERSZ:'):
            pid = key[len('WIERSZ:'):]
            found = [item for item in self.items if item['id'] == pid]
            if found:
                self.poem = found[0]
                self._confirm(key, self.showPoem)
        elif key == 'WROC' and self.screen == READING:
            self.showPoem()
        elif key == 'WROC':
            self.showList()
        elif key == 'PRZECZYTAJ' and self.poem:
            self._confirm(key, self.readPoem)
        elif key == 'DALEJ' and self.screen == READING:
            self.showPart(self.part + 1)
        elif key == 'WYSLIJ' and self.poem:
            pid = self.poem['id']
            self._confirm(key, lambda: self.toKompan(lambda: kompan_client.poem_start(pid, 'wyslij')))
        elif key == 'POPRAW' and self.poem:
            pid = self.poem['id']
            self._confirm(key, lambda: self.toKompan(lambda: kompan_client.poem_start(pid)))
        elif key == 'USUN' and self.poem:
            self._confirm(key, self.showConfirm)
        elif key == 'TAK' and self.screen == CONFIRM:
            self._confirm(key, self.removePoem)
        elif key == 'NIE' and self.screen == CONFIRM:
            self.showPoem()
