# -*- coding: utf-8 -*-
"""Word recordings of the writing exercises (EGaps "DZIURA", EMatch) - no wx,
so the lookup can be tested (test_word_audio.py, also in Python 2.7).

- find_recording: the recording of a word regardless of letter case
  (picture "amor.jpg", recording "AMOR.ogg").
- play_word / spell_word never raise: when a recording is missing or cannot
  be played, the AP voice (milena_say) reads the word and the error goes to
  the log. The callers start the scanning timer right after them, so an error
  here must not stop the exercise (ablelab-plany #128).
"""

import logging
import os
import shlex
import subprocess
import sys
import threading
import time

# In AP the root logger writes ap.log (ap_log.py) - the entries go there.
# Without it (tests, the exercise started alone): own handler on stderr.
log = logging.getLogger('ewriting')
if not log.handlers and not logging.getLogger().handlers:
    log.propagate = False
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s ewriting: %(message)s',
                                            '%Y-%m-%d %H:%M:%S'))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)

VOICES_DIR = u'multimedia/ewriting/voices/'
SPELLING_DIR = u'multimedia/ewriting/spelling/'
LETTERS_DIR = u'sounds/phone/'
SPELLING_WAIT = 1.5  # seconds for sox to build a new spelling (as before)


def to_text(value):
    """Unicode text (file names from os.listdir of a str path are UTF-8 bytes)."""
    if isinstance(value, type(u'')):
        return value
    return value.decode('utf-8', 'replace')


def find_recording(directory, word):
    """Path of "<word>.ogg" in directory, ignoring letter case; None if missing."""
    directory = to_text(directory)
    name = to_text(word) + u'.ogg'
    path = os.path.join(directory, name)
    if os.path.isfile(path):
        return path
    try:
        files = os.listdir(directory)
    except OSError:
        return None
    wanted = name.lower()
    for f in files:
        if to_text(f).lower() == wanted:
            return os.path.join(directory, f)
    return None


def say(text):
    """Read text with the AP voice, without waiting (as board.say)."""
    words = to_text(text).encode('utf-8').split()
    if not words:
        return
    try:
        p = subprocess.Popen(['milena_say'] + words)
        t = threading.Thread(target=p.wait)  # no zombie process
        t.daemon = True
        t.start()
    except OSError as e:
        log.error('milena_say: %r', e)


def play_word(ap_dir, word):
    """Play the word's recording; on any error the AP voice reads the word."""
    word = to_text(word)
    try:
        path = find_recording(os.path.join(to_text(ap_dir), VOICES_DIR), word)
        if path is None:
            raise IOError('no recording')
        from pygame import mixer
        # file object as before (unicode paths); music streams from it, keep it open
        mixer.music.load(open(path, 'rb'))
        mixer.music.play()
    except Exception as e:
        log.error(u'word recording %s: %r - read by the AP voice', word, e)
        say(word)


def spell_word(ap_dir, word):
    """Play the spelling of the word (built from letter sounds with sox when
    missing) and return its length in seconds. On any error the AP voice reads
    the letters and an estimated length is returned."""
    word = to_text(word)
    try:
        ap_dir = to_text(ap_dir)
        spelling_dir = os.path.join(ap_dir, SPELLING_DIR)
        path = os.path.join(spelling_dir, word + u'.ogg')
        if not os.path.isfile(path):
            letters = os.path.join(ap_dir, LETTERS_DIR)
            upper = list(word.upper())
            command = u'sox -m ' + letters + upper[0] + u'.ogg'
            pad = 0
            for letter in upper[1:]:
                pad += 2
                command += u' "|sox ' + letters + letter + u'.ogg' + u' -p pad ' + str(pad) + u'"'
            command += u' ' + path
            subprocess.Popen(shlex.split(command.encode('utf-8')))
        time.sleep(SPELLING_WAIT)
        from pygame import mixer
        with open(path, 'rb') as f:
            sound = mixer.Sound(f)
        sound.play()
        return sound.get_length()
    except Exception as e:
        log.error(u'spelling %s: %r - read by the AP voice', word, e)
        letters = u' '.join(word.upper())
        say(letters)
        return 1.0 + 0.7 * len(word)
