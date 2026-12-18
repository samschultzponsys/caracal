# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Notepad's own taskbar button: Notepad windows live in Caracal's process, so by default the
taskbar groups them with Explorer. Each Notepad window is given Notepad's identity as it's
first shown:

- Wayland (KDE, GNOME): the xdg app_id, which Qt takes from QGuiApplication.desktopFileName()
  when the window's shell surface is made. It's switched to com.spazcat.Caracal.Notepad for
  that moment, and back.
- X11: WM_CLASS "caracal-notepad" (set with Xlib before the window is mapped) plus
  _KDE_NET_WM_DESKTOP_FILE (Qt sets that from desktopFileName as the window is created).
  com.spazcat.Caracal.Notepad.desktop says StartupWMClass=caracal-notepad.
- Windows: the window's AppUserModelID "Spazcat.Caracal.Notepad" (the Start menu shortcut
  carries the same one, so a pinned Notepad collects its windows).

Preferences → Features → Notepad → "Notepad gets its own taskbar button"."""

import sys

from PySide6.QtGui import QGuiApplication

APP_ID = "com.spazcat.Caracal.Notepad"
WM_CLASS = ("caracal-notepad", "caracal-notepad")
WIN_ID = "Spazcat.Caracal.Notepad"
FEATURE = "features/notepad_own_taskbar"


def enabled():
    from caracal import features
    return features.on(FEATURE)


def show_as_notepad(window, show):
    """Call show() (the real QWidget.setVisible(True)) with Notepad's identity in place."""
    if not enabled():
        show()
        return
    platform = QGuiApplication.platformName()
    old = QGuiApplication.desktopFileName()
    QGuiApplication.setDesktopFileName(APP_ID)
    try:
        wid = int(window.winId())             # the native window exists from here
        if platform == "xcb":
            _x11_class(wid)
        show()
    finally:
        QGuiApplication.setDesktopFileName(old)
    if sys.platform == "win32":
        _windows_id(wid)


def _x11_class(wid):
    try:
        import ctypes
        import ctypes.util
        lib = ctypes.util.find_library("X11")
        if not lib:
            return
        x = ctypes.CDLL(lib)

        class XClassHint(ctypes.Structure):
            _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XSetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XClassHint)]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = x.XOpenDisplay(None)
        if not dpy:
            return
        hint = XClassHint(WM_CLASS[0].encode(), WM_CLASS[1].encode())
        x.XSetClassHint(dpy, wid, ctypes.byref(hint))
        x.XFlush(dpy)
        x.XCloseDisplay(dpy)
    except Exception:  # noqa: BLE001 - grouping is cosmetic, never fail a window over it
        pass


def _windows_id(hwnd):
    """IPropertyStore on the window: PKEY_AppUserModel_ID = Notepad's id."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                        ("d", ctypes.c_ubyte * 8)]

        def guid(a, b, c, d):
            return GUID(a, b, c, (ctypes.c_ubyte * 8)(*d))

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort),
                        ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                        ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]
        iid = guid(0x886D8EEB, 0x8CF2, 0x4446, (0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
        key = PROPERTYKEY(guid(0x9F4C2855, 0x9F79, 0x4B39,
                               (0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)), 5)
        store = ctypes.c_void_p()
        shell = ctypes.windll.shell32
        shell.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID),
                                                      ctypes.POINTER(ctypes.c_void_p)]
        if shell.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)) != 0 \
                or not store:
            return
        vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
                           ctypes.POINTER(ctypes.c_void_p))
        proto = ctypes.WINFUNCTYPE
        set_value = proto(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                          ctypes.POINTER(PROPVARIANT))(vtbl[6])
        commit = proto(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
        release = proto(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        value = PROPVARIANT(31, 0, 0, 0, WIN_ID, None)            # VT_LPWSTR
        set_value(store, ctypes.byref(key), ctypes.byref(value))
        commit(store)
        release(store)
    except Exception:  # noqa: BLE001
        pass
