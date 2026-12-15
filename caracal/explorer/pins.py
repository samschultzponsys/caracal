# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Folders pinned to Quick access, shared by Explorer windows and the Open/Save dialog.
Stored as a JSON list in QSettings explorer/pinned, in the order shown."""

import json

from caracal.explorer import places


def load(settings):
    raw = settings.value("explorer/pinned", "")
    try:
        pins = json.loads(raw) if raw else None
    except ValueError:
        pins = None
    if pins is None:
        pins = [p for _n, p, _i in places.user_dirs()[:4]]
    return [p for p in pins if isinstance(p, str)]


def save(settings, pins):
    out = []
    for p in pins:
        if isinstance(p, str) and p not in out:
            out.append(p)
    settings.setValue("explorer/pinned", json.dumps(out))
    return out


def add(settings, paths):
    pins = load(settings)
    return save(settings, pins + [p for p in paths if p not in pins])


def remove(settings, path):
    return save(settings, [p for p in load(settings) if p != path])


def moved(pins, path, target, after):
    """pins with path moved next to target (before it, or after when after is True).
    target None puts it first."""
    out = [p for p in pins if p != path]
    if target is None or target not in out:
        return [path] + out if target is None else out + [path]
    i = out.index(target) + (1 if after else 0)
    return out[:i] + [path] + out[i:]
