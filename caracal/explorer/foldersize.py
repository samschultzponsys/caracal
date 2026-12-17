# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Folder sizes for the Details view's Size column, worked out in the background.
Setting explorer/folder_sizes: "local" (default: folders on this computer only), "all"
(network drives too; each folder is a walk over the share) or "off". A walk stops after
TIME_LIMIT seconds or MAX_ENTRIES items and shows the size so far with a "+"."""

import os
import threading
import time
from caracal import paths as pth

TIME_LIMIT = 8.0
MAX_ENTRIES = 300_000
CACHE_TTL = 300.0           # sizes inside a folder change without its mtime changing
MODES = (("local", "On this computer"), ("all", "Everywhere (slow on network drives)"),
         ("off", "Off"))

_cache = {}                 # path -> (when, size, complete)
_lock = threading.Lock()


def mode(settings):
    v = str(settings.value("explorer/folder_sizes", "local") or "local")
    return v if v in ("local", "all", "off") else "local"


def wanted(settings, root):
    m = mode(settings)
    if m == "off":
        return False
    if m == "local":
        from caracal import fsinfo
        return not fsinfo.is_remote(root)
    return True


def cached(path):
    with _lock:
        hit = _cache.get(path)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1], hit[2]
    return None


def measure(path, cancelled=lambda: False):
    """(bytes, complete). Doesn't follow symlinks or cross into other mounts."""
    hit = cached(path)
    if hit:
        return hit
    total, seen, complete = 0, 0, True
    start = time.monotonic()
    try:
        dev = os.lstat(path).st_dev
    except OSError:
        return 0, False
    stack = [path]
    while stack:
        if cancelled() or time.monotonic() - start > TIME_LIMIT or seen > MAX_ENTRIES:
            complete = False
            break
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    seen += 1
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if st.st_dev == dev:
                            stack.append(e.path)
                    else:
                        total += st.st_size
        except OSError:
            continue
    if complete or not cancelled():
        with _lock:
            if len(_cache) > 20000:
                _cache.clear()
            _cache[path] = (time.monotonic(), total, complete)
    return total, complete


def forget(path=None):
    with _lock:
        if path is None:
            _cache.clear()
        else:
            for k in [k for k in _cache if k == path or pth.under(k, path)]:
                del _cache[k]
