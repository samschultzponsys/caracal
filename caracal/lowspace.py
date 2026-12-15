# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Low-space warnings (no Qt): this computer's disks, connected network drives and cloud
drive quotas. Each place is reported at most once a day while it stays low."""

import os
import shutil

from caracal import fsinfo

MIN_BYTES = 2 * 1024 ** 3        # always warn below 2 GB free, whatever the percentage


def is_low(total, free, percent):
    if total <= 0:
        return False
    return free < MIN_BYTES or free * 100.0 / total < percent and free < 50 * 1024 ** 3


def local_targets():
    """[(label, path)] for this computer: the disk with the home folder, and / if different."""
    home = os.path.expanduser("~")
    out = [("This computer (home folder)", home)]
    try:
        if os.stat("/").st_dev != os.stat(home).st_dev:
            out.append(("This computer (system)", "/"))
    except OSError:
        pass
    return out


def check(drives=(), locations=(), percent=10, quota=None):
    """[(key, label, free, total)] of places that are low. quota(loc) -> (total, free) or
    None for cloud drives (rclone's view of the server's quota)."""
    low = []
    for label, path in local_targets():
        try:
            du = shutil.disk_usage(path)
        except OSError:
            continue
        if is_low(du.total, du.free, percent):
            low.append(("local:" + path, label, du.free, du.total))
    for d in list(drives) + list(locations):
        if getattr(d, "state", "") not in ("connected", "ready"):
            continue
        mp = d.mount_point
        if not mp or not fsinfo.is_mounted(mp):
            continue
        total = free = None
        if quota is not None and getattr(d, "kind", "") in ("cloud", "webdav", "rclone"):
            q = quota(d)
            if q:
                total, free = q
        if total is None:
            du = fsinfo.call(shutil.disk_usage, mp, default=None, timeout=3)
            if du is None:
                continue
            total, free = du.total, du.free
            if total >= 1 << 50:          # placeholder sizes some servers report (1 PB+)
                continue
        if is_low(total, free, percent):
            low.append(("drive:" + d.id, d.name, free, total))
    return low
