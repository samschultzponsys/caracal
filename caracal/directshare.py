# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Hand a file or folder straight to another computer (no Qt, standard library only): a
small web server in Caracal answers one secret address per share. Opening the address in any
browser, or with curl, downloads the file; nothing is installed on the other side. By default
the address dies after one complete download. The server only runs while something is shared.

With encryption (the default) it's HTTPS with a certificate made on the spot. The curl commands
pin that certificate's key, so nobody in between can read or replace the file; a browser warns
that it doesn't know the certificate. Without encryption it's plain HTTP."""

import base64
import datetime
import hashlib
import http.server
import ipaddress
import os
import secrets
import shlex
import socket
import ssl
import stat
import tempfile
import threading
import time
import urllib.parse
import zipfile

PORT = 8765                 # the first free one from here, so a firewall rule can stay
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"      # nothing that's easy to misread
STALL = 60                  # seconds without progress before a download counts as broken
_lock = threading.RLock()
_shares = {}
_server = None
listeners = []              # fn(share, event), event: "done" | "failed" | "ended"; any thread


class ShareError(Exception):
    pass


def download_name(paths):
    """(file name the other side gets, is it a ZIP)."""
    base = os.path.basename(paths[0]) or "files"
    if len(paths) > 1:
        return "files.zip", True
    return (base + ".zip", True) if os.path.isdir(paths[0]) else (base, False)


class Share:
    def __init__(self, paths, minutes, limit, pin=""):
        self.paths = [os.path.abspath(p) for p in paths]
        self.name, self.zip = download_name(self.paths)
        self.limit = limit      # downloads allowed, 0: any number
        self.pin = pin          # encrypted: curl's name for our certificate's key
        self.token = "".join(secrets.choice(ALPHABET) for _ in range(12))   # ~59 bits
        self.expires = time.time() + minutes * 60 if minutes else 0
        self.port = 0
        self.busy = 0           # downloads running now
        self.count = 0          # complete downloads
        self.last_peer = ""
        self.error = ""

    @property
    def active(self):
        return _shares.get(self.token) is self

    def expired(self):
        return bool(self.expires) and time.time() >= self.expires

    def url(self, address):
        return "%s://%s:%d/%s" % ("https" if self.pin else "http", address, self.port, self.token)


def _emit(share, event):
    for fn in list(listeners):
        try:
            fn(share, event)
        except Exception:       # a listener's problem must not break the transfer
            pass


def can_encrypt():
    try:
        from cryptography import x509  # noqa: F401
        return True
    except ImportError:
        return False


def _certificate():
    """(SSLContext, pin) with a new key and certificate, kept in memory only."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Caracal direct share")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("caracal.local")]), False)
            .sign(key, hashes.SHA256()))
    pub = key.public_key().public_bytes(ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)
    pin = "sha256//" + base64.b64encode(hashlib.sha256(pub).digest()).decode()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    # ssl only loads from files: a private folder, gone again right away, key encrypted
    password = secrets.token_hex(16).encode()
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.pem")
        with open(path, "wb") as fh:
            fh.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                       ser.BestAvailableEncryption(password)))
            fh.write(cert.public_bytes(ser.Encoding.PEM))
        ctx.load_cert_chain(path, password=password)
    return ctx, pin


def start(paths, minutes=60, limit=1, encrypt=False):
    """Share files/folders; returns the Share."""
    global _server
    if not paths:
        raise ShareError("Nothing to share.")
    for p in paths:
        if not os.access(p, os.R_OK):
            raise ShareError("“%s” can't be read." % os.path.basename(p))
    if encrypt and not can_encrypt():
        raise ShareError("Encryption needs Python's cryptography package.")
    with _lock:
        if _server is None:
            _server = _listen()
            threading.Thread(target=_server.serve_forever, name="direct-share",
                             daemon=True).start()
            threading.Thread(target=_expire_loop, args=(_server,), daemon=True).start()
        if encrypt and _server.tls is None:
            _server.tls = _certificate()
        share = Share(paths, minutes, limit, _server.tls[1] if encrypt else "")
        share.port = _server.server_address[1]
        _shares[share.token] = share
    return share


def set_encrypted(share, on):
    """Switch a running share between HTTPS and HTTP. The address stays the same but for
    http/https; the old form stops working."""
    if on and not can_encrypt():
        raise ShareError("Encryption needs Python's cryptography package.")
    with _lock:
        if _shares.get(share.token) is not share:
            return
        if on and _server.tls is None:
            _server.tls = _certificate()
        share.pin = _server.tls[1] if on else ""


def stop(share, event="ended"):
    """End a share; the server closes with the last one. Running downloads finish."""
    global _server
    with _lock:
        if _shares.get(share.token) is not share:
            if event == "done":     # it ran out while the download was finishing
                _emit(share, event)
            return
        del _shares[share.token]
        srv = None
        if not _shares:
            srv, _server = _server, None
    if srv is not None:
        # in its own thread: shutdown() waits for the serving loop
        threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()),
                         daemon=True).start()
    _emit(share, event)


def active():
    with _lock:
        return list(_shares.values())


def find(paths):
    want = [os.path.abspath(p) for p in paths]
    return next((s for s in active() if s.paths == want and not s.expired()), None)


def _expire_loop(srv):
    while _server is srv:
        time.sleep(1)
        for s in active():
            if s.expired():
                stop(s)


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    tls = None                  # (SSLContext, pin) once an encrypted share was made

    def finish_request(self, request, client_address):
        """HTTPS and HTTP on the same port: a TLS connection starts with byte 22."""
        request.settimeout(STALL)
        if self.tls and request.recv(1, socket.MSG_PEEK) == b"\x16":
            request = self.tls[0].wrap_socket(request, server_side=True)
            try:
                super().finish_request(request, client_address)
            finally:
                request.close()         # wrapping took the socket over
        else:
            super().finish_request(request, client_address)
    # On Windows SO_REUSEADDR would let two programs share one port
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        pass


def _listen():
    for port in list(range(PORT, PORT + 20)) + [0]:
        try:
            return _Server(("", port), _Handler)
        except OSError as exc:
            err = exc
    raise ShareError("Couldn't open a network port: %s" % err)


class _Chunked:
    """Writes for a ZIP whose size isn't known yet; a broken one lacks the final chunk, so
    the other side sees that it's incomplete."""

    def __init__(self, raw):
        self.raw = raw

    def write(self, data):
        if data:
            self.raw.write(b"%x\r\n" % len(data) + bytes(data) + b"\r\n")
        return len(data)

    def flush(self):
        pass

    def finish(self):
        self.raw.write(b"0\r\n\r\n")


def zip_entries(paths):
    """[(file or folder, name in the ZIP)]. Links that lead outside what was shared and
    special files (sockets, pipes) are left out."""
    out, used = [], set()
    for top in paths:
        name = os.path.basename(top)
        base, ext = os.path.splitext(name)
        n = 2
        while name.lower() in used:
            name = "%s (%d)%s" % (base, n, ext)
            n += 1
        used.add(name.lower())
        if not os.path.isdir(top):
            out.append((top, name))
            continue
        real = os.path.realpath(top)

        def fail(exc):
            raise exc
        for d, dirs, files in os.walk(top, onerror=fail):
            rel = os.path.relpath(d, top)
            inside = name if rel == "." else name + "/" + rel.replace(os.sep, "/")
            dirs.sort()
            if not dirs and not files:
                out.append((d, inside))
            for f in sorted(files):
                p = os.path.join(d, f)
                if os.path.islink(p):
                    target = os.path.realpath(p)
                    if not target.startswith(real.rstrip(os.sep) + os.sep):
                        continue
                try:
                    if not stat.S_ISREG(os.stat(p).st_mode):
                        continue
                except FileNotFoundError:             # dangling link, or just deleted
                    continue
                out.append((p, inside + "/" + f))
    return out


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Caracal"
    sys_version = ""
    timeout = STALL

    def log_message(self, *_a):
        pass

    def _share(self):
        parts = urllib.parse.urlsplit(self.path).path.strip("/").split("/")
        with _lock:
            s = _shares.get(parts[0])
        if s is None or s.expired() or \
                bool(s.pin) != isinstance(self.connection, ssl.SSLSocket):
            return None
        return s

    def _refuse(self, code, text):
        body = (text + "\n").encode("utf-8")
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _headers(self, share, size):
        plain = "".join(c if 32 <= ord(c) < 127 and c not in '"\\%' else "_" for c in share.name)
        self.close_connection = True
        self.send_response(200)
        # always a download: a shared .html never runs as a page
        self.send_header("Content-Type", "application/zip" if share.zip
                         else "application/octet-stream")
        self.send_header("Content-Disposition", "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                         % (plain, urllib.parse.quote(share.name, safe="",
                                                      errors="surrogateescape")))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Accept-Ranges", "none")
        if size is None:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(size))
        self.send_header("Connection", "close")
        self.end_headers()

    def do_HEAD(self):          # looking doesn't use the link up
        share = self._share()
        if share is None:
            return self._refuse(404, "This link has been used or has expired.")
        try:
            size = None if share.zip else os.path.getsize(share.paths[0])
        except OSError:
            return self._refuse(410, "The file isn't there any more.")
        self._headers(share, size)

    def do_GET(self):
        share = self._share()
        if share is None:
            return self._refuse(404, "This link has been used or has expired.")
        with _lock:
            taken = share.limit and share.count + share.busy >= share.limit
            if not taken:
                share.busy += 1
        if taken:
            return self._refuse(409, "This link's last download is running right now.")
        done = False
        try:
            self._send(share)
            done = True
            share.error = ""
        except Exception as exc:
            share.error = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
        finally:
            share.last_peer = self.client_address[0]
            self.close_connection = True
            with _lock:
                share.busy -= 1
                if done:
                    share.count += 1
            if done and share.limit and share.count >= share.limit:
                stop(share, "done")
            else:
                _emit(share, "done" if done else "failed")

    def _send(self, share):
        if share.zip:
            try:
                entries = zip_entries(share.paths)
            except OSError:
                self._refuse(410, "The files can't be read any more.")
                raise
            if self.request_version == "HTTP/1.0":
                self._refuse(505, "This needs HTTP/1.1.")
                raise ShareError("the other computer's program is too old")
            self._headers(share, None)
            out = _Chunked(self.wfile)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as z:
                for path, name in entries:
                    z.write(path, name)
            out.finish()
        else:
            try:
                fh = open(share.paths[0], "rb")
            except OSError:
                self._refuse(410, "The file can't be read any more.")
                raise
            with fh:
                left = os.fstat(fh.fileno()).st_size
                self._headers(share, left)
                while left:
                    data = fh.read(min(left, 1 << 20))
                    if not data:
                        raise ShareError("the file got shorter while it was sent")
                    self.wfile.write(data)
                    left -= len(data)
        # The last bytes are only in this computer's buffer: the other side closing its end
        # normally means they arrived; a reset means they didn't.
        self.wfile.flush()
        self.connection.shutdown(socket.SHUT_WR)
        while self.connection.recv(4096):
            pass


# --------------------------------------------------------------------------
# addresses and commands to give to the other computer
# --------------------------------------------------------------------------

VIRTUAL = ("docker", "br-", "veth", "virbr", "vmnet", "vboxnet", "podman", "cni", "lxc", "lxd",
           "vethernet", "waydroid")


def rank_addresses(found, default=""):
    """[(address, label)] best first from [(interface name, IPv4 address)]."""
    out = []
    for dev, addr in found:
        try:
            ip = ipaddress.IPv4Address(addr)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or \
                dev.lower().startswith(VIRTUAL):
            continue
        tail = ip in ipaddress.ip_network("100.64.0.0/10")
        vpn = tail or dev.lower().startswith(("wg", "tun", "tap", "zt", "ppp"))
        label = "Tailscale" if tail else "VPN" if vpn else "this network"
        out.append((addr != default, vpn, addr, label))
    out.sort(key=lambda t: t[:2])
    return [(a, l) for _d, _v, a, l in out]


def default_address():
    """This computer's address on the way out (nothing is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def commands(name, url, password=False, pin=""):
    """{"linux": …, "windows": …}: one line that downloads the share under its own name. With
    a password, curl asks for it (so it isn't in the command)."""
    if pin:         # our own certificate: curl checks its key instead of who signed it
        url = "-k --pinnedpubkey %s %s" % (pin, url)
    url = ("-u x " if password else "") + url
    safe = "".join("_" if c in '<>:"/\\|?*`$%&^!\'' or ord(c) < 32 else c for c in name)
    return {"linux": "curl -f -o %s %s" % (shlex.quote(name), url),
            "windows": 'curl.exe -f -o "%s" %s' % (safe, url)}
