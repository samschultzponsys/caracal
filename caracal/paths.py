# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Path helpers that work the same on Linux ("/home/sam/x") and Windows ("C:\\Users\\sam\\x",
"\\\\server\\share\\x"). Explorer locations are either filesystem paths or pseudo locations
("caracal:recent", "search:…", "net:add"); these tell them apart and compare paths without
assuming "/" is the separator. No Qt imports.

Windows paths are kept in their native form (backslashes, as os.path.normpath gives them);
anything coming from Qt ("C:/Users/sam") goes through native() first."""

import ntpath
import os
import posixpath
import re
import sys

WINDOWS = sys.platform == "win32"
_p = ntpath if WINDOWS else posixpath
SEP = "\\" if WINDOWS else "/"
_DRIVE = re.compile(r"^[A-Za-z]:([\\/]|$)")


def use_windows(on):
    """Switch the rules (tests run the Windows rules on Linux)."""
    global WINDOWS, _p, SEP
    WINDOWS = bool(on)
    _p = ntpath if WINDOWS else posixpath
    SEP = "\\" if WINDOWS else "/"


def is_fs(loc):
    """True for a filesystem path (not a pseudo location such as caracal:recent)."""
    if not loc:
        return False
    if WINDOWS:
        return bool(_DRIVE.match(loc)) or loc.startswith(("\\\\", "//"))
    return loc.startswith("/")


def native(path):
    """Qt's "C:/Users/x" or "c:" -> "C:\\Users\\x" / "C:\\" on Windows; unchanged elsewhere."""
    if not WINDOWS or not path or not is_fs(path):
        return path
    p = path.replace("/", "\\")
    if len(p) >= 2 and p[1] == ":":
        p = p[0].upper() + p[1:]
        if len(p) == 2:
            p += "\\"
    return ntpath.normpath(p)


def strip(path):
    """Without trailing separators, except for a root ("/", "C:\\", "\\\\srv\\share\\")."""
    if not path:
        return path
    if not WINDOWS:
        return path.rstrip("/") or "/"
    drive, rest = ntpath.splitdrive(path)
    rest2 = rest.rstrip("\\/")
    if rest2:
        return drive + rest2
    return drive + "\\" if drive else (path[:1] or path)


def trail(path):
    """With exactly one trailing separator: a prefix for "is inside" checks."""
    s = strip(path)
    return s if s.endswith(("/", "\\")) else s + SEP


def key(path):
    """Comparable form: Windows paths ignore case and separator style."""
    if not WINDOWS:
        return strip(path)
    return strip(native(path)).casefold()


def same(a, b):
    return bool(a) and bool(b) and key(a) == key(b)


def under(child, parent):
    """child is parent or inside it."""
    if not child or not parent:
        return False
    c, p = key(child), key(parent)
    if c == p:
        return True
    return c.startswith(p if p.endswith(("/", "\\")) else p + SEP)


def inside(child, parent):
    """child is strictly inside parent (not parent itself)."""
    return under(child, parent) and not same(child, parent)


def is_root(path):
    """"/" on Linux; "C:\\" or a bare "\\\\server\\share" on Windows."""
    if not is_fs(path):
        return False
    s = strip(path)
    return _p.dirname(s) == s or (WINDOWS and not ntpath.splitdrive(s)[1].strip("\\/"))


def name(path):
    """The last part of a path ("" for a root)."""
    if not path:
        return ""
    if is_root(path):
        return ""
    return _p.basename(strip(path))


def parent(path):
    """The folder a path is in (a root is its own parent)."""
    s = strip(path)
    if is_root(s):
        return s
    d = _p.dirname(s)
    return strip(d) if d else s


def parts(rel):
    """Non-empty parts of a relative path (either separator on Windows)."""
    seps = r"[\\/]" if WINDOWS else "/"
    return [x for x in re.split(seps, rel or "") if x]


def relative(path, base):
    """path below base, without leading separators ("" when path is base)."""
    rest = strip(path)[len(strip(base)):]
    return rest.lstrip("\\/") if WINDOWS else rest.lstrip("/")


def join(*a):
    return _p.join(*a)


def root_of(path):
    """The root a path starts at: "/" or "C:\\" / "\\\\server\\share\\"."""
    if not WINDOWS:
        return "/"
    drive = ntpath.splitdrive(native(path))[0]
    return drive + "\\" if drive else "\\"


def root_label(path):
    """What Explorer calls the top of the disk: "Local Disk (/)" or "Local Disk (C:)"."""
    if not WINDOWS:
        return "Local Disk (/)"
    drive = ntpath.splitdrive(native(path))[0]
    if drive.startswith("\\\\"):
        bits = parts(drive)
        return "%s (\\\\%s)" % (bits[-1], bits[0]) if len(bits) >= 2 else drive
    return "Local Disk (%s)" % drive


def home():
    return os.path.expanduser("~")
