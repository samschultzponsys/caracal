# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Drive letters, volume names, free space and the user's known folders, from the Win32
API through ctypes. No Qt imports. Importable on Linux (functions then return nothing),
so shared code and tests can import it."""

import ctypes
import os
import string
import sys
import uuid

WINDOWS = sys.platform == "win32"

DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR, DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM, \
    DRIVE_RAMDISK = range(7)

# Known folder ids (KNOWNFOLDERID)
FOLDERS = {
    "DESKTOP": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "DOWNLOAD": "{374DE290-123F-4565-9164-39C4925E467B}",
    "DOCUMENTS": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "PICTURES": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "MUSIC": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "VIDEOS": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "TEMPLATES": "{A63293E8-664E-48DB-A079-DF759E0509F7}",
}


def _k32():
    return ctypes.windll.kernel32


def letters():
    """Drive roots in use: ["C:\\", "D:\\", …]."""
    if not WINDOWS:
        return []
    mask = _k32().GetLogicalDrives()
    return ["%s:\\" % c for i, c in enumerate(string.ascii_uppercase) if mask & (1 << i)]


def drive_type(root):
    if not WINDOWS:
        return DRIVE_UNKNOWN
    return _k32().GetDriveTypeW(ctypes.c_wchar_p(root))


def volume_info(root):
    """(label, filesystem name) of a drive, ("", "") when it can't be read (empty DVD
    drive, disconnected network drive)."""
    if not WINDOWS:
        return "", ""
    label = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    serial, maxlen, flags = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
    k = _k32()
    old = k.SetErrorMode(1)          # SEM_FAILCRITICALERRORS: no "insert a disk" dialog
    try:
        ok = k.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 261, ctypes.byref(serial),
                                     ctypes.byref(maxlen), ctypes.byref(flags), fs, 261)
    finally:
        k.SetErrorMode(old)
    return (label.value, fs.value) if ok else ("", "")


FS_KIND = {DRIVE_REMOTE: "cifs", DRIVE_CDROM: "iso9660", DRIVE_REMOVABLE: "vfat",
           DRIVE_RAMDISK: "tmpfs"}


def mount_table():
    """[(root, fstype)] in the shape fsinfo.mounts() gives on Linux: network drive letters
    say "cifs" (fsinfo treats them as remote), local ones their filesystem. Never touches
    the network (GetDriveType reads the drive table only)."""
    out = []
    for root in letters():
        t = drive_type(root)
        out.append((root, FS_KIND.get(t, "ntfs")))
    return out


def local_volumes():
    """[(root, label, removable, total, free)] for This PC (network drives excluded: they
    are listed as Caracal drives)."""
    import shutil
    out = []
    for root in letters():
        t = drive_type(root)
        if t in (DRIVE_REMOTE, DRIVE_NO_ROOT_DIR, DRIVE_UNKNOWN):
            continue
        label, _fs = volume_info(root)
        if t == DRIVE_CDROM and not _fs:
            label = label or "DVD Drive"
            total = free = 0
        else:
            try:
                total, _used, free = shutil.disk_usage(root)
            except OSError:
                total = free = 0
        default = "Local Disk" if t == DRIVE_FIXED else ("USB Drive" if t == DRIVE_REMOVABLE
                                                         else "Drive")
        out.append((root, "%s (%s)" % (label or default, root[:2]),
                    t in (DRIVE_REMOVABLE, DRIVE_CDROM), total, free))
    return out


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        u = uuid.UUID(text)
        self.Data1, self.Data2, self.Data3 = u.fields[0], u.fields[1], u.fields[2]
        for i, b in enumerate(u.bytes[8:]):
            self.Data4[i] = b


def known_folder(key):
    """The real path of a known folder (Documents may be redirected to OneDrive or D:),
    or None."""
    if not WINDOWS or key not in FOLDERS:
        return None
    path = ctypes.c_wchar_p()
    guid = _GUID(FOLDERS[key])
    shell32 = ctypes.windll.shell32
    if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) != 0:
        return None
    try:
        return path.value
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path)


def user_dirs():
    """{XDG key: path} for the folders Explorer shows under This PC."""
    out = {}
    for key in FOLDERS:
        p = known_folder(key)
        if p and os.path.isdir(p):
            out[key] = p
    return out
