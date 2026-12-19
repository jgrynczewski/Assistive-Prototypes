# -*- coding: utf-8 -*-
"""The technical log of AP: ap.log next to gra.log (ablelab-plany: watki/logi.md).

Imported at the very start of ap.py (setup()). Works in Python 2.7 (AP) and 3
(tests) and needs no wx - the wx glue (wx.CallAfter, the list of windows) is
passed in by ap.py.

- one line per entry: "2026-12-17 10:20:41 ERROR ap: what happened key=value",
  a traceback under it; ABLELAB_LOG=DEBUG turns on DEBUG
- every log file rotates (5 files of 2 MB); a failed write stops nothing
- uncaught exceptions (sys.excepthook - also those in wx event handlers) go
  to the log with the traceback; Python's stderr too, and file descriptor 2
  (programs started by AP, GTK warnings) is written to ap.log as it is
- loggers without their own file ('board', 'background', 'powitanie',
  'co_nowego', 'ewriting', ...) land here through the root logger
- Watchdog: the window loop does not answer for HANG_AFTER seconds - one
  ERROR with the stack of the main thread, then one entry when it is back;
  closes nothing. Waiting for a program started by os.system (PISAK, games)
  is not a hang.
- Screens: a window opened / closed (module and class, no content)
- os.system: a program that ended with an error code - WARNING with the name
  of the program only (the arguments may be texts read aloud)

No content in the log: no texts of conversations, messages, names, tokens.
"""

from __future__ import print_function

import atexit
import binascii
import logging
import logging.handlers
import os
import sys
import threading
import time
import traceback

AP_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(AP_DIR, 'ap.log')
FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'
DATE_FORMAT = '%Y-%m-%d %H:%M:%S'
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 5
HANG_AFTER = 20.0  # [s] the window loop silent this long - a hang
PING_EVERY = 1.0   # [s]
SLOW_REQUEST = 5.0  # [s] an HTTP answer slower than this - WARNING

log = logging.getLogger('ap')


def level():
    """INFO, or DEBUG with ABLELAB_LOG=DEBUG."""
    name = os.environ.get('ABLELAB_LOG', '').strip().upper()
    return logging.DEBUG if name == 'DEBUG' else logging.INFO


#-----------------------------------------------------------------------------
class SafeRotatingHandler(logging.handlers.RotatingFileHandler):
    """A rotating file whose errors are swallowed: the log never stops AP
    (the default handleError writes to stderr - which may be this file).

    stderr_fd - after a rotation this descriptor (2) is pointed at the new
    file, so the raw stderr of AP and its programs keeps going to ap.log."""

    stderr_fd = None

    def handleError(self, record):
        pass

    def doRollover(self):
        try:
            logging.handlers.RotatingFileHandler.doRollover(self)
            if self.stderr_fd is not None:
                if self.stream is None:  # delay=True leaves no stream after a rollover
                    self.stream = self._open()
                os.dup2(self.stream.fileno(), self.stderr_fd)
        except Exception:  # noqa - the log never stops AP
            pass


def rotating_handler(path, fmt=FORMAT, max_bytes=MAX_BYTES, backups=BACKUPS):
    """A handler for a log file (ap.log, gra.log, wicero.log, iot.log)."""
    try:
        handler = SafeRotatingHandler(path, maxBytes=max_bytes, backupCount=backups, delay=True)
    except Exception:  # noqa - no log rather than no AP
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter(fmt, DATE_FORMAT))
    return handler


def file_logger(name, path, fmt, min_level=logging.INFO):
    """A logger with its own rotating file and not passed on to ap.log
    (gra.log, wicero.log, iot.log keep their names and format). Once per
    process: a second call returns the logger as it is."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.addHandler(rotating_handler(path, fmt))
        logger.setLevel(min(min_level, level()))
        logger.propagate = False
    return logger


#-----------------------------------------------------------------------------
def version(ap_dir=AP_DIR):
    """The short commit of AP from .git, without running git; '?' - unknown."""
    try:
        git = os.path.join(ap_dir, '.git')
        with open(os.path.join(git, 'HEAD')) as f:
            head = f.read().strip()
        if not head.startswith('ref:'):
            return head[:7]
        ref = head[4:].strip()
        path = os.path.join(git, ref)
        if os.path.isfile(path):
            with open(path) as f:
                return f.read().strip()[:7]
        with open(os.path.join(git, 'packed-refs')) as f:
            for line in f:
                parts = line.strip().split(' ')
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0][:7]
    except (IOError, OSError):
        pass
    return '?'


def request_id():
    """A short identifier of one HTTP request (header X-Request-ID, req= in the logs)."""
    return str(binascii.hexlify(os.urandom(4)).decode('ascii'))  # str also in Python 2 (headers)


def took(start):
    """Seconds since start (time.time()), rounded for the log."""
    return round(time.time() - start, 2)


def request_level(method, seconds):
    """GET (also polling every second) - DEBUG; a choice of the user - INFO;
    a slow answer - WARNING."""
    if seconds >= SLOW_REQUEST:
        return logging.WARNING
    return logging.DEBUG if method == 'GET' else logging.INFO


#-----------------------------------------------------------------------------
def log_exception(exc_type, exc, tb, logger=None):
    """sys.excepthook: the exception with its traceback, as one ERROR entry."""
    logger = logger or log
    try:
        logger.error('wyjatek %s', exc_type.__name__, exc_info=(exc_type, exc, tb))
    except Exception:  # noqa - the log never stops AP
        pass


class StderrToLog(object):
    """sys.stderr: whole lines to the log (WARNING, logger 'stderr'), and a
    copy to the original stderr (the terminal with `python ap.py | tee`)."""

    def __init__(self, logger, echo=None):
        self.logger = logger
        self.echo = echo
        self.buffer = ''
        self._inside = threading.local()

    def write(self, text):
        if self.echo is not None:
            try:
                self.echo.write(text)
            except Exception:  # noqa - the terminal may be gone
                pass
        if getattr(self._inside, 'on', False):
            return  # the log itself writes to stderr - no loop
        self._inside.on = True
        try:
            if not isinstance(text, str):
                text = text.encode('utf-8') if sys.version_info[0] < 3 else str(text)
            self.buffer += text
            while '\n' in self.buffer:
                line, self.buffer = self.buffer.split('\n', 1)
                if line.strip():
                    self.logger.warning('%s', line)
        except Exception:  # noqa - the log never stops AP
            pass
        finally:
            self._inside.on = False

    def flush(self):
        if self.echo is not None:
            try:
                self.echo.flush()
            except Exception:  # noqa
                pass

    def isatty(self):
        return False

    def fileno(self):
        return 2


#-----------------------------------------------------------------------------
class ExternalPrograms(object):
    """os.system wrapped: the same call and result; the main thread waiting
    for a program is marked (the watchdog does not call it a hang), and a
    program that ended with an error code gets a WARNING - its name only."""

    def __init__(self, system, logger=None):
        self.system = system
        self.logger = logger or log
        self.running = None  # (name, since) of the program the main thread waits for

    def __call__(self, command):
        name = program_name(command)
        main = isinstance(threading.current_thread(), threading._MainThread)
        if main:
            self.running = (name, time.time())
        try:
            status = self.system(command)
        finally:
            if main:
                self.running = None
        try:
            self.check(name, status)
        except Exception:  # noqa - the log never stops AP
            pass
        return status

    def check(self, name, status):
        if not status:
            return
        signal, code = status & 0x7f, (status >> 8) & 0xff
        if signal:  # stopped by AP itself (e.g. milena_say cut short)
            self.logger.debug('program przerwany program=%s sygnal=%d', name, signal)
        elif code == 130:  # Ctrl+C / SIGINT passed on by the shell
            self.logger.debug('program przerwany program=%s kod=%d', name, code)
        else:
            self.logger.warning('program zakonczony bledem program=%s kod=%d', name, code)


def program_name(command):
    """The first word that is a program, without arguments: 'bash -c "... python
    main.py"' -> 'bash', 'milena_say Tekst' -> 'milena_say'."""
    if not isinstance(command, (str, type(u''))):
        return '?'
    words = command.strip().split()
    for word in words:
        if '=' not in word:  # VAR=value before the program
            return os.path.basename(word.strip('"\''))[:40]
    return '?'


#-----------------------------------------------------------------------------
class Watchdog(object):
    """Checks that the window loop answers: every PING_EVERY a call is queued
    with call_after (wx.CallAfter); not run for HANG_AFTER - one ERROR with the
    stack of the main thread, then one entry when it is back. Closes nothing.

    on_tick() - run in the window loop at every answer (the screens)."""

    def __init__(self, call_after, programs=None, on_tick=None, logger=None, hang_after=HANG_AFTER,
                 clock=time.time, frames=None, main_ident=None):
        self.call_after = call_after
        self.programs = programs
        self.on_tick = on_tick
        self.logger = logger or log
        self.hang_after = hang_after
        self.clock = clock
        self.frames = frames or sys._current_frames
        self.main_ident = main_ident or threading.current_thread().ident
        self.last = clock()
        self.pending = False
        self.hung = None   # since when, reported as a hang
        self.waiting = None  # the program waited for, reported

    def pong(self):
        """In the window loop: it answers."""
        self.pending = False
        now = self.clock()
        if self.hung is not None:
            self.logger.warning('petla okien znow odpowiada po %.0f s', now - self.hung)
            self.hung = None
        if self.waiting is not None:
            self.logger.info('program skonczony, AP wraca program=%s po %.0f s', self.waiting[0],
                             now - self.waiting[1])
            self.waiting = None
        self.last = now
        if self.on_tick:
            try:
                self.on_tick()
            except Exception:  # noqa - the log never stops AP
                self.logger.debug('ekrany: blad', exc_info=True)

    def check(self):
        """In the watchdog thread: queue a ping, report a silent loop."""
        if not self.pending:
            self.pending = True
            self.call_after(self.pong)
            return
        silent = self.clock() - self.last
        if silent < self.hang_after or self.hung is not None or self.waiting is not None:
            return
        running = self.programs.running if self.programs else None
        if running is not None:
            self.waiting = running
            self.logger.info('AP czeka na program program=%s', running[0])
            return
        self.hung = self.last
        self.logger.error('petla okien nie odpowiada od %.0f s, watek glowny:\n%s', silent, self.main_stack())

    def main_stack(self):
        frame = self.frames().get(self.main_ident)
        if frame is None:
            return '(brak)'
        return ''.join(traceback.format_stack(frame)).rstrip()

    def run(self, every=PING_EVERY):
        while True:
            time.sleep(every)
            try:
                self.check()
            except Exception:  # noqa - e.g. wx.CallAfter after the end of the app
                pass

    def start(self):
        self.last = self.clock()
        thread = threading.Thread(target=self.run, name='ap_log.watchdog')
        thread.daemon = True
        thread.start()
        return thread


#-----------------------------------------------------------------------------
class Screens(object):
    """Which windows are open: update([(key, name)]) with the top-level
    windows; a new one - INFO 'ekran otwarty', a gone one - 'ekran zamkniety'.
    name - module.class of the window, never its texts."""

    def __init__(self, logger=None):
        self.logger = logger or log
        self.open = {}

    def update(self, windows):
        now = dict(windows)
        for key, name in now.items():
            if key not in self.open:
                self.logger.info('ekran otwarty modul=%s', name)
        for key, name in self.open.items():
            if key not in now:
                self.logger.info('ekran zamkniety modul=%s', name)
        self.open = now


def wx_windows(wx):
    """The top-level windows for Screens.update (in the window loop)."""
    return [(id(w), '%s.%s' % (type(w).__module__, type(w).__name__)) for w in wx.GetTopLevelWindows()]


def tile(module, number, name=None):
    """A tile chosen: the module and the number of the tile; name - only a
    fixed name of a tile (MUSIC, NOWE), never a text from data."""
    if name:
        log.info('kafel modul=%s numer=%s nazwa=%s', module, number, name)
    else:
        log.info('kafel modul=%s numer=%s', module, number)


#-----------------------------------------------------------------------------
def setup(path=LOG_FILE, redirect_stderr=True):
    """ap.log on the root logger, sys.excepthook, stderr to the file, os.system
    watched, the start and end lines. Returns the ExternalPrograms (for the
    Watchdog). Never raises; a second call only returns the first result."""
    global _setup_done
    if _setup_done is not None:
        return _setup_done
    programs = None
    try:
        root = logging.getLogger()
        handler = rotating_handler(path)
        root.addHandler(handler)
        root.setLevel(level())
        sys.excepthook = log_exception
        if redirect_stderr and isinstance(handler, SafeRotatingHandler):
            _redirect_stderr(handler)
        programs = ExternalPrograms(os.system)
        os.system = programs
        log.info('AP start wersja=%s python=%s pid=%d', version(), sys.version.split()[0], os.getpid())
        atexit.register(lambda: log.info('AP koniec'))
    except Exception:  # noqa - no log rather than no AP
        pass
    _setup_done = programs
    return programs


_setup_done = None


def _redirect_stderr(handler):
    """Descriptor 2 (programs, GTK, C) to ap.log as it is; sys.stderr to the log
    as lines, with a copy to the original stderr."""
    try:
        echo = os.fdopen(os.dup(2), 'w')
    except (IOError, OSError):
        echo = None
    try:
        handler.acquire()
        try:
            if handler.stream is None:
                handler.stream = handler._open()
        finally:
            handler.release()
        sys.stderr.flush()
        os.dup2(handler.stream.fileno(), 2)
        handler.stderr_fd = 2
    except (IOError, OSError, AttributeError):
        pass
    sys.stderr = StderrToLog(logging.getLogger('stderr'), echo)
