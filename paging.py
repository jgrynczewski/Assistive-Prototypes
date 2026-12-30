# -*- coding: utf-8 -*-
"""Pages of a board with a fixed number of places (modules/wicero.py, the
board of people; ablelab-plany #127). Without wx - tested in test_paging.py,
also in Python 2.7."""


def pages(items, places):
    """[[item, ...], ...] - everything on one page when it fits in `places`;
    otherwise one place on every page is the "next page" button, so a page
    holds places - 1 items. At least one page (empty)."""
    items = list(items)
    if len(items) <= places:
        return [items]
    size = places - 1
    return [items[i:i + size] for i in range(0, len(items), size)]
