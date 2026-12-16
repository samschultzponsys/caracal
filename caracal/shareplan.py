# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Give access to…: which protocol suits the computers that will open a shared folder, what
is shared already (SMB and NFS), and a look at the local network for who's there. No Qt."""

import json
import os
import shutil
import socket
import subprocess

SMB_CONF = "/etc/samba/caracal-shares.conf"
EXPORTS_FILE = "/etc/exports.d/caracal.exports"

OSES = (("windows", "Windows PCs"), ("mac", "Macs"), ("linux", "Linux computers"),
        ("phone", "Phones and tablets"))


def recommend(oses):
    """("smb" | "nfs" | "both", why) for the set of systems that will open the folder.

    NFS is the native, fastest choice between Linux computers; Windows, Macs and phones all
    speak SMB out of the box (NFS on them is an extra, fiddly install), and SMB is the only
    one of the two with passwords."""
    oses = set(oses or ())
    others = oses - {"linux"}
    if not oses or oses == {"linux"}:
        return "nfs", ("Linux computers open NFS shares natively, and it's the fastest "
                       "between them.")
    if "linux" in oses:
        return "both", ("NFS for the Linux computers (fastest), SMB for %s."
                        % _names(others))
    text = _names(others)
    return "smb", "%s open SMB shares without installing anything." % (text[:1].upper() + text[1:])


IN_TEXT = {"windows": "Windows PCs", "mac": "Macs", "linux": "Linux computers",
           "phone": "phones"}


def _names(keys):
    names = [IN_TEXT[k] for k, _ in OSES if k in keys]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def protocols(choice):
    return {"smb": ["smb"], "nfs": ["nfs"], "both": ["smb", "nfs"]}[choice]


# -- what's shared ----------------------------------------------------------------------

def smb_shares(path=SMB_CONF):
    """{name: folder} of folders shared over SMB with Give access to (world-readable file)."""
    out, cur = {}, None
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    cur = line[1:-1]
                elif cur and line.startswith("path = "):
                    out[cur] = line[7:]
    except OSError:
        pass
    return out


def nfs_shares(path=EXPORTS_FILE):
    """{name: {"path", "access", "clients"}} shared over NFS (the helper's exports file)."""
    out, meta = {}, None
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("# caracal-share "):
                    try:
                        meta = json.loads(line[len("# caracal-share "):])
                    except ValueError:
                        meta = None
                elif line.startswith('"') and isinstance(meta, dict) and meta.get("name"):
                    out[meta["name"]] = {"path": line[1:].split('"', 1)[0],
                                         "access": meta.get("access", "read"),
                                         "clients": list(meta.get("clients") or [])}
                    meta = None
    except OSError:
        pass
    return out


def shared(folder, smb=None, nfs=None):
    """(name, ["smb", "nfs"], nfs_entry) for a folder, or (None, [], None)."""
    real = os.path.realpath(folder)
    smb = smb_shares() if smb is None else smb
    nfs = nfs_shares() if nfs is None else nfs
    name, protos, entry = None, [], None
    for n, p in smb.items():
        if p == real:
            name, protos = n, ["smb"]
            break
    for n, e in nfs.items():
        if e["path"] == real:
            name = name or n
            protos.append("nfs")
            entry = e
            break
    return name, protos, entry


# -- who's on the network -----------------------------------------------------------------

APPLE_TYPES = ("_companion-link._tcp", "_airplay._tcp", "_raop._tcp")
LINUX_TYPES = ("_workstation._tcp", "_sftp-ssh._tcp")


def parse_browse(text, own=""):
    """{os: set(host)} from `avahi-browse -ptr` lines of the service types we ask for.
    _device-info's model= (Mac…, iMac, MacBook…) marks Macs; iPhones/iPads mark phones."""
    found = {k: set() for k, _ in OSES}
    for line in text.splitlines():
        parts = line.split(";")
        if len(parts) < 9 or parts[0] != "=":
            continue
        stype, host = parts[4], parts[6].rstrip(".")
        txt = parts[9] if len(parts) > 9 else ""
        short = host.split(".")[0].lower()
        if own and short == own.lower():
            continue
        if stype == "_device-info._tcp":
            low = txt.lower()
            if "model=mac" in low or "model=imac" in low:
                found["mac"].add(short)
            elif "model=iphone" in low or "model=ipad" in low:
                found["phone"].add(short)
        elif stype in APPLE_TYPES:
            name = parts[3].lower()
            if "iphone" in name or "ipad" in name:
                found["phone"].add(short)
            elif short not in found["phone"]:
                found["mac"].add(short)
        elif stype in LINUX_TYPES:
            found["linux"].add(short)
    found["mac"] -= found["phone"]
    found["linux"] -= found["mac"]
    return found


def detect(timeout=4):
    """Look around the local network: {os: sorted hosts}. Windows via WS-Discovery; Macs,
    iPhones and Linux via mDNS. Android phones don't announce themselves, so they're never
    found — the person ticks them."""
    own = socket.gethostname().split(".")[0]
    found = {k: set() for k, _ in OSES}
    if shutil.which("avahi-browse"):
        out = ""
        for stype in ("_device-info._tcp",) + APPLE_TYPES + LINUX_TYPES:
            try:
                out += subprocess.run(["avahi-browse", "-ptr", stype], capture_output=True,
                                      text=True, timeout=timeout).stdout
            except (OSError, subprocess.SubprocessError):
                pass
        for k, hosts in parse_browse(out, own).items():
            found[k] |= hosts
    try:
        from caracal import discovery
        known = set().union(*found.values())
        for srv in discovery.discover_wsd(timeout=min(3.0, timeout)):
            short = srv.host.split(".")[0].lower()
            if short != own.lower() and short not in known:
                found["windows"].add(short)
    except Exception:
        pass
    return {k: sorted(v) for k, v in found.items()}


def sftp_available():
    """True when this computer runs an SSH server, so Macs and Linux can also use sftp://."""
    for unit in ("sshd.service", "ssh.service"):
        try:
            if subprocess.run(["systemctl", "is-active", "--quiet", unit],
                              timeout=5).returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False
