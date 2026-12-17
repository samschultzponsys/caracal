# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""One-file backup of everything Caracal keeps for you: a ZIP named after the computer that
made it (caracal-<host>-<date>.zip) holding the parts you tick:

  manifest.json            what's inside, which computer, which Caracal version
  settings.json            settings_io export (preferences, appearance keys, features,
                           shortcuts, pins, views, searches, tags, backup jobs)
  theme/…                  the Explorer theme folder (theme.json, icons, fonts, style.qss)
  icon-theme/<name>/…      the icon pack it uses, when it lives in your home folder
  drives.json              mapped network drives (SMB/NFS), never passwords
  locations.json           SFTP/FTP/WebDAV/cloud locations, never passwords
  desktop-look.zip         the desktop look (KDE Plasma / GNOME), as Save this computer's look

Restoring writes the settings and theme files right away; drives, locations and the desktop
look are handed back to the caller (they need passwords or a Compare/Apply step).
Qt-free except settings objects passed in."""

import json
import os
import shutil
import socket
import tempfile
import time
import zipfile

from caracal import settings_io

FORMAT = "caracal-backup"
VERSION = 1
MAX_THEME_BYTES = 200 * 1024 * 1024        # skip a giant icon pack rather than make a 1 GB zip

# (key, label); settings_io groups first, then file parts
FILE_PARTS = (
    ("drives", "Network drives and locations (without passwords)"),
    ("look", "Desktop look (Plasma/GNOME theme, icons, wallpaper, panels)"),
)


def parts(windows=False, look=True):
    out = list(settings_io.GROUPS)
    for key, label in FILE_PARTS:
        if key == "drives" or (key == "look" and look and not windows):
            out.append((key, label))
    return out


def host():
    return (socket.gethostname() or "computer").split(".")[0] or "computer"


def default_name(when=None):
    return "caracal-%s-%s.zip" % (host(), time.strftime("%Y-%m-%d", time.localtime(when)))


def _theme_dir():
    from caracal.explorer import theme
    return theme.theme_dir()


def _user_icon_theme():
    """(name, folder) of the Explorer theme's icon pack if it's installed in the home folder."""
    try:
        with open(os.path.join(_theme_dir(), "theme.json"), encoding="utf-8") as fh:
            name = (json.load(fh) or {}).get("icon_theme") or ""
    except (OSError, ValueError, AttributeError):
        return None
    if not name or "/" in name or "\\" in name:
        return None
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    for d in (os.path.join(base, "icons", name), os.path.expanduser("~/.icons/" + name)):
        if os.path.isdir(d):
            return name, d
    return None


def _size(folder):
    total = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _add_tree(z, folder, arc):
    n = 0
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            if os.path.islink(p) and not os.path.exists(p):
                continue
            rel = os.path.relpath(p, folder).replace(os.sep, "/")
            try:
                z.write(p, arc + "/" + rel)
                n += 1
            except OSError:
                pass
    return n


def export(settings, path, chosen, drives=None, locations=None, look_zip=None):
    """Write the backup. drives/locations: lists of specs (passwords already left out);
    look_zip: a desktop-look file made beforehand. Returns a summary dict."""
    chosen = list(chosen)
    groups = [g for g, _l in settings_io.GROUPS if g in chosen]
    summary = {"settings": 0, "theme_files": 0, "icon_theme": "", "drives": 0, "locations": 0,
               "look": False}
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        if groups:
            data = {"format": settings_io.FORMAT, "version": settings_io.VERSION,
                    "exported": time.time(), "groups": groups,
                    "settings": settings_io.collect(settings, set(groups))}
            summary["settings"] = len(data["settings"])
            z.writestr("settings.json", json.dumps(data, indent=1, sort_keys=True))
        if "appearance" in chosen:
            td = _theme_dir()
            if os.path.isdir(td):
                summary["theme_files"] = _add_tree(z, td, "theme")
            it = _user_icon_theme()
            if it and _size(it[1]) <= MAX_THEME_BYTES:
                _add_tree(z, it[1], "icon-theme/" + it[0])
                summary["icon_theme"] = it[0]
        if "drives" in chosen:
            if drives:
                z.writestr("drives.json", json.dumps(
                    {"format": "caracal-drives", "version": 1, "drives": drives}, indent=2))
                summary["drives"] = len(drives)
            if locations:
                z.writestr("locations.json", json.dumps(
                    {"format": "caracal-locations", "version": 1, "locations": locations},
                    indent=2))
                summary["locations"] = len(locations)
        if "look" in chosen and look_zip and os.path.exists(look_zip):
            z.write(look_zip, "desktop-look.zip")
            summary["look"] = True
        from caracal import __version__
        z.writestr("manifest.json", json.dumps({
            "format": FORMAT, "version": VERSION, "host": host(), "created": time.time(),
            "caracal": __version__, "parts": chosen, "summary": summary}, indent=2))
    os.replace(tmp, path)
    return summary


def read_manifest(path):
    with zipfile.ZipFile(path) as z:
        m = json.loads(z.read("manifest.json").decode("utf-8"))
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        raise ValueError("not a Caracal backup")
    return m


def contents(path):
    """Which parts the file really holds (by what's in it, not just the manifest)."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        have = set()
        if "settings.json" in names:
            data = json.loads(z.read("settings.json").decode("utf-8"))
            have |= set(data.get("groups") or [])
        if any(n.startswith(("theme/", "icon-theme/")) for n in names):
            have.add("appearance")
        if "drives.json" in names or "locations.json" in names:
            have.add("drives")
        if "desktop-look.zip" in names:
            have.add("look")
    return have


def _safe_extract(z, prefix, dest):
    """Extract entries under prefix into dest, refusing paths that climb out."""
    n = 0
    root = os.path.realpath(dest)
    for info in z.infolist():
        if not info.filename.startswith(prefix) or info.is_dir():
            continue
        rel = info.filename[len(prefix):]
        target = os.path.realpath(os.path.join(dest, rel))
        if not (target == root or target.startswith(root + os.sep)):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with z.open(info) as src, open(target + ".part", "wb") as out:
            shutil.copyfileobj(src, out)
        os.replace(target + ".part", target)
        n += 1
    return n


def restore(settings, path, chosen):
    """Apply the ticked parts. Settings and theme files are written now; returns a dict
    with counts plus "drives_file", "locations_file", "look_file" (extracted to a temp
    folder) for the caller to offer."""
    chosen = set(chosen)
    out = {"settings": 0, "theme_files": 0, "icon_theme": "", "drives_file": None,
           "locations_file": None, "look_file": None}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "settings.json" in names:
            data = json.loads(z.read("settings.json").decode("utf-8"))
            groups = [g for g in (data.get("groups") or []) if g in chosen]
            if groups:
                out["settings"] = settings_io.apply(settings, data, groups)
        if "appearance" in chosen:
            if any(n.startswith("theme/") for n in names):
                td = _theme_dir()
                if os.path.isdir(td):           # keep the old one, just in case
                    keep = td.rstrip(os.sep) + ".before-restore"
                    shutil.rmtree(keep, ignore_errors=True)
                    shutil.copytree(td, keep)
                out["theme_files"] = _safe_extract(z, "theme/", td)
            icon_dirs = {n.split("/")[1] for n in names
                         if n.startswith("icon-theme/") and n.count("/") >= 2}
            for name in icon_dirs:
                if not name or name in (".", ".."):
                    continue
                base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
                dest = os.path.join(base, "icons", name)
                if not os.path.exists(dest):
                    _safe_extract(z, "icon-theme/%s/" % name, dest)
                out["icon_theme"] = name
        tmp = None
        for key, arc in (("drives_file", "drives.json"), ("locations_file", "locations.json"),
                         ("look_file", "desktop-look.zip")):
            part = "look" if key == "look_file" else "drives"
            if part in chosen and arc in names:
                tmp = tmp or tempfile.mkdtemp(prefix="caracal-restore-")
                p = os.path.join(tmp, arc)
                with z.open(arc) as src, open(p, "wb") as fh:
                    shutil.copyfileobj(src, fh)
                out[key] = p
    return out
