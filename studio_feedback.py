# -*- coding: utf-8 -*-
"""Weekly feedback from AbleLab Studio (ablelab-plany #117, #61): once a week,
at the first start of AP from Monday on (Monday, or the first day AP is
started that week), one sentence about all the user's works
together ("W zeszłym tygodniu Twoje wiersze przeczytano 5 razy, a 2 osobom
się spodobały."). Nothing new - silence.

Wicero gives only the totals of every work (GET v1/studio/works -> stats), so
AP keeps the totals it saw last Monday (~/.ap/studio_feedback.json) and tells
the difference. The first Monday only writes the totals down (silence).

- due: is it the time to ask Wicero (this week's Monday not told yet)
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


def week_monday(today):
    """The Monday of today's week."""
    return today - datetime.timedelta(days=today.weekday() - MONDAY)


def due(state, today):
    """This week not told yet (the Monday it was told for is kept). A wrong
    clock at start is not guarded (accepted: the computer sets it from the net)."""
    return (state or {}).get('monday') != week_monday(today).isoformat()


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
    # Each kind's likes said with that kind: never a poem's like heard as a game's
    for kind, started_text, liked_text in (
            (KIND_POEM, u'Twoje wiersze przeczytano %s', u'Twoje wiersze spodobały się %s'),
            (KIND_GAME, u'w Twoje gry zagrano %s', u'Twoje gry spodobały się %s')):
        started = _delta(before, after, kind, STARTED)
        liked = _delta(before, after, kind, LIKED)
        if started and liked:
            parts.append(started_text % _times(started) + u', a %s się spodobały' % _people(liked))
        elif started:
            parts.append(started_text % _times(started))
        elif liked:
            parts.append(liked_text % _people(liked))
    # Other kinds (none today): their likes together
    others = sum(_delta(before, after, kind, LIKED)
                 for kind in (_kinds(before) | _kinds(after)) - {KIND_POEM, KIND_GAME})
    if others:
        parts.append(u'Twoje prace spodobały się %s' % _people(others))
    if not parts:
        return None
    start = u'W zeszłym tygodniu ' if last_week else u'Od ostatniego razu '
    return start + u', '.join(parts) + u'.'


def _days_since(day, today):
    """Days from the kept day (RRRR-MM-DD) to today; None - no day / broken."""
    try:
        return (today - datetime.datetime.strptime(day, '%Y-%m-%d').date()).days
    except (TypeError, ValueError):
        return None


def load_state(path=STATE_FILE):
    """{"monday": "RRRR-MM-DD", "day": "RRRR-MM-DD", "totals": {...}} or None (no file, broken file)."""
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
    stay - the announcer asks again a little later.
    The totals are written down when the sentence is handed to the announcer,
    not when it is heard: a hard power-off in the seconds between loses that
    one sentence (accepted - the next Monday tells the week after)."""
    today = today or datetime.date.today()
    state = load_state(path)
    if not due(state, today):
        return None
    now = totals(my_works())
    text = None
    if state and isinstance(state.get('totals'), dict):
        # "W zeszłym tygodniu" only when the totals are about a week old
        # (the day they were taken is kept; any other gap - "Od ostatniego razu")
        last_week = _days_since(state.get('day'), today) in (6, 7, 8)
        text = sentence(state['totals'], now, last_week)
    save_state({'monday': week_monday(today).isoformat(), 'day': today.isoformat(),
                'totals': now}, path)
    return text
