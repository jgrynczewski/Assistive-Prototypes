# -*- coding: utf-8 -*-
"""Messages for the user from work done in the background (e.g. a poem
published to AbleLab Studio, ablelab-plany #115). Any thread adds them; the
background announcer (modules/wicero.Notifier) reads them out at its next
tick, after the messages of Wicero and Kompan."""

import threading

_lock = threading.Lock()
_texts = []


def add(text):
    with _lock:
        _texts.append(text)


def take():
    """All waiting messages, oldest first; the list is emptied."""
    with _lock:
        texts = list(_texts)
        del _texts[:]
    return texts
