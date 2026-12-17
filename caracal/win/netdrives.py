# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Mapped network drives on Windows: what File Explorer's "Map network drive" makes.

Windows itself keeps the drives (HKCU\\Network\\<letter> for ones that reconnect at
sign-in) and the passwords (Credential Manager), so Caracal doesn't store either: it reads
the drive table, maps with WNetAddConnection2 and disconnects with WNetCancelConnection2,
exactly like File Explorer and `net use`. Drives mapped elsewhere show up too.

Kinds: SMB (built in), WebDAV (the WebClient service, built in), NFS (needs the optional
"Client for NFS" feature) and SFTP (needs SSHFS-Win). No Qt imports."""

import ctypes
import os
import re
import string
import subprocess
import sys

from caracal.model import Drive

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import winreg
    from ctypes import wintypes
else:
    winreg = None
    wintypes = None

RESOURCETYPE_DISK = 1
CONNECT_UPDATE_PROFILE = 0x1      # remember it: reconnect at sign-in
CONNECT_INTERACTIVE = 0x8
CONNECT_TEMPORARY = 0x4
NO_ERROR = 0
ERROR_NOT_CONNECTED = 2250
ERROR_CONNECTION_UNAVAIL = 1201
ERROR_MORE_DATA = 234
CREATE_NO_WINDOW = 0x08000000

ERRORS = {
    5: "Access is denied.",
    53: "The network path wasn't found. Check the server name and that it's switched on.",
    67: "The network name wasn't found. Check the share name.",
    85: "That drive letter is already in use.",
    86: "The password is wrong.",
    1203: "No network provider accepted the path. For NFS, turn on \"Client for NFS\" in "
          "Windows Features; for SFTP, install SSHFS-Win; for WebDAV, start the WebClient "
          "service.",
    1219: "Windows already has a connection to this server under a different user name. "
          "Disconnect the other drives on that server first, or use the same user.",
    1222: "The network isn't available.",
    1326: "The user name or password is wrong.",
    1244: "The server wants you to sign in.",
    2202: "The user name isn't valid.",
}


def error_text(code):
    if code in ERRORS:
        return ERRORS[code]
    try:
        return ctypes.FormatError(code).strip() if WINDOWS else "Error %d" % code
    except Exception:
        return "Error %d" % code


# --------------------------------------------------------------------------
# addresses
# --------------------------------------------------------------------------

def unc_for(kind, server, share, user=""):
    """The path Windows maps for each kind of location."""
    share = (share or "").strip("/\\").replace("/", "\\")
    if kind == "nfs":
        return "\\\\%s\\%s" % (server, share)
    if kind == "sftp":
        # SSHFS-Win: \\sshfs\user@host\path (sshfs.r for paths from /, sshfs for home)
        who = ("%s@" % user) if user else ""
        return "\\\\sshfs.r\\%s%s\\%s" % (who, server, share) if share else \
            "\\\\sshfs\\%s%s" % (who, server)
    if kind == "webdav":
        return "\\\\%s@SSL\\DavWWWRoot\\%s" % (server, share) if share else \
            "\\\\%s@SSL\\DavWWWRoot" % server
    return "\\\\%s\\%s" % (server, share)


_UNC = re.compile(r"^\\\\([^\\]+)\\(.+)$")


def parse_unc(remote):
    """(kind, server, share, user) from a mapped drive's remote path."""
    m = _UNC.match(remote or "")
    if not m:
        return "smb", "", remote or "", ""
    host, rest = m.group(1), m.group(2)
    low = host.lower()
    if low in ("sshfs", "sshfs.r", "sshfs.k", "sshfs.kr"):
        first, _, path = rest.partition("\\")
        user, _, server = first.rpartition("@")
        return "sftp", server, path, user
    if "@ssl" in low or rest.lower().startswith("davwwwroot"):
        server = host.split("@")[0]
        path = re.sub(r"^DavWWWRoot\\?", "", rest, flags=re.I)
        return "webdav", server, path, ""
    return "smb", host, rest, ""


def free_letters():
    """Letters not in use (and not remembered for a disconnected drive), Z first."""
    used = {r[0] for r in _live_letters()} | set(remembered())
    return [c for c in reversed(string.ascii_uppercase[3:]) if c not in used]


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------

def _live_letters():
    from caracal.win import volumes
    return [r for r in volumes.letters()]


def remote_of(letter):
    """(error code, remote path) of a drive letter (ERROR_CONNECTION_UNAVAIL = remembered
    but not connected right now)."""
    if not WINDOWS:
        return ERROR_NOT_CONNECTED, ""
    size = wintypes.DWORD(1024)
    buf = ctypes.create_unicode_buffer(size.value)
    code = ctypes.windll.mpr.WNetGetConnectionW("%s:" % letter, buf, ctypes.byref(size))
    return code, buf.value


def remembered():
    """{letter: {"remote", "user"}} for drives Windows reconnects at sign-in."""
    out = {}
    if winreg is None:
        return out
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Network") as k:
            i = 0
            while True:
                try:
                    letter = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(k, letter) as sub:
                        remote = winreg.QueryValueEx(sub, "RemotePath")[0]
                        try:
                            user = winreg.QueryValueEx(sub, "UserName")[0] or ""
                        except OSError:
                            user = ""
                    out[letter.upper()] = {"remote": remote, "user": user}
                except OSError:
                    continue
    except OSError:
        pass
    return out


def _names():
    """Caracal's own names for drives (letter -> name), kept with the app's settings."""
    from PySide6.QtCore import QSettings
    s = QSettings("caracal", "caracal")
    out = {}
    s.beginGroup("windrives")
    for k in s.childKeys():
        out[k.upper()] = str(s.value(k) or "")
    s.endGroup()
    return out


def set_name(letter, name):
    from PySide6.QtCore import QSettings
    s = QSettings("caracal", "caracal")
    if name:
        s.setValue("windrives/%s" % letter.upper(), name)
    else:
        s.remove("windrives/%s" % letter.upper())


def load_drives(names=None):
    """Every mapped network drive, connected or not, as Caracal Drive objects. The drive
    letter is the id; mount_point is "Z:\\"."""
    if not WINDOWS:
        return []
    from caracal.win import volumes
    names = _names() if names is None else names
    found = {}
    for root in volumes.letters():
        if volumes.drive_type(root) != volumes.DRIVE_REMOTE:
            continue
        letter = root[0]
        code, remote = remote_of(letter)
        state = "connected" if code == NO_ERROR else \
            ("disconnected" if code == ERROR_CONNECTION_UNAVAIL else "failed")
        found[letter] = (remote, "", state)
    for letter, info in remembered().items():
        if letter not in found:
            found[letter] = (info["remote"], info["user"], "disconnected")
        else:
            remote, _u, state = found[letter]
            found[letter] = (remote or info["remote"], info["user"], state)
    persistent = set(remembered())
    out = []
    for letter in sorted(found):
        remote, user, state = found[letter]
        kind, server, share, sftp_user = parse_unc(remote)
        label = names.get(letter) or "%s (%s)" % (share.split("\\")[-1] or server or remote,
                                                   "\\\\%s" % server if server else remote)
        spec = {"id": letter, "name": label, "type": kind, "server": server,
                "share": share, "mount_point": "%s:\\" % letter, "remote": remote,
                "username": user or sftp_user, "letter": letter}
        d = Drive(spec, mount_unit="", state=state, enabled=letter in persistent)
        out.append(d)
    return out


# --------------------------------------------------------------------------
# changing
# --------------------------------------------------------------------------

class _NETRESOURCE(ctypes.Structure):
    _fields_ = [("dwScope", ctypes.c_ulong), ("dwType", ctypes.c_ulong),
                ("dwDisplayType", ctypes.c_ulong), ("dwUsage", ctypes.c_ulong),
                ("lpLocalName", ctypes.c_wchar_p), ("lpRemoteName", ctypes.c_wchar_p),
                ("lpComment", ctypes.c_wchar_p), ("lpProvider", ctypes.c_wchar_p)]


def connect(letter, remote, user="", password="", persistent=True, save_password=True):
    """Map `letter` to `remote`. Raises OSError with a plain-words message."""
    if not WINDOWS:
        raise OSError("Mapping drives needs Windows.")
    if password and user and save_password:
        save_credential(remote, user, password)
    nr = _NETRESOURCE()
    nr.dwType = RESOURCETYPE_DISK
    nr.lpLocalName = "%s:" % letter if letter else None
    nr.lpRemoteName = remote
    flags = CONNECT_UPDATE_PROFILE if persistent else CONNECT_TEMPORARY
    code = ctypes.windll.mpr.WNetAddConnection2W(ctypes.byref(nr), password or None,
                                                 user or None, flags)
    if code != NO_ERROR:
        raise OSError(code, error_text(code))


def reconnect(drive, password=""):
    """Connect a remembered drive again (Windows normally does this on first access)."""
    connect(drive.spec["letter"], drive.spec["remote"], drive.spec.get("username", ""),
            password, persistent=drive.enabled, save_password=bool(password))


def disconnect(letter, forget=False, force=False):
    """Disconnect; forget=True also stops Windows reconnecting it at sign-in."""
    if not WINDOWS:
        return
    code = ctypes.windll.mpr.WNetCancelConnection2W("%s:" % letter,
                                                    CONNECT_UPDATE_PROFILE if forget else 0,
                                                    bool(force))
    if code not in (NO_ERROR, ERROR_NOT_CONNECTED):
        raise OSError(code, error_text(code))
    if forget and winreg is not None:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, "Network\\%s" % letter.upper())
        except OSError:
            pass


def _target(remote):
    """Credential Manager target for a remote path: the server name."""
    m = _UNC.match(remote or "")
    host = m.group(1) if m else remote
    return host.split("@")[0]


def save_credential(remote, user, password):
    """Store the sign-in in Windows Credential Manager (like "Remember my credentials")."""
    subprocess.run(["cmdkey", "/add:%s" % _target(remote), "/user:%s" % user,
                    "/pass:%s" % password], capture_output=True, timeout=30,
                   creationflags=CREATE_NO_WINDOW)


def forget_credential(remote):
    subprocess.run(["cmdkey", "/delete:%s" % _target(remote)], capture_output=True,
                   timeout=30, creationflags=CREATE_NO_WINDOW)


def nfs_available():
    return WINDOWS and os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                                   "System32", "nfsclnt.exe"))


def sshfs_available():
    pf = [os.environ.get("ProgramFiles", r"C:\Program Files"),
          os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    return WINDOWS and any(os.path.isdir(os.path.join(p, "SSHFS-Win")) for p in pf)
