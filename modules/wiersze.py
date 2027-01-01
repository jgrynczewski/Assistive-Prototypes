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
  In the row of fixed buttons (the 4 places for options are taken):
  OPUBLIKUJ (after "Opublikować wiersz ...?" - TAK / NIE) or COFNIJ
  PUBLIKACJĘ - AbleLab Studio through Wicero (ablelab-plany #61, #115):
  Kompan gives the poem with the narrator's recording, AP sends it with the
  device token. Shown only when Wicero answered with the user's works.
- NAPISZ WIERSZ, POPRAW Z KOMPANEM and WYŚLIJ KOMUŚ open a Kompan
  conversation about the poem (modules/kompan.py); ZAKOŃCZ there comes back
  here, and the list is loaded again.
The poems have no recordings: titles and texts are read by milena.
"""

import os, sys, logging, threading, time

import wx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gra_client
import kompan_client
import notices
import poems
import wicero_client
from modules import board, gra, kompan
from modules.board import say, resume

_log = logging.getLogger('gra')

MIN_FONT = 8
# Duration of a segment read by milena (no recording): the reading waits for
# milena to finish, not for a guessed time (_playSegment)
SPOKEN = -1

LIST, POEM, READING, CONFIRM = 'list', 'poem', 'reading', 'confirm'


def load_works():
    """The user's works in AbleLab Studio; None - Wicero did not answer (no
    internet, no token on this computer): no OPUBLIKUJ / COFNIJ PUBLIKACJĘ."""
    try:
        return wicero_client.my_works()
    except Exception as e:  # noqa - the poems work without Wicero
        _log.warning('poems - studio works: %r', e)
        return None


def load():
    """In a thread: the list of poems and the recordings of Kompan's buttons.
    The works in AbleLab Studio come separately (PoemsBoard.fetchWorks) - the
    poems are on this computer and must not wait for the internet."""
    health = kompan_client.health()
    for item in health.get('interface', {}).values():
        item['path'] = kompan_client.audio_file(item.get('audio'))
    return health, kompan_client.poems()


def publish(pid):
    """In a thread: the poem from Kompan to AbleLab Studio, made public -> its work id."""
    work = wicero_client.upload_poem(kompan_client.poem_for_studio(pid))
    try:
        wicero_client.publish_work(work['workId'])
    except Exception as e:
        e.uploaded_work = work['workId']  # sent; only publishing failed (maybe only its answer)
        raise
    return work['workId']


RECHECKS = 3          # a lost answer of publish_work: ask Wicero this many times...
RECHECK_PAUSE = 3     # ...every this many seconds


def public_after_all(work_id):
    """In a thread: True - the work turned out public (only the answer was lost)."""
    for _ in range(RECHECKS):
        time.sleep(RECHECK_PAUSE)
        for work in load_works() or []:
            if isinstance(work, dict) and work.get('workId') == work_id:
                if work.get('visibility') == poems.PUBLIC:
                    return True
    return False


def update(pid):
    """In a thread: the poem's new version over its published work (Wicero
    replaces the files of the work with the same source; it stays public and
    the limit of publications counts only the first publication) -> work id,
    or NOT_PUBLIC (withdrawn / removed meanwhile elsewhere, e.g. the web panel:
    the new version is there, but nobody else sees it)."""
    work = wicero_client.upload_poem(kompan_client.poem_for_studio(pid))
    if work.get('visibility') != poems.PUBLIC:
        return NotPublic(work['workId'])
    return work['workId']


class NotPublic(object):
    def __init__(self, work_id):
        self.work_id = work_id


# Publications in the background. Both are changed ONLY in the GUI thread (the
# start here, the end through wx.CallAfter), so two publications never race.
PUBLISHING = set()   # ids of poems being published now
PUBLISHED = {}       # pid -> work id, published in this AP run; laid over the
                     # works from Wicero when shown, so a reload with an older
                     # answer does not lose it (withdrawing removes the entry)
HIDDEN = {}          # pid -> (work id, time), found private when sending a new
                     # version; until a fresher answer of Wicero (fetchWorks)
PUBLISHING_TEXT = u'Publikuję wiersz. Powiem Ci, kiedy inni będą mogli go przeczytać.'
STILL_PUBLISHING = u'Ten wiersz jeszcze się publikuje.'
UPDATING_TEXT = u'Wysyłam nową wersję. Powiem Ci, kiedy inni będą ją widzieć.'
RESULTS = {}         # pid -> the last result text, until said (announcer or screen)


def with_published(works):
    """The works from Wicero with this run's publications laid over them;
    None stays None (unknown - no OPUBLIKUJ / COFNIJ PUBLIKACJĘ)."""
    if works is None:
        return None
    for pid, work_id in PUBLISHED.items():
        works = poems.with_visibility(works, pid, work_id, poems.PUBLIC)
    for pid, (work_id, _) in HIDDEN.items():
        works = poems.with_visibility(works, pid, work_id, 'private')
    return works


def publish_in_background(pid, title, new_version=False):
    """OPUBLIKUJ -> TAK: the poem goes to AbleLab Studio in a thread; the user
    goes on. The board is never refreshed by it; the result is one message
    from the background announcer (notices), after the speaking modules are
    left. The error is kept as it is (gra.run_in_thread would turn the limit
    of publications into a plain server error). new_version - a fixed poem
    over its published work (no new publication). GUI thread only."""
    if pid in PUBLISHING:
        return False
    PUBLISHING.add(pid)

    def worker():
        try:
            work_id = update(pid) if new_version else publish(pid)
        except Exception as e:  # noqa - any failure is said, AP goes on
            _log.warning('poems - publish %s: %r', pid, e)
            work_id = None
            uploaded = getattr(e, 'uploaded_work', None)
            if uploaded and poems.failure_text(e) == poems.PUBLISH_FAILED:
                # Sent, then publishing failed but not on the limit - maybe only
                # the answer was lost: ask again before saying it did not work
                if public_after_all(uploaded):
                    _log.info('poems - publish %s: public after all', pid)
                    work_id = uploaded
            if work_id is None:
                wx.CallAfter(finished, None, e)
                return
        wx.CallAfter(finished, work_id, None)

    def finished(work_id, error):  # GUI thread
        PUBLISHING.discard(pid)
        if isinstance(work_id, NotPublic):
            PUBLISHED.pop(pid, None)
            HIDDEN[pid] = (work_id.work_id, time.time())
            text = (u'Nowa wersja wiersza „%s” jest w AbleLab Studio, '
                    u'ale wiersz nie jest teraz opublikowany.' % title)
        elif work_id is not None:
            HIDDEN.pop(pid, None)
            PUBLISHED[pid] = work_id
            text = u'Wiersz „%s” mogą już czytać inni w AbleLab Studio.' % title
            if new_version:
                text = u'Inni widzą już nową wersję wiersza „%s” w AbleLab Studio.' % title
        elif new_version:
            text = (u'Nie udało się wysłać nowej wersji wiersza „%s”. '
                    u'W AbleLab Studio jest nadal poprzednia.' % title)
        else:
            text = poems.failure_text(error)
            if text == poems.PUBLISH_FAILED:
                text = u'Nie udało się opublikować wiersza „%s”. Spróbuj później.' % title
            else:  # the limit - the server's own words
                text = u'Wiersz „%s” nie został opublikowany. %s' % (title, text)
        if notices.has_reader():
            RESULTS[pid] = text
            notices.add(text)
        else:  # no announcer in this process: said at once, or the promise is not kept
            say(text)

    t = threading.Thread(target=worker)
    t.daemon = True
    t.start()
    return True


def withdraw(work_id):
    wicero_client.withdraw_work(work_id)
    return work_id


def open_wiersze(parent, failed=None):
    """The tile on the NOWE board. parent.stoper is stopped by the caller.
    failed(text) - instead of saying text and resuming the parent, when the
    board could not be loaded or built (parent stays)."""

    def make(health, items):
        poems_board = PoemsBoard(parent, health, items)
        poems_board.Show(True)
        return poems_board

    def on_success(result):
        poems_board = board.build(lambda: make(*result))
        if poems_board is None:  # failed while being built - taken down
            on_error(gra_client.GraError('server', 'board'))
            return
        parent.Hide()
        poems_board.fetchWorks()

    def on_error(e):
        if failed:
            failed(kompan.error_text(e))
            return
        say(kompan.error_text(e))
        resume(parent)

    gra.run_in_thread(load, on_success, on_error)


def spoken(text, before=u''):
    """A segment read by milena."""
    return (before, text, None, SPOKEN)


#=============================================================================
class PoemsBoard(gra.NarratedBoard):

    title = 'AP Wiersze'

    def __init__(self, parent, health, items, works=None):
        self.tileLabel = poems.tile_label()
        self.items = items       # poems from the server, newest first
        self.works = works       # the user's works in AbleLab Studio; None - unknown
        self.confirming = None   # USUN / OPUBLIKUJ - what TAK does
        self.page = 0
        self.poem = None         # the chosen poem (entry of the list)
        self.parts = []          # PRZECZYTAJ: the poem's text in parts
        self.part = 0
        self.screen = None
        self.shownOnce = False
        self.worksAsked = 0      # fetchWorks: only the latest answer counts
        self.fixing = None       # POPRAW: (pid, its "zmieniono") - after Kompan:
                                 # published and changed -> send the new version?
        gra.NarratedBoard.__init__(self, parent, health.get('interface', {}),
                                   [('WROC', 'wroc'), ('ZAKONCZ', 'zakoncz'),
                                    ('WYBRALES', 'wybrales'), ('DALEJ', 'dalej'),
                                    ('PRZECZYTAJ', 'przeczytaj')])
        # Fixed buttons without a recording - milena reads their label
        for button in self.bottomButtons():
            self.speech[button['key']] = self.speech.get(button['key']) or button['text']
        self.showList()
        # Background results said after leaving (a speaking module); only once
        # the board exists - a failed build must not hold them forever
        notices.hold('wiersze')

    def bottomButtons(self):
        return [{'key': 'INNE', 'text': u'Inne wiersze'},
                {'key': 'OPUBLIKUJ', 'text': u'Opublikuj'},
                {'key': 'COFNIJ', 'text': u'Cofnij publikację'},
                {'key': 'PUBLIKUJE', 'text': u'Publikuję…'},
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

    def showPoem(self, before=None):
        """The chosen poem: its title and what to do with it; before - segments
        first (e.g. "Wiersz opublikowany.")."""
        self.screen = POEM
        studio = []
        works = with_published(self.works)
        if works is not None:
            if self.poem['id'] in PUBLISHING:
                studio = ['PUBLIKUJE']
            else:
                studio = ['COFNIJ' if poems.is_published(works, self.poem['id']) else 'OPUBLIKUJ']
        self.setButtons([self._interfaceOption('PRZECZYTAJ', u'Przeczytaj'),
                         self._option('WYSLIJ', u'Wyślij komuś'),
                         self._option('POPRAW', u'Popraw z Kompanem'),
                         self._option('USUN', u'Usuń')], studio + ['WROC', 'ZAKONCZ'])
        segments = list(before or [])
        segments.append(spoken(u'Wiersz „%s”.' % self.poem['tytul'], u'\n\n' if segments else u''))
        self.setSegments(segments)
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

    def showConfirm(self, action):
        """USUŃ: "Usunąć wiersz ...?", OPUBLIKUJ: "Opublikować wiersz ...?" - TAK / NIE."""
        self.screen = CONFIRM
        self.confirming = action
        question = {'USUN': u'Usunąć wiersz „%s”?',
                    'OPUBLIKUJ': u'Opublikować wiersz „%s”? Każdy będzie mógł go przeczytać.',
                    'AKTUALIZUJ': u'Wiersz „%s” jest opublikowany. Wysłać nową wersję do AbleLab Studio?'}[action]
        self.setButtons([self._option('TAK', u'Tak'), self._option('NIE', u'Nie')], ['ZAKONCZ'])
        self.setSegments([spoken(question % self.poem['tytul'])])
        self.startReading()

    #-------------------------------------------------------------------------
    def _request(self, call, on_success, on_error=None):
        """call() in a thread, then on_success(result); an error - on_error(e),
        by default a message and back to the NOWE board (as in Kompan)."""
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
            if not self:
                return
            if on_error:
                on_error(e)
            else:
                board.say_then(kompan.error_text(e), self.onExit)

        gra.run_in_thread(call, success, error)

    def reload(self, before=None):
        """The list again from the server (after Kompan: a poem may be new or changed)."""
        def shown(items):
            self.items = items
            self.fetchWorks()
            self.page = 0
            fixed = self.fixedPublished()
            if fixed:  # the user's own action (POPRAW) comes back with a question
                self.poem = fixed
                self.showConfirm('AKTUALIZUJ')
            else:
                self.showList(before)
        self._request(kompan_client.poems, shown)

    def fixedPublished(self):
        """After POPRAW: the poem if it changed and is public (as known now) -
        else None. A publication still going: no question (rare - its result
        is said as usual)."""
        fixing, self.fixing = self.fixing, None
        if not fixing:
            return None
        pid, before = fixing
        item = next((i for i in self.items or [] if i.get('id') == pid), None)
        if (item is None or item.get('zmieniono') == before or pid in PUBLISHING
                or not poems.is_published(with_published(self.works), pid)):
            return None
        return item

    def fetchWorks(self):
        """The works in AbleLab Studio in the background (Wicero may be slow or
        away). Nothing is refreshed: OPUBLIKUJ / COFNIJ PUBLIKACJĘ show up the
        next time a poem is shown. No answer - what was known stays."""
        self.worksAsked += 1
        asked = self.worksAsked

        started = time.time()

        def worker():
            works = load_works()
            wx.CallAfter(got, works)

        def got(works):  # GUI thread
            if self and asked == self.worksAsked and works is not None:
                self.works = works
                for pid in [p for p, (_, at) in HIDDEN.items() if at < started]:
                    del HIDDEN[pid]  # Wicero asked after it - its answer counts

        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()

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

    def publishPoem(self):
        """In the background (publish_in_background): said at once, back to the
        list of poems - the matter is closed for the user (owner 2026-12-30)."""
        if publish_in_background(self.poem['id'], self.poem['tytul']):
            self.showList([spoken(PUBLISHING_TEXT)])
        else:
            self.showList([spoken(STILL_PUBLISHING)])

    def updatePoem(self):
        """AKTUALIZUJ -> TAK: like publishing - in the background, back to the list."""
        if publish_in_background(self.poem['id'], self.poem['tytul'], new_version=True):
            self.showList([spoken(UPDATING_TEXT)])
        else:
            self.showList([spoken(STILL_PUBLISHING)])

    def publishingState(self):
        """"Publikuję…" pressed: still going - said so; finished meanwhile (the
        board refreshes nothing by itself) - the result here, not again later."""
        pid = self.poem['id']
        if pid in PUBLISHING:
            self.showPoem([spoken(STILL_PUBLISHING)])
            return
        text = RESULTS.pop(pid, None)
        if text:
            notices.discard(text)
        self.showPoem([spoken(text)] if text else None)

    def withdrawPoem(self):
        pid = self.poem['id']
        work = poems.poem_work(with_published(self.works), pid)
        if work is None:
            self.showPoem()
            return

        def shown(work_id):
            PUBLISHED.pop(pid, None)
            HIDDEN.pop(pid, None)
            self.worksAsked += 1  # an answer from before the withdrawal does not count
            self.works = poems.with_visibility(with_published(self.works), pid, work_id, 'private')
            self.showPoem([spoken(poems.WITHDRAWN)])

        def failed(e):
            self.showPoem([spoken(poems.failure_text(e, publishing=False))])
        self._request(lambda: withdraw(work['workId']), shown, failed)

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

    def onExit(self):
        notices.release('wiersze')
        gra.NarratedBoard.onExit(self)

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
            self.fixing = (pid, self.poem.get('zmieniono'))
            self._confirm(key, lambda: self.toKompan(lambda: kompan_client.poem_start(pid)))
        elif key == 'USUN' and self.poem:
            self._confirm(key, lambda: self.showConfirm('USUN'))
        elif key == 'OPUBLIKUJ' and self.poem and self.screen == POEM:
            self._confirm(key, lambda: self.showConfirm('OPUBLIKUJ'))
        elif key == 'PUBLIKUJE' and self.poem and self.screen == POEM:
            self._confirm(key, self.publishingState)
        elif key == 'COFNIJ' and self.poem and self.screen == POEM:
            self._confirm(key, self.withdrawPoem)
        elif key == 'TAK' and self.screen == CONFIRM and self.confirming == 'OPUBLIKUJ':
            self._confirm(key, self.publishPoem)
        elif key == 'TAK' and self.screen == CONFIRM and self.confirming == 'AKTUALIZUJ':
            self._confirm(key, self.updatePoem)
        elif key == 'NIE' and self.screen == CONFIRM and self.confirming == 'AKTUALIZUJ':
            self.showList()
        elif key == 'TAK' and self.screen == CONFIRM:
            self._confirm(key, self.removePoem)
        elif key == 'NIE' and self.screen == CONFIRM:
            self.showPoem()
