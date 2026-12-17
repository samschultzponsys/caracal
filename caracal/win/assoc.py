# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows file associations, the way File Explorer uses them:

- handlers(path): the apps Windows offers for a file (its "Open with" list), the
  default app first;
- Handler.launch(paths): open files with one of them (through the shell, so Store apps,
  DDE apps and "Applications\\x.exe" entries all work);
- open_with_dialog(path): Windows' own "How do you want to open this file?" with
  **Always** / **Just once** (the old rundll32 chooser only offered "Just once" on
  Windows 11);
- register_notepad(): put Caracal Notepad in the Open with lists and in Settings →
  Default apps for text files (Windows doesn't let apps make themselves the default; the
  person picks it there or with "Always").

Per user (HKCU) only. No Qt imports; importable on Linux (everything returns nothing)."""

import ctypes
import os
import sys
from dataclasses import dataclass

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import winreg
    from ctypes import wintypes
else:
    winreg = None

FILE_EXTS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
NOTEPAD_PROGID = "Caracal.Notepad"
NOTEPAD_NAME = "Caracal Notepad"
CAPABILITIES = r"Software\Caracal\Capabilities"
TEXT_EXTS = (".txt", ".log", ".json", ".jsonc", ".yaml", ".yml", ".toml", ".md", ".markdown",
             ".xml", ".ini", ".cfg", ".conf", ".csv", ".tsv", ".env", ".properties")

ASSOCF_OPEN_BYEXENAME = 0x2
ASSOCF_NOTRUNCATE = 0x20
ASSOCF_REMAPRUNDLL = 0x80
ASSOCF_INIT_IGNOREUNKNOWN = 0x400
ASSOCSTR_COMMAND = 1
ASSOCSTR_EXECUTABLE = 2
ASSOCSTR_FRIENDLYAPPNAME = 4
OAIF_ALLOW_REGISTRATION = 0x1      # shows "Always" (the "Always use this app" choice)
OAIF_REGISTER_EXT = 0x2
OAIF_EXEC = 0x4
SEE_MASK_CLASSNAME = 0x1
SEE_MASK_NOASYNC = 0x100
SHCNE_ASSOCCHANGED = 0x08000000


@dataclass
class Handler:
    cls: str            # ProgID, or Applications\<exe>
    name: str
    exe: str = ""       # program file, when Windows knows it (for its icon)
    default: bool = False

    def launch(self, paths):
        for p in paths:
            shell_open(p, cls=self.cls)


# --------------------------------------------------------------------------
# registry and shell helpers
# --------------------------------------------------------------------------

def _key(root, path):
    try:
        return winreg.OpenKey(root, path)
    except OSError:
        return None


def _query(root, path, name=""):
    if winreg is None:
        return None
    k = _key(root, path)
    if k is None:
        return None
    try:
        with k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _value_names(root, path):
    out = []
    k = _key(root, path) if winreg else None
    if k is None:
        return out
    with k:
        i = 0
        while True:
            try:
                out.append(winreg.EnumValue(k, i)[0])
            except OSError:
                break
            i += 1
    return [n for n in out if n]


def _subkeys(root, path):
    out = []
    k = _key(root, path) if winreg else None
    if k is None:
        return out
    with k:
        i = 0
        while True:
            try:
                out.append(winreg.EnumKey(k, i))
            except OSError:
                break
            i += 1
    return out


def _assoc(assoc, what, flags=0, verb=None):
    if not WINDOWS:
        return ""
    fn = ctypes.windll.shlwapi.AssocQueryStringW
    fn.argtypes = [ctypes.c_uint, ctypes.c_uint, wintypes.LPCWSTR, wintypes.LPCWSTR,
                   wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    n = wintypes.DWORD(1024)
    buf = ctypes.create_unicode_buffer(n.value)
    hr = fn(flags | ASSOCF_NOTRUNCATE | ASSOCF_INIT_IGNOREUNKNOWN | ASSOCF_REMAPRUNDLL,
            what, assoc, verb, buf, ctypes.byref(n))
    return buf.value if hr == 0 else ""


def _indirect(text):
    """Resolve "@{Package?ms-resource://…}" / "@dll,-123" names (Store apps, system apps)."""
    if not WINDOWS or not text or not text.startswith("@"):
        return text or ""
    buf = ctypes.create_unicode_buffer(512)
    if ctypes.windll.shlwapi.SHLoadIndirectString(text, buf, 512, None) == 0:
        return buf.value
    return ""


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("fMask", ctypes.c_ulong),
                ("hwnd", ctypes.c_void_p), ("lpVerb", ctypes.c_wchar_p),
                ("lpFile", ctypes.c_wchar_p), ("lpParameters", ctypes.c_wchar_p),
                ("lpDirectory", ctypes.c_wchar_p), ("nShow", ctypes.c_int),
                ("hInstApp", ctypes.c_void_p), ("lpIDList", ctypes.c_void_p),
                ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
                ("dwHotKey", ctypes.c_uint32), ("hIcon", ctypes.c_void_p),
                ("hProcess", ctypes.c_void_p)]


class _OPENASINFO(ctypes.Structure):
    _fields_ = [("pcszFile", ctypes.c_wchar_p), ("pcszClass", ctypes.c_wchar_p),
                ("oaifInFlags", ctypes.c_int)]


def shell_open(path, cls=None, verb=None, hwnd=0):
    """Open a file like double-clicking it in File Explorer, optionally with the app of
    a given ProgID. Raises OSError if Windows refuses."""
    if not WINDOWS:
        raise OSError("Windows only")
    info = _SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOASYNC | (SEE_MASK_CLASSNAME if cls else 0)
    info.hwnd = hwnd or None
    info.lpVerb = verb
    info.lpFile = os.path.normpath(path)
    info.lpDirectory = os.path.dirname(os.path.normpath(path)) or None
    info.nShow = 1
    info.lpClass = cls
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError()


def open_with_dialog(path, hwnd=0):
    """Windows' "How do you want to open this file?" with Always / Just once. False if it
    couldn't be shown (the caller can fall back)."""
    if not WINDOWS:
        return False
    info = _OPENASINFO(os.path.normpath(path), None,
                       OAIF_ALLOW_REGISTRATION | OAIF_REGISTER_EXT | OAIF_EXEC)
    fn = ctypes.windll.shell32.SHOpenWithDialog
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(_OPENASINFO)]
    fn.restype = ctypes.c_long
    hr = fn(hwnd or None, ctypes.byref(info))
    # S_OK, or "cancelled" (the person closed it): both mean the dialog was shown
    return hr == 0 or (hr & 0xFFFFFFFF) == 0x800704C7


def assoc_changed():
    if WINDOWS:
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, 0, None, None)


# --------------------------------------------------------------------------
# which apps open a file
# --------------------------------------------------------------------------

def _ext(path):
    return os.path.splitext(path)[1].lower()


def default_class(ext):
    """The ProgID Windows uses for an extension: the person's choice, else the system's."""
    if winreg is None or not ext:
        return ""
    return (_query(winreg.HKEY_CURRENT_USER, FILE_EXTS + "\\" + ext + r"\UserChoice", "ProgId")
            or _query(winreg.HKEY_CLASSES_ROOT, ext) or "")


def _handler(cls):
    hkcr = winreg.HKEY_CLASSES_ROOT
    k = _key(hkcr, cls)
    if k is None:
        return None
    k.Close()
    if _query(hkcr, cls, "NoOpenWith") is not None:
        return None
    is_app = cls.lower().startswith("applications\\")
    exe = _assoc(cls, ASSOCSTR_EXECUTABLE)
    if is_app and not exe:
        exe = _assoc(cls.split("\\", 1)[1], ASSOCSTR_EXECUTABLE, ASSOCF_OPEN_BYEXENAME)
    name = (_indirect(_query(hkcr, cls + r"\Application", "ApplicationName") or "")
            or _indirect(_query(hkcr, cls + r"\shell\open", "FriendlyAppName") or "")
            or _assoc(cls, ASSOCSTR_FRIENDLYAPPNAME))
    if is_app and not name:
        name = _assoc(cls.split("\\", 1)[1], ASSOCSTR_FRIENDLYAPPNAME, ASSOCF_OPEN_BYEXENAME)
    if not name and exe:
        name = os.path.splitext(os.path.basename(exe))[0]
    if not name or not (exe or _assoc(cls, ASSOCSTR_COMMAND) or _subkeys(hkcr, cls + r"\shell")):
        return None
    return Handler(cls, name, exe)


def handlers(path):
    """The apps Windows offers in "Open with" for this file, the default one first."""
    if winreg is None:
        return []
    ext = _ext(path)
    if not ext:
        return []
    hkcr, hkcu = winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER
    classes = []

    def add(c):
        if c and c.lower() not in (x.lower() for x in classes):
            classes.append(c)
    default = default_class(ext)
    add(default)
    for c in _value_names(hkcu, FILE_EXTS + "\\" + ext + r"\OpenWithProgids") + \
            _value_names(hkcr, ext + r"\OpenWithProgids"):
        add(c)
    mru = _query(hkcu, FILE_EXTS + "\\" + ext + r"\OpenWithList", "MRUList") or ""
    for letter in mru:
        exe = _query(hkcu, FILE_EXTS + "\\" + ext + r"\OpenWithList", letter)
        if exe:
            add("Applications\\" + exe)
    for exe in _subkeys(hkcr, ext + r"\OpenWithList"):
        add("Applications\\" + exe)
    perceived = _query(hkcr, ext, "PerceivedType")
    if perceived:
        for exe in _subkeys(hkcr, r"SystemFileAssociations\%s\OpenWithList" % perceived):
            add("Applications\\" + exe)
    out, names = [], set()
    for c in classes:
        try:
            h = _handler(c)
        except OSError:
            h = None
        if h is None or h.name.lower() in names:
            continue
        h.default = c == default
        names.add(h.name.lower())
        out.append(h)
    return out


def default_app_name(path):
    h = next((h for h in handlers(path) if h.default), None)
    return h.name if h else ""


# --------------------------------------------------------------------------
# Caracal Notepad as an app for text files
# --------------------------------------------------------------------------

def _hkcu_set(path, name, value):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def notepad_registered():
    return winreg is not None and \
        _query(winreg.HKEY_CURRENT_USER, r"Software\Classes\%s\shell\open\command" % NOTEPAD_PROGID) \
        is not None


def register_notepad():
    """Offer Caracal Notepad for text files: in every file's Open with list and in
    Settings → Default apps → Caracal. It doesn't take over any type by itself."""
    if winreg is None:
        return
    from caracal.win import shell
    exe = shell.exe_command()
    base = "Software\\Classes\\" + NOTEPAD_PROGID
    _hkcu_set(base, "", "Text document")
    _hkcu_set(base + r"\DefaultIcon", "", exe[0] + ",0")
    _hkcu_set(base + r"\Application", "ApplicationName", NOTEPAD_NAME)
    _hkcu_set(base + r"\shell\open", "FriendlyAppName", NOTEPAD_NAME)
    _hkcu_set(base + r"\shell\open\command", "", shell._quoted(exe) + ' --edit "%1"')
    _hkcu_set(CAPABILITIES, "ApplicationName", "Caracal")
    _hkcu_set(CAPABILITIES, "ApplicationDescription",
              "File manager with instant search, and Caracal Notepad for text files")
    for ext in TEXT_EXTS:
        _hkcu_set(r"Software\Classes\%s\OpenWithProgids" % ext, NOTEPAD_PROGID, "")
        _hkcu_set(CAPABILITIES + r"\FileAssociations", ext, NOTEPAD_PROGID)
    _hkcu_set(r"Software\RegisteredApplications", "Caracal", CAPABILITIES)
    assoc_changed()


def unregister_notepad():
    if winreg is None:
        return
    from caracal.win import shell
    for ext in TEXT_EXTS:
        shell._delete_value(r"Software\Classes\%s\OpenWithProgids" % ext, NOTEPAD_PROGID)
    shell._delete_tree("Software\\Classes\\" + NOTEPAD_PROGID)
    shell._delete_value(r"Software\RegisteredApplications", "Caracal")
    shell._delete_tree(r"Software\Caracal")
    assoc_changed()


def open_default_apps_settings():
    """Settings → Default apps, on Caracal's own page where Windows supports that."""
    if WINDOWS:
        os.startfile("ms-settings:defaultapps?registeredAppUser=Caracal")
