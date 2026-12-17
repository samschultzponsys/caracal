# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Drag files out of Caracal the way File Explorer does: the Windows shell builds the
drag data for the selected items (file list, shell items, file names, preferred effect…)
and runs the drag with its own drag image. Every program that takes files from File
Explorer (mail, chat, browsers, Office, other file managers, the desktop) takes them from
Caracal too. Qt's own drag offered a URL and plain text next to the file list, which some
programs treated as a link or as text.

drag(paths, hwnd) returns "copy", "move", "link", "" (cancelled) or None (couldn't start:
the caller falls back to Qt's drag). No Qt imports."""

import ctypes
import os
import sys

WINDOWS = sys.platform == "win32"
if WINDOWS:
    from ctypes import wintypes

DROPEFFECT_COPY, DROPEFFECT_MOVE, DROPEFFECT_LINK = 1, 2, 4
DRAGDROP_S_DROP = 0x00040100


if WINDOWS:
    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    _shell32 = ctypes.windll.shell32
    _ole32 = ctypes.windll.ole32
    _shell32.SHParseDisplayName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p,
                                            ctypes.POINTER(ctypes.c_void_p), ctypes.c_ulong,
                                            ctypes.POINTER(ctypes.c_ulong)]
    _shell32.SHParseDisplayName.restype = ctypes.c_long
    _shell32.SHCreateShellItemArrayFromIDLists.argtypes = [
        ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)]
    _shell32.SHCreateShellItemArrayFromIDLists.restype = ctypes.c_long
    _shell32.SHDoDragDrop.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    _shell32.SHDoDragDrop.restype = ctypes.c_long
    _ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    _ole32.IIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_GUID)]


def _guid(text):
    g = _GUID()
    _ole32.IIDFromString(text, ctypes.byref(g))
    return g


def _method(obj, index, *argtypes):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(obj):
    if obj:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
            ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(obj)


def data_object(paths):
    """The shell's IDataObject for these files (caller releases it), or None."""
    pidls = []
    items = ctypes.c_void_p()
    try:
        for p in paths:
            pidl = ctypes.c_void_p()
            if _shell32.SHParseDisplayName(os.path.normpath(p), None, ctypes.byref(pidl), 0,
                                           None) != 0 or not pidl.value:
                return None
            pidls.append(pidl.value)
        arr = (ctypes.c_void_p * len(pidls))(*pidls)
        if _shell32.SHCreateShellItemArrayFromIDLists(len(pidls), arr, ctypes.byref(items)) != 0:
            return None
        bhid = _guid("{B8C0BD9F-ED24-455C-83E6-D5390C4FE8C4}")        # BHID_DataObject
        iid = _guid("{0000010e-0000-0000-C000-000000000046}")         # IID_IDataObject
        obj = ctypes.c_void_p()
        bind = _method(items, 3, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID),
                       ctypes.POINTER(ctypes.c_void_p))               # IShellItemArray::BindToHandler
        if bind(items, None, ctypes.byref(bhid), ctypes.byref(iid), ctypes.byref(obj)) != 0:
            return None
        return obj.value
    finally:
        _release(items.value)
        for pidl in pidls:
            _ole32.CoTaskMemFree(pidl)


def drag(paths, hwnd=0, allow_move=True):
    if not WINDOWS or not paths:
        return None
    try:
        obj = data_object(paths)
    except (OSError, ValueError):
        return None
    if not obj:
        return None
    try:
        effects = DROPEFFECT_COPY | DROPEFFECT_LINK | (DROPEFFECT_MOVE if allow_move else 0)
        done = wintypes.DWORD(0)
        hr = _shell32.SHDoDragDrop(hwnd or None, obj, None, effects, ctypes.byref(done))
    finally:
        _release(obj)
    if hr & 0xFFFFFFFF != DRAGDROP_S_DROP:
        return ""
    if done.value & DROPEFFECT_MOVE:
        return "move"
    if done.value & DROPEFFECT_COPY:
        return "copy"
    return "link" if done.value & DROPEFFECT_LINK else ""
