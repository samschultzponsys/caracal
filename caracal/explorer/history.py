# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""File operations history: every undoable change (copy, move, delete to Trash, rename,
new file/folder) from every Explorer window, kept between runs in
~/.local/state/caracal/history.json (newest last, at most KEEP). Any entry can be undone
from the history window, not just the last one."""

import json
import os
import threading
import time
import uuid

KEEP = 300
_lock = threading.Lock()


def path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "caracal", "history.json")


def load():
    try:
        with open(path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return [e for e in data if isinstance(e, dict) and isinstance(e.get("rec"), dict)] \
            if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(entries):
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    tmp = path() + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(entries[-KEEP:], fh)
    os.replace(tmp, path())


def _n(k):
    return "%d item%s" % (k, "" if k == 1 else "s")


def describe(rec):
    """(what happened, the folder it happened in)."""
    kind = rec.get("kind")
    b = os.path.basename
    try:
        if kind == "rename":
            return "Renamed “%s” to “%s”" % (b(rec["old"]), b(rec["new"])), os.path.dirname(rec["new"])
        if kind == "rename_many":
            pairs = rec["pairs"]
            return "Renamed %s" % _n(len(pairs)), os.path.dirname(pairs[0][1]) if pairs else ""
        if kind == "mkdir":
            return "New folder “%s”" % b(rec["path"]), os.path.dirname(rec["path"])
        if kind == "create":
            return "New file “%s”" % b(rec["path"]), os.path.dirname(rec["path"])
        if kind == "move":
            moves = rec["moves"]
            return "Moved %s" % _n(len(moves)), os.path.dirname(moves[0][1]) if moves else ""
        if kind == "copy":
            made = rec["created"]
            return "Copied %s" % _n(len(made)), os.path.dirname(made[0]) if made else ""
        if kind == "trash":
            items = rec["items"]
            return "Moved %s to the Trash" % _n(len(items)), \
                os.path.dirname(items[0][0]) if items else ""
    except (KeyError, IndexError, TypeError):
        pass
    return "Change", ""


def record(rec):
    """Add an undoable change; returns its entry id."""
    plain = json.loads(json.dumps({k: v for k, v in rec.items() if k != "_hid"}))
    what, where = describe(plain)
    entry = {"id": uuid.uuid4().hex, "time": time.time(), "what": what, "where": where,
             "rec": plain, "undone": False}
    with _lock:
        entries = load()
        entries.append(entry)
        try:
            _save(entries)
        except OSError:
            pass
    rec["_hid"] = entry["id"]
    return entry["id"]


def mark_undone(entry_id):
    with _lock:
        entries = load()
        for e in entries:
            if e["id"] == entry_id:
                e["undone"] = True
        try:
            _save(entries)
        except OSError:
            pass


def undo(entry_id):
    """Undo one entry. Returns a list of errors (empty = done)."""
    from caracal.explorer import fileops
    entry = next((e for e in load() if e["id"] == entry_id), None)
    if entry is None:
        return ["That change is no longer in the history."]
    if entry.get("undone"):
        return ["That change was already undone."]
    errors = fileops.undo(entry["rec"])
    if not errors:
        mark_undone(entry_id)
    return errors


def clear():
    with _lock:
        try:
            _save([])
        except OSError:
            pass


class Stack(list):
    """A window's undo stack that also writes every change to the shared history
    (when enabled)."""

    def __init__(self, enabled=lambda: True):
        super().__init__()
        self.enabled = enabled

    def append(self, rec):
        if isinstance(rec, dict) and self.enabled():
            try:
                record(rec)
            except Exception:       # history must never break the operation itself
                pass
        super().append(rec)

    def forget(self, entry_id):
        """Drop an entry undone from the history window."""
        for r in list(self):
            if isinstance(r, dict) and r.get("_hid") == entry_id:
                self.remove(r)
