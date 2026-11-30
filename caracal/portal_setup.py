# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Turn Caracal's Open/Save dialogs on or off for other apps.

Two independent switches:

1. Portal file chooser: xdg-desktop-portal routes org.freedesktop.portal.FileChooser to the
   backend named in its portals.conf. We set
   ``org.freedesktop.impl.portal.FileChooser=caracal`` in the user's config
   (~/.config/xdg-desktop-portal/). xdg-desktop-portal reads only the FIRST config file it
   finds (user dir before system dirs; within a dir ``<desktop>-portals.conf`` before
   ``portals.conf``), so we edit the user file that is already in effect, or create one seeded
   from the system file that is in effect, so nothing else changes. Covers Flatpak apps,
   Firefox, Chrome/Chromium, most Electron apps.

2. Other apps (opt-in): environment variables that make apps which draw their own dialog use
   the portal instead: PLASMA_INTEGRATION_USE_PORTAL=1 (KDE/Qt apps on Plasma, keeps their
   KDE look), QT_QPA_PLATFORMTHEME=xdgdesktopportal (Qt apps on other desktops, only if
   nothing else set it) and GTK_USE_PORTAL=1 (GTK 3 apps). Written to
   ~/.config/environment.d/ and ~/.config/plasma-workspace/env/; takes effect at next login.
"""

import os
import shutil
import subprocess

PORTAL_NAME = "caracal"
KEY = "org.freedesktop.impl.portal.FileChooser"
CREATED_MARK = "# Created by Caracal for its Open/Save dialogs. Delete this file to undo."
PREV_MARK = "# caracal-previous: "
SYSTEM_DIRS_FALLBACK = ("/usr/share/xdg-desktop-portal",)
ENV_NAME = "60-caracal-file-dialogs.conf"
PLASMA_ENV_NAME = "caracal-file-dialogs.sh"


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def user_dir():
    return os.path.join(config_home(), "xdg-desktop-portal")


def desktops():
    """XDG_CURRENT_DESKTOP as xdg-desktop-portal reads it: lower case, ':'-separated."""
    return [d.strip().lower() for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
            if d.strip()]


def is_kde():
    return "kde" in desktops()


def system_dirs():
    dirs = ["/etc/xdg-desktop-portal"]
    for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":"):
        if d:
            dirs.append(os.path.join(d, "xdg-desktop-portal"))
    dirs.extend(SYSTEM_DIRS_FALLBACK)
    return dirs


def _first_in(directory, names):
    for name in names:
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            return path
    return None


def _names():
    return ["%s-portals.conf" % d for d in desktops()] + ["portals.conf"]


def effective_config():
    """The portals.conf xdg-desktop-portal uses now (path), or None."""
    for directory in [user_dir()] + system_dirs():
        path = _first_in(directory, _names())
        if path:
            return path
    return None


def portal_installed():
    """Our backend is installed (the .portal file xdg-desktop-portal looks for)."""
    return any(os.path.isfile(os.path.join(d, "portals", PORTAL_NAME + ".portal"))
               for d in ("/usr/share/xdg-desktop-portal", "/usr/local/share/xdg-desktop-portal"))


def xdp_available():
    return any(os.path.exists(p) for p in (
        "/usr/libexec/xdg-desktop-portal", "/usr/lib/xdg-desktop-portal",
        "/usr/lib/x86_64-linux-gnu/xdg-desktop-portal",
        "/usr/lib/systemd/user/xdg-desktop-portal.service"))


# -- portals.conf editing (line based, keeps comments and everything else) -----------------

def get_value(text, key=KEY):
    section = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
        elif section == "preferred" and "=" in s and not s.startswith("#"):
            k, v = s.split("=", 1)
            if k.strip() == key:
                return v.strip()
    return None


def set_value(text, value, key=KEY):
    """text with key=value in [preferred] (replacing any existing value)."""
    lines = text.splitlines()
    out, section, done, pref_at = [], None, False, None
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if section == "preferred" and not done:
                out.insert(pref_at, "%s=%s" % (key, value))
                done = True
            section = s[1:-1].strip()
            out.append(line)
            if section == "preferred":
                pref_at = len(out)
            continue
        if section == "preferred" and "=" in s and not s.startswith("#") and \
                s.split("=", 1)[0].strip() == key:
            if not done:
                out.append("%s=%s" % (key, value))
                done = True
            continue
        out.append(line)
        if section == "preferred" and s:
            pref_at = len(out)
    if not done:
        if pref_at is None:
            if out and out[-1].strip():
                out.append("")
            out.append("[preferred]")
            pref_at = len(out)
        out.insert(pref_at, "%s=%s" % (key, value))
    return "\n".join(out) + "\n"


def remove_value(text, key=KEY):
    out, section = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
        elif section == "preferred" and "=" in s and not s.startswith("#") and \
                s.split("=", 1)[0].strip() == key:
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def is_enabled():
    path = effective_config()
    if not path:
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            value = get_value(fh.read())
    except OSError:
        return False
    return bool(value) and value.split(";")[0].strip() == PORTAL_NAME


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".caracal-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def chooser_value(text):
    """'caracal' followed by what was used before, so xdg-desktop-portal falls back to the
    desktop's own dialog if Caracal is ever uninstalled."""
    rest = get_value(text) or get_value(text, "default") or ""
    fall = [p.strip() for p in rest.split(";") if p.strip() and p.strip() != PORTAL_NAME]
    return ";".join([PORTAL_NAME] + fall)


def enable():
    """Route the portal's file chooser to Caracal. Returns the file changed."""
    current = _first_in(user_dir(), _names())
    if current:
        text = _read(current)
        prev = get_value(text)
        value = chooser_value(text)
        if prev and prev.split(";")[0].strip() != PORTAL_NAME:
            text = remove_value(text)
            text = text.rstrip("\n") + "\n%s%s=%s\n" % (PREV_MARK, KEY, prev)
        _write(current, set_value(text, value))
        return current
    seed = effective_config()
    name = ("%s-portals.conf" % desktops()[0]) if desktops() else "portals.conf"
    try:
        body = _read(seed) if seed else "[preferred]\ndefault=*\n"
    except OSError:
        body = "[preferred]\ndefault=*\n"
    path = os.path.join(user_dir(), name)
    _write(path, CREATED_MARK + "\n" + set_value(body, chooser_value(body)))
    return path


def disable():
    """Undo enable(). Returns the file changed or removed, or None."""
    path = _first_in(user_dir(), _names())
    if not path:
        return None
    text = _read(path)
    if text.startswith(CREATED_MARK):
        os.remove(path)
        return path
    prev = None
    kept = []
    for line in text.splitlines():
        if line.startswith(PREV_MARK + KEY + "="):
            prev = line.split("=", 1)[1]
            continue
        kept.append(line)
    text = "\n".join(kept) + "\n"
    value = get_value(text)
    if value and value.split(";")[0].strip() == PORTAL_NAME:
        text = set_value(text, prev) if prev else remove_value(text)
    _write(path, text)
    return path


def restart_portal():
    """Make xdg-desktop-portal re-read its config (it reads it only at start)."""
    if not shutil.which("systemctl"):
        return False
    try:
        r = subprocess.run(["systemctl", "--user", "try-restart", "xdg-desktop-portal.service"],
                           capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


# -- on by default --------------------------------------------------------------------

DEFAULTS_KEY = "filechooser/defaults_applied"


def apply_defaults(settings):
    """Once per user: turn both switches on (Caracal is meant to replace the file explorer,
    dialogs included). Turning them off in Preferences afterwards sticks. Returns True if
    anything changed. Blocking (restarts the portal): run it off the UI thread."""
    if settings.value(DEFAULTS_KEY, False) in (True, "true", "1"):
        return False
    if not (portal_installed() and xdp_available()):
        return False          # try again on a later start (e.g. portal installed later)
    settings.setValue(DEFAULTS_KEY, True)
    changed = False
    if not is_enabled():
        enable()
        restart_portal()
        changed = True
    if not other_apps_enabled():
        set_other_apps(True)
        changed = True
    return changed


# -- other apps (environment variables, next login) ---------------------------------------

def env_vars():
    """The variables the 'other apps' switch sets on this desktop."""
    out = {"GTK_USE_PORTAL": "1"}
    if is_kde():
        out["PLASMA_INTEGRATION_USE_PORTAL"] = "1"
    elif not os.environ.get("QT_QPA_PLATFORMTHEME") or \
            os.environ.get("QT_QPA_PLATFORMTHEME") == "xdgdesktopportal":
        out["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
    return out


def _env_paths():
    return (os.path.join(config_home(), "environment.d", ENV_NAME),
            os.path.join(config_home(), "plasma-workspace", "env", PLASMA_ENV_NAME))


def other_apps_enabled():
    return any(os.path.isfile(p) for p in _env_paths())


def set_other_apps(on):
    conf, plasma = _env_paths()
    if not on:
        for p in (conf, plasma):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        return
    vars_ = env_vars()
    head = "# Written by Caracal: other apps use Caracal's Open/Save dialogs.\n" \
           "# Turn off in Caracal (Preferences) or delete this file, then log out and in.\n"
    _write(conf, head + "".join("%s=%s\n" % kv for kv in sorted(vars_.items())))
    if is_kde():
        _write(plasma, "#!/bin/sh\n" + head +
               "".join("export %s=%s\n" % kv for kv in sorted(vars_.items())))
        os.chmod(plasma, 0o755)
