# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows: the icon of Caracal's shortcuts (Start menu, desktop, pinned to the taskbar).

The taskbar shows a pinned app with its shortcut's icon, so changing only the window icon
left the pinned button showing Caracal's cat folder while it wasn't open. Preferences →
Appearance → App icon now also sets the IconLocation of those shortcuts (Caracal's own
ones only: target Caracal.exe, not Notepad's --edit shortcut). The installer recreates the
Start menu shortcut on every update, so this runs again after an update.
"""
import os
import subprocess
import sys

EXPLORER_ICON = (os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"), 0)


def _exe():
    return os.path.abspath(sys.executable if getattr(sys, "frozen", False)
                           else sys.argv[0] or "Caracal.exe")


def _ico_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Caracal", "app-icon.ico")


def icon_location(choice, icon=None):
    """(file, index) for IconLocation. Other choices are saved to an .ico file first."""
    if choice == "explorer":
        return EXPLORER_ICON
    if choice == "caracal" or icon is None or icon.isNull():
        return _exe(), 0
    p = _ico_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        img = icon.pixmap(256, 256).toImage()
        if img.isNull() or not img.save(p, "ICO"):
            return _exe(), 0
    except Exception:
        return _exe(), 0
    return p, 0


def shortcut_dirs():
    appdata = os.environ.get("APPDATA", "")
    home = os.path.expanduser("~")
    return [os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(appdata, r"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"),
            os.path.join(appdata, r"Microsoft\Internet Explorer\Quick Launch\User Pinned\StartMenu"),
            os.path.join(home, "Desktop"),
            os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")]


def script(location, dirs):
    """PowerShell that points Caracal's own shortcuts in `dirs` at `location`."""
    file, index = location
    q = lambda s: "'" + s.replace("'", "''") + "'"      # noqa: E731 - PowerShell quoting
    return "\n".join([
        "$ws = New-Object -ComObject WScript.Shell",
        "$icon = %s" % q("%s,%d" % (file, index)),
        "foreach ($d in @(%s)) {" % ", ".join(q(d) for d in dirs),
        "  if (-not (Test-Path -LiteralPath $d)) { continue }",
        "  Get-ChildItem -LiteralPath $d -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {",
        "    try {",
        "      $s = $ws.CreateShortcut($_.FullName)",
        "      if ($s.TargetPath -like '*\\Caracal.exe' -and $s.Arguments -notlike '*--edit*' "
        "-and $s.IconLocation -ne $icon) { $s.IconLocation = $icon; $s.Save() }",
        "    } catch {}",
        "  }",
        "}",
    ])


def sync(settings, choice, icon=None, custom_file=""):
    """On the window's thread: when the choice (or Caracal's exe, after an update) changed
    since the shortcuts were last set, set them again in the background. Nothing happens
    for people who never changed the icon."""
    if os.name != "nt":
        return False
    stored = str(settings.value("win/shortcut_icon", "") or "")
    sig = signature(choice, custom_file)
    if (choice == "caracal" and not stored) or stored == sig:
        return False
    loc = icon_location(choice, icon)          # Qt: here, not on the worker thread
    settings.setValue("win/shortcut_icon", "" if choice == "caracal" else sig)
    import threading
    threading.Thread(target=apply, args=(loc,), daemon=True).start()
    return True


def apply(loc):
    """Point the shortcuts at `loc` and tell Explorer (and the taskbar) to redraw."""
    if os.name != "nt":
        return False
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                        "Bypass", "-Command", script(loc, shortcut_dirs())],
                       capture_output=True, timeout=60, creationflags=0x08000000)
    except Exception:
        return False
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
        subprocess.Popen(["ie4uinit.exe", "-show"], creationflags=0x08000000)   # icon cache
    except Exception:
        pass
    return True


def signature(choice, custom_file=""):
    from caracal import __version__
    return "|".join((choice, custom_file or "", _exe(), __version__))
