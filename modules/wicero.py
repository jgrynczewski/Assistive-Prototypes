#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-
"""Modul Wicero - filmy od bliskich (ADR-0001: docs/adr/0001-modul-wicero.md).

Nawigacja:
    nowe.py [WICERO] -> SendersBoard (nadawcy) -> TypesBoard (FILMY)
        -> IntroScreen (komentarz, POWTORZ / START / NASTEPNY / POPRZEDNI / POWROT)
        -> WiceroPlayer

Cala logika (kolejnosc filmow, teksty do przeczytania, przypomnienia) jest
w Cloud Functions Wicero - tutaj tylko wyswietlanie i sterowanie.
Komunikacja: wicero_client.py (katalog AP).

Plansza ze skanowaniem (Board) - modules/board.py, wspolna z modulem Gra.

STATUS: napisany bez mozliwosci uruchomienia (brak wx 2.8 / VLC / milena
na komputerze deweloperskim) - do przetestowania na komputerze uzytkownika,
patrz WICERO_PLAN.md.
"""

import os, sys, time, threading, subprocess, logging, json
import urllib2
from cStringIO import StringIO

import wx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import wicero_client
import kompan_client
import notices
import paging
import studio_feedback
from modules import youtube2, board, background, kompan
# Wspolne z modulem Gra (modules/board.py); nazwy zostaja - uzywaja ich
# nowe.py (wicero.say) i youtube2.py (PRZESLIJ)
from modules.board import say, say_then, resume as _resume, fill as _fill

_log = logging.getLogger('wicero')

VIEWED_FRACTION = 0.85              # obejrzany = 85% dlugosci (jak _isRealEnd w youtube2)
NOTIFY_FIRST_DELAY = 15 * 1000      # pierwsze sprawdzenie po starcie AP [ms]
NOTIFY_INTERVAL = 60 * 1000         # kolejne co minute [ms]
WEEKLY_RETRY_SECONDS = 10 * 60      # Studio feedback: after a failure tried again this much later
MAX_SENDERS = 5                     # plansza 2x3: 5 nadawcow + POWROT; wiecej - strony (INNE OSOBY)
# The board of people: 4 places for them, ZADZWOŃ and POWRÓT (#80 stage 4)
SENDER_PLACES = MAX_SENDERS - 1
# Calling out: the "dzwonek" service (wicero_calls.py) places the call
DIAL_URL = 'http://127.0.0.1:8790/dial'
DIALING_URL = 'http://127.0.0.1:8790/dialing'
DIAL_TIMEOUT = 3
DIAL_COVER_SECONDS = 60             # AP keeps its presses until the call's page covers it (or the call ends)
CONFIRM_TEXT = u'%s. Zadzwonić?'    # the name in the nominative only
DIAL_FAILED_TEXT = u'Nie udało się zadzwonić.'
NOBODY_TO_CALL_TEXT = u'Nie masz do kogo zadzwonić.'

# Modul Wicero otwarty (od planszy nadawcow do wyjscia z niej) - Notifier
# wtedy nie oglasza: ani w trakcie filmu, ani przy czytaniu komentarza (T10)
ACTIVE = False

NOTIFIER_LOCK = '/tmp/ap_wicero_notifier.lock'  # jeden Notifier na komputer (T10, BUG 2)
# A video call rings or goes on (wicero_calls.py, ablelab-plany #80 stage 3):
# the announcer says nothing until it is over
CALL_FLAG = '/tmp/ap_wicero_call'


def in_call():
    return os.path.exists(CALL_FLAG)


def error_text(error):
    """Komunikat dla WiceroError."""
    if error.kind == 'offline':
        return u'Brak połączenia z internetem.'
    if error.kind == 'token':
        if os.path.exists(wicero_client.TOKEN_FILE):
            return u'Nieprawidłowy token Wicero.'  # serwer odrzucil (zly / uniewazniony)
        return u'Wicero nie jest skonfigurowane.'
    return u'Wystąpił błąd. Spróbuj później.'


def say_error(error):
    say(error_text(error))


def run_in_thread(target, on_success, on_error):
    """target() w watku; wynik / WiceroError do GUI przez wx.CallAfter."""
    def worker():
        try:
            result = target()
        except wicero_client.WiceroError as e:
            wx.CallAfter(on_error, e)
            return
        wx.CallAfter(on_success, result)
    t = threading.Thread(target=worker)
    t.daemon = True
    t.start()


def open_wicero(parent):
    """Wejscie z nowe.py: pobierz nadawcow, potem pokaz plansze.
    parent.stoper jest zatrzymany przez wywolujacego."""

    def on_success(senders):
        if not senders:
            say(u'Nie masz jeszcze żadnych filmów.')
            _resume(parent)
            return
        SendersBoard(parent, senders).Show(True)
        parent.Hide()

    def on_error(e):
        say_error(e)
        _resume(parent)

    run_in_thread(wicero_client.get_senders, on_success, on_error)


#=============================================================================
class Board(board.Board):
    """Plansza Wicero - wspolna plansza ze skanowaniem (modules/board.py)."""

    title = 'AP Wicero'


#=============================================================================
class PeopleBoard(Board):
    """People (names) on pages: `places` of them on the board, then `extra`
    buttons and POWROT. More people than places: pages of places - 1 and
    INNE OSOBY - the next page, from the last back to the first (ablelab-plany
    #127). A page change only relabels the buttons; scanning is untouched."""

    def __init__(self, parent, people, places, extra=()):
        self.people = dict(('S%d' % i, p) for i, p in enumerate(people))
        self.places = places
        self.pages = paging.pages(['S%d' % i for i in range(len(people))], places)
        self.page = 0
        buttons = [{'key': key, 'text': self.people[key]['name'],
                    'speech': self.people[key].get('say', self.people[key]['name'])}
                   for key in self.pages[0]]
        if len(self.pages) > 1:
            buttons.append({'key': 'INNE', 'text': u'INNE OSOBY', 'speech': u'Inne osoby'})
        while len(buttons) < places:
            buttons.append({'key': 'PUSTE', 'bitmap': 'icons/modules/puste.png'})
        Board.__init__(self, parent, _fill(buttons + list(extra), 6))

    def showPage(self, page):
        """The people of `page` on the first places - 1 places (the first page
        is always full, so they are all text buttons); a short last page -
        empty places (PUSTE)."""
        self.page = page % len(self.pages)
        keys = self.pages[self.page]
        for place in range(self.places - 1):
            b = self.buttonWindows[place]
            if place < len(keys):
                key = keys[place]
                person = self.people[key]
                b.SetLabel(person['name'])
                self.speech[key] = person.get('say', person['name'])
            else:
                key = 'PUSTE'
                b.SetLabel(u'')
            b.SetName(key)  # _voice reads the button by its name
            self.labels[place] = key
            b.Refresh()
        self._clearHighlight()
        self.Layout()

    def nextPage(self):
        """INNE OSOBY: the page change is said first (also back from the last
        to the first page), then scanning goes on from the start (reset before
        onSelect)."""
        self.stoper.Stop()
        self.showPage(self.page + 1)
        text = u'Strona %d z %d.' % (self.page + 1, len(self.pages))
        # After one scanning step: "Inne osoby" read at the press is over (say()
        # does not wait, two milena voices would overlap)
        wx.CallLater(self.timeGap, lambda: self and say_then(
            text, lambda: self and _resume(self)))


#=============================================================================
class SendersBoard(PeopleBoard):
    """Nadawcy (imiona) + ZADZWOŃ + POWROT (#80 stage 4: calling from the
    module Wicero, next to the films of the people)."""

    def __init__(self, parent, senders):
        global ACTIVE
        ACTIVE = True
        background.pause('wicero')  # film YouTube w tle czeka (wznowienie w onExit)
        PeopleBoard.__init__(self, parent, senders, SENDER_PLACES,
                             [{'key': 'ZADZWON', 'text': u'ZADZWOŃ', 'speech': u'Zadzwoń'}])
        self.shown = False
        self.holding = False  # AP called out: presses wait until the call's page covers AP

    def holdUntilCovered(self):
        """Back here right after TAK, before the call's page opens (shown after
        it, this STAY_ON_TOP board would cover the page - test 2027-01-01):
        presses do nothing until the page is up or the call is over."""
        self.holding = True

        def worker():
            wait_covered()
            wx.CallAfter(lambda: self and setattr(self, 'holding', False))
        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()

    def onPress(self, event):
        if self.holding:
            return
        Board.onPress(self, event)

    def Show(self, show=True):
        # Powrot z planszy typow / filmu (onExit dziecka): liczby nowych mogly
        # sie zmienic - pobierz je w tle (N3: kafel czytal stare "3 nowe filmy")
        if show and self.shown:
            run_in_thread(wicero_client.get_senders, self._refresh,
                          lambda e: None)  # blad juz w wicero.log; zostaja stare teksty
        self.shown = self.shown or show
        return Board.Show(self, show)

    def _refresh(self, senders):
        if not self:  # okno zamkniete w trakcie zapytania
            return
        fresh = dict((s['conversationId'], s) for s in senders)
        for key, sender in self.people.items():
            sender = fresh.get(sender['conversationId'])
            if sender:
                self.people[key] = sender
                self.speech[key] = sender.get('say', sender['name'])

    def onExit(self):
        # Wyjscie z modulu Wicero - Notifier znow oglasza (zalegle przy nastepnym takcie)
        global ACTIVE
        ACTIVE = False
        Board.onExit(self)
        background.resume('wicero')

    def onSelect(self, key):
        if key == 'INNE':
            self.nextPage()
            return
        self.stoper.Stop()
        if key == 'ZADZWON':
            self._call()
            return
        TypesBoard(self, self.people[key]).Show(True)
        self.Hide()

    def _call(self):
        """ZADZWOŃ: the people who can be called (their names, as for PRZEŚLIJ)."""
        def on_success(people):
            if not self:
                return
            if not people:
                say_then(NOBODY_TO_CALL_TEXT, lambda: self and _resume(self))
                return
            CallBoard(self, people).Show(True)
            self.Hide()

        def on_error(e):
            if self:
                say_then(error_text(e), lambda: self and _resume(self))

        # Names only: "Mama, 2 nowe filmy" is for the films; calls only with one person
        run_in_thread(lambda: [{'name': p['name'], 'conversationId': p['conversationId']}
                               for p in wicero_client.get_recipients()
                               if len(p.get('members') or [None]) == 1],
                      on_success, on_error)


#=============================================================================
class CallBoard(PeopleBoard):
    """ZADZWOŃ: who to call - the people + POWROT; a person - "X. Zadzwonić?"."""

    def __init__(self, parent, people):
        PeopleBoard.__init__(self, parent, people, MAX_SENDERS)

    def onSelect(self, key):
        if key == 'INNE':
            self.nextPage()
            return
        self.stoper.Stop()
        ConfirmCall(self, self.people[key]).Show(True)
        self.Hide()


#=============================================================================
def dial(person):
    """In a thread: the "dzwonek" service calls `person` -> True: it took it
    (it then says "Dzwonię: X" and shows the call itself)."""
    body = json.dumps({'conversationId': person['conversationId'], 'name': person['name']})
    request = urllib2.Request(DIAL_URL, body, {'Content-Type': 'application/json'})
    try:
        response = urllib2.urlopen(request, timeout=DIAL_TIMEOUT)
        return bool(json.loads(response.read()).get('ok'))
    except Exception as e:  # no service, a call going on (409), anything: not called
        _log.error('dial: %r', e)
        return False


def wait_covered():
    """In a thread, after dial(): until the call's page covers AP or the call
    is over (DIAL_COVER_SECONDS at most) - presses in between would act on
    AP's silenced board (owner: the button does nothing once AP calls)."""
    end = time.time() + DIAL_COVER_SECONDS
    while time.time() < end:
        try:
            state = json.loads(urllib2.urlopen(DIALING_URL, timeout=DIAL_TIMEOUT).read()).get('state')
        except Exception as e:
            _log.error('dialing: %r', e)
            return
        if state != 'waiting':
            return
        time.sleep(0.5)


class ConfirmCall(Board):
    """"X. Zadzwonić?" (said first), then TAK / NIE scanned from TAK, each
    said aloud (owner 2027-01-01: a call cannot be stopped, so it is
    confirmed). TAK: the service calls, AP goes back to the board of people
    of Wicero under the call; NIE: back to the people to call."""

    columnsOnly = True

    def __init__(self, parent, person):
        self.person = person
        self.ready = False   # presses count only after the question was said
        self.calling = False
        buttons = [{'key': 'TAK', 'text': u'TAK', 'speech': u'Tak'},
                   {'key': 'NIE', 'text': u'NIE', 'speech': u'Nie'}]
        Board.__init__(self, parent, buttons, rows=1, columns=2)
        self.stoper.Stop()
        say_then(CONFIRM_TEXT % person['name'], self._startScanning)

    def createTop(self, vbox):
        self.question = wx.StaticText(self, -1, CONFIRM_TEXT % self.person['name'], style=wx.ALIGN_CENTRE)
        self.question.SetFont(wx.Font(self.tableFontSize, wx.SWISS, wx.NORMAL, wx.BOLD))
        self.question.SetForegroundColour(self.textColour)
        vbox.Add(self.question, proportion=1, flag=wx.ALIGN_CENTER | wx.ALL, border=self.xBorder)
        return True

    def _startScanning(self):
        if not self:
            return
        self.ready = True
        self.resetScanning()
        _resume(self)

    def onPress(self, event):
        if not self.ready or self.calling:
            return
        Board.onPress(self, event)

    def onSelect(self, key):
        self.stoper.Stop()
        if key != 'TAK':
            self.onExit()
            return
        self.calling = True
        person = self.person

        def called(ok):
            if not self:
                return
            if not ok:
                self.calling = False
                say_then(DIAL_FAILED_TEXT, lambda: self and self.onExit())
                return
            # Back to the board of people of Wicero at once, before the call's
            # page opens over it; that board keeps the presses until then
            people = self.parent
            senders = people and people.parent
            self.onExit()
            if people:
                people.onExit()
            if senders and isinstance(senders, SendersBoard):
                senders.holdUntilCovered()

        def worker():
            ok = dial(person)
            wx.CallAfter(called, ok)
        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()


#=============================================================================
class TypesBoard(Board):
    """Typy materialow nadawcy - na razie tylko FILMY (od razu, zeby nawyk
    nawigacji nie zmienil sie, gdy dojda kolejne typy)."""

    def __init__(self, parent, sender):
        self.sender = sender
        self.types = dict((t['type'].upper(), t) for t in sender['types'])
        buttons = [{'key': t['type'].upper(), 'text': t['label'].upper(),
                    'speech': t.get('say', t['label'])}
                   for t in sender['types']]
        Board.__init__(self, parent, _fill(buttons, 6))
        self.shown = False

    def Show(self, show=True):
        # Powrot z ekranu przed filmem - jak w SendersBoard.Show
        if show and self.shown:
            run_in_thread(wicero_client.get_senders, self._refresh, lambda e: None)
        self.shown = self.shown or show
        return Board.Show(self, show)

    def _refresh(self, senders):
        if not self:
            return
        for sender in senders:
            if sender['conversationId'] == self.sender['conversationId']:
                self.sender = sender
                for t in sender['types']:
                    key = t['type'].upper()
                    if key in self.types:
                        self.types[key] = t
                        self.speech[key] = t.get('say', t['label'])

    def onSelect(self, key):
        self.stoper.Stop()
        material_type = self.types[key]['type']

        def on_success(items):
            if not items:
                say(u'Nie ma tu jeszcze filmów.')
                _resume(self)
                return
            IntroScreen(self, items).Show(True)
            self.Hide()

        def on_error(e):
            say_error(e)
            _resume(self)

        run_in_thread(lambda: wicero_client.get_messages(self.sender['conversationId'], material_type),
                      on_success, on_error)


#=============================================================================
class IntroScreen(Board):
    """Ekran przed filmem: miniatura, tytul, komentarz; milena czyta 'say'.
    Przyciski (jeden wiersz, skanowanie od razu po przyciskach - R6):
    POWTORZ / START / NASTEPNY / POPRZEDNI / POWROT."""

    columnsOnly = True

    def __init__(self, parent, items):
        self.items = items
        self.index = 0
        buttons = [
            {'key': 'POWTORZ', 'bitmap': 'icons/pilots/musicPilot/10_repeat.png', 'speech': u'Powtórz'},
            {'key': 'START', 'bitmap': 'icons/pilots/minitubePilot/12_play.png', 'speech': u'Start'},
            {'key': 'NASTEPNY', 'bitmap': 'icons/pilots/minitubePilot/4_next.png', 'speech': u'Następny'},
            {'key': 'POPRZEDNI', 'bitmap': 'icons/pilots/minitubePilot/3_previous.png', 'speech': u'Poprzedni'},
            {'key': 'POWROT', 'bitmap': 'icons/back.png'},
        ]
        Board.__init__(self, parent, buttons, rows=1, columns=5)
        self.showCurrent()

    def createTop(self, vbox):
        self.topPanel = wx.Panel(self, -1)
        self.topPanel.SetBackgroundColour(self.backgroundColour)
        box = wx.BoxSizer(wx.VERTICAL)

        self.thumbnail = wx.StaticBitmap(self.topPanel, -1)
        self.title = wx.StaticText(self.topPanel, -1, u'', style=wx.ALIGN_CENTRE)
        self.title.SetFont(wx.Font(self.tableFontSize / 2, wx.SWISS, wx.NORMAL, wx.NORMAL))
        self.comment = wx.StaticText(self.topPanel, -1, u'', style=wx.ALIGN_CENTRE)
        self.comment.SetFont(wx.Font(self.tableFontSize * 2 / 3, wx.SWISS, wx.NORMAL, wx.BOLD))
        for text in (self.title, self.comment):
            text.SetForegroundColour(self.textColour)

        box.Add(self.thumbnail, 0, wx.ALIGN_CENTER | wx.TOP, self.yBorder)
        box.Add(self.title, 0, wx.ALIGN_CENTER | wx.TOP, self.yBorder)
        box.Add(self.comment, 0, wx.ALIGN_CENTER | wx.TOP, self.yBorder)
        self.topPanel.SetSizer(box)

        vbox.Add(self.topPanel, proportion=3, flag=wx.EXPAND | wx.ALL, border=self.xBorder)
        return True

    #-------------------------------------------------------------------------
    def current(self):
        return self.items[self.index]

    def showCurrent(self):
        """Pokaz film self.index, zglos 'otwarty', przeczytaj tekst, potem skanowanie."""
        self.stoper.Stop()
        item = self.current()

        self.title.SetLabel(item['title'])
        self.title.Wrap(self.winWidth - 4 * self.xBorder)
        self.comment.SetLabel(item.get('comment') or u'')
        self.comment.Wrap(self.winWidth - 4 * self.xBorder)
        self.thumbnail.SetBitmap(wx.NullBitmap)
        self.topPanel.Layout()
        self._loadThumbnail(item)

        if item.get('isNew'):
            item['isNew'] = False
            run_in_thread(lambda: wicero_client.mark_opened(item),
                          lambda result: None,
                          lambda e: _log.error('mark_opened: %s', e.message))

        self._sayThenScan(item['say'])

    def _sayThenScan(self, text):
        """Skanowanie startuje dopiero po przeczytaniu - inaczej glosy sie nakladaja."""
        def worker():
            say(text, wait=True)
            wx.CallAfter(self._startScanning)
        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()

    def _startScanning(self):
        if not self:  # okno zamkniete w trakcie czytania
            return
        self.resetScanning()
        _resume(self)

    def _loadThumbnail(self, item):
        height = int(self.winHeight * 0.35)

        def worker():
            try:
                data = wicero_client._request.urlopen(item['thumbnailUrl'], timeout=10).read()
            except Exception as e:
                _log.error('thumbnail %s: %r', item['thumbnailUrl'], e)
                return
            wx.CallAfter(show, data)

        def show(data):
            if not self or self.current() is not item:
                return
            image = wx.ImageFromStream(StringIO(data))
            width = image.GetWidth() * height / image.GetHeight()
            image.Rescale(width, height, wx.IMAGE_QUALITY_HIGH)
            self.thumbnail.SetBitmap(wx.BitmapFromImage(image))
            self.topPanel.Layout()

        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()

    #-------------------------------------------------------------------------
    def onSelect(self, key):
        if key == 'POWTORZ':
            self.stoper.Stop()
            self._sayThenScan(self.current()['say'])
        elif key == 'START':
            self.stoper.Stop()
            WiceroPlayer(self, self.current()).Show(True)
            self.Hide()
        elif key == 'NASTEPNY':
            self.moveBy(1)
        elif key == 'POPRZEDNI':
            self.moveBy(-1)

    def moveBy(self, step):
        """NASTEPNY / POPRZEDNI - tutaj albo w WiceroPlayer; koniec filmu."""
        if not self:
            return
        index = self.index + step
        if index >= len(self.items):
            self.stoper.Stop()
            say(u'To już wszystkie filmy.')
            self.onExit()
            return
        self.index = max(index, 0)
        self.showCurrent()


#=============================================================================
def share_film(player, film):
    """PRZESLIJ w odtwarzaczu (youtube2.PlayerFrame - YouTube i Wicero):
    pauza -> plansza kontaktow -> wyslanie -> powrot do filmu w tym samym miejscu.
    film: jak w wicero_client.send_film, plus 'exclude' - rozmowa, z ktorej
    film przyszedl (Wicero) - jej nie ma na planszy (odsylanie nie ma sensu)."""
    player.stoper.Stop()
    resume = bool(player.player.is_playing())
    if resume:
        player.player.pause()

    def back():
        if resume:
            player.player.play()
        _resume(player)

    def on_success(recipients):
        if not recipients:
            say_then(u'Nie masz komu przesłać tego filmu.', back)
            return
        SendBoard(player, recipients, film, resume).Show(True)

    def on_error(e):
        say_then(error_text(e), back)

    run_in_thread(lambda: wicero_client.get_recipients(film.get('exclude')),
                  on_success, on_error)


#=============================================================================
class SendBoard(Board):
    """Komu przeslac film: kontakty (nazwy) + POWROT. Wybor = wyslanie od razu,
    "Film przesłany: <nazwa>." i powrot do filmu. Odtwarzacz (rodzic) zostaje
    pod spodem - bez Hide (VLC rysuje w jego oknie)."""

    def __init__(self, parent, recipients, film, resume):
        self.film = film
        self.resume = resume
        self.sending = False
        self.closed = False
        recipients = recipients[:MAX_SENDERS]  # stronicowanie - pozniej
        self.recipients = dict(('C%d' % i, c) for i, c in enumerate(recipients))
        buttons = [{'key': 'C%d' % i, 'text': c['name'], 'speech': c['name']}
                   for i, c in enumerate(recipients)]
        Board.__init__(self, parent, _fill(buttons, 6))

    def onSelect(self, key):
        if self.sending:  # drugie nacisniecie w trakcie wysylania
            return
        self.sending = True
        self.stoper.Stop()
        recipient = self.recipients[key]

        def on_success(result):
            say_then(u'Film przesłany: %s.' % recipient['name'], self.onExit)

        def on_error(e):
            say_then(error_text(e), self.onExit)

        # Komentarz (comment=...) - gdy AP dostanie sposob jego wpisania
        run_in_thread(lambda: wicero_client.send_film(recipient['conversationId'], self.film),
                      on_success, on_error)

    def onExit(self):
        # Tylko raz: POWROT w trakcie wysylania, potem koniec komunikatu
        if self.closed:
            return
        self.closed = True
        if self.resume:
            self.parent.player.play()
        Board.onExit(self)


#=============================================================================
class WiceroPlayer(youtube2.PlayerFrame):
    """Odtwarzacz jednego filmu Wicero (wzor: FavouritesPlayer).

    NASTEPNY / POPRZEDNI / koniec filmu -> powrot do IntroScreen
    z nastepnym / poprzednim filmem (kazdy film ma swoj ekran z komentarzem).
    Przy VIEWED_FRACTION dlugosci - zgloszenie 'obejrzany'.
    Nie zapisuje tabeli seen (stan obejrzenia jest w Wicero); ULUBIONE dziala
    jak w youtube2 (ulubione AP).

    W TLE (jak w YouTube): Wicero sie zamyka, AP wraca do NOWE, film gra
    dalej; powrot - kafel ODTWARZACZ w NOWE (albo w menu YOUTUBE). Ekranu
    przed filmem juz wtedy nie ma - koniec filmu / NASTEPNY / POPRZEDNI
    konczy odtwarzanie (w tle - po cichu, bez wyskakujacych plansz).
    """

    def __init__(self, parent, item):
        self.item = item
        self._viewedSent = item.get('status') == 'viewed'
        youtube2.PlayerFrame.__init__(self, parent, query='__wicero__')

        self.progress = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._checkProgress, self.progress)
        self.progress.Start(1000)

    def _cacheFile(self):
        return None

    def _shareable(self):
        # Przekazanie dalej (u odbiorcy "przekazany", bez pochodzenia);
        # bez nadawcy tego filmu na planszy
        return {'forwardFrom': {'conversationId': self.item['conversationId'],
                                'messageId': self.item['messageId']},
                'exclude': self.item['conversationId']}

    def _loadPlaylist(self):
        url = self.item['url']
        self.playlist = [url]
        self.playlist_meta[url] = {'id': self.item['videoId'], 'title': self.item['title']}
        wx.CallAfter(self._playCurrent)

    def _startPlay(self, url, video_url):
        # Jak FavouritesPlayer: bez tabeli seen i bez doladowywania playlisty
        self.player.set_xwindow(self.vlcPanel.GetHandle())
        media = self.vlc_instance.media_new(video_url)
        self.player.set_media(media)
        self.player.play()

    def _checkProgress(self, event):
        if self._viewedSent or self._length_ms <= 0:
            return
        if self.player.get_time() >= VIEWED_FRACTION * self._length_ms:
            self._viewedSent = True
            self.item['status'] = 'viewed'
            run_in_thread(lambda: wicero_client.mark_viewed(self.item),
                          lambda result: None,
                          lambda e: _log.error('mark_viewed: %s', e.message))

    def _next(self):
        self._leave(1)

    def _prev(self):
        self._leave(-1)

    def _leave(self, step):
        parent = self.parent
        inBackground = background.player() is self
        self._onExit()  # w tle: zamyka film po cichu (PlayerFrame._onExit)
        # Ekran przed filmem jest tylko wtedy, gdy film nie byl w tle (po
        # powrocie przez ODTWARZACZ rodzicem jest menu NOWE / YOUTUBE)
        if not inBackground and parent and hasattr(parent, 'moveBy'):
            wx.CallAfter(parent.moveBy, step)

    def _onExit(self):
        self.progress.Stop()
        youtube2.PlayerFrame._onExit(self)

    def closeBackground(self):
        self.progress.Stop()
        youtube2.PlayerFrame.closeBackground(self)


#=============================================================================
class Notifier(wx.EvtHandler):
    """Ogloszenia w tle - tworzony raz w ap.py (main_menu). Jeden zwiastun dla
    calego AP (decyzja 2026-11-15, docs/kompan.md w ap-gra -> "Powiadomienia
    i korespondencja w całym AP"): pyta kolejne zrodla i mowi po kolei.

    Zrodla - co minute pyta, co przeczytac (decyduje zrodlo):
    - Wicero (nowe filmy - raz; przypomnienie o nieotwartych - przy starcie i co
      godzine). Tylko gdy jest .wicero_token (AP z Wicero).
    - Kompan (nowe wiadomosci - raz; przy starcie - czekajace). Gdy Kompan nie
      dziala na tym komputerze - po cichu nic.
    Bledy - tylko log.

    Gdy modul zrodla jest otwarty (wicero.ACTIVE, kompan.ACTIVE) - nie pyta
    tego zrodla i nie czyta jego tekstow. Teksty pobrane tuz przed wejsciem
    do modulu (zapytanie trwa) nie gina - zrodlo oznaczylo je juz jako
    ogloszone - tylko czekaja w self.pending na wyjscie.

    Tylko jeden Notifier na komputer (blokada NOTIFIER_LOCK): gdy dziala
    drugi proces AP, ten nie oglasza - inaczej kazde ogloszenie padloby
    w kazdym procesie (log pokazywal zapytania co ~37 s / ~23 s).
    """

    def __init__(self):
        wx.EvtHandler.__init__(self)
        self.startup = True
        self.weeklyNext = 0  # studio feedback: not looked at before this time
        self.weeklyDone = False  # ... looked at in this start of AP
        self.busy = False
        self.pending = []        # [(zrodlo, tekst)] - czekaja na wyjscie z modulu zrodla
        self.wicero = os.path.exists(wicero_client.TOKEN_FILE)
        self.kompanDown = False  # Kompan nie odpowiada - zapisane w logu raz
        if not self._lock():
            return
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._tick, self.timer)
        self.timer.Start(NOTIFY_FIRST_DELAY, oneShot=True)
        notices.reader_started()  # background results are said by this announcer

    def _lock(self):
        """Blokada na czas zycia procesu (zwalniana przez system przy jego koncu)."""
        try:
            import fcntl
        except ImportError:  # nie-Linux (test na innym komputerze)
            return True
        self._lockFile = open(NOTIFIER_LOCK, 'a+')
        try:
            fcntl.flock(self._lockFile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except IOError:
            self._lockFile.seek(0)
            _log.warning('Notifier wylaczony - oglasza juz inny proces AP (PID %s). '
                         'Sprawdz: ps aux | grep ap.py', self._lockFile.read().strip() or '?')
            return False
        self._lockFile.seek(0)
        self._lockFile.truncate()
        self._lockFile.write(str(os.getpid()))
        self._lockFile.flush()
        return True

    def _tick(self, event):
        self.timer.Start(NOTIFY_INTERVAL)
        if self.busy or in_call():  # nothing fetched: nothing marked as announced
            return
        self.busy = True
        startup = self.startup

        def active(source):
            if in_call():  # a call started while reading: the rest waits
                return True
            if source == 'ap':  # background results: not over a speaking module
                return ACTIVE or kompan.ACTIVE or notices.held()
            return ACTIVE if source == 'wicero' else kompan.ACTIVE

        def fetch():
            texts = []
            if self.wicero and not ACTIVE:
                try:
                    texts += [('wicero', t) for t in wicero_client.get_notifications(startup=startup)]
                except wicero_client.WiceroError as e:
                    _log.error('notifications: %s %s', e.kind, e.message)
            if not kompan.ACTIVE:
                try:
                    texts += [('kompan', t) for t in kompan_client.notifications(startup=startup)]
                    self.kompanDown = False
                except Exception as e:  # Kompan nie dziala / nie ma go na tym komputerze
                    if not self.kompanDown:
                        _log.info('notifications kompan: %s', getattr(e, 'kind', e))
                    self.kompanDown = True
            return texts

        def worker():
            try:
                queue = self.pending
                self.pending = []
                if not queue:
                    queue = fetch()
                    self.startup = False
                    if self.wicero:
                        self._weekly()
                # Results of work done in the background (e.g. a published poem).
                # Held ones stay in notices, never in self.pending - pending
                # stops fetch(), and Wicero / Kompan must still be announced
                if not active('ap'):
                    queue += [('ap', text) for text in notices.take()]
                for source, text in queue:
                    if active(source):  # wejscie do modulu w trakcie zapytania / czytania
                        if source == 'ap':
                            notices.add(text)
                        else:
                            self.pending.append((source, text))
                        continue
                    say(text, wait=True)
            finally:
                self.busy = False

        t = threading.Thread(target=worker)
        t.daemon = True
        t.start()

    def _weekly(self):
        """AbleLab Studio: on Monday one sentence about the user's works
        (studio_feedback, ablelab-plany #117); said like other background results.
        Looked at once per start of AP (someone is at the computer then; AP left
        on overnight says nothing at midnight - the next start tells it); a
        failure (no network yet) is tried again WEEKLY_RETRY_SECONDS later.
        This week told already: no request."""
        now = time.time()
        if self.weeklyDone or now < self.weeklyNext:
            return
        self.weeklyNext = now + WEEKLY_RETRY_SECONDS
        try:
            text = studio_feedback.check(wicero_client.my_works)
        except Exception as e:  # offline, broken file - tried again later
            _log.error('studio feedback: %s %s', getattr(e, 'kind', type(e).__name__), getattr(e, 'message', e))
            return
        self.weeklyDone = True
        if text:
            notices.add(text)


#=============================================================================
class _Standalone(wx.Frame):
    """Rodzic zastepujacy nowe.py przy samodzielnym uruchomieniu.
    Powrot do rodzica (Show / stoper.Start) konczy program."""

    control = 'switch'
    timeGap = 1000

    def __init__(self):
        wx.Frame.__init__(self, None, -1, 'AP Wicero (test)')
        self.stoper = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda event: self.Destroy(), self.stoper)

    def Show(self, show=True):
        if show:
            wx.CallAfter(self.Destroy)
        return True


if __name__ == '__main__':
    # Test modulu bez ap.py / nowe.py - uruchamiac z katalogu AP:
    #     python2.7 modules/wicero.py
    app = wx.App(False)
    open_wicero(_Standalone())
    app.MainLoop()
