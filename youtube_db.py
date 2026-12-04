# -*- coding: utf-8 -*-
# Where the YouTube database lives (favourites, seen films).
# The tracked 'youtube.db' is an empty template only; AP writes to
# 'youtube.local.db' (outside git, like parameters.local), so the update
# finds no local changes. On the first start the template is copied.
# Works under Python 2.7 and 3.
import os
import shutil

TEMPLATE = 'youtube.db'
LOCAL = 'youtube.local.db'


def db_path(pathToAP):
    """The path of the local database; created from the template if missing."""
    local = os.path.join(pathToAP, LOCAL)
    template = os.path.join(pathToAP, TEMPLATE)
    if not os.path.exists(local) and os.path.exists(template):
        shutil.copy(template, local)
    return local
