# -*- coding: utf-8 -*-
"""Weekly feedback from AbleLab Studio (ablelab-plany #117, #61): once a week,
at the first start of AP on Monday, one sentence about all the user's works
together ("W zeszłym tygodniu Twoje wiersze przeczytano 5 razy, a 2 osobom
się spodobały."). Nothing new - silence.

Wicero gives only the totals of every work (GET v1/studio/works -> stats), so
AP keeps the totals it saw last Monday (~/.ap/studio_feedback.json) and tells
the difference. The first Monday only writes the totals down (silence).

- due: is it the time to ask Wicero (Monday, not asked today yet)
- totals: the counters of all works, per kind
- sentence: what the user hears, or None
- check: all of it, with the file (the announcer modules/wicero.Notifier)
"""

import datetime
import io
import json
import os

STATE_FILE = os.path.expanduser('~/.ap/studio_feedback.json')

KIND_POEM = 'poem'
KIND_GAME = 'game'
# Counted events of a work (Wicero functions/studio.py EVENTS): a poem's
# "started" - its page was opened, a game's - a game was started
STARTED = 'started'
LIKED = 'liked'
MONDAY = 0


def due(state, today):
    """Monday, and not this Monday already."""
    return today.weekday() == MONDAY and (state or {}).get('monday') != today.isoformat()


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def totals(works):
    """{kind: {"started": n, "liked": n}} summed over all works (also the
    withdrawn ones - their counters do not go back)."""
    result = {}
    for work in works or []:
        if not isinstance(work, dict):
            continue
        stats = work.get('stats') if isinstance(work.get('stats'), dict) else {}
        kind = result.setdefault(work.get('kind') or KIND_GAME, {STARTED: 0, LIKED: 0})
        for event in (STARTED, LIKED):
            kind[event] += _count(stats.get(event))
    return result


def _value(totals_, kind, event):
    """A counter from the totals; anything broken (e.g. an edited file) - 0."""
    counters = totals_.get(kind) if isinstance(totals_, dict) else None
    return _count(counters.get(event)) if isinstance(counters, dict) else 0


def _delta(before, after, kind, event):
    return max(0, _value(after, kind, event) - _value(before, kind, event))


def _kinds(totals_):
    return set(totals_) if isinstance(totals_, dict) else set()


def _times(n):
    return u'raz' if n == 1 else u'%d razy' % n


def _people(n):
    return u'jednej osobie' if n == 1 else u'%d osobom' % n


def sentence(before, after, last_week=True):
    """The sentence about what happened between the two totals; None - nothing
    (silence). last_week=False - the totals before are older than a week
    (AP was not started on some Monday)."""
    parts = []
    poems = _delta(before, after, KIND_POEM, STARTED)
    games = _delta(before, after, KIND_GAME, STARTED)
    liked = sum(_delta(before, after, kind, LIKED) for kind in _kinds(before) | _kinds(after))
    if poems:
        parts.append(u'Twoje wiersze przeczytano %s' % _times(poems))
    if games:
        parts.append(u'w Twoje gry zagrano %s' % _times(games))
    if liked and parts:
        parts[-1] += u', a %s się spodobały' % _people(liked)
    elif liked:
        parts.append(u'Twoje prace spodobały się %s' % _people(liked))
    if not parts:
        return None
    start = u'W zeszłym tygodniu ' if last_week else u'Od ostatniego razu '
    return start + u', '.join(parts) + u'.'


def load_state(path=STATE_FILE):
    """{"monday": "RRRR-MM-DD", "totals": {...}} or None (no file, broken file)."""
    if not os.path.exists(path):
        return None
    try:
        with io.open(path, encoding='utf-8') as f:
            state = json.load(f)
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def save_state(state, path=STATE_FILE):
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    temp = path + '.tmp'
    text = json.dumps(state, ensure_ascii=False, indent=1)
    if isinstance(text, bytes):  # Python 2: ASCII only - str, io.open wants unicode
        text = text.decode('utf-8')
    with io.open(temp, 'w', encoding='utf-8') as f:
        f.write(text)
    try:
        os.rename(temp, path)  # replaced whole - switching off halfway does not break it
    except OSError:  # Windows (tests) - rename does not overwrite
        os.remove(path)
        os.rename(temp, path)


def check(my_works, today=None, path=STATE_FILE):
    """The sentence to say now, or None. my_works - a function giving the
    user's works (wicero_client.my_works); its error goes up and the totals
    stay for the next start (the same Monday asks again)."""
    today = today or datetime.date.today()
    state = load_state(path)
    if not due(state, today):
        return None
    now = totals(my_works())
    text = None
    if state and isinstance(state.get('totals'), dict):
        last_week = state.get('monday') == (today - datetime.timedelta(days=7)).isoformat()
        text = sentence(state['totals'], now, last_week)
    save_state({'monday': today.isoformat(), 'totals': now}, path)
    return text
