# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Private (encrypted) folder on a cloud drive (no Qt): an rclone "crypt" location whose
files are encrypted on this computer before they upload. On the server they're stored in
one folder with scrambled names; only Caracal (or rclone) with the password can read them.

Its rclone config holds two sections: [base], a copy of the cloud drive's own settings, and
[loc], the crypt remote over base:<folder>. Only the password is used (no separate salt),
so the password alone is enough to get the files back, also with plain rclone elsewhere."""

import os
import re
import uuid

from caracal import user_mounts

MIN_PASSWORD = 8


def can_add(loc):
    return loc.kind in user_mounts.RCLONE_KINDS and loc.spec.get("rclone_type") != "crypt" \
        and os.path.exists(user_mounts.rclone_conf(loc.id))


def default_mount_point(base, name):
    parent = os.path.dirname((base.mount_point or "").rstrip("/")) or os.path.expanduser("~")
    safe = re.sub(r"[^\w .-]+", "-", name).strip() or "Private"
    if not os.access(parent, os.W_OK):
        parent = os.path.expanduser("~")
    return os.path.join(parent, safe)


def render_conf(base_conf, folder, obscured_password):
    """The private folder's rclone config: base drive as [base] + [loc] = crypt."""
    if not re.search(r"^\[loc\]\s*$", base_conf, re.M):
        raise user_mounts.LocationError("The cloud drive's settings couldn't be read.")
    base = re.sub(r"^\[loc\]\s*$", "[base]", base_conf, count=1, flags=re.M).rstrip("\n")
    folder = folder.strip().strip("/")
    if not folder or "\n" in folder or any(p in ("", ".", "..") for p in folder.split("/")):
        raise user_mounts.LocationError("Choose a folder name on the server.")
    return (base + "\n\n[loc]\ntype = crypt\nremote = base:%s\nfilename_encryption = standard\n"
            "directory_name_encryption = true\npassword = %s\n" % (folder, obscured_password))


def create(base, name, folder, password, mount_point=None, connect=True):
    """Make and (optionally) connect the private folder. Returns the new Location."""
    if not can_add(base):
        raise user_mounts.LocationError("%s can't hold a private folder." % base.name)
    if len(password) < MIN_PASSWORD:
        raise user_mounts.LocationError("Use a password of at least %d characters."
                                        % MIN_PASSWORD)
    with open(user_mounts.rclone_conf(base.id), encoding="utf-8") as fh:
        base_conf = fh.read()
    loc_id = str(uuid.uuid4())
    conf = render_conf(base_conf, folder, user_mounts.obscure(password))
    user_mounts._write_private(user_mounts.rclone_conf(loc_id), conf)
    raw = {"id": loc_id, "type": "rclone", "name": name, "remote_name": "private",
           "rclone_type": "crypt", "path": "", "user": "", "auth": "none",
           "mount_point": mount_point or default_mount_point(base, name),
           "start_at_login": base.spec.get("start_at_login", True), "read_only": False,
           "bookmark": True, "vfs_full": True, "private_of": base.id,
           "cache_gb": min(int(base.spec.get("cache_gb", 20)), 20),
           "cache_days": base.spec.get("cache_days", 30)}
    try:
        return user_mounts.save(raw, connect=connect)
    except Exception:
        user_mounts._remove(user_mounts.rclone_conf(loc_id))
        raise
