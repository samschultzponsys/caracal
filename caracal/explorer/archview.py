# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Open an archive (ZIP, TAR, 7z…) like a folder: it's unpacked once into a read-only copy in
~/.cache/caracal/archives and Explorer shows that, with a bar saying which archive it is.
Opening it again reuses the copy until the archive changes; copies unused for a week are
removed. Qt-free."""

import hashlib
import json
import os
import shutil
import stat
import time
from caracal import paths as pth

STAMP = ".caracal-archive.json"
KEEP_DAYS = 7


class TooBig(Exception):
    def __init__(self, size):
        super().__init__(size)
        self.size = size


def cache_root():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "caracal", "archives")


def _slot(path):
    return os.path.join(cache_root(), hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:16])


def _stamp(slot):
    try:
        with open(os.path.join(slot, STAMP), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def unpacked_size(path):
    """Total size of the files inside, or None when it can't be told cheaply."""
    low = path.lower()
    try:
        if low.endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(path) as zf:
                return sum(i.file_size for i in zf.infolist())
        if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
            import tarfile
            with tarfile.open(path) as tf:
                return sum(m.size for m in tf.getmembers() if m.isfile())
    except Exception:
        return None
    return None


def _make_writable(root):
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            try:
                if not os.path.islink(p):
                    os.chmod(p, (os.lstat(p).st_mode | stat.S_IWUSR | stat.S_IXUSR) if n in dirs
                             else os.lstat(p).st_mode | stat.S_IWUSR)
            except OSError:
                pass
    try:
        os.chmod(root, os.stat(root).st_mode | stat.S_IWUSR)
    except OSError:
        pass


def _make_readonly(root):
    for d, dirs, files in os.walk(root, topdown=False):
        for n in files:
            p = os.path.join(d, n)
            if not os.path.islink(p):
                try:
                    os.chmod(p, os.lstat(p).st_mode & ~0o222)
                except OSError:
                    pass
        try:
            os.chmod(d, os.stat(d).st_mode & ~0o222)
        except OSError:
            pass


def remove_slot(slot):
    _make_writable(slot)
    shutil.rmtree(slot, ignore_errors=True)


def open_view(path, max_bytes=0):
    """The folder showing path's contents, unpacking it if needed. Raises TooBig when the
    contents are bigger than max_bytes (0 = no limit), OSError when it can't be read."""
    from caracal.explorer import fileops
    path = os.path.abspath(path)
    st = os.stat(path)
    slot = _slot(path)
    d = _stamp(slot)
    if d and d.get("source") == path and d.get("mtime") == st.st_mtime and \
            d.get("size") == st.st_size and os.path.isdir(d.get("folder", "")):
        os.utime(os.path.join(slot, STAMP))         # still in use: keep it past the cleanup
        return d["folder"]
    if max_bytes:
        n = unpacked_size(path)
        if n is not None and n > max_bytes:
            raise TooBig(n)
    if os.path.exists(slot):
        remove_slot(slot)
    os.makedirs(slot, mode=0o700)
    try:
        folder = fileops.extract_archive(path, dest_parent=slot)
    except BaseException:
        remove_slot(slot)
        raise
    _make_readonly(folder)
    with open(os.path.join(slot, STAMP), "w", encoding="utf-8") as fh:
        json.dump({"source": path, "mtime": st.st_mtime, "size": st.st_size, "folder": folder}, fh)
    return folder


def source_of(path):
    """(archive path, top folder of its view) when path is inside an archive view, else None."""
    root = pth.trail(cache_root())
    if not path or not path.startswith(root):
        return None
    slot = os.path.join(cache_root(), path[len(root):].split("/", 1)[0])
    d = _stamp(slot)
    if not d or not d.get("folder"):
        return None
    return d.get("source"), d["folder"]


def cleanup(days=KEEP_DAYS, keep=()):
    """Remove views not opened for `days` days (and any whose stamp is missing)."""
    root = cache_root()
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for n in names:
        slot = os.path.join(root, n)
        try:
            t = os.stat(os.path.join(slot, STAMP)).st_mtime
        except OSError:
            t = 0
        if t < cutoff and not any(pth.under(k, slot) for k in keep):
            remove_slot(slot)
            removed += 1
    return removed
