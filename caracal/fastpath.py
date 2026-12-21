# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Spot a faster way to reach a share: many NAS boxes (TrueNAS, Synology, Unraid, QNAP)
export the same folder over both SMB and NFS, and NFS is usually quicker and lighter from
Linux. Probing is quiet and cached: a TCP check of port 2049, then `showmount -e`.
No Qt imports."""

import os
import shutil
import socket
import subprocess
import threading
import time

CACHE_FOR = 30 * 60
_cache = {}          # server -> (time, exports list or None)
_clients = {}        # server -> {export: "who may mount it" as showmount lists it}
_lock = threading.Lock()


def port_open(server, port=2049, timeout=1.5):
    try:
        with socket.create_connection((server, port), timeout=timeout):
            return True
    except OSError:
        return False


def nfs_exports(server, timeout=6):
    """Export paths the server offers over NFS, [] if it answers with none, or None if it
    doesn't offer NFS (or can't be asked). Cached for 30 minutes."""
    with _lock:
        hit = _cache.get(server)
        if hit and time.monotonic() - hit[0] < CACHE_FOR:
            return hit[1]
    result = None
    if port_open(server):
        result = []
        exe = shutil.which("showmount") or next(
            (p for p in ("/usr/sbin/showmount", "/sbin/showmount") if os.path.exists(p)), None)
        if exe:
            try:
                out = subprocess.run([exe, "-e", "--no-headers", server], capture_output=True,
                                     text=True, timeout=timeout).stdout
                rows = [line.split(None, 1) for line in out.splitlines() if line.strip()]
                result = [r[0] for r in rows]
                with _lock:
                    _clients[server] = {r[0]: (r[1] if len(r) > 1 else "") for r in rows}
            except (OSError, subprocess.SubprocessError):
                pass
    with _lock:
        _cache[server] = (time.monotonic(), result)
    return result


def match_export(share, exports):
    """The export that most likely is the same folder as SMB share `share`."""
    leaf = [p for p in share.replace("\\", "/").split("/") if p]
    if not leaf or not exports:
        return None
    want = leaf[-1].lower()
    exact = [e for e in exports if e.rstrip("/").rsplit("/", 1)[-1].lower() == want]
    if exact:
        return min(exact, key=len)
    loose = [e for e in exports if want in e.lower()]
    return min(loose, key=len) if len(loose) == 1 else None


def nfs_alternative(server, share):
    """{"export": path or None, "exports": [...], "allowed": True/False/None, "clients": str,
    "my_ip": str} if the server offers NFS, else None. "allowed" says whether the export's
    client list (from showmount) includes this computer: None when it can't tell."""
    exports = nfs_exports(server)
    if exports is None:
        return None
    export = match_export(share, exports)
    with _lock:
        clients = (_clients.get(server) or {}).get(export or "", "")
    me = my_address(server)
    return {"export": export, "exports": exports, "clients": clients, "my_ip": me,
            "allowed": allowed_here(clients, me) if export else None}


def my_address(server):
    """This computer's address as `server` sees it (the local end of a route to it)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect((server, 2049))         # UDP: nothing is sent
            return sk.getsockname()[0]
    except OSError:
        return ""


def allowed_here(clients, my_ip, hostnames=None):
    """Does an export's client list ("*", "10.0.1.0/24", "10.0.1.25", "pc.lan", "(everyone)",
    comma or space separated) include this computer? True / False, or None when it can't
    tell (empty list, netgroups, wildcard host names). NFS says nothing about read-only vs
    read-write here: that's in the server's rule."""
    import ipaddress
    items = [c.strip() for c in clients.replace(",", " ").split() if c.strip()]
    if not items:
        return None
    if hostnames is None:
        hostnames = {socket.gethostname().lower(), socket.getfqdn().lower()}
    unknown = False
    for c in items:
        c = c.split("(", 1)[0] if not c.startswith("(") else c
        if c in ("*", "(everyone)", "everyone"):
            return True
        try:
            if "/" in c:
                if my_ip and ipaddress.ip_address(my_ip) in ipaddress.ip_network(c, strict=False):
                    return True
                continue
            if ipaddress.ip_address(c) and c == my_ip:
                return True
            continue
        except ValueError:
            pass
        if c.lower() in hostnames:
            return True
        unknown = True                          # a host name pattern or a netgroup
    return None if unknown else False


def cached(server):
    with _lock:
        hit = _cache.get(server)
    return hit[1] if hit else None
