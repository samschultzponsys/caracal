# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""File tags, stored the freedesktop way: the extended attribute user.xdg.tags (a comma-
separated list), which KDE Dolphin/Baloo and GNOME's tracker also read and write, so tags
follow the file and other file managers see them. Colours for tag names live in QSettings
explorer/tag_colors ({name: "#rrggbb"}). Filesystems without user xattrs (some network
shares, FAT) can't hold tags: set() raises OSError and the UI says so.
Qt-free except colors()/save_colors()."""

import os

ATTR = "user.xdg.tags"
DEFAULT_COLORS = {"red": "#e5484d", "orange": "#f76b15", "yellow": "#ffc53d",
                  "green": "#30a46c", "blue": "#0090ff", "purple": "#8e4ec6", "gray": "#8b8d98"}


def get(path):
    """The file's tags (as written, in order), [] when none or unsupported."""
    try:
        raw = os.getxattr(path, ATTR, follow_symlinks=False)
    except (OSError, AttributeError):
        return []
    out = []
    for t in raw.decode("utf-8", "replace").split(","):
        t = t.strip()
        if t and t not in out:
            out.append(t)
    return out


def set_tags(path, tags):
    """Replace the file's tags. Raises OSError when the filesystem can't store them."""
    clean = []
    for t in tags:
        t = t.strip().replace(",", " ")
        if t and t.lower() not in [c.lower() for c in clean]:
            clean.append(t)
    if clean:
        os.setxattr(path, ATTR, ",".join(clean).encode("utf-8"), follow_symlinks=False)
    else:
        try:
            os.removexattr(path, ATTR, follow_symlinks=False)
        except OSError as exc:
            if exc.errno not in (61, 95):      # ENODATA (no tags), ENOTSUP
                raise
    return clean


def add(path, tag):
    return set_tags(path, get(path) + [tag])


def remove(path, tag):
    return set_tags(path, [t for t in get(path) if t.lower() != tag.lower()])


def has_all(path, wanted):
    have = {t.lower() for t in get(path)}
    return all(w.lower() in have for w in wanted)


def supported(folder):
    """Whether files in folder can hold tags (reads the attribute: "no data" means yes)."""
    try:
        os.getxattr(folder, ATTR, follow_symlinks=False)
        return True
    except OSError as exc:
        return exc.errno == 61                     # ENODATA: supported, just none set
    except AttributeError:
        return False


def colors(settings):
    import json
    try:
        data = json.loads(settings.value("explorer/tag_colors", "") or "{}")
    except ValueError:
        data = {}
    out = dict(DEFAULT_COLORS)
    if isinstance(data, dict):
        out.update({str(k).lower(): str(v) for k, v in data.items()})
    return out


def save_colors(settings, mapping):
    import json
    settings.setValue("explorer/tag_colors", json.dumps(mapping))


def known(settings):
    """Tag names offered in menus: the colour names plus ones the user has used."""
    import json
    try:
        used = json.loads(settings.value("explorer/tags_used", "") or "[]")
    except ValueError:
        used = []
    out = list(DEFAULT_COLORS)
    for t in used if isinstance(used, list) else []:
        if isinstance(t, str) and t.lower() not in [o.lower() for o in out]:
            out.append(t)
    return out


def remember(settings, tag):
    import json
    try:
        used = json.loads(settings.value("explorer/tags_used", "") or "[]")
    except ValueError:
        used = []
    if not isinstance(used, list):
        used = []
    if tag.lower() not in [u.lower() for u in used if isinstance(u, str)] and \
            tag.lower() not in DEFAULT_COLORS:
        used.append(tag)
        settings.setValue("explorer/tags_used", json.dumps(used[-50:]))


# -- where tags are -------------------------------------------------------------------
# Tags live on the files (extended attributes), so finding "everything tagged red" would mean
# reading every file. Caracal remembers what it tagged instead; the Tags section in the
# navigation pane lists those, checking each one still carries the tag.

ITEMS_KEY = "explorer/tagged_items"
MAX_ITEMS = 5000


def _items(settings):
    import json
    try:
        d = json.loads(settings.value(ITEMS_KEY, "") or "{}")
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def record(settings, path, tags):
    """Remember path's tags (call after set_tags). An empty list forgets it."""
    import json
    d = _items(settings)
    d.pop(path, None)
    if tags:
        d[path] = list(tags)
    if len(d) > MAX_ITEMS:
        for k in list(d)[:len(d) - MAX_ITEMS]:
            del d[k]
    settings.setValue(ITEMS_KEY, json.dumps(d))


def in_use(settings):
    """Tag names with at least one remembered item, in menu order."""
    used = {t.lower() for v in _items(settings).values() if isinstance(v, list) for t in v
            if isinstance(t, str)}
    return [t for t in known(settings) if t.lower() in used]


def tagged(settings, name, check=True):
    """Paths remembered with tag name. check=True re-reads each file's tags and forgets the
    ones that no longer have it (or are gone)."""
    paths, items = check_items(_items(settings), name, check)
    if items is not None:
        save_items(settings, items)
    return paths


def check_items(d, name, check=True):
    """(paths with tag name, updated items or None when nothing changed). Qt-free, so it can
    run in a worker; save the result with save_items() on the UI thread."""
    out, changed = [], False
    d = dict(d)
    for p, tl in list(d.items()):
        if not isinstance(tl, list) or name.lower() not in [t.lower() for t in tl
                                                             if isinstance(t, str)]:
            continue
        if check:
            if not os.path.lexists(p):
                del d[p]
                changed = True
                continue
            now = get(p)
            if now != tl:
                if now:
                    d[p] = now
                else:
                    del d[p]
                changed = True
                if name.lower() not in [t.lower() for t in now]:
                    continue
        out.append(p)
    return out, (d if changed else None)


def save_items(settings, d):
    import json
    settings.setValue(ITEMS_KEY, json.dumps(d))
