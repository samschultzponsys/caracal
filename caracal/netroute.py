# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""How a server is reached right now: LAN, VPN, WAN or This PC.

Asks the kernel which interface it would use (`ip route get <address>`), then names it:
a VPN interface (WireGuard, OpenVPN tun/tap, Tailscale, ZeroTier, NetworkManager VPNs…)
or a Tailscale address → VPN; any other interface to a private address → LAN; a public
address → WAN. Results are cached for 30 s. No Qt; run it off the GUI thread (it may
resolve a host name)."""

import ipaddress
import shutil
import socket
import subprocess
import threading
import time

VPN_PREFIXES = ("wg", "tun", "tap", "tailscale", "zt", "nordlynx", "proton", "ipsec", "vti",
                "utun", "mullvad", "gpd", "cscotun", "ppp", "vpn", "ovpn", "wt")
VPN_NM_TYPES = ("wireguard", "tun", "vpn", "ip-tunnel", "wireguard-vpn")
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
TTL = 30.0

_cache = {}
_lock = threading.Lock()


def parse_route_get(text):
    """(dev, via, src) from `ip route get` output; missing parts are ""."""
    words = text.split()
    out = {"dev": "", "via": "", "src": ""}
    for i, w in enumerate(words[:-1]):
        if w in out and not out[w]:
            out[w] = words[i + 1]
    return out["dev"], out["via"], out["src"]


def parse_nm_devices(text):
    """{device: type} from `nmcli -t -f DEVICE,TYPE device`."""
    out = {}
    for line in text.splitlines():
        if ":" in line:
            dev, typ = line.rsplit(":", 1)
            out[dev.replace("\\:", ":")] = typ.strip()
    return out


def classify(address, dev, via="", dev_types=None):
    """"LAN", "VPN", "WAN" or "This PC" for reaching `address` through `dev`."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return ""
    if ip.is_loopback or dev == "lo":
        return "This PC"
    typ = (dev_types or {}).get(dev, "")
    if typ in VPN_NM_TYPES or dev.lower().startswith(VPN_PREFIXES) or \
            (ip.version == 4 and ip in TAILSCALE):
        return "VPN"
    if not dev:
        return ""
    if ip.is_private or ip.is_link_local:
        return "LAN"
    return "WAN"


def _run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _resolve(host):
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return ""
    v4 = [i[4][0] for i in infos if i[0] == socket.AF_INET]
    return (v4 or [i[4][0] for i in infos] or [""])[0]


def _dev_types():
    if not shutil.which("nmcli"):
        return {}
    return parse_nm_devices(_run("nmcli", "-t", "-f", "DEVICE,TYPE", "device"))


def route(host, dev_types=None):
    """{"kind": "LAN"|"VPN"|"WAN"|"This PC"|"", "dev": interface, "address": ip} for host,
    cached for TTL seconds."""
    host = (host or "").strip()
    if not host:
        return {"kind": "", "dev": "", "address": ""}
    now = time.monotonic()
    with _lock:
        hit = _cache.get(host)
        if hit and now - hit[0] < TTL:
            return hit[1]
    address = _resolve(host)
    dev = via = ""
    if address and shutil.which("ip"):
        dev, via, _src = parse_route_get(_run("ip", "route", "get", address))
    if dev_types is None:
        dev_types = _dev_types()
    res = {"kind": classify(address, dev, via, dev_types) if address else "", "dev": dev,
           "address": address}
    with _lock:
        _cache[host] = (now, res)
    return res


def routes(hosts):
    """{host: route(host)} for several hosts, sharing one NetworkManager query."""
    hosts = sorted({h for h in hosts if h})
    if not hosts:
        return {}
    types = _dev_types()
    return {h: route(h, types) for h in hosts}


def describe(r):
    """Tooltip text: "Reached over VPN (wg0)"."""
    if not r or not r.get("kind"):
        return ""
    if r["kind"] == "This PC":
        return "On this computer"
    return "Reached over %s%s" % (r["kind"], " (%s)" % r["dev"] if r.get("dev") else "")


def clear():
    with _lock:
        _cache.clear()
