# -*- coding: utf-8 -*-
"""Video calls from Wicero on the AP computer - the "dzwonek" service
(ablelab-plany #80, stage 3; owner's decisions 2027-01-01 in that issue).

A separate Python 3 program next to AP, started by ablelab/uruchom_ap.sh
(one per computer). It works whatever AP does - also while AP waits for
PISAK or a game:

- every POLL_SECONDS asks the Wicero API who rings (GET /v1/calls/ringing,
  the device token of AP, .wicero_token);
- somebody rings: AP falls silent (its sounds muted, its announcer holds -
  CALL_FLAG), a film or music in smplayer pauses, the browser opens on top of
  everything with "Dzwoni X. Odebrać?", the bell and the question every
  REPEAT_SECONDS; TAK / NIE by scanning, starting from TAK (owner 2027-01-01,
  #229), each highlighted word said aloud, presses counted only after the
  question was said;
- TAK: the service answers the call (accept) and the same page shows the
  video; "alive" every ALIVE_SECONDS; the other person ends the call - the
  browser closes and everything is as it was;
- NIE or no answer: the browser closes (the caller sees "nie może teraz
  rozmawiać" / "nie odbiera"; a missed call is announced once by AP).

Calling out (stage 4, owner's decisions 2027-01-01): AP's ZADZWOŃ, a person
and TAK send POST /dial here. AP falls silent the same way, the browser shows
"Dzwonię: X", the service says it and plays the line tone (the apps' own)
until the other person answers - then the same video page - or RING_OUT
seconds pass: "X nie odbiera." (the call cancelled: a missed call for them).
The button does nothing from the moment AP calls.

The page (call_page/) is served here, on 127.0.0.1 - a secure place for the
camera, no login in the browser: it only gets the LiveKit address and token.

The button does nothing during the call (decision 2026-12-11): the page has
nothing to press; only the other person ends it. If the other person's
connection is gone for 30 s the page says so and the call ends (as in the app).

Run: python3 wicero_calls.py (from the AP folder). Log: wicero_calls.log.
Test without the API: python3 wicero_calls.py --demo (rings as "Test" once).
"""

from __future__ import print_function

import binascii
import json
import logging
import random
import logging.handlers
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

AP_DIR = os.path.dirname(os.path.abspath(__file__))
PAGE_DIR = os.path.join(AP_DIR, 'call_page')
TOKEN_FILE = os.path.join(AP_DIR, '.wicero_token')
LOG_FILE = os.path.join(AP_DIR, 'wicero_calls.log')
BELL = os.path.join(AP_DIR, 'sounds', 'dzwonek.wav')
RINGBACK = os.path.join(AP_DIR, 'sounds', 'sygnal.wav')  # the line tone (wicero app's sygnal.wav)
# 5 s of raw silence for forget(): a player left behind by anything ends by itself
SILENCE = os.path.join(os.path.expanduser('~'), '.ap', 'ap_wicero_cisza.raw')
SILENCE_BYTES = 8000 * 2 * 5  # 8 kHz, 16 bit, mono
BASE_URL = 'https://europe-central2-wicero-d9a70.cloudfunctions.net/api'

# AP reads it (modules/wicero.py, Notifier): a call rings or goes on - the
# announcer holds its texts until it is gone
CALL_FLAG = '/tmp/ap_wicero_call'
LOCK_FILE = '/tmp/ap_wicero_calls.lock'   # one service per computer
AP_LOCK = '/tmp/ap_wicero_notifier.lock'   # AP writes its PID there
# PulseAudio's names of the muted programs (kept over a crash / power-off)
MUTED_FILE = os.path.join(os.path.expanduser('~'), '.ap', 'ap_wicero_muted.json')

# Not 8765-8768: the IoT hub (8765) and ap-gra's servers (docker) listen there on the AP computer
PORT = 8790
HOST = '127.0.0.1:%d' % PORT
POLL_SECONDS = 5          # owner 2027-01-01: every 5 s (one read in the API)
REPEAT_SECONDS = 15       # the bell and the question again
ALIVE_SECONDS = 30        # as the apps (functions/calls.py ALIVE_SECONDS)
WATCH_SECONDS = 3         # during ringing / a call: has it ended?
QUIET_SECONDS = 1         # AP's new streams muted this often (every scanning word opens one)
# The browser is up while its page keeps asking for its state (every 0.3 s) -
# not by its process: a launcher may hand the page to another process and exit
PAGE_START_SECONDS = 30   # from the browser's start: no page by then - not rung here (a cold snap on an old PC)
PAGE_GONE_SECONDS = 5     # the page stopped asking: the browser is gone
TIMEOUT = 20
LOOP_TIMEOUT = 5          # API calls while it rings / lasts: the loop must keep going

RING_TEXT_FALLBACK = u'Ktoś dzwoni. Odebrać?'
ACCEPT_FAILED_TEXT = u'Nie udało się odebrać.'
# Calling out: names in the nominative only (no gendered or inflected forms)
DIAL_TEXT = u'Dzwonię: {}.'
NO_ANSWER_TEXT = u'{} nie odbiera.'
REJECTED_TEXT = u'{} nie może teraz rozmawiać.'
DIAL_FAILED_TEXT = u'Nie udało się zadzwonić.'
RING_OUT = 30             # the server's ring for a phone (functions/calls.py RING_SECONDS)
ANSWER_MARGIN = 2         # the answer window closes this much before the server's

log = logging.getLogger('wicero_calls')

# Intervals by a clock the system time cannot move (a correction after a hard
# power-off must not end a call)
clock = time.monotonic


# --- small helpers -----------------------------------------------------------

def read_parameters():
    """AP's settings: 'parameters' with 'parameters.local' over it (reader.py)."""
    values = {}
    for name in ('parameters', 'parameters.local'):
        try:
            with open(os.path.join(AP_DIR, name)) as f:
                for line in f:
                    line = ''.join(line.split())
                    if '=' in line and not line.startswith('#'):
                        key, value = line.split('=', 1)
                        values[key] = value
        except IOError:
            pass
    return values


def page_settings(parameters):
    """What the page needs from AP's settings: scanning speed and colours,
    the camera (callCamera=on|off, owner 2027-01-01: on by default)."""
    try:
        gap = int(parameters.get('timeGap', 2500))
    except ValueError:
        gap = 2500
    return {
        'timeGap': max(gap, 500),
        'scanningColour': parameters.get('scanningColour', '#0033FF'),
        'backgroundColour': parameters.get('backgroundColour', 'white'),
        'textColour': parameters.get('textColour', 'black'),
        'camera': parameters.get('callCamera', 'on').lower() != 'off',
    }


def run(args, wait=True):
    """A program; missing or failing - only the log."""
    try:
        p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if wait:
            p.wait()
        return p
    except OSError as e:
        log.warning('%s: %s', args[0], e)
        return None


# The service's own sounds: under its own PulseAudio name (never muted by
# Quiet, whose mutes of "aplay" / "paplay" in AP would otherwise hit them too)
# and its own speech files (milena_say writes one shared file, AP speaks too)
VOICE_NAME = 'ap-wicero-dzwonek'
VOICE_DIR = os.path.join(os.path.expanduser('~'), '.ap', 'ap-wicero-glos')
MILENA = '/tmp/milena_say_out.wav'  # milena_say's file (its script, AP computer)
WORDS = {'yes': u'TAK', 'no': u'NIE'}
SPEECH_LOCK = threading.Lock()
SPEECH_LOCK_WORDS = threading.Lock()


def play(path, wait=True):
    if shutil.which('paplay'):
        return run(['paplay', '--property=application.name=' + VOICE_NAME, path], wait=wait)
    log.error('no paplay - aplay (may be muted in a call)')
    return run(['aplay', '-q', path], wait=wait)


def speech(text, path):
    """`text` in milena_say's voice into `path` (its own script, with its own
    file instead of the shared one and without playing) -> True when made."""
    script_path = shutil.which('milena_say')
    try:
        with open(script_path) as f:
            script = f.read()
    except (TypeError, IOError, OSError):
        return False
    if MILENA not in script:
        return False
    new = path + '.new'  # made aside, put in place whole: never a half file in use
    lines = [line for line in script.replace(MILENA, new).splitlines()
             if not line.strip().startswith(('aplay', 'paplay'))]
    with SPEECH_LOCK:  # one at a time (piper is heavy; the start-up words, a question)
        try:
            os.makedirs(VOICE_DIR, exist_ok=True)
            if os.path.exists(new):
                os.remove(new)
            subprocess.call(['bash', '-c', '\n'.join(lines), 'milena_say'] + text.split(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            if os.path.getsize(new) < 1000:
                raise OSError('empty speech')
            os.replace(new, path)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning('speech: %s', e)
            return False
    return True


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def speech_file(text):
    """`text` said into its own new file -> the path, or None."""
    path = os.path.join(VOICE_DIR, 'mowa-%s.wav' % binascii.hexlify(os.urandom(4)).decode())
    if shutil.which('paplay') and speech(text, path):
        return path
    log.error('own voice not made: %s', text)
    return None


class Group(object):
    """A command with all it starts (milena_say: bash, piper, aplay) - stopped together."""

    def __init__(self, process):
        self.process = process

    @classmethod
    def start(cls, args):
        try:
            return cls(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=True))
        except OSError as e:
            log.warning('%s: %s', args[0], e)
            return None

    def poll(self):
        return self.process.poll()

    def terminate(self):
        if self.process.poll() is not None:
            return  # ended: its group id may be someone else's by now
        try:
            os.killpg(self.process.pid, signal.SIGTERM)  # its own session: its group id = its pid
        except (OSError, AttributeError):  # gone already (AttributeError: no killpg off Linux)
            self.process.terminate()


def fallback_voice(text):
    """The own voice could not be made: milena_say - better than silence for
    a user who cannot read, though it may be muted in a call and shares its
    file with AP (logged)."""
    log.error('fallback voice (milena_say): %s', text)
    return ['milena_say'] + text.split()


WORDS_BEING_MADE = set()


def word_file(choice):
    """TAK / NIE made ahead -> its file, or None (then made in the background,
    once: never waited for while scanning)."""
    path = os.path.join(VOICE_DIR, choice + '.wav')
    if os.path.exists(path):
        return path
    with SPEECH_LOCK_WORDS:
        if choice in WORDS_BEING_MADE:
            return None
        WORDS_BEING_MADE.add(choice)

    def make():
        try:
            speech(WORDS[choice], path)
        finally:
            with SPEECH_LOCK_WORDS:
                WORDS_BEING_MADE.discard(choice)
    threading.Thread(target=make, daemon=True).start()
    return None


# --- the Wicero API ------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, message, code=None, text=u''):
        Exception.__init__(self, message)
        self.code = code   # HTTP status, None - no answer
        self.text = text   # the server's own words for the user ("Ta osoba teraz rozmawia...")


def api(method, endpoint, body=None, timeout=TIMEOUT):
    try:
        with open(TOKEN_FILE) as f:
            token = f.read().strip()
    except IOError as e:
        raise ApiError(repr(e))
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(BASE_URL + '/' + endpoint, data=data, method=method, headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read().decode('utf-8')).get('error', '')
        except Exception:
            error = ''
        raise ApiError('HTTP %d %s' % (e.code, error), e.code, error)
    except Exception as e:
        raise ApiError(repr(e))


# --- what AP and other programs do while it rings --------------------------------

class Quiet(object):
    """AP falls silent for the call and comes back after it.
    - CALL_FLAG: AP's announcer holds its texts;
    - AP's own sounds (scanning voice, milena_say started by AP, a YouTube
      film in the background) muted in PulseAudio - the streams of AP and of
      every program it started, checked again while it rings and lasts
      (refresh); AP keeps scanning underneath, silently; its window is
      covered, so presses go to the call page;
    - smplayer (films, music, audiobooks, radio): paused, then played again.
    PulseAudio remembers a mute for the program's name (module-stream-restore),
    not for one stream: a program whose sound ended during the call would start
    muted for good (PISAK's symbols, 2027-01-01). So every name muted is kept
    (MUTED_FILE) and "forgotten" after the call (forget)."""

    def __init__(self):
        self.muted = []
        self.names = set()  # PulseAudio's names (module-stream-restore.id) muted
        self.smplayer = False
        self.on = threading.Event()
        self.lock = threading.Lock()  # refresh (its thread) and stop never interleave

    def start(self):
        open(CALL_FLAG, 'w').close()
        self.muted = []
        self.on.set()
        self.refresh()
        threading.Thread(target=self._keep, daemon=True).start()
        self.smplayer = run(['pgrep', '-x', 'smplayer']) is not None and self._running('smplayer')
        if self.smplayer:
            run(['smplayer', '-send-action', 'pause'])

    def _keep(self):
        """Its own thread: a slow API call in the service's loop does not stop it."""
        while self.on.is_set():
            time.sleep(QUIET_SECONDS)
            self.refresh()

    def refresh(self):
        """Mute AP's streams opened since (every scanning step says a word)."""
        with self.lock:
            if not self.on.is_set():  # the call is over: nothing muted any more
                return
            for sink_input, name in self._ap_sink_inputs().items():
                if sink_input in self.muted:
                    continue
                if name and name not in self.names:
                    self.names.add(name)
                    save_muted(load_muted() | {name})  # first kept, then muted
                if run(['pactl', 'set-sink-input-mute', sink_input, '1']) is not None:
                    self.muted.append(sink_input)

    def stop(self):
        with self.lock:
            self.on.clear()
            for sink_input in self.muted:
                run(['pactl', 'set-sink-input-mute', sink_input, '0'])
            self.muted = []
            self.names = set()
        if self.smplayer:
            run(['smplayer', '-send-action', 'play'])
            self.smplayer = False
        try:
            os.remove(CALL_FLAG)
        except OSError:
            pass
        self.forget_all()  # after AP and the music are back; no call runs now

    @staticmethod
    def forget_all():
        """Every kept name (also of a broken run), FORGET_SECONDS at most in
        all; one not forgotten waits for the next time (PulseAudio not up yet).
        In the service's own thread, between calls: nothing else writes the file."""
        deadline = clock() + FORGET_SECONDS
        left = set()
        names = list(load_muted())
        random.shuffle(names)  # one name failing every time never holds back the rest
        for name in names:
            if clock() >= deadline or not forget(name):
                left.add(name)
        save_muted(left)

    @staticmethod
    def _running(name):
        try:
            return subprocess.call(['pgrep', '-x', name], stdout=subprocess.DEVNULL) == 0
        except OSError:
            return False

    @staticmethod
    def _ap_sink_inputs():
        """{sink input: its PulseAudio name} of AP (its PID from AP_LOCK) and of its children."""
        try:
            with open(AP_LOCK) as f:
                pid = f.read().strip()
        except (IOError, OSError):
            return {}
        out = pactl_sink_inputs()
        names = restore_names(out)
        return {i: names.get(i) for i in sink_inputs_of(out, family(pid, parents()))}


def pactl_sink_inputs():
    """`pactl list sink-inputs`, English headers whatever the system language."""
    try:
        out = subprocess.check_output(['pactl', 'list', 'sink-inputs'], stderr=subprocess.DEVNULL,
                                      env=dict(os.environ, LC_ALL='C'), timeout=3)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ''
    return out.decode('utf-8', 'replace')


def restore_names(pactl_output):
    """{sink input: module-stream-restore.id} - the name PulseAudio remembers
    a mute for, e.g. "sink-input-by-application-name:pisak-symboler"."""
    found, current = {}, None
    for line in pactl_output.splitlines():
        line = line.strip()
        if line.startswith('Sink Input #'):
            current = line[len('Sink Input #'):]
        elif current and line.startswith('module-stream-restore.id = "'):
            found[current] = line[len('module-stream-restore.id = "'):-1]
    return found


def load_muted():
    try:
        with open(MUTED_FILE) as f:
            return set(json.load(f))
    except (IOError, OSError, ValueError, TypeError):
        return set()


def save_muted(names):
    try:
        with open(MUTED_FILE + '.new', 'w') as f:
            json.dump(sorted(names), f)
        os.replace(MUTED_FILE + '.new', MUTED_FILE)  # never half written
    except (IOError, OSError) as e:
        log.warning('muted: %s', e)


FORGET_NAME = 'ap-wicero-odcisz'
FORGET_TRIES = 2
FORGET_SECONDS = 5  # all the names after a call, at most


def forget(name):
    """PulseAudio forgets the mute for `name` -> True when done. A silent
    stream kept under that very entry (module-stream-restore.id set on it)
    starts muted by PulseAudio's memory and is unmuted - remembered so; done
    when a fresh one starts unmuted."""
    if not name.startswith('sink-input-'):
        log.error('forget %s: not a sound going out', name)
        return True  # never kept for ever
    if not shutil.which('paplay') or not silence():
        return False
    for _ in range(FORGET_TRIES):
        player = run(['paplay', '--raw', '--rate=8000', '--channels=1', '--format=s16le',
                      '--stream-name=' + FORGET_NAME, '--property=module-stream-restore.id=' + name,
                      SILENCE],
                     wait=False)
        if player is None:
            return False
        try:
            found, deadline = None, clock() + 2  # 2 s for the stream, whatever pactl does
            while found is None and clock() < deadline:
                time.sleep(0.1)
                found = stream_of(pactl_sink_inputs(), player.pid)
            if not found:
                log.warning('forget %s: no stream', name)
                return False  # PulseAudio not up yet: next time
            sink_input, muted, restored_as = found
            if restored_as != name:  # PulseAudio did not take it: retrying will not help
                log.error('forget %s: the stream is kept as %s', name, restored_as)
                return True
            if not muted:
                return True
            run(['pactl', 'set-sink-input-mute', sink_input, '0'])
            time.sleep(0.5)  # PulseAudio saves it a moment later
        finally:
            player.terminate()
            player.wait()
    log.warning('forget %s: still muted', name)
    return False


def silence():
    try:
        if os.path.getsize(SILENCE) != SILENCE_BYTES:
            raise OSError
    except OSError:
        try:
            with open(SILENCE + '.new', 'wb') as f:
                f.write(b'\0' * SILENCE_BYTES)
            os.replace(SILENCE + '.new', SILENCE)
        except (IOError, OSError) as e:
            log.warning('silence: %s', e)
            return False
    return True


def stream_of(pactl_output, pid):
    """(sink input, muted, module-stream-restore.id) of the process `pid`,
    None when it has no stream."""
    for sink_input, block in sink_input_blocks(pactl_output):
        if 'application.process.id = "%s"' % pid in block:
            muted = any(line == 'Mute: yes' for line in block)
            restored_as = next((line[len('module-stream-restore.id = "'):-1] for line in block
                                if line.startswith('module-stream-restore.id = "')), None)
            return sink_input, muted, restored_as
    return None


def sink_input_blocks(pactl_output):
    """[(sink input, [its stripped lines])] of `pactl list sink-inputs`."""
    blocks = []
    for line in pactl_output.splitlines():
        line = line.strip()
        if line.startswith('Sink Input #'):
            blocks.append((line[len('Sink Input #'):], []))
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def parents():
    """{pid: parent pid} of the running processes (/proc)."""
    found = {}
    for name in os.listdir('/proc'):
        if name.isdigit():
            try:
                with open('/proc/%s/stat' % name) as f:
                    # "pid (name) state ppid ..." - the name may hold spaces
                    found[name] = f.read().rsplit(')', 1)[1].split()[1]
            except (IOError, IndexError):
                pass
    return found


def family(pid, parent_of):
    """`pid` and all processes started by it, directly or not."""
    result, grew = {pid}, True
    while grew:
        grew = False
        for child, parent in parent_of.items():
            if parent in result and child not in result:
                result.add(child)
                grew = True
    return result


def sink_inputs_of(pactl_output, pids):
    """Numbers of the sink inputs of processes `pids` in `pactl list sink-inputs`."""
    found, current = [], None
    for line in pactl_output.splitlines():
        line = line.strip()
        if line.startswith('Sink Input #'):
            current = line[len('Sink Input #'):]
        elif current and line.replace(' ', '').startswith('application.process.id="'):
            if line.replace(' ', '')[len('application.process.id="'):-1] in pids:
                found.append(current)
    return found


# --- the browser -------------------------------------------------------------

def browser_command(url, which=shutil.which, home=os.path.expanduser('~'),
                    snap=os.path.isdir('/snap/chromium')):
    """Chromium / Chrome (preferred) or Firefox, full screen, the camera and
    sound allowed without asking (only this page, on 127.0.0.1)."""
    for name in ('chromium-browser', 'chromium', 'google-chrome', 'google-chrome-stable'):
        path = which(name)
        if path:
            # A snap reaches no hidden folders in home (on Ubuntu 20.04
            # /usr/bin/chromium-browser only starts the snap)
            base = os.path.join(home, 'snap', 'chromium', 'common') if snap or '/snap/' in path \
                else os.path.join(home, '.ap')
            return [path, '--kiosk', '--no-first-run', '--noerrdialogs', '--disable-infobars',
                    '--disable-session-crashed-bubble', '--password-store=basic',
                    '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required',
                    '--user-data-dir=' + os.path.join(base, 'ap-rozmowa-przegladarka'), url]
    path = which('firefox')
    if path:
        profile = os.path.join(home, '.ap', 'ap-rozmowa-firefox')
        if not os.path.isdir(profile):
            os.makedirs(profile)
        with open(os.path.join(profile, 'user.js'), 'w') as f:
            f.write('user_pref("media.navigator.permission.disabled", true);\n'
                    'user_pref("media.autoplay.default", 0);\n'
                    'user_pref("browser.shell.checkDefaultBrowser", false);\n'
                    'user_pref("browser.sessionstore.resume_from_crash", false);\n'
                    'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n'
                    # The browser is closed by force after each call; after 3 such
                    # "crashed while starting" Firefox asks about Troubleshoot Mode
                    # instead of the page (2027-01-01) - never ask, count from 0
                    'user_pref("toolkit.startup.max_resumed_crashes", -1);\n'
                    'user_pref("toolkit.startup.recent_crashes", 0);\n')
        return [path, '--kiosk', '--no-remote', '--profile', profile, url]
    return None


class Browser(object):
    def __init__(self):
        self.process = None

    def open(self, url):
        command = browser_command(url)
        if not command:
            log.error('no browser (chromium / google-chrome / firefox)')
            return False
        log.info('browser: %s', command[0])
        self.process = run(command, wait=False)
        return self.process is not None

    def close(self):
        p, self.process = self.process, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        # A launcher may leave the browser itself running (a wrapper, a snap):
        # every process with our profile folder goes - and is gone before the
        # next call opens one, or its page would land in the dying one
        run(['pkill', '-f', 'ap-rozmowa-'])
        for _ in range(50):
            if not self._left():
                return
            time.sleep(0.1)
        run(['pkill', '-9', '-f', 'ap-rozmowa-'])
        for _ in range(20):
            if not self._left():
                return
            time.sleep(0.1)

    @staticmethod
    def _left():
        try:
            return subprocess.call(['pgrep', '-f', 'ap-rozmowa-'], stdout=subprocess.DEVNULL) == 0
        except OSError:
            return False


# --- one call ----------------------------------------------------------------

class Call(object):
    """What the page sees (GET /state) and what it reports (POST /answer, /ended).
    phase: ringing -> call -> over."""

    def __init__(self, found, settings):
        self.id = found['callId']
        self.name = found.get('callerName') or u''
        self.say = found.get('say') or RING_TEXT_FALLBACK
        # A press in the last seconds would come after the server's end of ringing
        self.deadline = clock() + int(found.get('secondsLeft', 60)) - ANSWER_MARGIN
        # Only the page opened for this call may ask and answer (another page in
        # a browser on this computer reaches 127.0.0.1 too)
        self.key = binascii.hexlify(os.urandom(16)).decode('ascii')
        self.message = u''        # shown by the page (a failed answer)
        self.opened = clock()
        self.asked_at = None      # the page's last question (the browser is up)
        self.settings = settings
        self.phase = 'ringing'
        self.asked = False        # presses count only after the first question
        self.join = None          # {url, token} once answered
        self.answer = None        # True / False from the page
        self.ended = False        # the page: the other person is gone / the room closed
        self.asking = False       # the bell and the question are being said
        self.round = 0            # questions said so far (the page then says its word again)
        self.over = False         # the server: the call ended (the caller gave up, hung up)
        self.status = None        # the server's last status seen (_watch)
        self.lock = threading.Lock()

    def state(self):
        with self.lock:
            answer = {'phase': self.phase, 'name': self.name, 'asked': self.asked, 'round': self.round,
                      'settings': self.settings, 'message': self.message}
            if self.phase == 'call' and self.join:
                answer.update(url=self.join['url'], token=self.join['token'])
            return answer


class Service(object):
    def __init__(self, demo=False):
        self.demo = demo
        self.call = None
        self.handled = set()      # calls already rung here (a failed reject must not ring again)
        self.quiet = Quiet()
        # One speaker: each sound stops the one before; a press or the end stops it at once
        self.sound = None
        self.sound_lock = threading.Lock()  # held only to swap the player
        self.closing = False                # the service ends: no sound starts any more
        self.browser = Browser()
        self.taking = threading.Lock()  # one call at a time: ringing in or calling out

    # The page's requests (PageHandler); `key` - the page's own call
    def _mine(self, key):
        call = self.call
        return call if call and key and key == call.key else None

    def page_state(self, key):
        call = self._mine(key)
        if not call:
            return {'phase': 'over'}
        call.asked_at = clock()
        return call.state()

    def page_answer(self, key, yes):
        call = self._mine(key)
        if call and call.phase == 'ringing' and call.asked and call.answer is None:
            call.answer = bool(yes)
            self._silence()  # the choice made: the word or the question stops

    def page_scanned(self, key, choice):
        """The page highlighted TAK / NIE (or says it again after a question):
        said aloud, as AP's scanning does - never over the bell and the question."""
        call = self._mine(key)
        if not call or choice not in WORDS or call.phase != 'ringing' or not call.asked \
                or call.answer is not None or call.asking:
            return
        path = word_file(choice)
        if path:
            self._sound(path, word_of=call)

    def _sound(self, path, word_of=None):
        """Play `path` (stopping what plays) -> its player. A scanned word
        (`word_of` its call) never while the bell and the question are said."""
        with self.sound_lock:
            if self.closing or (word_of is not None and word_of.asking):
                return None
            if self.sound is not None:
                self.sound.terminate()
            # a file, or a command (the fallback voice) - stopped the same way
            self.sound = Group.start(path) if isinstance(path, list) else play(path, wait=False)
            return self.sound

    def _silence(self, closing=False):
        with self.sound_lock:
            self.closing = self.closing or closing
            if self.sound is not None:
                self.sound.terminate()
                self.sound = None

    def _say_out(self, path, still=lambda: True):
        """Play `path` to its end, or until `still()` turns False -> said whole."""
        if not still():
            return False
        player = self._sound(path)
        if player is None:
            return False  # nothing played (closing, no player)
        while player.poll() is None:
            if not still():
                self._silence()
                return False
            time.sleep(0.05)
        return still() and self.sound is player  # not stopped or replaced meanwhile

    def _take(self, call):
        """`call` becomes the one call of the service -> False: another goes on."""
        with self.taking:
            if self.call is not None:
                return False
            self.call = call
            return True

    def dial(self, conversation_id, name):
        """AP's ZADZWOŃ (POST /dial) -> False: a call rings or goes on already."""
        call = Call({'callId': None, 'callerName': name, 'secondsLeft': RING_OUT},
                    page_settings(read_parameters()))
        call.phase = 'dialing'
        if not self._take(call):
            return False
        threading.Thread(target=self._dial, args=(call, conversation_id), daemon=True).start()
        return True

    def dialing(self):
        """AP's question after /dial: 'waiting' - the page not up yet (AP keeps
        its presses), 'shown' - the page covers AP, 'over' - no call any more."""
        call = self.call
        if call is None or call.phase == 'over':
            return 'over'
        return 'waiting' if call.asked_at is None else 'shown'

    def page_ended(self, key):
        call = self._mine(key)
        if call:
            call.ended = True

    # The loop
    def forever(self):
        demo = self.demo
        while True:
            if self.call is not None:  # calling out: a call ringing in waits for the next look
                time.sleep(POLL_SECONDS)
                continue
            try:
                found = self._who_rings(demo)
                demo = False
                if found and found['callId'] not in self.handled:
                    self.ring(found)
            except Exception:
                log.exception('loop')
            time.sleep(POLL_SECONDS)

    def _who_rings(self, demo):
        if demo:
            return {'callId': 'demo', 'callerName': 'Test', 'say': u'Dzwoni Test. Odebrać?',
                    'secondsLeft': 60}
        try:
            return api('GET', 'v1/calls/ringing').get('call')
        except ApiError as e:
            log.warning('ringing: %s', e)
            return None

    def ring(self, found):
        call = Call(found, page_settings(read_parameters()))
        if not self._take(call):  # AP is calling out just now: the next look rings it
            log.info('rings while calling out: %s', call.id)
            return
        self.handled.add(call.id)  # rung here once, whatever happens
        log.info('rings: %s (%s s)', call.id, int(call.deadline - clock()))
        self.quiet.start()
        try:
            if not self._open(call):
                return
            self._ringing(call)
            if call.phase == 'call':
                self._talking(call)
        finally:
            self._finish(call)

    def _open(self, call):
        """The browser on top with the call's page, and its watcher -> False: no browser."""
        if not self.browser.open('http://127.0.0.1:%d/#%s' % (PORT, call.key)):
            return False
        call.opened = clock()
        threading.Thread(target=self._watch, args=(call,), daemon=True).start()
        return True

    def _finish(self, call):
        call.phase = 'over'
        self._silence()
        time.sleep(3 if call.message else 1)  # the page shows the end (or why)
        self.browser.close()
        self.quiet.stop()
        self.call = None
        log.info('over: %s', call.id)

    def _dial(self, call, conversation_id):
        """Calling out, its own thread: the call started on the server, the
        page, "Dzwonię: X" and the line tone until an answer or RING_OUT."""
        log.info('dials: %s', conversation_id)
        self.quiet.start()
        try:
            try:
                started = api('POST', 'v1/conversations/%s/calls' % conversation_id, {})
            except ApiError as e:
                log.warning('dial %s: %s', conversation_id, e)
                # The server's own words when it has them (busy, the monthly limit)
                self._say_text(e.text if e.code in (400, 409, 429) and e.text else DIAL_FAILED_TEXT)
                return
            call.id = started.get('callId')
            call.deadline = clock() + min(int(started.get('ringSeconds') or RING_OUT), RING_OUT)
            with call.lock:
                call.join = {'url': started.get('url'), 'token': started.get('token')}
                call.status = started.get('status')
            if not self._open(call):
                self._event(call, 'cancel')
                return
            self._calling(call)
            if call.phase == 'call':
                self._talking(call)
        finally:
            self._finish(call)

    def _calling(self, call):
        """Until the other person answers (the call), says no, or RING_OUT passes."""
        def waiting():
            return call.phase == 'dialing' and call.status == 'ringing' and not call.over \
                and clock() < call.deadline and self._page_up(call)
        self._say_text(DIAL_TEXT.format(call.name), waiting)
        while waiting():
            self._say_out(RINGBACK, waiting)
            time.sleep(0.05)
        if call.status == 'active' and call.join.get('token'):
            with call.lock:
                call.phase = 'call'
            return
        if not self._page_up(call):
            log.error('no call page: %s', call.id)
            self._event(call, 'cancel')
            return
        if call.status == 'rejected':
            text = REJECTED_TEXT.format(call.name)
        else:
            if not call.over:
                # Rang out here: a missed call for them - unless they answered in
                # the last seconds (the watcher looks every few seconds)
                answer = self._event(call, 'cancel')
                if answer and answer.get('status') == 'active' and call.join.get('token'):
                    with call.lock:
                        call.status = 'active'
                        call.phase = 'call'
                    return
            text = NO_ANSWER_TEXT.format(call.name)
        log.info('not answered: %s (%s)', call.id, call.status)
        call.message = text
        self._say_text(text)

    def _ringing(self, call):
        """The bell and the question every REPEAT_SECONDS until an answer, the
        end of the ring, or the caller giving up."""
        sayer = threading.Thread(target=self._ask, args=(call,))
        sayer.daemon = True
        sayer.start()
        while clock() < call.deadline:
            if call.answer is not None:
                break
            if not self._page_up(call):
                log.error('no call page: %s', call.id)
                return
            if call.over:
                log.info('caller gave up: %s', call.id)
                return
            time.sleep(0.2)
        if call.answer is None:
            log.info('not answered: %s', call.id)
            return
        if not call.answer:
            self._event(call, 'reject')
            return
        answered = self._event(call, 'accept')
        if answered and answered.get('status') == 'active' and answered.get('token'):
            with call.lock:
                call.join = {'url': answered['url'], 'token': answered['token']}
                call.phase = 'call'
        elif self.demo and call.id == 'demo':
            call.phase = 'call'  # no real room: the page shows "Łączę..."
        else:
            log.error('accept failed: %s %s', call.id, answered)
            call.message = ACCEPT_FAILED_TEXT
            self._say_text(ACCEPT_FAILED_TEXT)

    def _say_text(self, text, still=lambda: True):
        """`text` in the service's own voice; milena_say when it cannot be made
        (the user cannot read: the message must be heard)."""
        path = speech_file(text)
        if path:
            self._say_out(path, still)
            remove(path)
        else:
            self._say_out(fallback_voice(text), still)

    def _ask(self, call):
        def still():
            return call.answer is None and call.phase == 'ringing'
        made = {}
        maker = threading.Thread(target=lambda: made.update(path=speech_file(call.say)), daemon=True)
        maker.start()  # the question is made while the first bell rings
        try:
            while still() and clock() < call.deadline:
                with self.sound_lock:
                    call.asking = True
                self._say_out(BELL, still)
                if still():  # the question also without a bell (no player for it)
                    maker.join(20)
                    if made.get('path'):
                        self._say_out(made['path'], still)
                    else:
                        self._say_out(fallback_voice(call.say), still)
                call.asking = False
                if not still():
                    return
                call.asked = True  # (no voice made: presses count all the same)
                call.round += 1  # the page says its highlighted word again
                waited = 0
                while waited < REPEAT_SECONDS and still():
                    time.sleep(0.5)
                    waited += 0.5
        finally:
            call.asking = False
            maker.join(20)
            if made.get('path'):
                remove(made['path'])

    def _page_up(self, call):
        """The page asks for its state every 0.3 s: up unless it never came or stopped."""
        if call.asked_at is None:
            return clock() - call.opened < PAGE_START_SECONDS
        return clock() - call.asked_at < PAGE_GONE_SECONDS

    def _talking(self, call):
        """Until the other person ends it (or the page says they are gone)."""
        while True:
            if call.ended:
                self._event(call, 'end')
                return
            if not self._page_up(call):
                log.warning('call page gone: %s', call.id)
                self._event(call, 'end')
                return
            if call.over:
                return
            time.sleep(0.2)

    def _watch(self, call):
        """Its own thread, so a slow network never holds the loops: has the
        server ended the call? During the call also "alive" every ALIVE_SECONDS."""
        if self.demo and call.id == 'demo':
            return
        next_alive = clock() + ALIVE_SECONDS
        while call.phase != 'over':
            time.sleep(WATCH_SECONDS)
            try:
                if self._watch_once(call, next_alive):
                    return
            except Exception:  # never dies silently: logged, watching goes on
                log.exception('watch %s', call.id)
            if call.phase == 'call' and clock() >= next_alive:
                next_alive = clock() + ALIVE_SECONDS

    def _watch_once(self, call, next_alive):
        """One look at the server -> True when the call is over there."""
        if call.phase == 'call' and clock() >= next_alive:
            answer = self._event(call, 'alive', LOOP_TIMEOUT)
            status = answer.get('status') if answer else None
        else:
            try:
                status = api('GET', 'v1/calls/' + call.id, timeout=LOOP_TIMEOUT).get('status')
            except ApiError as e:
                log.warning('call %s: %s', call.id, e)
                status = None
        if status is not None:
            call.status = status
        if status is not None and status not in ('ringing', 'active'):
            call.over = True
            return True
        return False

    def _event(self, call, event, timeout=TIMEOUT):
        """accept / reject / end wait the full time (the server may be slow
        to wake); "alive" - short (_watch)."""
        if self.demo and call.id == 'demo':
            return None
        try:
            return api('POST', 'v1/calls/%s/events' % call.id, {'event': event}, timeout=timeout)
        except ApiError as e:
            log.warning('%s %s: %s', event, call.id, e)
            return None


# --- the page on 127.0.0.1 -------------------------------------------------------

FILES = {'/': ('index.html', 'text/html; charset=utf-8'),
         '/call.js': ('call.js', 'application/javascript; charset=utf-8'),
         '/livekit-client.umd.js': ('livekit-client.umd.js', 'application/javascript; charset=utf-8')}


class PageServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def handler_for(service):
    class PageHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body, kind='application/json; charset=utf-8'):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def _ours(self):
            """Asked by name of this address (no other site by a DNS trick) and
            not by another site's page (no cross-site Origin)."""
            origin = self.headers.get('Origin')
            return self.headers.get('Host') == HOST and origin in (None, 'http://' + HOST)

        def do_GET(self):
            if not self._ours():
                return self._send(403, b'{}')
            if self.path == '/state':
                state = service.page_state(self.headers.get('X-Call-Key'))
                return self._send(200, json.dumps(state).encode('utf-8'))
            if self.path == '/dialing':  # AP only (a program: no Origin)
                if self.headers.get('Origin') is not None:
                    return self._send(403, b'{}')
                return self._send(200, json.dumps({'state': service.dialing()}).encode('utf-8'))
            if self.path in FILES:
                name, kind = FILES[self.path]
                with open(os.path.join(PAGE_DIR, name), 'rb') as f:
                    return self._send(200, f.read(), kind)
            self._send(404, b'{}')

        def do_POST(self):
            if not self._ours():
                return self._send(403, b'{}')
            key = self.headers.get('X-Call-Key')
            length = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(length).decode('utf-8') or '{}')
            except ValueError:
                body = {}
            if self.path == '/answer':
                service.page_answer(key, body.get('yes'))
            elif self.path == '/scanned':
                service.page_scanned(key, body.get('choice'))
            elif self.path == '/ended':
                service.page_ended(key)
            elif self.path == '/dial':
                # AP only (a program, no page: pages always send an Origin)
                if self.headers.get('Origin') is not None or not body.get('conversationId'):
                    return self._send(403, b'{}')
                ok = service.dial(body['conversationId'], body.get('name') or u'')
                return self._send(200 if ok else 409, json.dumps({'ok': ok}).encode('utf-8'))
            else:
                return self._send(404, b'{}')
            self._send(200, b'{}')

    return PageHandler


# --- start -------------------------------------------------------------------

def single():
    """Only one service per computer (uruchom_ap.sh starts it with every AP start)."""
    import fcntl  # Linux (AP); the tests run anywhere
    handle = open(LOCK_FILE, 'a+')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except IOError:
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def main():
    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1024 * 1024, backupCount=3)
    handler.setFormatter(logging.Formatter('%(asctime)s [%(process)d] %(levelname)s %(message)s'))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    demo = '--demo' in sys.argv
    if not demo and not os.path.exists(TOKEN_FILE):
        return 0  # AP without Wicero
    lock = single()
    if lock is None:
        return 0  # already running
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))  # before anything starts a player
    service = Service(demo)
    service.quiet.stop()  # a flag or a mute left by a broken run
    threading.Thread(target=lambda: [word_file(c) for c in WORDS], daemon=True).start()
    try:
        server = PageServer(('127.0.0.1', PORT), handler_for(service))
    except OSError:
        log.exception('port %d taken - no calls on this computer', PORT)
        return 1
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info('start (port %d%s)', PORT, ', demo' if demo else '')
    try:
        service.forever()
    finally:
        service._silence(closing=True)  # the fallback voice runs in its own session: stopped, none after
        service.browser.close()
        service.quiet.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
