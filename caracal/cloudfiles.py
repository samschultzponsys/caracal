# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Files-on-demand details for rclone locations (no Qt): which files are on this device,
which are still uploading, freeing up one folder, and metered-connection detection.

rclone's VFS cache keeps each file's data under <cache>/vfs/<remote>/<path> and a JSON
record under <cache>/vfsMeta/<remote>/<path> ({"Size", "Rs": [{"Pos", "Size"}], "Dirty"})."""

import json
import os
import shutil
import subprocess

from caracal import user_mounts

ONLINE, LOCAL, PARTIAL, UPLOADING = "online", "local", "partial", "uploading"


def _remote_root(loc):
    spec = loc.spec
    sub = "" if spec.get("type") in ("webdav", "cloud") else (spec.get("path") or "")
    return os.path.join("loc", sub.strip("/")) if sub.strip("/") else "loc"


def data_root(loc):
    return os.path.join(user_mounts.cache_dir(loc.id), "vfs", _remote_root(loc))


def meta_root(loc):
    return os.path.join(user_mounts.cache_dir(loc.id), "vfsMeta", _remote_root(loc))


def _rel(loc, path):
    mp = (loc.mount_point or "").rstrip("/")
    if not mp or not (path == mp or path.startswith(mp + "/")):
        return None
    return path[len(mp) + 1:]


def _meta(loc, rel):
    try:
        with open(os.path.join(meta_root(loc), rel), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _covered(meta):
    size = int(meta.get("Size") or 0)
    got = 0
    for r in meta.get("Rs") or []:
        try:
            got += int(r.get("Size") or 0)
        except (AttributeError, TypeError, ValueError):
            pass
    return size == 0 or got >= size


def status(loc, path):
    """ONLINE (only on the server), LOCAL (all of it on this device), PARTIAL (some of it)
    or UPLOADING (changed here, not uploaded yet); None outside the location / for folders."""
    rel = _rel(loc, path)
    if not rel:
        return None
    meta = _meta(loc, rel)
    if meta is None:
        return ONLINE if not os.path.exists(os.path.join(data_root(loc), rel)) else LOCAL
    if meta.get("Dirty"):
        return UPLOADING
    if not os.path.exists(os.path.join(data_root(loc), rel)):
        return ONLINE
    return LOCAL if _covered(meta) else PARTIAL


def statuses(loc, folder, names):
    """status() for many files of one folder (one listing of the cache folder)."""
    rel = _rel(loc, folder.rstrip("/"))
    if rel is None:
        rel = "" if folder.rstrip("/") == (loc.mount_point or "").rstrip("/") else None
    if rel is None:
        return {}
    droot = os.path.join(data_root(loc), rel)
    try:
        cached = set(os.listdir(droot))
    except OSError:
        cached = set()
    try:
        metas = set(os.listdir(os.path.join(meta_root(loc), rel)))
    except OSError:
        metas = set()
    out = {}
    for n in names:
        if n not in cached and n not in metas:
            out[n] = ONLINE
            continue
        out[n] = status(loc, os.path.join(folder, n))
    return out


def uploads(loc):
    """Files changed on this device that haven't reached the server: [(path, size)]."""
    out = []
    root = meta_root(loc)
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                with open(p, encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and meta.get("Dirty"):
                rel = os.path.relpath(p, root)
                out.append((os.path.join(loc.mount_point, rel), int(meta.get("Size") or 0)))
    out.sort()
    return out


def folder_cache_size(loc, folder):
    rel = _rel(loc, folder.rstrip("/"))
    base = data_root(loc) if not rel else os.path.join(data_root(loc), rel)
    total = 0
    for dirpath, _dirs, files in os.walk(base):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_blocks * 512
            except OSError:
                pass
    return total


def free_up_folder(loc, folder):
    """Drop this device's copies of one folder's files (they stay listed and download again
    when opened). Changed files that haven't uploaded are kept. rclone is restarted around
    it, as it is for the whole location; returns bytes freed."""
    rel = _rel(loc, folder.rstrip("/"))
    if rel is None:
        raise user_mounts.LocationError("That folder isn't on %s." % loc.name)
    if rel == "":
        before = user_mounts.cache_size_on_disk(loc.id)
        user_mounts.free_up_space(loc)
        return before
    dirty = {p for p, _s in uploads(loc)}
    prefix = folder.rstrip("/") + "/"
    if folder.rstrip("/") in dirty or any(p.startswith(prefix) for p in dirty):
        raise user_mounts.LocationError("Some files in this folder haven't finished uploading. "
                                        "Try again once they're done.")
    target = os.path.join(data_root(loc), rel)
    freed = folder_cache_size(loc, folder) if os.path.isdir(target) else \
        (os.lstat(target).st_blocks * 512 if os.path.lexists(target) else 0)
    running = user_mounts.systemctl("is-active", loc.unit, check=False).stdout.strip() == "active"
    if running and not user_mounts.stop_and_wait(loc.unit):
        raise user_mounts.LocationError("%s is still finishing its uploads. Try again in a "
                                        "minute." % loc.name)
    try:
        for root in (data_root(loc), meta_root(loc)):
            target = os.path.join(root, rel)
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target, ignore_errors=True)
            else:
                try:
                    os.unlink(target)
                except OSError:
                    pass
    finally:
        if running:
            user_mounts.systemctl("start", loc.unit, check=False)
    return freed


# -- metered connections ----------------------------------------------------

def metered():
    """True on a metered connection (phone hotspot, mobile data), per NetworkManager."""
    try:
        out = subprocess.run(["busctl", "get-property", "org.freedesktop.NetworkManager",
                              "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager",
                              "Metered"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    parts = out.split()
    # NMMetered: 0 unknown, 1 yes, 2 no, 3 guess yes, 4 guess no
    return len(parts) == 2 and parts[1] in ("1", "3")


def set_uploads_paused(loc_id, paused):
    """Hold back uploads (downloads keep working) by limiting rclone's upload rate."""
    try:
        r = user_mounts.rc_call(loc_id, "core/bwlimit", {"rate": "1:off" if paused else "off"})
    except user_mounts.LocationError:
        return False
    return True
