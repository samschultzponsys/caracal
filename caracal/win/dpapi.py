# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows Data Protection API (CryptProtectData / CryptUnprotectData) through ctypes.

Data protected here can only be read back by the same Windows account (on this PC, or on
another one when the account roams). Caracal uses it for the search index key, the way
Linux keeps that key in the desktop keyring. No Qt imports; importable on Linux (then
available() is False)."""

import ctypes
import sys

WINDOWS = sys.platform == "win32"
CRYPTPROTECT_UI_FORBIDDEN = 0x01
ENTROPY = b"Caracal search index key v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _take(blob):
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob.pbData)


def available():
    return WINDOWS


def protect(data, entropy=ENTROPY):
    """Encrypt bytes for the current Windows account. Raises OSError."""
    if not WINDOWS:
        raise OSError("DPAPI needs Windows")
    src, _k1 = _blob(data)
    ent, _k2 = _blob(entropy)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(src), ctypes.c_wchar_p("Caracal"), ctypes.byref(ent), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    return _take(out)


def unprotect(data, entropy=ENTROPY):
    """Decrypt bytes protected by protect() for this account. Raises OSError."""
    if not WINDOWS:
        raise OSError("DPAPI needs Windows")
    src, _k1 = _blob(data)
    ent, _k2 = _blob(entropy)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(src), None, ctypes.byref(ent), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    return _take(out)
