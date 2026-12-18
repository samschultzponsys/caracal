# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Run first, before anything else of Caracal's is imported.

The shared code keeps its files where the XDG base directories say (as on Linux). On
Windows those point into the user's profile: %LOCALAPPDATA%\\Caracal\\{config,data,cache,
state}. Settings themselves (QSettings) go to the registry: HKCU\\Software\\caracal."""

import os
import sys


def setup():
    if sys.platform != "win32":
        return
    # A windowed .exe has no console: print() and tracebacks must not crash it
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    hide_console_windows()
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"),
                        "Caracal")
    for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                     ("XDG_CACHE_HOME", "cache"), ("XDG_STATE_HOME", "state")):
        if not os.environ.get(var):
            os.environ[var] = os.path.join(base, sub)
            os.makedirs(os.environ[var], exist_ok=True)
    # Tools Caracal can use when installed (7-Zip for archives); they aren't on PATH by default
    extra = []
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            extra.append(os.path.join(pf, "7-Zip"))
    extra = [d for d in extra if os.path.isdir(d)]
    if extra:
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", "")] + extra)
    try:
        import ctypes
        # Our own taskbar group and icon, not python.exe's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Spazcat.Caracal")
    except Exception:
        pass


CREATE_NO_WINDOW = 0x08000000


def hide_console_windows():
    """Command-line tools Caracal runs in the background (ffmpeg and ffprobe for thumbnails
    and previews, 7-Zip, PowerShell, net use…) flashed a black console window each time:
    a windowed program's console children get a console of their own. Every subprocess now
    starts without one, unless the caller chose its own creationflags (opening a terminal
    passes creationflags=0 and still shows its window). QProcess already does this."""
    import subprocess
    if getattr(subprocess.Popen, "_caracal_no_window", False):
        return
    original = subprocess.Popen.__init__

    def __init__(self, *args, **kwargs):
        if "creationflags" not in kwargs and len(args) < 14:
            kwargs["creationflags"] = CREATE_NO_WINDOW
        original(self, *args, **kwargs)
    subprocess.Popen.__init__ = __init__
    subprocess.Popen._caracal_no_window = True
