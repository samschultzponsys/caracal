# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal Share: the small server behind Caracal's "Share link…" for links that work from
anywhere. Caracal uploads a file here; whoever has the link downloads it, by default once,
and then it's deleted. Put an HTTPS reverse proxy in front.

Files are stored encrypted (AES-256). The key is part of the link and is never written down here:
Caracal sends it along with an upload, a visitor with a download.

Nothing has to be configured. Optional (environment): MAX_GB, MAX_DAYS, SHARE_KEY, OPEN_ON_START, PUID, PGID,
PORT, DATA_DIR."""

import base64
import errno
import hashlib
import hmac
import html
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
import urllib.parse

VERSION = "1.4"
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
CLAIM_SECONDS = 15 * 60          # after a start, while no Caracal is connected yet
CODE_SECONDS = 15 * 60           # after a start, for the code in the log
ALLOW_SECONDS = 10 * 60          # after "Allow another computer" was clicked
MAX_WAITING = 5                  # computers asking at the same time
MAX_PART = 128 << 20
ABANDONED = 24 * 3600            # an upload nobody finished
KEEP_FREE = 1 << 30              # never fill the disk to the last GB
STALL = 120
WRONG_MAX = 5                    # wrong passwords for one link before it pauses
WRONG_PAUSE = 60
DIRECT = re.compile(r"^(curl|wget|aria2|WindowsPowerShell|.*PowerShell/)", re.I)
PATH_ID = re.compile(r"^/api/shares/([a-z0-9]{12})(/finish|/options)?$")


SECRET = re.compile(r"^[a-z0-9]{26}$")          # ~128 bits
LINK = re.compile(r"^([a-z0-9]{12})-([a-z0-9]{26})$")


class Refused(Exception):
    def __init__(self, code, text, **more):
        super().__init__(text)
        self.code, self.more = code, more


class Store:
    """Shares in SQLite, their contents in files/<id>."""

    def __init__(self, folder, max_gb=None, max_days=30, key="", open_on_start=False):
        self.files = os.path.join(folder, "files")
        os.makedirs(self.files, mode=0o700, exist_ok=True)
        self.fixed_gb, self.max_days = max_gb, max_days    # fixed_gb: set by MAX_GB
        self.fixed_key = key
        self.open_on_start = open_on_start      # no code needed for a while after a start
        self.started = time.monotonic()
        self.lock = threading.RLock()
        code = "".join(secrets.choice(ALPHABET) for _ in range(8)).upper()
        self.code = code[:4] + "-" + code[4:]
        self.allow_until = 0
        self.waiting = {}              # secret id -> a computer that asks to be connected
        self.busy = {}                 # id -> downloads running
        self.wrong = {}                # id -> (wrong passwords, time of the last)
        self.scrypt = threading.Lock()
        self.parts = set()             # ids with an upload part running
        self.db = sqlite3.connect(os.path.join(folder, "shares.sqlite"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
            # one key for each computer added later; the first one's is in settings
            self.db.execute("CREATE TABLE IF NOT EXISTS keys (hash TEXT PRIMARY KEY, name TEXT,"
                            " created REAL)")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS shares (id TEXT PRIMARY KEY, name TEXT, size INTEGER,"
                " created REAL, touched REAL, expires REAL, once INTEGER, ready INTEGER,"   # once: the
                # number of downloads allowed, 0 for no limit (1.0 only knew 1 and 0)
                " downloads INTEGER, password TEXT, checksum TEXT)")

    # -- space ---------------------------------------------------------------------

    def max_gb(self):
        if self.fixed_gb is not None:
            return self.fixed_gb
        with self.lock:
            row = self.db.execute("SELECT v FROM settings WHERE k = 'max_gb'").fetchone()
        return float(row["v"]) if row else 50

    def set_max_gb(self, gb):
        if self.fixed_gb is not None:
            raise Refused(409, "The storage limit is set by MAX_GB in the container's settings.")
        gb = float(gb)
        if not 1 <= gb <= 1e6:
            raise Refused(400, "The storage limit has to be at least 1 GB.")
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('max_gb', ?)", (str(gb),))

    def info(self):
        return {"app": "caracal-share", "version": VERSION, "used": self.used(),
                "max_gb": self.max_gb(), "max_bytes": int(self.max_gb() * 1e9),
                "max_gb_locked": self.fixed_gb is not None, "max_days": self.max_days,
                "free": max(0, shutil.disk_usage(self.files).free - KEEP_FREE)}

    # -- the key -------------------------------------------------------------------

    def _saved(self):
        with self.lock:
            row = self.db.execute("SELECT v FROM settings WHERE k = 'key'").fetchone()
        return row["v"] if row else ""

    def claimed(self):
        return bool(self.fixed_key or self._saved())

    def key_ok(self, key):
        want = _sha(self.fixed_key) if self.fixed_key else self._saved()
        if not want:
            return False
        if hmac.compare_digest(want, _sha(key)):
            return True
        if self.fixed_key:
            return False
        with self.lock:
            return self.db.execute("SELECT 1 FROM keys WHERE hash = ?",
                                   (_sha(key),)).fetchone() is not None

    # Another computer: with the code from the log, or allowed on one that's connected

    def _new_key(self, name):
        print("Connected: %s" % name, flush=True)
        if self.fixed_key:
            return self.fixed_key
        key = secrets.token_urlsafe(32)
        with self.lock, self.db:
            self.db.execute("INSERT INTO keys VALUES (?, ?, ?)", (_sha(key), name, time.time()))
        return key

    def use_code(self, code, name):
        if not self.claimed():
            raise Refused(409, "No computer is connected yet, so no code is needed: just click "
                               "Connect.")
        if time.monotonic() - self.started > CODE_SECONDS:
            raise Refused(403, "The code in the container's log works for 15 minutes after a "
                               "start. Restart the container for a new one.")
        if not hmac.compare_digest(_sha(_plain(code)), _sha(_plain(self.code))):
            raise Refused(403, "That code isn't right. Every start of the container makes a new "
                               "one: use the last one in its log.")
        return self._new_key(_name(name))

    def allow(self, on):
        with self.lock:
            self.allow_until = time.monotonic() + ALLOW_SECONDS if on else 0
            self._allowing()
        return ALLOW_SECONDS if on else 0

    def _allowing(self):
        """Is the door open? When it isn't, only those let in already may fetch their key."""
        now = time.monotonic()
        on = now < self.allow_until
        self.waiting = {k: w for k, w in self.waiting.items()
                        if (now < w["until"] if w["ok"] else on)}
        return on

    def ask(self, name):
        with self.lock:
            if not self._allowing():
                raise Refused(403, "Another computer is connected to this server already. Click "
                                   "Allow another computer there (Preferences → Sharing) and then "
                                   "Connect here. Or restart the container and click Use a "
                                   "code: it's in the container's log.")
            if len(self.waiting) >= MAX_WAITING:
                raise Refused(429, "Too many computers are asking to connect. Try again later.")
            taken = {w["number"] for w in self.waiting.values()}
            number = next(n for n in iter(lambda: str(1000 + secrets.randbelow(9000)), None)
                          if n not in taken)
            wid = secrets.token_urlsafe(24)
            self.waiting[wid] = {"number": number, "name": _name(name), "ok": None, "until": 0}
            return {"id": wid, "number": number}

    def asked(self):
        """Who's waiting, for the computer that allows it."""
        with self.lock:
            on = self._allowing()
            return {"open": on, "waiting": [{"number": w["number"], "name": w["name"]}
                                            for w in self.waiting.values() if w["ok"] is None]}

    def answer(self, number, ok):
        with self.lock:
            self._allowing()
            for w in self.waiting.values():
                if w["number"] == number and w["ok"] is None:
                    w["ok"], w["until"] = bool(ok), time.monotonic() + 60
                    return
        raise Refused(404, "That computer isn't waiting any more.")

    def answered(self, wid):
        """For the computer that asked: its key, once, or {} while nobody has answered."""
        with self.lock:
            self._allowing()
            w = self.waiting.get(wid)
            if w is None:
                raise Refused(403, "It wasn't allowed in time. Click Allow another computer on "
                                   "the other one again, then Connect here.")
            if w["ok"] is None:
                return {}
            del self.waiting[wid]
            if not w["ok"]:
                raise Refused(403, "The other computer refused this one.")
            return {"key": self._new_key(w["name"])}

    def claim(self, name=""):
        with self.lock:
            if self.claimed():
                if self.open_on_start and time.monotonic() - self.started <= CODE_SECONDS:
                    return self._new_key(_name(name))
                raise Refused(409, "This server is already connected to a Caracal. Use a code: "
                                   "restart the container and look in its log, or click Copy "
                                   "code on that computer (Preferences → Sharing).")
            if time.monotonic() - self.started > CLAIM_SECONDS:
                raise Refused(403, "Restart the container, then connect within 15 minutes.")
            key = secrets.token_urlsafe(32)
            with self.db:
                self.db.execute("INSERT INTO settings VALUES ('key', ?)", (_sha(key),))
            print("Connected: %s" % _name(name), flush=True)
            return key

    # -- shares ----------------------------------------------------------------------

    def path(self, sid):
        return os.path.join(self.files, sid)

    def get(self, sid):
        with self.lock:
            row = self.db.execute("SELECT * FROM shares WHERE id = ?", (sid,)).fetchone()
        return dict(row) if row and row["expires"] > time.time() else None

    def all(self):
        with self.lock:
            rows = self.db.execute("SELECT * FROM shares WHERE expires > ? ORDER BY created DESC",
                                   (time.time(),)).fetchall()
        return [dict(r) for r in rows]

    def used(self):
        with self.lock:
            return self.db.execute("SELECT COALESCE(SUM(size), 0) FROM shares").fetchone()[0]

    def _until(self, expires):
        now = time.time()
        return min(max(float(expires), now + 60), now + self.max_days * 86400)

    def options(self, sid, d):
        """Change a link that exists; what isn't in d stays. "password": "" removes it."""
        with self.lock, self.db:
            if self.get(sid) is None:
                raise Refused(404, "That link has been used or has expired.")
            if "expires" in d:
                self.db.execute("UPDATE shares SET expires = ? WHERE id = ?",
                                (self._until(d["expires"]), sid))
            if "once" in d or "limit" in d:
                limit, had = _limit(d), self.get(sid)["downloads"]
                if limit and limit <= had:
                    raise Refused(400, "It has been downloaded %d time%s already. Allow more than "
                                       "that, or remove the link." % (had, "" if had == 1 else "s"))
                self.db.execute("UPDATE shares SET once = ? WHERE id = ?", (limit, sid))
            if "password" in d:
                self.db.execute("UPDATE shares SET password = ? WHERE id = ?",
                                (_hash(d["password"]), sid))
                self.wrong.pop(sid, None)
        return self.get(sid)

    def password_ok(self, s, given):
        if not s["password"]:
            return True
        if not given:
            return False
        with self.scrypt:              # one at a time: hashing is slow on purpose
            n, last = self.wrong.get(s["id"], (0, 0))
            if n >= WRONG_MAX and time.time() - last < WRONG_PAUSE:
                raise Refused(429, "Too many wrong passwords. Try again in a minute.")
            if hmac.compare_digest(s["password"], _hash(given, s["password"].split("$")[0])):
                self.wrong.pop(s["id"], None)
                return True
            self.wrong[s["id"]] = (n + 1 if n < WRONG_MAX else 1, time.time())
        return False

    def create(self, name, expires, limit, password="", secret=""):
        name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", str(name)).strip()[:200] or "file"
        if not SECRET.match(secret):
            raise Refused(400, "The link's key is missing.")
        expires, password = self._until(expires), _hash(password)
        sid = "".join(secrets.choice(ALPHABET) for _ in range(12))
        now = time.time()
        with self.lock, self.db:
            self.db.execute("INSERT INTO shares VALUES (?, ?, 0, ?, ?, ?, ?, 0, 0, ?, ?)",
                            (sid, name, now, now, expires, limit, password, _sha("check " + secret)))
        open(self.path(sid), "wb").close()
        return self.get(sid)

    def secret_ok(self, s, secret):
        return hmac.compare_digest(s["checksum"], _sha("check " + secret))

    def append(self, sid, offset, length, read, secret):
        """Add one part; read(n) gives its bytes. A broken part leaves nothing behind."""
        if length > MAX_PART:
            raise Refused(413, "That part is too big.")
        with self.lock:
            s = self.get(sid)
            if s is None or s["ready"]:
                raise Refused(404, "No such upload.")
            if not self.secret_ok(s, secret):
                raise Refused(400, "That isn't this link's key.")
            if sid in self.parts:
                raise Refused(409, "Still busy with this upload.", size=-1)
            if offset != s["size"]:
                raise Refused(409, "That isn't the next part.", size=s["size"])
            if self.used() + length > self.max_gb() * 1e9 or \
                    shutil.disk_usage(self.files).free - length < KEEP_FREE:
                raise Refused(507, "The share server is full.")
            self.parts.add(sid)
        try:
            with open(self.path(sid), "r+b") as fh:
                fh.truncate(offset)          # whatever a broken part left
                fh.seek(offset)
                left = length
                crypt = _cipher(secret, offset)
                while left:
                    data = read(min(left, 1 << 20))
                    if not data:
                        raise Refused(400, "The part was cut off.")
                    fh.write(crypt(data))
                    left -= len(data)
            with self.lock, self.db:
                self.db.execute("UPDATE shares SET size = ?, touched = ? WHERE id = ?",
                                (offset + length, time.time(), sid))
        finally:
            with self.lock:
                self.parts.discard(sid)
        return offset + length

    def finish(self, sid):
        with self.lock, self.db:
            if self.get(sid) is None:
                raise Refused(404, "No such upload.")
            self.db.execute("UPDATE shares SET ready = 1 WHERE id = ?", (sid,))
        return self.get(sid)

    def delete(self, sid):
        with self.lock, self.db:
            self.db.execute("DELETE FROM shares WHERE id = ?", (sid,))
            self.wrong.pop(sid, None)
        try:
            os.unlink(self.path(sid))
        except OSError:
            pass

    def begin(self, sid):
        """Start a download: the share, or None when there's nothing (left) to get."""
        with self.lock:
            s = self.get(sid)
            if s is None or not s["ready"]:
                return None
            if s["once"] and s["downloads"] + self.busy.get(sid, 0) >= s["once"]:
                raise Refused(409, "This link's last download is running right now.")
            self.busy[sid] = self.busy.get(sid, 0) + 1
            return s

    def end(self, s, complete):
        with self.lock:
            self.busy[s["id"]] -= 1
            if not self.busy[s["id"]]:
                del self.busy[s["id"]]
            if complete:
                with self.db:
                    self.db.execute("UPDATE shares SET downloads = downloads + 1 WHERE id = ?",
                                    (s["id"],))
                now = self.get(s["id"])         # the limit may have been changed meanwhile
                if now and now["once"] and now["downloads"] >= now["once"]:
                    self.delete(s["id"])

    def tidy(self):
        """Delete what has expired, uploads left unfinished, and files without a record."""
        now = time.time()
        with self.lock:
            for r in self.db.execute("SELECT id FROM shares WHERE expires <= ? OR (ready = 0 AND "
                                     "touched < ?)", (now, now - ABANDONED)).fetchall():
                if not self.busy.get(r["id"]) and r["id"] not in self.parts:
                    self.delete(r["id"])
            known = {r["id"] for r in self.db.execute("SELECT id FROM shares")}
            for f in os.listdir(self.files):
                p = os.path.join(self.files, f)
                if f not in known and not self.busy.get(f) and now - os.path.getmtime(p) > 3600:
                    os.unlink(p)


def _plain(code):
    return re.sub(r"[^A-Z0-9]", "", str(code).upper())


def _name(name):
    return re.sub(r"[^\w .()-]", "", str(name)).strip()[:40] or "A computer"


def _limit(d):
    """Downloads allowed, 0 for no limit. Caracal before 12.2 sends only "once"."""
    n = d["limit"] if "limit" in d else int(bool(d.get("once", True)))
    if type(n) is not int or not 0 <= n <= 1000000:
        raise ValueError("limit")
    return n


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hash(password, salt=""):
    """"salt$hash" (scrypt); "" for no password."""
    if not isinstance(password, str):
        raise TypeError("password")
    if not password:
        return ""
    salt = salt or secrets.token_hex(16)
    return "%s$%s" % (salt, hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt),
                                          n=1 << 14, r=8, p=1).hex())


def _cipher(secret, offset=0):
    """Encrypts or decrypts (the same thing in AES-CTR) from a place in the file onwards. Every
    link has its own random key, so the counter can start at 0."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    key = hashlib.sha256(b"caracal-share file " + secret.encode()).digest()
    c = Cipher(algorithms.AES(key), modes.CTR((offset // 16).to_bytes(16, "big"))).encryptor()
    c.update(bytes(offset % 16))
    return c.update


def _size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" if unit == "bytes" else "%.1f %s") % (n, unit)
        n /= 1024


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>%(title)s</title><style nonce="%(nonce)s">
:root{color-scheme:light dark}body{font:16px/1.5 system-ui,sans-serif;margin:0;min-height:100vh;
display:grid;place-items:center;text-align:center;background:light-dark(#f5f6f7,#17191c);
color:light-dark(#1c1e21,#e8eaed)}main{padding:24px;max-width:90vw;overflow-wrap:anywhere}
input{font:inherit;padding:11px;border:1px solid #8888;border-radius:8px;margin:0 8px 8px 0}
button{font:inherit;font-weight:600;padding:12px 28px;border:0;border-radius:8px;cursor:pointer;
background:#1f7a4d;color:#fff}</style></head><body><main>%(body)s</main>%(script)s</body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "CaracalShare"
    sys_version = ""
    timeout = STALL
    store = None

    def log_message(self, *_a):          # addresses of shares are secrets: no request log
        pass

    # -- answers ---------------------------------------------------------------------

    def _send(self, code, body, ctype, extra=()):
        # A body that wasn't read would be taken for the next request
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Connection", "close")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data).encode(), "application/json")

    def _page(self, code, title, body, script=""):
        nonce = secrets.token_urlsafe(12)
        if script:
            script = '<script nonce="%s">%s</script>' % (nonce, script)
        self._send(code, (PAGE % {"title": html.escape(title), "body": body, "nonce": nonce,
                                  "script": script}).encode("utf-8"),
                   "text/html; charset=utf-8",
                   [("Content-Security-Policy", "default-src 'none'; style-src 'nonce-%s'; "
                     "script-src 'nonce-%s'; form-action 'self'; frame-ancestors 'none'; "
                     "base-uri 'none'" % (nonce, nonce))])

    def _sorry(self, code, text):
        if self._direct():
            self._send(code, (text + "\n").encode(), "text/plain; charset=utf-8")
        else:
            self._page(code, "Caracal Share", "<p>%s</p>" % html.escape(text))

    def _direct(self):
        return bool(DIRECT.match(self.headers.get("User-Agent") or ""))

    # -- requests ----------------------------------------------------------------------

    def _read(self, n):
        data = self.rfile.read(n)
        self.got += len(data)
        return data

    def _drain(self):
        """Read the rest of a refused upload, so the other side gets to see the answer."""
        n = self.headers.get("Content-Length") or ""
        left = int(n) - self.got if n.isdigit() else 0
        while 0 < left <= MAX_PART:
            data = self.rfile.read(min(left, 1 << 20))
            if not data:
                break
            left -= len(data)

    def _route(self):
        path = urllib.parse.urlsplit(self.path).path
        self.got = 0
        try:
            if path == "/healthz":
                self._send(200, b"ok\n", "text/plain")
            elif path.startswith("/api/"):
                self._api(path)
            elif path.startswith("/s/") and self.command in ("GET", "HEAD", "POST"):
                self._shared(path[3:].strip("/"))
            else:
                self._sorry(404, "There's nothing here.")
        except Refused as exc:
            self._drain()
            if path.startswith("/api/"):
                self._json(exc.code, dict(exc.more, error=str(exc)))
            else:
                self._sorry(exc.code, str(exc))
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = _route

    def _length(self, limit):
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise Refused(411, "Content-Length is missing.")
        if not 0 <= n <= limit:
            raise Refused(413, "That's too big.")
        return n

    def _data(self):
        try:
            d = json.loads(self._read(self._length(1 << 12)))
        except ValueError:
            d = None
        if not isinstance(d, dict):
            raise Refused(400, "That request doesn't make sense.")
        return d

    def _api(self, path):
        st = self.store
        if self.headers.get("Origin"):       # a web page somewhere, not Caracal
            raise Refused(403, "Only Caracal can use this.")
        if (self.command, path) == ("POST", "/api/claim"):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            return self._json(200, {"key": st.claim(q.get("name", ""))})
        if (self.command, path) == ("POST", "/api/pair"):
            d = self._data()
            if "code" in d:
                return self._json(200, {"key": st.use_code(d["code"], d.get("name", ""))})
            return self._json(200, st.answered(str(d["id"])) if "id" in d
                              else st.ask(d.get("name", "")))
        kind, _, key = (self.headers.get("Authorization") or "").partition(" ")
        if kind != "Bearer" or not st.key_ok(key.strip()):
            raise Refused(401, "The key isn't right.")
        if (self.command, path) == ("GET", "/api/info"):
            return self._json(200, st.info())
        if (self.command, path) == ("POST", "/api/allow"):
            d = self._data()
            if "number" in d:
                st.answer(str(d["number"]), d.get("ok") is True)
                return self._json(200, st.asked())
            return self._json(200, {"seconds": st.allow(d.get("on") is True)})
        if (self.command, path) == ("GET", "/api/allow"):
            return self._json(200, st.asked())
        if (self.command, path) == ("POST", "/api/settings"):
            try:
                st.set_max_gb(json.loads(self._read(self._length(1 << 16)))["max_gb"])
            except (ValueError, KeyError, TypeError):
                raise Refused(400, "That request doesn't make sense.")
            return self._json(200, st.info())
        if path == "/api/shares":
            if self.command == "GET":
                return self._json(200, {"shares": [_public(s) for s in st.all()]})
            if self.command == "POST":
                try:
                    d = json.loads(self._read(self._length(1 << 16)))
                    s = st.create(d["name"], d["expires"], _limit(d),
                                  d.get("password", ""), str(d.get("key", "")))
                except (ValueError, KeyError, TypeError):
                    raise Refused(400, "That request doesn't make sense.")
                return self._json(200, _public(s))
        m = PATH_ID.match(path)
        if m and self.command == "PUT" and not m[2]:
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if not q.get("offset", "").isdigit():
                raise Refused(400, "Which part is this?")
            size = st.append(m[1], int(q["offset"]), self._length(MAX_PART), self._read,
                             self.headers.get("X-Share-Key") or "")
            return self._json(200, {"size": size})
        if m and self.command == "POST" and m[2] == "/options":
            try:
                s = st.options(m[1], json.loads(self._read(self._length(1 << 16))))
            except (ValueError, TypeError):
                raise Refused(400, "That request doesn't make sense.")
            return self._json(200, _public(s))
        if m and self.command == "POST" and m[2]:
            return self._json(200, _public(st.finish(m[1])))
        if m and self.command == "DELETE" and not m[2]:
            st.delete(m[1])
            return self._json(200, {})
        raise Refused(404, "No such command.")

    def _shared(self, sid):
        """curl and friends get the file. Browsers get a page that starts the download by
        itself: chat apps and mail scanners open links to preview them, and that must not use
        up a one-time link."""
        m = LINK.match(sid)
        s = self.store.get(m[1]) if m else None
        if s is None or not s["ready"] or not self.store.secret_ok(s, m[2]):
            return self._sorry(404, "This link has been used or has expired.")
        note = ""
        if self.command == "POST" or (self.command == "GET" and self._direct()):
            given = self._password()
            if self.store.password_ok(s, given):
                return self._download(s["id"], m[2])
            note = "That password isn't right." if given else "Enter the password."
            if self._direct():
                return self._send(401, (note + " With curl: curl -u x -OJ and the link\n").encode(),
                                  "text/plain; charset=utf-8",
                                  [("WWW-Authenticate", 'Basic realm="Caracal Share"')])
        locked = bool(s["password"])
        # With a password even the name stays private until it's given
        title = "This file needs a password" if locked else s["name"]
        body = ("<h1>%s</h1><p>%s</p><form method=\"post\">%s<button>Download</button></form>"
                % (html.escape(title), html.escape(note) if locked else _size(s["size"]),
                   '<input type="password" name="password" aria-label="Password" '
                   'placeholder="Password" autofocus required>' if locked else "")
                + ("<p>This link works for %s.</p>" % ("one more download" if s["downloads"] else
                                                       "one download")
                   if s["once"] - s["downloads"] == 1 else ""))
        self._page(403 if note else 200, title, body,
                   "" if locked else "document.forms[0].submit()")

    def _password(self):
        """From the page's form, or curl -u anything:password."""
        if self.command == "POST":
            n = self.headers.get("Content-Length") or "0"
            text = self._read(self._length(4096)) if n != "0" else b""
            form = urllib.parse.parse_qs(text.decode("utf-8", "replace"))
            return form.get("password", [""])[0]
        kind, _, value = (self.headers.get("Authorization") or "").partition(" ")
        try:
            return base64.b64decode(value).decode("utf-8").partition(":")[2] \
                if kind.lower() == "basic" else ""
        except ValueError:
            return ""

    def _download(self, sid, secret):
        s = self.store.begin(sid)
        if s is None:
            return self._sorry(404, "This link has been used or has expired.")
        complete = False
        try:
            with open(self.store.path(sid), "rb") as fh:
                plain = re.sub(r'[^ -~]|["\\%]', "_", s["name"])
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(s["size"]))
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                 % (plain, urllib.parse.quote(s["name"], safe="")))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store, no-transform")
                self.send_header("X-Accel-Buffering", "no")     # nginx: pass it on as it comes
                self.send_header("Accept-Ranges", "none")
                self.send_header("Connection", "close")
                self.end_headers()
                left, crypt = s["size"], _cipher(secret)
                while left:
                    data = fh.read(min(left, 1 << 20))
                    if not data:
                        return
                    self.wfile.write(crypt(data))
                    left -= len(data)
            # Closed normally by the other side: it arrived. Reset or silence: it may not have.
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            while self.connection.recv(4096):
                pass
            complete = True
        finally:
            self.store.end(s, complete)


def _public(s):
    return {"id": s["id"], "path": "/s/" + s["id"], "name": s["name"], "size": s["size"],
            "created": s["created"], "expires": s["expires"], "once": bool(s["once"]), "limit": s["once"],
            "ready": bool(s["ready"]), "downloads": s["downloads"],
            "password": bool(s["password"])}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if not isinstance(exc, (ConnectionError, TimeoutError)) and \
                getattr(exc, "errno", None) != errno.ENOTCONN:      # they hung up
            print("Error: %s: %s" % (type(exc).__name__, exc), flush=True)


def make_server(store, port, host=""):
    return Server((host, port), type("Bound", (Handler,), {"store": store}))


def _drop_root(folder):
    """Started as root (the image does): become the owner of the data folder, or PUID:PGID when
    that's set or root owns it (Docker just made it)."""
    if not hasattr(os, "getuid") or os.getuid() != 0:
        return
    st = os.stat(folder)
    uid = int(os.environ.get("PUID") or st.st_uid or 1000)
    gid = int(os.environ.get("PGID") or st.st_gid or 1000)
    for d, dirs, files in os.walk(folder):
        for p in [d] + [os.path.join(d, f) for f in files]:
            os.chown(p, uid, gid, follow_symlinks=False)
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)


def main():
    if "--selftest" in sys.argv:         # while the image is built: everything it needs is there
        assert _hash("x") and _cipher("x")(b"x")
        return
    folder = os.environ.get("DATA_DIR", "/data")
    os.makedirs(folder, exist_ok=True)
    _drop_root(folder)
    os.umask(0o077)
    store = Store(folder, float(os.environ["MAX_GB"]) if os.environ.get("MAX_GB") else None,
                  float(os.environ.get("MAX_DAYS", 30)), os.environ.get("SHARE_KEY", ""),
                  os.environ.get("OPEN_ON_START", "").strip().lower() in ("1", "true", "yes", "on"))
    srv = make_server(store, int(os.environ.get("PORT", 8080)))

    def tidy():
        while True:
            try:
                store.tidy()
            except (OSError, sqlite3.Error) as exc:
                print("Tidying up failed: %s" % exc, flush=True)
            time.sleep(60)
    threading.Thread(target=tidy, daemon=True).start()
    print("Caracal Share %s is running. %s" % (VERSION, "Connected to Caracal." if store.claimed()
          else "Not connected yet: enter this server's address in Caracal → Preferences → Sharing "
               "within 15 minutes."), flush=True)
    if store.claimed() and store.open_on_start:
        print("Any computer can connect without a code in the next 15 minutes (OPEN_ON_START is "
              "on): Caracal → Preferences → Sharing → Connect", flush=True)
    elif store.claimed():
        # Short-lived: logs get kept, copied and shipped elsewhere
        print("To connect another computer in the next 15 minutes: Caracal → Preferences → "
              "Sharing → Use a code\n\n    Code: %s\n\nRestart the container for a new code."
              % store.code, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
