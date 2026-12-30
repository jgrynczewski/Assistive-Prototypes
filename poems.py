# -*- coding: utf-8 -*-
"""The "Wiersze" board (modules/wiersze.py) without wx - so it can be tested
(test_poems.py, also in Python 2.7).

- tile_label: the name on the tile of the NOWE board, from a local setting
  of this computer (~/.ap/local_settings.json, key "poems_tile"), default
  "WIERSZE". The user picks the name with Kompan; the technical person
  writes it there (ablelab-plany #60, #82).
- pages: "Napisz wiersz" first, then the poems newest first (as the server
  gives them), PER_PAGE on a page.
- parts: a poem in parts that fit the screen, cut between stanzas, a long
  stanza between its lines - never inside a verse. The same measure as
  Kompan's reading on the server (ap-gra kompan/poczta.py parts, verses=True).
- AbleLab Studio (ablelab-plany #61, #115): poem_work - the poem's work among
  the user's works in Wicero (kind "poem", source = the poem's id);
  is_published; failure_text - what the user hears when it does not work.
"""

import io
import json
import logging
import os

try:
    TEXT_TYPES = (basestring,)  # Python 2.7 (AP computers)
except NameError:
    TEXT_TYPES = (str,)  # Python 3 (tests on the development computer)

_log = logging.getLogger('gra')

LOCAL_FILE = os.path.join(os.path.expanduser('~'), '.ap', 'local_settings.json')
TILE_KEY = 'poems_tile'
DEFAULT_LABEL = u'WIERSZE'
MAX_LABEL = 16          # longer names do not fit on the tile

NEW = 'NEW'             # "Napisz wiersz" in the list of pages
PER_PAGE = 4            # gra.MAX_OPTIONS

# Kompan's screen (ap-gra engine/screen.py, kompan/poczta.py): about 80
# characters in a line, 10 lines; a blank line between stanzas - half a line
LINE_CHARS = 80
PART_LINES = 10
STANZA_GAP = 0.5


# AbleLab Studio (Wicero functions/studio.py)
KIND_POEM = 'poem'
PUBLIC = 'public'
PUBLISHED = u'Wiersz opublikowany.'
WITHDRAWN = u'Publikacja cofnięta.'
PUBLISH_FAILED = u'Nie udało się opublikować wiersza.'
WITHDRAW_FAILED = u'Nie udało się cofnąć publikacji.'


def tile_label(path=LOCAL_FILE):
    """The name on the tile; a missing or broken setting - DEFAULT_LABEL."""
    if not os.path.exists(path):
        return DEFAULT_LABEL
    try:
        with io.open(path, encoding='utf-8') as f:
            label = json.load(f).get(TILE_KEY)
    except (IOError, OSError, ValueError, AttributeError) as e:
        _log.error('poems - local setting %s: %r', path, e)
        return DEFAULT_LABEL
    if not isinstance(label, TEXT_TYPES) or not label.strip():
        return DEFAULT_LABEL
    return u' '.join(label.split())[:MAX_LABEL]


def pages(poems, per_page=PER_PAGE):
    """[[NEW, poem, poem, poem], [poem, ...], ...] - at least one page."""
    items = [NEW] + list(poems)
    return [items[i:i + per_page] for i in range(0, len(items), per_page)]


def _wrapped(line, width=LINE_CHARS):
    count, length = 1, 0
    for word in line.split():
        if length and length + 1 + len(word) > width:
            count, length = count + 1, len(word)
        else:
            length += (1 if length else 0) + len(word)
    return count


def text_lines(text):
    """Screen lines of a text: stanzas split by a blank line, verses by a new line."""
    if not text:
        return 0
    stanzas = text.split(u'\n\n')
    lines = sum(_wrapped(line) for stanza in stanzas for line in stanza.split(u'\n'))
    return lines + STANZA_GAP * (len(stanzas) - 1)


def _stanza_pieces(stanza, lines):
    if text_lines(stanza) <= lines:
        return [stanza]
    out, current = [], u''
    for line in stanza.split(u'\n'):
        candidate = current + u'\n' + line if current else line
        if current and text_lines(candidate) > lines:
            out.append(current)
            current = line
        else:
            current = candidate
    return out + ([current] if current else [])


def parts(text, lines=PART_LINES):
    """The poem in parts of at most `lines` screen lines (a single very long
    verse - its own part, as it is)."""
    text = (text or u'').replace(u'\r\n', u'\n')
    result, current = [], u''
    for stanza in [s.strip(u'\n ') for s in text.split(u'\n\n') if s.strip()]:
        for piece in _stanza_pieces(stanza, lines):
            candidate = current + u'\n\n' + piece if current else piece
            if current and text_lines(candidate) > lines:
                result.append(current)
                current = piece
            else:
                current = candidate
    return result + ([current] if current else []) or [u'']


def poem_work(works, pid):
    """The poem's work in AbleLab Studio, or None (never sent there)."""
    for work in works or []:
        if isinstance(work, dict) and work.get('kind') == KIND_POEM and work.get('source') == pid:
            return work
    return None


def is_published(works, pid):
    work = poem_work(works, pid)
    return work is not None and work.get('visibility') == PUBLIC


def failure_text(error, publishing=True):
    """The limit of publications - the server's own words ("Dziś już 3
    publikacje. Następna jutro."); anything else - that it did not work."""
    message = getattr(error, 'message', None)
    if getattr(error, 'kind', None) == 'limit' and isinstance(message, TEXT_TYPES) and message.strip():
        return message
    return PUBLISH_FAILED if publishing else WITHDRAW_FAILED


def with_visibility(works, pid, work_id, visibility):
    """The list of works after publishing / withdrawing the poem (without
    asking Wicero again)."""
    work = poem_work(works, pid)
    updated = dict(work or {'kind': KIND_POEM, 'source': pid})
    updated.update(workId=work_id, visibility=visibility)
    return [w for w in works or [] if w is not work] + [updated]
