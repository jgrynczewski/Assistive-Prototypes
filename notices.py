# -*- coding: utf-8 -*-
"""Messages for the user from work done in the background (e.g. a poem
published to AbleLab Studio, ablelab-plany #115). Any thread adds them; the
background announcer (modules/wicero.Notifier) reads them out at its next
tick, after the messages of Wicero and Kompan - not while a speaking module
(Wicero, Kompan, one that called hold()) is open."""

import threading

_lock = threading.Lock()
_texts = []
_held = {}      # owner -> count: speaking modules open now (e.g. poems boards)
_reader = [False]  # the background announcer runs in this AP process


def add(text):
    with _lock:
        _texts.append(text)


def take():
    """All waiting messages, oldest first; the list is emptied."""
    with _lock:
        texts = list(_texts)
        del _texts[:]
    return texts


def hold(owner):
    """A module that speaks itself is open: messages wait until it is left.
    Counted - the same module may be open twice (nested boards)."""
    with _lock:
        _held[owner] = _held.get(owner, 0) + 1


def release(owner):
    with _lock:
        count = _held.get(owner, 0) - 1
        if count > 0:
            _held[owner] = count
        else:
            _held.pop(owner, None)


def discard(text):
    """A message already said in another way (e.g. on the screen) - not again."""
    with _lock:
        if text in _texts:
            _texts.remove(text)


def reader_started():
    _reader[0] = True


def has_reader():
    """False - no announcer in this process (another AP holds its lock, or a
    module runs alone): the caller says the result itself."""
    return _reader[0]


def held():
    with _lock:
        return bool(_held)
