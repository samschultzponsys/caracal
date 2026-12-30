# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Per-folder view settings (sort, grouping), shared by Explorer windows and the Open/Save
dialog, like Windows remembering each folder's view. Stored as JSON in QSettings
explorer/folder_prefs: {folder: {"sort": [column, order], "group": key, "view": mode}}.
The view mode (icons / list / details) is per folder only while explorer/view_per_folder
is on (default); explorer/view is the view for folders without one of their own: Details
unless the user picks another with "Use this view for all folders" (or turns per-folder views
off and picks one). Picking a view in a search or on This PC doesn't change it."""

import json

from PySide6.QtCore import Qt

from caracal import paths as pth
from caracal import fsinfo
from caracal.explorer import places
from caracal.explorer.columns import DATE, NAME

KEY = "explorer/folder_prefs"
MAX_FOLDERS = 2000


def _all(settings):
    try:
        data = json.loads(settings.value(KEY, "{}") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def download_dirs():
    return {fsinfo.realpath(p) for _n, p, icon in places.user_dirs() if icon == "folder-download"}


def get(settings, loc, key, default):
    p = _all(settings).get(loc or "", {})
    if key in p:
        return p[key]
    if key in ("group", "sort") and loc and pth.is_fs(loc) and \
            fsinfo.realpath(loc) in download_dirs():
        return "date" if key == "group" else [DATE, int(Qt.DescendingOrder.value)]
    return default


def sort(settings, loc):
    """(column, Qt.SortOrder) for loc."""
    try:
        col, order = get(settings, loc, "sort", [NAME, int(Qt.AscendingOrder.value)])
        return int(col), Qt.SortOrder(int(order))
    except (TypeError, ValueError):
        return NAME, Qt.AscendingOrder


def save(settings, loc, key, value):
    if not loc or not pth.is_fs(loc):
        return
    prefs = _all(settings)
    prefs.setdefault(loc, {})[key] = value
    if len(prefs) > MAX_FOLDERS:
        prefs = dict(list(prefs.items())[-(MAX_FOLDERS * 3 // 4):])
    settings.setValue(KEY, json.dumps(prefs))


# -- view mode (icons / list / details) ------------------------------------------------

def per_folder_view(settings):
    v = settings.value("explorer/view_per_folder", True)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


RESET_FLAG = "explorer/view_default_reset_3_3"


def default_view(settings):
    if not settings.value(RESET_FLAG, False):
        # before 3.3 a view picked in a search or on This PC became every folder's default
        settings.setValue("explorer/view", "details")
        settings.setValue(RESET_FLAG, True)
    return str(settings.value("explorer/view", "details") or "details")


def view_for(settings, loc):
    """The view mode to show `loc` in."""
    if per_folder_view(settings) and loc and pth.is_fs(loc):
        v = _all(settings).get(loc, {}).get("view")
        if isinstance(v, str) and v:
            return v
    return default_view(settings)


def _px(v):
    try:
        return max(0, min(2048, int(v or 0)))
    except (TypeError, ValueError):
        return 0


def icon_size_for(settings, loc):
    """The icon size Ctrl+scroll left `loc` at (0: the view's own size). It goes with the
    view: a folder with a view of its own never gets the default's size."""
    if per_folder_view(settings) and loc and pth.is_fs(loc):
        p = _all(settings).get(loc, {})
        if p.get("view"):
            return _px(p.get("icon_size"))
    return _px(settings.value("explorer/icon_size", 0))


def save_view(settings, loc, mode, icon_size=0):
    """The user picked a view while in `loc` (None/"" = not in a folder). With per-folder
    views on, only that folder remembers it; outside a folder (a search, This PC) nothing is
    saved, so the default for other folders stays as it is."""
    if per_folder_view(settings):
        if loc and pth.is_fs(loc):
            save(settings, loc, "view", mode)
            if icon_size or "icon_size" in _all(settings).get(loc, {}):
                save(settings, loc, "icon_size", int(icon_size))
    else:
        settings.setValue("explorer/view", mode)
        settings.setValue("explorer/icon_size", int(icon_size))


def apply_view_to_all(settings, mode, icon_size=0):
    """Make `mode` the view everywhere: the default, and no folder keeps its own."""
    settings.setValue("explorer/view", mode)
    settings.setValue("explorer/icon_size", int(icon_size))
    settings.setValue(RESET_FLAG, True)
    prefs = _all(settings)
    for p in prefs.values():
        if isinstance(p, dict):
            p.pop("view", None)
            p.pop("icon_size", None)
    settings.setValue(KEY, json.dumps({k: v for k, v in prefs.items() if v}))
