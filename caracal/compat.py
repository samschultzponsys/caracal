# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The few POSIX calls Caracal uses, with stand-ins on Windows. No Qt imports."""

import os
import shutil
import sys
from collections import namedtuple

WINDOWS = sys.platform == "win32"

try:
    import pwd
    import grp
except ImportError:          # Windows
    pwd = grp = None

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None

StatVFS = namedtuple("StatVFS", "f_bsize f_frsize f_blocks f_bfree f_bavail f_files f_ffree "
                                "f_favail f_flag f_namemax")


def getuid():
    return os.getuid() if hasattr(os, "getuid") else 0


def getgid():
    return os.getgid() if hasattr(os, "getgid") else 0


def statvfs(path):
    """os.statvfs, or the same numbers from GetDiskFreeSpaceEx on Windows (1-byte blocks)."""
    if hasattr(os, "statvfs"):
        return os.statvfs(path)
    total, _used, free = shutil.disk_usage(path)
    return StatVFS(1, 1, total, free, free, 0, 0, 0, 0, 255)


def user_name(uid):
    if pwd is None:
        return ""
    try:
        return pwd.getpwuid(uid).pw_name
    except (KeyError, OverflowError):
        return str(uid)


def group_name(gid):
    if grp is None:
        return ""
    try:
        return grp.getgrgid(gid).gr_name
    except (KeyError, OverflowError):
        return str(gid)


def lock(fd):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX)


def unlock(fd):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
