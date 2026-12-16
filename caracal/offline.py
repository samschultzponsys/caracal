# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Offline copies: keep a folder from a network drive on this computer and sync both ways
whenever the drive is reachable.

Each pair remembers what both sides looked like after the last sync (a manifest of size
and modification time per file), so it can tell which side changed:
  - changed on one side only → copied to the other;
  - changed on both → both kept: the local edit is saved next to it as
    "name (conflict from this computer 2026-12-15 1430).ext";
  - deleted on one side and unchanged on the other → deleted there too (local files go to
    the Trash; set delete_remote=False to never delete on the share);
  - deleted on one side but edited on the other → the edit wins and is copied back.
Safety: a side that's suddenly empty while the manifest lists files (a share that isn't
mounted shows an empty folder) stops the sync instead of deleting everything.
Registry: QSettings offline/folders = JSON [{id, remote, local}]. Qt-free."""

import json
import os
import shutil
import time
import uuid

SKIP_PREFIX = (".caracal-", ".~lock.")
SKIP_SUFFIX = (".caracal-part", ".tmp", "~")
MTIME_SLACK = 2.0


class SyncError(Exception):
    pass


def state_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "caracal", "offline")


def default_root(where="mnt"):
    """Where offline copies go unless Preferences says otherwise: next to the online drives
    (Preferences → Network drives → "Put new … drives in"), so /mnt/SpazcatDrive's copies
    land in /mnt/Offline, and ~/SpazcatDrive's in ~/Offline."""
    if where == "home":
        return os.path.expanduser("~/Offline")
    return "/mnt/Offline"


def root(settings):
    """The folder new offline copies go in: the Preferences value, else default_root()."""
    chosen = str(settings.value("offline/root", "") or "").strip()
    if chosen:
        return os.path.expanduser(chosen)
    return default_root(str(settings.value("locations/root", "mnt") or "mnt"))


# -- registry -------------------------------------------------------------------------------

def load(settings):
    try:
        data = json.loads(settings.value("offline/folders", "") or "[]")
    except ValueError:
        data = []
    return [d for d in data if isinstance(d, dict) and d.get("remote") and d.get("local")]


def _store(settings, items):
    settings.setValue("offline/folders", json.dumps(items))


def add(settings, remote, local=None, root=None):
    remote = remote.rstrip("/")
    for d in load(settings):
        if d["remote"] == remote:
            return d
    if local is None:
        base = os.path.basename(remote) or "Offline"
        local = os.path.join(root or default_root(), base)
        n = 2
        while os.path.exists(local) and os.listdir(local):
            local = os.path.join(root or default_root(), "%s (%d)" % (base, n))
            n += 1
    item = {"id": str(uuid.uuid4()), "remote": remote, "local": local.rstrip("/")}
    _store(settings, load(settings) + [item])
    return item


def remove(settings, item_id, delete_state=True):
    _store(settings, [d for d in load(settings) if d["id"] != item_id])
    if delete_state:
        try:
            os.unlink(os.path.join(state_dir(), item_id + ".json"))
        except OSError:
            pass


def find(settings, path):
    """The pair whose local or remote folder contains path, or None."""
    for d in load(settings):
        for side in ("local", "remote"):
            if path == d[side] or path.startswith(d[side] + "/"):
                return d
    return None


# -- scanning and the manifest ---------------------------------------------------------------

def _skip(name):
    return name.startswith(SKIP_PREFIX) or name.endswith(SKIP_SUFFIX)


def scan(root, should_stop=lambda: False):
    """{relpath: (is_dir, size, mtime)} below root (symlinks and temp files skipped)."""
    out = {}
    stack = [""]
    while stack:
        if should_stop():
            raise SyncError("stopped")
        rel = stack.pop()
        full = os.path.join(root, rel) if rel else root
        with os.scandir(full) as it:
            for e in it:
                if _skip(e.name) or e.is_symlink():
                    continue
                r = os.path.join(rel, e.name) if rel else e.name
                st = e.stat(follow_symlinks=False)
                if e.is_dir(follow_symlinks=False):
                    out[r] = (True, 0, 0.0)
                    stack.append(r)
                elif e.is_file(follow_symlinks=False):
                    out[r] = (False, st.st_size, st.st_mtime)
    return out


def room_for(folder, root, should_stop=lambda: False):
    """(bytes in folder, bytes free where the copy would go) — checked before keeping a
    network folder offline."""
    total = 0
    for dirpath, dirs, files in os.walk(folder):
        if should_stop():
            break
        dirs[:] = [d for d in dirs if not _skip(d)]
        for f in files:
            if _skip(f):
                continue
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    probe = root
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)
    try:
        free = shutil.disk_usage(probe or "/").free
    except OSError:
        free = 0
    return total, free


def room_verdict(size, free):
    """"ok", "ask" (it fits but uses most of the space) or "no" (it doesn't fit)."""
    if size >= free * 0.95:
        return "no"
    if size > free * 0.5:
        return "ask"
    return "ok"


def _manifest_path(item):
    return os.path.join(state_dir(), item["id"] + ".json")


def _load_manifest(item):
    try:
        with open(_manifest_path(item), encoding="utf-8") as fh:
            data = json.load(fh)
        return data.get("files", {}) if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_manifest(item, files):
    os.makedirs(state_dir(), exist_ok=True)
    p = _manifest_path(item)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"remote": item["remote"], "local": item["local"], "synced": time.time(),
                   "files": files}, fh)
    os.replace(tmp, p)


def last_synced(item):
    try:
        with open(_manifest_path(item), encoding="utf-8") as fh:
            return json.load(fh).get("synced")
    except (OSError, ValueError, AttributeError):
        return None


def _same(stat, rec_size, rec_mtime):
    """Unchanged since the last sync? (same side, so the time must match exactly)"""
    return stat is not None and not stat[0] and stat[1] == rec_size and \
        abs(stat[2] - rec_mtime) <= 0.001


# -- syncing ----------------------------------------------------------------------------------

def _copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dst), ".caracal-" + os.path.basename(dst) + ".caracal-part")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _conflict_name(rel, when=None):
    d, name = os.path.split(rel)
    stem, ext = os.path.splitext(name)
    stamp = time.strftime("%Y-%m-%d %H%M", time.localtime(when or time.time()))
    return os.path.join(d, "%s (conflict from this computer %s)%s" % (stem, stamp, ext))


def _stat(path):
    st = os.stat(path)
    return (False, st.st_size, st.st_mtime)


def sync(item, trash=None, delete_remote=True, should_stop=lambda: False,
         progress=lambda text: None):
    """Sync one pair. Returns {up, down, deleted, conflicts, errors}. Raises SyncError when
    the share can't be read or looks wrongly empty (nothing is changed then)."""
    local, remote = item["local"], item["remote"]
    if not os.path.isdir(remote):
        raise SyncError("%s isn't reachable" % remote)
    os.makedirs(local, exist_ok=True)
    manifest = _load_manifest(item)
    try:
        L = scan(local, should_stop)
        R = scan(remote, should_stop)
    except OSError as exc:
        raise SyncError("couldn't read the folders: %s" % (exc.strerror or exc))
    known_files = sum(1 for v in manifest.values() if not v.get("dir"))
    for side, listing in (("The network folder", R), ("The offline copy", L)):
        if known_files >= 3 and not any(not v[0] for v in listing.values()):
            raise SyncError("%s is suddenly empty (is the drive mounted?). Nothing was "
                            "changed." % side)
    res = {"up": 0, "down": 0, "deleted": 0, "conflicts": 0, "errors": []}
    new_manifest = {}
    rels = sorted(set(L) | set(R) | set(manifest))
    # folders first (shallow to deep), files next, folder deletions last (deep to shallow)
    for rel in [r for r in rels if (L.get(r) or R.get(r) or (None,))[0] is True]:
        lp, rp = os.path.join(local, rel), os.path.join(remote, rel)
        l, r, m = L.get(rel), R.get(rel), manifest.get(rel)
        try:
            if l and r:
                new_manifest[rel] = {"dir": True}
            elif l and not r and not m:
                os.makedirs(rp, exist_ok=True)
                new_manifest[rel] = {"dir": True}
            elif r and not l and not m:
                os.makedirs(lp, exist_ok=True)
                new_manifest[rel] = {"dir": True}
            else:
                new_manifest[rel] = {"dir": True, "gone": True}   # decided after the files
        except OSError as exc:
            res["errors"].append("%s: %s" % (rel, exc.strerror or exc))
    for rel in rels:
        if should_stop():
            raise SyncError("stopped")
        l, r, m = L.get(rel), R.get(rel), manifest.get(rel)
        if (l and l[0]) or (r and r[0]) or (m and m.get("dir")):
            continue
        lp, rp = os.path.join(local, rel), os.path.join(remote, rel)
        try:
            l_changed = l is not None and (m is None or not _same(l, m["size"], m["lm"]))
            r_changed = r is not None and (m is None or not _same(r, m["size"], m["rm"]))
            if l and r:
                if m is None and l[1] == r[1] and abs(l[2] - r[2]) <= MTIME_SLACK:
                    pass                                    # already the same
                elif l_changed and r_changed:
                    if l[1] == r[1] and _equal(lp, rp):
                        pass
                    else:
                        progress("Conflict: %s" % rel)
                        _copy(lp, os.path.join(remote, _conflict_name(rel)))
                        _copy(lp, os.path.join(local, _conflict_name(rel)))
                        _copy(rp, lp)
                        res["conflicts"] += 1
                elif r_changed:
                    progress("Downloading %s" % rel)
                    _copy(rp, lp)
                    res["down"] += 1
                elif l_changed:
                    progress("Uploading %s" % rel)
                    _copy(lp, rp)
                    res["up"] += 1
            elif l and not r:
                if m is not None and not l_changed:          # deleted on the share
                    (trash or os.remove)(lp)
                    res["deleted"] += 1
                    continue
                progress("Uploading %s" % rel)
                _copy(lp, rp)
                res["up"] += 1
            elif r and not l:
                if m is not None and not r_changed:
                    if delete_remote:                       # deleted here
                        os.remove(rp)
                        res["deleted"] += 1
                        continue
                progress("Downloading %s" % rel)
                _copy(rp, lp)
                res["down"] += 1
            else:
                continue                                    # gone on both sides
            ls, rs = _stat(lp), _stat(rp)
            new_manifest[rel] = {"size": ls[1], "lm": ls[2], "rm": rs[2]}
        except OSError as exc:
            res["errors"].append("%s: %s" % (rel, exc.strerror or exc))
            if m is not None:
                new_manifest[rel] = m
    for rel in sorted((r for r, v in new_manifest.items() if v.get("gone")), reverse=True):
        lp, rp = os.path.join(local, rel), os.path.join(remote, rel)
        for p in (lp, rp):
            try:
                if os.path.isdir(p) and not os.listdir(p):
                    os.rmdir(p)
            except OSError:
                pass
        if os.path.isdir(lp) and os.path.isdir(rp):
            new_manifest[rel] = {"dir": True}
        elif os.path.isdir(lp) or os.path.isdir(rp):
            # one side still has files in it: recreate the folder on the other side
            try:
                os.makedirs(rp if os.path.isdir(lp) else lp, exist_ok=True)
                new_manifest[rel] = {"dir": True}
            except OSError:
                new_manifest.pop(rel, None)
        else:
            new_manifest.pop(rel, None)
    _save_manifest(item, new_manifest)
    return res


def _equal(a, b, chunk=1024 * 1024):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(chunk), fb.read(chunk)
            if x != y:
                return False
            if not x:
                return True
