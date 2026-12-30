# -*- coding: utf-8 -*-
"""Messages for the user from work done in the background (e.g. a poem
published to AbleLab Studio, ablelab-plany #115). Any thread adds them; the
background announcer (modules/wicero.Notifier) reads them out at its next
tick, after the messages of Wicero and Kompan - not while a speaking module
(Wicero, Kompan, one that called hold()) is open."""

import threading

_lock = threading.Lock()
_texts = []
_held = set()   # speaking modules open now (e.g. the poems board): wait for them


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
    """A module that speaks itself is open: messages wait until it is left."""
    with _lock:
        _held.add(owner)


def release(owner):
    with _lock:
        _held.discard(owner)


def held():
    with _lock:
        return bool(_held)
