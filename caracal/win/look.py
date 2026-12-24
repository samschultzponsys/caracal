# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal for Windows looks like Windows by default:

- files, folders, drives and special places (This PC, Network, Recycle Bin, Documents…)
  get the icons File Explorer shows, straight from the Windows shell (by extension, so
  a network folder is never touched);
- the Type column says what File Explorer says ("Text Document");
- command icons Qt has no Windows icon for are drawn from Windows' own icon font
  (Segoe Fluent Icons; Segoe MDL2 Assets on Windows 10), in the current text colour;
- QIcon.fromTheme() falls back to all of the above, so every icon the shared Linux code
  asks for by its freedesktop name gets a Windows icon;
- the accent colour is the Windows accent colour unless one was picked;
- small fixes for Qt's Windows 11 style (selection bars repeated in the folder tree).

An icon pack picked in Preferences → Appearance, and icons in the theme folder, still win.
Everything here is Windows-only; on other systems the functions return None."""

import ctypes
import os
import sys

WINDOWS = sys.platform == "win32"
if WINDOWS:
    from ctypes import wintypes

FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_NORMAL = 0x80
SHGFI_PIDL = 0x8
SHGFI_USEFILEATTRIBUTES = 0x10
SHGFI_TYPENAME = 0x400
SHGFI_SYSICONINDEX = 0x4000
SHGSI_SYSICONINDEX = 0x4000
SHIL_LARGE, SHIL_SMALL, SHIL_EXTRALARGE, SHIL_JUMBO = 0, 1, 2, 4
ILD_TRANSPARENT = 0x1
DEFAULT_ACCENT = "#0067C0"

# Windows shell places by CSIDL
CSIDL = {"documents": 0x05, "recent": 0x08, "trash": 0x0A, "music": 0x0D, "videos": 0x0E,
         "desktop": 0x10, "this-pc": 0x11, "network": 0x12, "pictures": 0x27, "profile": 0x28}
# stock shell icons (SHSTOCKICONID)
SIID = {"file": 0, "folder": 3, "removable": 7, "fixed": 8, "netdrive": 9, "netdrive-off": 10,
        "cd": 11, "server": 15, "trash-full": 32}

# freedesktop icon name -> where Windows keeps that icon
SHELL_NAMES = {
    "folder": ("stock", "folder"), "inode-directory": ("stock", "folder"),
    "folder-open": ("stock", "folder"),
    "user-home": ("csidl", "profile"),
    "computer": ("csidl", "this-pc"), "computer-laptop": ("csidl", "this-pc"),
    "user-desktop": ("csidl", "desktop"), "desktop": ("csidl", "desktop"),
    "folder-documents": ("csidl", "documents"), "folder-pictures": ("csidl", "pictures"),
    "folder-images": ("csidl", "pictures"), "folder-music": ("csidl", "music"),
    "folder-videos": ("csidl", "videos"), "folder-download": ("downloads", ""),
    "folder-downloads": ("downloads", ""), "folder-recent": ("csidl", "recent"),
    "network-workgroup": ("csidl", "network"), "folder-network": ("csidl", "network"),
    "network": ("csidl", "network"), "user-trash": ("csidl", "trash"),
    "user-trash-full": ("stock", "trash-full"), "trash-empty": ("csidl", "trash"),
    "drive-harddisk": ("stock", "fixed"), "drive-harddisk-system": ("sysdrive", ""),
    "drive-removable-media": ("stock", "removable"),
    "drive-removable-media-usb": ("stock", "removable"), "media-removable": ("stock", "removable"),
    "drive-optical": ("stock", "cd"), "media-optical": ("stock", "cd"),
    "drive-network": ("stock", "netdrive"), "folder-remote": ("stock", "netdrive"),
    "folder-remote-symbolic": ("stock", "netdrive"), "network-server": ("stock", "server"),
    "text-x-generic": ("ext", ""), "unknown": ("ext", ""),
    "application-octet-stream": ("ext", ""), "empty": ("ext", ""),
    "explorer": ("exe", "explorer.exe"), "file-explorer": ("exe", "explorer.exe"),
    "file-manager": ("exe", "explorer.exe"), "system-file-manager": ("exe", "explorer.exe"),
    "org.kde.dolphin": ("exe", "explorer.exe"),
}
MIME_PREFIXES = ("text-", "image-", "audio-", "video-", "application-", "font-", "model-")

# Segoe Fluent Icons / Segoe MDL2 Assets code points, for names Qt doesn't draw itself
GLYPHS = {
    "application-menu": 0xE700, "open-menu": 0xE700, "view-more-horizontal": 0xE712,
    "view-more": 0xE712, "bookmark-new": 0xE734, "bookmarks": 0xE8A4, "starred": 0xE735,
    "emblem-favorite": 0xE734, "configure": 0xE713, "preferences-system": 0xE713,
    "preferences-other": 0xE713, "edit-entry": 0xE8AC, "edit-rename": 0xE8AC,
    "emblem-pin": 0xE718, "pin": 0xE718, "pin-symbolic": 0xE718, "view-pin": 0xE718,
    "view-pin-symbolic": 0xE718, "window-pin": 0xE718, "network-connect": 0xE8CE,
    "network-disconnect": 0xE8CD, "tab-new": 0xE710, "tag": 0xE8EC, "tag-symbolic": 0xE8EC,
    "view-grid": 0xE8A9, "view-list-details": 0xE8FD, "view-list-icons": 0xECA5,
    "view-preview": 0xE8FF, "view-reveal-symbolic": 0xE890, "view-visible": 0xE890,
    "view-sort": 0xE8CB, "view-sort-ascending": 0xE8CB, "view-sort-descending": 0xE8CB,
    "view-split-left-right": 0xE89A, "appointment-recent": 0xE81C,
    "document-open-recent": 0xE81C, "go-home": 0xE80F,
    "preferences-desktop-theme": 0xE790, "preferences-desktop-notification": 0xEA8F,
    "preferences-desktop-keyboard-shortcuts": 0xE765, "document-save": 0xE74E,
    "edit-find": 0xE721, "view-refresh": 0xE72C, "system-search": 0xE721,
    "document-print": 0xE749,
}

_installed = False
_icons = {}
_types = {}
_lists = {}
_engines = []          # Python icon engines must outlive the icons that use them
_drive_types = {}
_glyph_font = None


# --------------------------------------------------------------------------
# Win32 plumbing
# --------------------------------------------------------------------------

if WINDOWS:
    class _SHFILEINFOW(ctypes.Structure):
        _fields_ = [("hIcon", wintypes.HANDLE), ("iIcon", ctypes.c_int),
                    ("dwAttributes", wintypes.DWORD), ("szDisplayName", wintypes.WCHAR * 260),
                    ("szTypeName", wintypes.WCHAR * 80)]

    class _SHSTOCKICONINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
                    ("iSysImageIndex", ctypes.c_int), ("iIcon", ctypes.c_int),
                    ("szPath", wintypes.WCHAR * 260)]

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class _ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                    ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
                    ("hbmColor", wintypes.HBITMAP)]

    class _BITMAP(ctypes.Structure):
        _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG),
                    ("bmHeight", wintypes.LONG), ("bmWidthBytes", wintypes.LONG),
                    ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
                    ("bmBits", ctypes.c_void_p)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    _shell32 = ctypes.windll.shell32
    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32
    _ole32 = ctypes.windll.ole32
    _shell32.SHGetFileInfoW.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(_SHFILEINFOW), ctypes.c_uint, ctypes.c_uint]
    _shell32.SHGetFileInfoW.restype = ctypes.c_size_t
    _shell32.SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(_GUID),
                                        ctypes.POINTER(ctypes.c_void_p)]
    _shell32.SHGetImageList.restype = ctypes.c_long
    _shell32.SHGetStockIconInfo.argtypes = [ctypes.c_int, ctypes.c_uint,
                                            ctypes.POINTER(_SHSTOCKICONINFO)]
    _shell32.SHGetStockIconInfo.restype = ctypes.c_long
    _shell32.SHGetSpecialFolderLocation.argtypes = [wintypes.HWND, ctypes.c_int,
                                                    ctypes.POINTER(ctypes.c_void_p)]
    _shell32.SHGetSpecialFolderLocation.restype = ctypes.c_long
    _ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    _user32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ICONINFO)]
    _user32.DestroyIcon.argtypes = [wintypes.HANDLE]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    _gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, ctypes.c_uint, ctypes.c_uint,
                                 ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    _gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    _ole32.IIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_GUID)]


def _guid(text):
    g = _GUID()
    _ole32.IIDFromString(text, ctypes.byref(g))
    return g


def _image_list(kind):
    if kind not in _lists:
        ptr = ctypes.c_void_p()
        iid = _guid("{46EB5926-582E-4017-9FDF-E8998DAA0950}")      # IImageList
        hr = _shell32.SHGetImageList(kind, ctypes.byref(iid), ctypes.byref(ptr))
        _lists[kind] = ptr.value if hr == 0 and ptr.value else None
    return _lists[kind]


def _list_icon(kind, index):
    """HICON of one image from a system image list (IImageList::GetIcon), or None."""
    lst = _image_list(kind)
    if not lst:
        return None
    vtbl = ctypes.cast(lst, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_icon = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint,
                                  ctypes.POINTER(wintypes.HANDLE))(vtbl[10])
    h = wintypes.HANDLE()
    if get_icon(lst, index, ILD_TRANSPARENT, ctypes.byref(h)) != 0 or not h.value:
        return None
    return h.value


def _dib_bits(hbm, width, height):
    bmi = _BITMAPINFOHEADER(40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(width * height * 4)
    hdc = _user32.GetDC(None)
    try:
        _gdi32.GetDIBits(hdc, hbm, 0, height, buf, ctypes.byref(bmi), 0)
    finally:
        _user32.ReleaseDC(None, hdc)
    return bytearray(buf.raw)


def _hicon_image(hicon):
    """A QImage of an HICON, with its transparency (alpha, or the mask of old icons)."""
    from PySide6.QtGui import QImage
    info = _ICONINFO()
    if not _user32.GetIconInfo(hicon, ctypes.byref(info)):
        return None
    try:
        if not info.hbmColor:
            return None
        bm = _BITMAP()
        _gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm))
        w, h = bm.bmWidth, bm.bmHeight
        if w <= 0 or h <= 0:
            return None
        color = _dib_bits(info.hbmColor, w, h)
        if not any(color[3::4]):                     # no alpha channel: use the mask
            mask = _dib_bits(info.hbmMask, w, h)
            color[3::4] = bytes(0 if m else 255 for m in mask[0::4])
        return QImage(bytes(color), w, h, w * 4, QImage.Format_ARGB32).copy()
    finally:
        if info.hbmColor:
            _gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            _gdi32.DeleteObject(info.hbmMask)


def _content_size(img):
    """Width of the visible part of an image (jumbo icons of old types are a small icon
    in the corner of a 256 px square)."""
    from PySide6.QtGui import QImage
    a = img.convertToFormat(QImage.Format_Alpha8)
    w, h = a.width(), a.height()
    raw = bytes(a.constBits())[: a.bytesPerLine() * h]
    right = 0
    for y in range(0, h, 4):
        row = raw[y * a.bytesPerLine(): y * a.bytesPerLine() + w].rstrip(b"\x00")
        right = max(right, len(row))
    return right


def _index_icon(index):
    """QIcon for an index in the system image lists (16, 32, 48 and 256 px)."""
    key = ("i", index)
    if key in _icons:
        return _icons[key]
    from PySide6.QtGui import QIcon, QPixmap
    icon = QIcon()
    for kind in (SHIL_SMALL, SHIL_LARGE, SHIL_EXTRALARGE, SHIL_JUMBO):
        h = _list_icon(kind, index)
        if not h:
            continue
        try:
            img = _hicon_image(h)
        finally:
            _user32.DestroyIcon(h)
        if img is None or img.isNull():
            continue
        if kind == SHIL_JUMBO and _content_size(img) <= 64:
            continue
        icon.addPixmap(QPixmap.fromImage(img))
    icon = icon if not icon.isNull() else None
    _icons[key] = icon
    return icon


def _info(target, attrs, flags):
    sfi = _SHFILEINFOW()
    if isinstance(target, str):
        arg = ctypes.c_wchar_p(target)
        ptr = ctypes.cast(arg, ctypes.c_void_p)
    else:
        arg, ptr = None, target
    ok = _shell32.SHGetFileInfoW(ptr, attrs, ctypes.byref(sfi), ctypes.sizeof(sfi), flags)
    del arg
    return sfi if ok else None


# --------------------------------------------------------------------------
# icons
# --------------------------------------------------------------------------

def ext_icon(ext):
    """File Explorer's icon for a file type (never reads the disk). ext without the dot."""
    if not WINDOWS:
        return None
    key = ("ext", ext.lower())
    if key not in _icons:
        sfi = _info("file." + ext if ext else "file", FILE_ATTRIBUTE_NORMAL,
                    SHGFI_SYSICONINDEX | SHGFI_USEFILEATTRIBUTES)
        _icons[key] = _index_icon(sfi.iIcon) if sfi else None
    return _icons[key]


def folder_icon():
    if not WINDOWS:
        return None
    key = ("folder",)
    if key not in _icons:
        sfi = _info("folder", FILE_ATTRIBUTE_DIRECTORY, SHGFI_SYSICONINDEX | SHGFI_USEFILEATTRIBUTES)
        _icons[key] = _index_icon(sfi.iIcon) if sfi else None
    return _icons[key]


def path_icon(path):
    """The icon of one real file or folder (its own icon: programs, shortcuts, special
    folders, drives). Reads the disk: only for local paths."""
    if not WINDOWS:
        return None
    key = ("path", os.path.normcase(path))
    if key not in _icons:
        sfi = _info(os.path.normpath(path), 0, SHGFI_SYSICONINDEX)
        _icons[key] = _index_icon(sfi.iIcon) if sfi else None
        if len(_icons) > 5000:
            _icons.clear()
    return _icons[key]


def stock_icon(name):
    if not WINDOWS or name not in SIID:
        return None
    key = ("stock", name)
    if key not in _icons:
        info = _SHSTOCKICONINFO()
        info.cbSize = ctypes.sizeof(info)
        ok = _shell32.SHGetStockIconInfo(SIID[name], SHGSI_SYSICONINDEX, ctypes.byref(info)) == 0
        _icons[key] = _index_icon(info.iSysImageIndex) if ok else None
    return _icons[key]


def place_icon(name):
    """This PC, Network, Recycle Bin, Documents, … as File Explorer shows them."""
    if not WINDOWS or name not in CSIDL:
        return None
    key = ("csidl", name)
    if key not in _icons:
        pidl = ctypes.c_void_p()
        icon = None
        if _shell32.SHGetSpecialFolderLocation(None, CSIDL[name], ctypes.byref(pidl)) == 0:
            try:
                sfi = _info(pidl, 0, SHGFI_SYSICONINDEX | SHGFI_PIDL)
                icon = _index_icon(sfi.iIcon) if sfi else None
            finally:
                _ole32.CoTaskMemFree(pidl)
        _icons[key] = icon
    return _icons[key]


KNOWN_NAMES = ("desktop", "documents", "downloads", "music", "pictures", "videos", "favorites",
               "links", "contacts", "saved games", "searches", "3d objects", "onedrive")
OWN_ICON_EXTS = (".exe", ".lnk", ".ico", ".url", ".appref-ms", ".msc", ".cpl", ".scr")


def known_folder_icon(path):
    """The special icon of the user's own folders (Desktop, Documents, Downloads, …) when
    `path` is one of them, else None. Cheap: compares names only."""
    if not WINDOWS:
        return None
    home = os.path.expanduser("~")
    norm = os.path.normcase(os.path.normpath(path))
    if os.path.normcase(os.path.dirname(norm)) != os.path.normcase(home) and \
            norm != os.path.normcase(home):
        return None
    if os.path.basename(norm) in KNOWN_NAMES or norm == os.path.normcase(home):
        return path_icon(path)
    return None


def own_icon(path):
    """Per-file icons File Explorer shows for programs, shortcuts and icon files, on local
    drives only (a network folder is never read just to draw icons)."""
    if not WINDOWS:
        return None
    ext = os.path.splitext(path)[1].lower()
    if ext not in OWN_ICON_EXTS:
        return None
    if not _local(path):
        return None
    return path_icon(path)


# -- per-file icons without blocking the window ------------------------------------------
# SHGetFileInfo on a program, shortcut or icon file opens the file (and Windows Defender
# usually scans it; a shortcut to a share that's gone waits for the network). A Downloads
# folder full of installers took about a minute on the window's thread (8.0). So a folder
# view asks own_icon_target() what to look up, shows the plain type icon, and looks the
# real one up on a worker thread (own_icon_index), then stores it (store_own_icon).

_MISSING = object()
_com_threads = set()


def own_icon_target(path, is_dir):
    """The path whose own icon a folder view should show for this item, or None (cheap:
    no disk access, except a cached drive type)."""
    if not WINDOWS:
        return None
    if is_dir:
        home = os.path.expanduser("~")
        norm = os.path.normcase(os.path.normpath(path))
        if norm == os.path.normcase(home):
            return path
        if os.path.normcase(os.path.dirname(norm)) != os.path.normcase(home):
            return None
        return path if os.path.basename(norm) in KNOWN_NAMES else None
    ext = os.path.splitext(path)[1].lower()
    if ext not in OWN_ICON_EXTS:
        return None
    try:
        return path if _local(path) else None
    except Exception:
        return None


def own_icon_cached(path):
    """(True, icon or None) when the icon of `path` was looked up already, else (False, None)."""
    icon = _icons.get(("path", os.path.normcase(path)), _MISSING)
    return (False, None) if icon is _MISSING else (True, icon)


def own_icon_index(path):
    """On a worker thread: the system image list index of `path`'s icon, or None."""
    import threading
    tid = threading.get_ident()
    if tid not in _com_threads:
        _com_threads.add(tid)
        try:
            _ole32.CoInitializeEx(None, 0x2)      # apartment threaded, as the docs ask
        except Exception:
            pass
    sfi = _info(os.path.normpath(path), 0, SHGFI_SYSICONINDEX)
    return sfi.iIcon if sfi else None


def store_own_icon(path, index):
    """On the window's thread: turn the looked-up index into the cached icon."""
    key = ("path", os.path.normcase(path))
    if len(_icons) > 5000:
        _icons.clear()
    _icons[key] = _index_icon(index) if index is not None else None
    return _icons[key]


def _local(path):
    p = os.path.normpath(path)
    if p.startswith("\\\\"):
        return False
    root = p[:3]
    if root not in _drive_types:
        _drive_types[root] = ctypes.windll.kernel32.GetDriveTypeW(root)
    return _drive_types[root] in (2, 3, 6)        # removable, fixed, RAM disk


def _sysdrive_icon():
    return path_icon((os.environ.get("SystemDrive") or "C:") + "\\")


def _exe_icon(exe):
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    p = os.path.join(windir, exe)
    return path_icon(p) if os.path.isfile(p) else None


def _mime_icon(name):
    from PySide6.QtCore import QMimeDatabase
    mt = QMimeDatabase().mimeTypeForName(name.replace("-", "/", 1))
    if not mt.isValid():
        return None
    suffix = mt.preferredSuffix()
    return ext_icon(suffix) if suffix else None


def shell_icon(name):
    """A Windows icon for a freedesktop icon name, or None."""
    if not WINDOWS:
        return None
    where = SHELL_NAMES.get(name)
    if where is None:
        if name.startswith(MIME_PREFIXES):
            return _mime_icon(name)
        return None
    kind, arg = where
    if kind == "stock":
        return stock_icon(arg)
    if kind == "csidl":
        return place_icon(arg)
    if kind == "ext":
        return ext_icon(arg)
    if kind == "downloads":
        p = os.path.join(os.path.expanduser("~"), "Downloads")
        return path_icon(p) if os.path.isdir(p) else stock_icon("folder")
    if kind == "sysdrive":
        return _sysdrive_icon()
    if kind == "exe":
        return _exe_icon(arg)
    return None


def glyph_font():
    global _glyph_font
    if _glyph_font is None:
        from PySide6.QtGui import QFontDatabase
        fams = set(QFontDatabase.families())
        _glyph_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _glyph_font


def glyph_icon(code):
    """An icon drawn from Windows' icon font in the current text colour (light and dark)."""
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QFont, QIcon, QIconEngine, QPainter, QPalette, QPixmap
    from PySide6.QtWidgets import QApplication
    if not glyph_font():
        return None

    class Glyph(QIconEngine):
        def __init__(self, ch):
            super().__init__()
            self.ch = ch

        def paint(self, painter, rect, mode, state):
            pal = QApplication.palette()
            if mode == QIcon.Disabled:
                color = pal.color(QPalette.Disabled, QPalette.WindowText)
            elif mode == QIcon.Selected:
                color = pal.color(QPalette.HighlightedText)
            else:
                color = pal.color(QPalette.Active, QPalette.WindowText)
            f = QFont(glyph_font())
            f.setPixelSize(max(8, int(min(rect.width(), rect.height()) * 0.8)))
            painter.save()
            painter.setRenderHint(QPainter.TextAntialiasing)
            painter.setFont(f)
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignCenter, self.ch)
            painter.restore()

        def pixmap(self, size, mode, state):
            pm = QPixmap(size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            self.paint(p, QRect(QPoint(0, 0), size), mode, state)
            p.end()
            return pm

        def clone(self):
            e = Glyph(self.ch)
            _engines.append(e)
            return e

    engine = Glyph(chr(code))
    _engines.append(engine)
    return QIcon(engine)


def command_icon(name):
    code = GLYPHS.get(name)
    if code is None:
        return None
    key = ("glyph", code)
    if key not in _icons:
        _icons[key] = glyph_icon(code)
    return _icons[key]


def windows_icons_on():
    """Windows icons are used unless an icon pack was picked in Preferences."""
    from PySide6.QtGui import QIcon
    return WINDOWS and not QIcon.themeName()


# --------------------------------------------------------------------------
# type names and accent
# --------------------------------------------------------------------------

def type_name(ext):
    """File Explorer's Type column for an extension (without the dot)."""
    if not WINDOWS:
        return None
    ext = ext.lower()
    if ext not in _types:
        sfi = _info("file." + ext if ext else "file", FILE_ATTRIBUTE_NORMAL,
                    SHGFI_TYPENAME | SHGFI_USEFILEATTRIBUTES)
        _types[ext] = sfi.szTypeName if sfi and sfi.szTypeName else None
    return _types[ext]


def accent():
    """The Windows accent colour (#RRGGBB), or None."""
    if not WINDOWS:
        return None
    from PySide6.QtGui import QGuiApplication, QPalette
    role = getattr(QPalette, "Accent", None)
    if role is None or QGuiApplication.instance() is None:
        return None
    c = QGuiApplication.palette().color(role)
    return c.name() if c.isValid() else None


# --------------------------------------------------------------------------
# install
# --------------------------------------------------------------------------

def install():
    """Route QIcon.fromTheme through Windows' icons and patch the Windows 11 style. Once."""
    global _installed
    if not WINDOWS or _installed:
        return
    _installed = True
    from PySide6.QtGui import QIcon
    original = QIcon.fromTheme

    def from_theme(name, fallback=None):
        if isinstance(name, str) and windows_icons_on():
            icon = shell_icon(name)
            if icon is not None:
                return icon
        icon = original(name) if fallback is None else original(name, fallback)
        if isinstance(name, str) and icon.isNull() and windows_icons_on():
            glyph = command_icon(name)
            if glyph is not None:
                return glyph
        return icon
    QIcon.fromTheme = staticmethod(from_theme)


def fix_tree(view):
    """Qt's Windows 11 style draws the selected row's accent bar once per indent level
    (|  |  | before a nested folder). Draw the branch area without the selection state."""
    if not WINDOWS:
        return
    from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleOptionViewItem
    # the view's own style() is the style-sheet wrapper by now: ask the application's
    if QApplication.style().name().lower() != "windows11":
        return

    class TreeStyle(QProxyStyle):
        # Windows 11 draws the accent bar in PE_PanelItemViewRow, which QTreeView paints
        # once per indent level: keep only the leftmost one, like File Explorer.
        def drawPrimitive(self, el, opt, painter, widget=None):
            if el == QStyle.PE_PanelItemViewRow and opt.state & QStyle.State_Selected and \
                    opt.rect.left() > 0:
                o = QStyleOptionViewItem(opt)
                o.state = o.state & ~QStyle.State_Selected
                return super().drawPrimitive(el, o, painter, widget)
            return super().drawPrimitive(el, opt, painter, widget)
    from PySide6.QtWidgets import QStyleFactory
    style = TreeStyle(QStyleFactory.create("windows11"))
    style.setParent(view)
    view.setStyle(style)
