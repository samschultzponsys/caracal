# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows shell integration: Recycle Bin, Open with, eject, terminals, start at login,
and opening folders in Caracal instead of File Explorer. Everything is per user (HKCU):
no administrator rights, and turning a switch off puts back exactly what was there.
No Qt imports."""

import os
import shutil
import subprocess
import sys

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import winreg
else:                       # importable on Linux for tests (registry calls are then no-ops)
    winreg = None

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Caracal"
VERB = "caracal"
# Folder-opening verbs Caracal takes over (Directory = folders, Drive = C:\ etc.)
FOLDER_CLASSES = ("Directory", "Drive")
# Win+E and the File Explorer taskbar button open "This PC" through this verb
WIN_E_KEY = r"Software\Classes\CLSID\{52205fd8-5dfb-447d-801a-d0b52f2e83e1}\shell\opennewwindow"


def exe_command():
    """How to start this copy of Caracal: the installed Caracal.exe, or python + the
    package when run from source."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "caracal.win"]


def _quoted(args):
    return " ".join('"%s"' % a for a in args)


def _popen(args, **kw):
    kw.setdefault("creationflags", CREATE_NO_WINDOW)
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True, **kw)


# --------------------------------------------------------------------------
# shell actions
# --------------------------------------------------------------------------

def open_recycle_bin():
    _popen(["explorer.exe", "shell:RecycleBinFolder"], creationflags=0)


def open_with_dialog(path, hwnd=0):
    """Windows' own "How do you want to open this file?" chooser, with Always / Just once."""
    from caracal.win import assoc
    try:
        if assoc.open_with_dialog(path, hwnd):
            return
    except (OSError, AttributeError):
        pass
    _popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", os.path.normpath(path)], creationflags=0)


def show_in_file_explorer(path):
    _popen(["explorer.exe", "/select,", os.path.normpath(path)], creationflags=0)


def eject(root):
    """Eject a USB drive or disc like File Explorer's Eject (the shell's own verb)."""
    drive = os.path.normpath(root)[:2]
    script = ("(New-Object -ComObject Shell.Application).Namespace(17).ParseName('%s')"
              ".InvokeVerb('Eject')" % drive.replace("'", ""))
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW)


def open_terminal(path, custom=""):
    """Windows Terminal if installed, else PowerShell, in `path`."""
    if custom:
        _popen([custom], cwd=path, creationflags=0)
        return
    wt = shutil.which("wt.exe") or shutil.which("wt")
    if wt:
        _popen([wt, "-d", path], creationflags=0)
        return
    _popen(["powershell.exe", "-NoExit"], cwd=path, creationflags=0x00000010)  # new console


# --------------------------------------------------------------------------
# registry helpers (HKCU only)
# --------------------------------------------------------------------------

def _get(path, name=""):
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _set(path, name, value):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def _delete_value(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def _delete_tree(path):
    """Delete an HKCU key and everything below it (missing is fine)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(path + "\\" + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# start at login
# --------------------------------------------------------------------------

def autostart_enabled():
    return bool(_get(RUN_KEY, RUN_NAME))


def set_autostart(on):
    if winreg is None:
        return
    if on:
        _set(RUN_KEY, RUN_NAME, _quoted(exe_command()) + " --tray")
    else:
        _delete_value(RUN_KEY, RUN_NAME)


# --------------------------------------------------------------------------
# open folders in Caracal (instead of File Explorer)
# --------------------------------------------------------------------------

def folders_enabled():
    return _get(r"Software\Classes\Directory\shell") == VERB


def set_folders(on, win_e=True):
    """Make double-clicked folders, drives and (optionally) Win+E open Caracal. Folders
    Windows draws itself (Control Panel, Recycle Bin, Open/Save dialogs) still use File
    Explorer. Off removes only what Caracal added."""
    if winreg is None:
        return
    cmd = _quoted(exe_command()) + ' "%V"'
    for cls in FOLDER_CLASSES:
        base = r"Software\Classes\%s\shell" % cls
        if on:
            _set(base + "\\" + VERB, "", "Open in Caracal")
            _set(base + "\\" + VERB, "Icon", exe_command()[0] + ",0")
            _set(base + "\\" + VERB + r"\command", "", cmd)
            _set(base, "", VERB)                 # the default verb: double-click opens it
        else:
            if _get(base) == VERB:
                _delete_value(base, "")
            _delete_tree(base + "\\" + VERB)
    if on and win_e:
        _set(WIN_E_KEY + r"\command", "", _quoted(exe_command()))
        _set(WIN_E_KEY + r"\command", "DelegateExecute", "")
    else:
        _delete_tree(WIN_E_KEY)


def win_e_enabled():
    return _get(WIN_E_KEY + r"\command") is not None


def refresh_registrations():
    """After an update or a move: point every switch that's on at this copy of Caracal."""
    if winreg is None:
        return
    if autostart_enabled():
        set_autostart(True)
    if folders_enabled():
        set_folders(True, win_e=win_e_enabled())
    from caracal.win import assoc
    if assoc.notepad_registered():
        assoc.register_notepad()
