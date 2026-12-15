# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Recent files: the desktop's shared list (~/.local/share/recently-used.xbel, written by
GTK/KDE apps) plus files opened from Caracal (QSettings explorer/recent_opened, on unless
explorer/recent_track is off). "Remove from Recent files" and "Clear recent files" only
hide entries in Caracal (explorer/recent_hidden, explorer/recent_cleared); the shared list
belongs to the desktop and is left alone."""

import json
import os
import time
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlparse

KEEP = 200


def _bool(settings, key, default=True):
    v = settings.value(key, default)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def _json(settings, key, default):
    try:
        v = json.loads(settings.value(key, "") or "null")
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


def _xbel():
    path = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                        "recently-used.xbel")
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return []
    out = []
    for b in root.iter("bookmark"):
        href = b.get("href", "")
        if not href.startswith("file://"):
            continue
        p = unquote(urlparse(href).path)
        stamp = b.get("modified") or b.get("visited") or ""
        try:
            ts = time.mktime(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
        except ValueError:
            ts = 0
        out.append((p, ts))
    return out


def record(settings, path):
    """A file was opened from Caracal."""
    if not _bool(settings, "explorer/recent_track"):
        return
    items = [i for i in _json(settings, "explorer/recent_opened", [])
             if isinstance(i, list) and len(i) == 2 and i[0] != path]
    items.insert(0, [path, time.time()])
    settings.setValue("explorer/recent_opened", json.dumps(items[:KEEP]))
    hidden = _json(settings, "explorer/recent_hidden", [])
    if path in hidden:
        hidden.remove(path)
        settings.setValue("explorer/recent_hidden", json.dumps(hidden))


def files(settings, limit=20, exists=os.path.isfile):
    """[(path, timestamp)] newest first."""
    cleared = float(settings.value("explorer/recent_cleared", 0) or 0)
    hidden = set(_json(settings, "explorer/recent_hidden", []))
    items = _xbel() + [tuple(i) for i in _json(settings, "explorer/recent_opened", [])
                       if isinstance(i, list) and len(i) == 2]
    items.sort(key=lambda x: -float(x[1] or 0))
    seen, out = set(), []
    for p, ts in items:
        if p in seen or p in hidden or float(ts or 0) <= cleared:
            continue
        seen.add(p)
        if exists(p):
            out.append((p, float(ts or 0)))
        if len(out) >= limit:
            break
    return out


def hide(settings, path):
    hidden = _json(settings, "explorer/recent_hidden", [])
    if path not in hidden:
        hidden.append(path)
        settings.setValue("explorer/recent_hidden", json.dumps(hidden[-1000:]))


def clear(settings):
    settings.setValue("explorer/recent_cleared", time.time())
    settings.setValue("explorer/recent_opened", "[]")
    settings.setValue("explorer/recent_hidden", "[]")
