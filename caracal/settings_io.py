# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Export and import Caracal's settings as a JSON file, by group (preferences, pinned
folders, folder views, saved searches, tags), and keep them in step with a sync file on a
share (settings/sync_file): imported at startup when the file is newer than the last sync,
written back at quit. Machine-specific state (window positions, the open-windows session,
recent files, update notices, index state) is never exported. Qt-free: takes any object
with QSettings' value/setValue/allKeys/remove."""

import json
import os
import time

FORMAT = "caracal-settings"
VERSION = 2          # 2: appearance, features, shortcuts and backup jobs split out of prefs

GROUPS = (
    ("prefs", "Preferences (the options on the other pages)"),
    ("appearance", "Appearance and theme (Caracal's theme, colours, icons and fonts)"),
    ("features", "Feature switches (Features page)"),
    ("shortcuts", "Keyboard shortcuts"),
    ("backups", "Backup jobs (what's backed up, where and when)"),
    ("pins", "Pinned folders, Quick access and toolbar"),
    ("views", "Folder views, columns and layout"),
    ("searches", "Saved searches"),
    ("tags", "Tag colours and tag names"),
)

# never leave this machine
_LOCAL = ("explorer/geometry", "explorer/session", "explorer/recent_", "explorer/visits",
          "explorer/previous_fm", "filechooser/geometry", "filechooser/last/", "search/geometry",
          "window/geometry", "notified_version", "tray_hint_shown", "rclone_seen", "index/",
          "settings/", "update/", "share/how", "explorer/view_default_reset", "seen/")
_SPLIT = ("appearance", "features", "shortcuts", "backups")   # were part of prefs in v1 files
_APPEARANCE = ("theme", "app_icon", "tray_icon_style")
_PINS = ("explorer/pinned", "explorer/qat", "explorer/ribbon_pinned", "bookmarks",
         "explorer/nav_hidden", "explorer/nav")
_VIEWS = ("explorer/folder_prefs", "explorer/view", "explorer/icon_size", "explorer/columns", "search/columns",
          "window/columns", "explorer/preview", "explorer/split", "filechooser/preview",
          "filechooser/split")
_SEARCHES = ("explorer/saved_searches",)
_TAGS = ("explorer/tag_colors", "explorer/tags_used")


def _starts(key, prefixes):
    return any(key == p or key.startswith(p) for p in prefixes)


def group_of(key):
    """Which group a settings key belongs to, or None for machine-only state."""
    if key == "explorer/recent_track":
        return "prefs"
    if _starts(key, _LOCAL):
        # index/ prefs that are preferences rather than state
        if key in ("index/rescan_minutes", "index/full_hours", "index/max_content_mb",
                   "index/watch_local", "index/pause_on_battery", "index/yield_browse",
                   "index/separate_process", "index/read_workers",
                   "index/mount_ready",
                   "index/skip_system"):
            return "prefs"
        return None
    if key in ("explorer/view_per_folder", "explorer/recent_track"):
        return "prefs"
    for name, prefixes in (("searches", _SEARCHES), ("tags", _TAGS), ("pins", _PINS),
                           ("views", _VIEWS), ("appearance", _APPEARANCE),
                           ("features", ("features/",)), ("shortcuts", ("shortcuts/",)),
                           ("backups", ("backup/",))):
        if _starts(key, prefixes):
            return name
    return "prefs"


def _plain(v):
    """QSettings values as JSON: bytes (QByteArray) are skipped by the caller."""
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


def collect(settings, groups):
    out = {}
    for key in settings.allKeys():
        g = group_of(key)
        if g is None or g not in groups:
            continue
        v = settings.value(key)
        if isinstance(v, (bytes, bytearray)) or type(v).__name__ == "QByteArray":
            continue
        out[key] = _plain(v)
    return out


def export(settings, path, groups=None):
    groups = set(groups or [g for g, _t in GROUPS])
    data = {"format": FORMAT, "version": VERSION, "exported": time.time(),
            "groups": sorted(groups), "settings": collect(settings, groups)}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return len(data["settings"])


def read(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or data.get("format") != FORMAT or \
            not isinstance(data.get("settings"), dict):
        raise ValueError("not a Caracal settings file")
    return data


def apply(settings, data, groups=None, replace=False):
    """Write the file's settings for `groups`. With replace, keys of those groups that the
    file doesn't have are removed (so the result matches the file). Returns the count."""
    groups = set(groups or data.get("groups") or [g for g, _t in GROUPS])
    if int(data.get("version", 1) or 1) < 2 and "prefs" in groups:
        groups |= set(_SPLIT)        # an older file's "prefs" held these too
    incoming = {k: v for k, v in data["settings"].items() if group_of(k) in groups}
    if replace:
        for key in settings.allKeys():
            if group_of(key) in groups and key not in incoming:
                settings.remove(key)
    for k, v in incoming.items():
        settings.setValue(k, v)
    return len(incoming)


# -- sync file -------------------------------------------------------------------------------

def sync_path(settings):
    return (settings.value("settings/sync_file", "") or "").strip()


def sync_groups(settings):
    raw = settings.value("settings/sync_groups2", None)
    if raw is None:                      # saved before 6.5: "prefs" included the split groups
        old = [g for g in str(settings.value("settings/sync_groups", "") or "").split(",")
               if g in dict(GROUPS)]
        if "prefs" in old:
            old += list(_SPLIT)
        return old or [g for g, _t in GROUPS]
    got = [g for g in str(raw).split(",") if g in dict(GROUPS)]
    return got if got or raw == "-" else [g for g, _t in GROUPS]


def sync_in(settings):
    """At startup: take the sync file's settings if it changed since we last synced.
    Returns the number of settings applied (0 = nothing to do or unreachable)."""
    path = sync_path(settings)
    if not path:
        return 0
    try:
        mtime = os.path.getmtime(path)
        last = float(settings.value("settings/sync_mtime", 0) or 0)
        if mtime <= last + 1:
            return 0
        n = apply(settings, read(path), sync_groups(settings))
    except (OSError, ValueError, TypeError):
        return 0
    settings.setValue("settings/sync_mtime", mtime)
    return n


def bounded(fn, settings, timeout=4.0):
    """Run sync_in/sync_out without letting a share that stopped answering hold up
    starting or quitting: gives up waiting after `timeout` seconds."""
    import threading
    box = {}
    t = threading.Thread(target=lambda: box.update(r=fn(settings)), daemon=True)
    t.start()
    t.join(timeout)
    return box.get("r")


def sync_out(settings):
    """At quit (and after Preferences OK): write this machine's settings to the sync file."""
    path = sync_path(settings)
    if not path:
        return False
    try:
        export(settings, path, sync_groups(settings))
        settings.setValue("settings/sync_mtime", os.path.getmtime(path))
    except OSError:
        return False
    return True
