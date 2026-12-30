# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A FileRun or Nextcloud sign-in used only for web links (no Qt). Linux can use its cloud
drives for that; Windows has none, so Preferences → Sharing offers this instead. The app
password is kept in one private file (DPAPI on Windows), never in the synced settings."""

import json
import os
import urllib.parse

from caracal import cloud, compat, shareserver, user_mounts

ID = "webaccount"


def _file():
    return os.path.join(user_mounts.secrets_dir(), "web-account")


def load():
    """{"product", "url", "user", "password"} or None."""
    try:
        conf = json.loads(shareserver.read_private(_file()))
        return conf if conf.get("url") and conf.get("password") else None
    except (OSError, ValueError, AttributeError):
        return None


def save(product, server, user, password):
    """Check the sign-in and remember it."""
    url = cloud.webdav_url(product, server, user)
    if not url.startswith("https://"):
        raise cloud.CloudError("Use an https:// address: the password would be readable on the "
                               "way otherwise.")
    cloud.check_login(url, user, password)
    shareserver.write_private(_file(), json.dumps(
        {"product": product, "url": url, "user": user, "password": password}))


def forget():
    user_mounts._remove(_file())


def _drive(url):
    """The drive letter this account is mapped to on Windows ("S:\\"), or ""."""
    if not compat.WINDOWS:
        return ""
    from caracal.win import netdrives
    try:
        remotes = [(l[0], netdrives.remote_of(l[0])[1]) for l in netdrives._live_letters()]
    except OSError:
        return ""
    return match_drive(url, remotes)


def match_drive(url, remotes):
    """Which of [(letter, remote path)] is exactly this WebDAV address?"""
    from caracal.win import netdrives

    def norm(host, path):
        return host.lower(), urllib.parse.unquote(path).replace("\\", "/").strip("/").lower()
    u = urllib.parse.urlsplit(url)
    want = norm(u.hostname or "", u.path)
    for letter, remote in remotes:
        if remote.lower().startswith(("http://", "https://")):
            r = urllib.parse.urlsplit(remote)
            got = norm(r.hostname or "", r.path)
        else:
            kind, host, path, _user = netdrives.parse_unc(remote)
            if kind != "webdav":
                continue
            got = norm(host, path)
        if got == want:
            return letter + ":\\"
    return ""


def location():
    """The account as a connected cloud drive for cloudapi, or None."""
    conf = load()
    if conf is None:
        return None
    label = cloud.PRESETS[conf["product"]]["label"]
    return user_mounts.Location(
        {"id": ID, "name": "%s (%s)" % (label, urllib.parse.urlsplit(conf["url"]).hostname),
         "type": "cloud", "product": conf["product"], "url": conf["url"], "user": conf["user"],
         "mount_point": _drive(conf["url"])}, "connected")


def with_account(locations):
    """The locations plus the account, unless a cloud drive is signed in to the same place."""
    acc = location()
    if acc is None or any(l.state == "connected" and l.spec.get("url", "").rstrip("/") ==
                          acc.spec["url"].rstrip("/") for l in locations):
        return list(locations)
    return list(locations) + [acc]
