# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""NFS access rule generator: lets only the addresses you pick (this computer's LAN
address, its VPN addresses, other machines) into an NFS export, as text to paste into
Unraid's "Rule" box, /etc/exports, or a NAS's per-host list.

NFS (sec=sys) has no password: the server trusts the client's address. So the rule should
name exact addresses, never a whole network or "*"."""

import ipaddress
import json
import re
import shutil
import socket
import subprocess

# interface name → what it is, for VPNs people use with home servers
VPN_PREFIXES = (("tailscale", "Tailscale"), ("wg", "WireGuard"), ("tun", "VPN (OpenVPN)"),
                ("tap", "VPN"), ("zt", "ZeroTier"), ("nebula", "Nebula"), ("ppp", "VPN"),
                ("netbird", "NetBird"), ("nordlynx", "NordVPN"), ("proton", "Proton VPN"),
                ("mullvad", "Mullvad"))
CGNAT = ipaddress.ip_network("100.64.0.0/10")      # Tailscale / NetBird addresses
SQUASH = ("all", "root", "none")


def _vpn_kind(ifname, ip):
    low = ifname.lower()
    for pre, name in VPN_PREFIXES:
        if low.startswith(pre):
            return name
    try:
        if ipaddress.ip_address(ip) in CGNAT:
            return "VPN (Tailscale-style)"
    except ValueError:
        pass
    return ""


def local_addresses(run=subprocess.run):
    """[{"if": "enp3s0", "ip": "10.0.1.50", "prefix": 24, "vpn": ""|"Tailscale"…}] for this
    computer's IPv4 addresses (no loopback, no container bridges)."""
    out = []
    if shutil.which("ip"):
        try:
            proc = run(["ip", "-j", "-4", "addr", "show", "up"], capture_output=True,
                       text=True, timeout=5)
            data = json.loads(proc.stdout or "[]")
        except (OSError, ValueError, subprocess.SubprocessError):
            data = []
        for link in data:
            name = link.get("ifname", "")
            if name == "lo" or name.startswith(("docker", "br-", "veth", "virbr", "podman",
                                                "cni", "flannel", "lxc")):
                continue
            for a in link.get("addr_info") or []:
                ip = a.get("local", "")
                if a.get("family") != "inet" or not ip or ip.startswith("127."):
                    continue
                out.append({"if": name, "ip": ip, "prefix": int(a.get("prefixlen") or 32),
                            "vpn": _vpn_kind(name, ip)})
    if not out:
        try:
            for ip in sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None,
                                                                   socket.AF_INET)}):
                if not ip.startswith("127."):
                    out.append({"if": "", "ip": ip, "prefix": 32, "vpn": _vpn_kind("", ip)})
        except OSError:
            pass
    return out


def parse_hosts(text):
    """Addresses typed by the user ("10.0.1.7, 100.101.5.9 192.168.4.0/30") →
    (hosts, problems). Hosts are normalised: "10.0.1.7", "192.168.4.0/30"."""
    hosts, bad = [], []
    for item in re.split(r"[\s,;]+", text or ""):
        if not item:
            continue
        try:
            if "/" in item:
                net = ipaddress.ip_network(item, strict=False)
                h = str(net.network_address) if net.prefixlen == net.max_prefixlen else str(net)
            else:
                h = str(ipaddress.ip_address(item))
        except ValueError:
            bad.append(item)
            continue
        if h not in hosts:
            hosts.append(h)
    return hosts, bad


def options(access="rw", squash="all", anonuid=99, anongid=100, exports_file=False):
    """The option list for each host. squash: "all" (everyone is anonuid/anongid, Unraid's
    nobody:users: simplest, files stay readable from SMB too), "root" (keep your own user
    IDs, root becomes nobody), "none" (root stays root: risky)."""
    opts = ["rw" if access == "rw" else "ro", "sec=sys", "insecure"]
    if squash == "all":
        opts += ["anonuid=%d" % int(anonuid), "anongid=%d" % int(anongid), "all_squash"]
    elif squash == "root":
        opts.append("root_squash")
    else:
        opts.append("no_root_squash")
    if exports_file:
        opts += ["sync", "no_subtree_check"]
    return ",".join(opts)


def rule(hosts, opts):
    """Unraid's Rule box (and most NAS "advanced" boxes): space-separated host(options)."""
    return " ".join("%s(%s)" % (h, opts) for h in hosts)


# Unraid 7.1 and later (still in 7.3.4) remove the spaces between host entries when the
# Rule box is saved, so a rule with two or more computers breaks every export of that
# share ("exportfs: syntax error: bad option list"). This puts them back.
UNRAID_FIX = ("#!/bin/bash\n"
              "#description=Puts back the spaces Unraid removes between NFS rule entries "
              "(made by Caracal)\n"
              "# Unraid removes the spaces between NFS rule entries: put them back.\n"
              "sed -i -E 's/\\)([^ ,\"])/) \\1/g' /etc/exports\n"
              "exportfs -ra\n")


def unraid_fix(hosts):
    """The User Scripts fix for Unraid's space-stripping bug, or "" for one computer
    (one entry has no space to lose)."""
    return UNRAID_FIX if len(hosts) > 1 else ""


def exports_line(path, hosts, opts):
    """A line for /etc/exports on a plain Linux server."""
    path = path or "/path/to/share"
    if " " in path:
        path = '"%s"' % path
    return "%s %s" % (path, rule(hosts, opts))


def warnings(hosts, squash="all"):
    """Plain-language problems with a host list: whole networks, everyone, public
    addresses, no_root_squash."""
    out = []
    if not hosts:
        out.append("No addresses chosen: nobody would be let in.")
    for h in hosts:
        if h in ("*", "0.0.0.0/0"):
            out.append("%s lets everyone in." % h)
            continue
        try:
            net = ipaddress.ip_network(h, strict=False)
        except ValueError:
            continue
        if net.prefixlen < net.max_prefixlen:
            size = net.num_addresses
            out.append("%s lets in every device on that network (%d addresses), not just your "
                       "computers. Use exact addresses instead." % (h, size)
                       if size > 4 else
                       "%s covers %d addresses." % (h, size))
        public = not net.is_private and not (net.version == 4 and net.subnet_of(CGNAT))
        if public:
            out.append("%s is a public internet address: never expose NFS to the internet; "
                       "use a VPN address instead." % h)
    if squash == "none":
        out.append("no_root_squash lets root on those computers act as root on the share.")
    return out


def route_address(server):
    """This computer's address as `server` sees it (the local end of a route)."""
    if not server:
        return ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect((server, 2049))         # UDP: nothing is sent
            return sk.getsockname()[0]
    except OSError:
        return ""
