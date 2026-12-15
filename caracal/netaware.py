# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Wake-on-LAN and network-aware drives (no Qt).

- wol_mac: a drive's server is woken (magic packet) before Caracal connects it.
- networks: a drive connects only while one of these Wi-Fi networks (SSID) or
  NetworkManager connections is active; elsewhere it is left alone instead of timing out."""

import re
import socket
import subprocess
import time

MAC_RE = re.compile(r"^([0-9a-f]{2})[:-]?([0-9a-f]{2})[:-]?([0-9a-f]{2})[:-]?"
                    r"([0-9a-f]{2})[:-]?([0-9a-f]{2})[:-]?([0-9a-f]{2})$", re.I)
NET_RE = re.compile(r"^[^\x00-\x1f]{1,64}$")


def normalize_mac(text):
    """"aa:bb:cc:dd:ee:ff", "" for empty, ValueError if it isn't a MAC address."""
    text = (text or "").strip()
    if not text:
        return ""
    m = MAC_RE.match(text)
    if not m:
        raise ValueError("“%s” isn't a network card address (like 00:11:32:ab:cd:ef)." % text)
    return ":".join(g.lower() for g in m.groups())


def normalize_networks(value):
    """A list of network names from a list or a comma/line separated string."""
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    out = []
    for n in value or []:
        n = str(n).strip()
        if n and NET_RE.match(n) and n not in out:
            out.append(n)
    return out[:20]


def magic_packet(mac):
    raw = bytes.fromhex(normalize_mac(mac).replace(":", ""))
    return b"\xff" * 6 + raw * 16


def wake(mac, host=None):
    """Send the magic packet to the local broadcast address (and the host itself, which
    works across some routers). Returns True if it was sent."""
    pkt = magic_packet(mac)
    sent = False
    targets = [("255.255.255.255", 9), ("255.255.255.255", 7)]
    if host:
        try:
            targets.append((socket.gethostbyname(host), 9))
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for t in targets:
            try:
                s.sendto(pkt, t)
                sent = True
            except OSError:
                continue
    return sent


def reachable(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wake_and_wait(mac, host, port, timeout=90, should_stop=lambda: False):
    """Wake host and wait until port answers. True when it's up."""
    if reachable(host, port):
        return True
    wake(mac, host)
    end = time.monotonic() + timeout
    last = time.monotonic()
    while time.monotonic() < end and not should_stop():
        if reachable(host, port, 2):
            return True
        if time.monotonic() - last > 15:        # a second packet, in case the first got lost
            wake(mac, host)
            last = time.monotonic()
        time.sleep(1)
    return False


def active_networks():
    """Names of the active Wi-Fi networks (SSIDs) and NetworkManager connections, or None
    when NetworkManager can't be asked (then nothing is held back)."""
    names = set()
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    for line in out.stdout.splitlines():
        name = line.rsplit(":", 1)[0].replace("\\:", ":")
        if name and name != "lo":
            names.add(name)
    try:
        wifi = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"],
                              capture_output=True, text=True, timeout=5).stdout
        for line in wifi.splitlines():
            active, _, ssid = line.partition(":")
            if active == "yes" and ssid:
                names.add(ssid.replace("\\:", ":"))
    except (OSError, subprocess.SubprocessError):
        pass
    return names


def allowed(spec, active):
    """May this drive connect on the current network?"""
    nets = (spec or {}).get("networks") or []
    if not nets or active is None:
        return True
    return any(n in active for n in nets)


def server_of(spec):
    """(host, port) to wait for after waking."""
    kind = spec.get("type")
    if kind == "smb":
        return spec.get("server"), 445
    if kind == "nfs":
        return spec.get("server"), 2049
    if kind in ("webdav", "cloud"):
        from urllib.parse import urlparse
        u = urlparse(spec.get("url") or spec.get("server") or "")
        return u.hostname, u.port or (443 if u.scheme != "http" else 80)
    return spec.get("host"), int(spec.get("port") or {"sftp": 22, "ftp": 21, "ftps": 21}.get(kind, 22))
