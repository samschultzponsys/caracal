# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Client for Caracal Share (server/share, a small container you run yourself): upload a file
or folder, get a link that works from anywhere. No Qt, standard library only. The address and
key are kept in one private file on this computer (never in the synced settings)."""

import base64
import ipaddress
import json
import os
import re
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from caracal import compat, directshare, tls, user_mounts

USER_AGENT = "Caracal"
PART = 32 << 20             # below the 100 MB that Cloudflare lets through
MIN_PART = 512 << 10
SETUP_URL = "https://github.com/samschultzponsys/caracal/blob/main/server/share/README.md"

SHORT_CODE = re.compile(r"^[A-Za-z0-9]{4}[ -]?[A-Za-z0-9]{4}$")     # from the container's log
POLL = 2.0
TOO_OLD = "Update the caracal-share container for this, or use Copy code on the connected computer."


class ServerError(Exception):
    status = 0
    cut_off = False         # the other side closed the connection on us
    data = {}


def _file():
    return os.path.join(user_mounts.secrets_dir(), "share-server")


def read_private(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if compat.WINDOWS:
        from caracal.win import dpapi
        text = dpapi.unprotect(base64.b64decode(text)).decode("utf-8")
    return text


def write_private(path, text):
    """Only for this user: file rights on Linux, DPAPI on Windows."""
    if compat.WINDOWS:
        from caracal.win import dpapi
        text = base64.b64encode(dpapi.protect(text.encode("utf-8"))).decode("ascii")
    user_mounts._write_private(path, text)


def load():
    """{"url", "key"} of the connected server, or None."""
    try:
        conf = json.loads(read_private(_file()))
        return conf if conf.get("url") and conf.get("key") else None
    except (OSError, ValueError, AttributeError):
        return None


def save(url, key):
    write_private(_file(), json.dumps({"url": url, "key": key}))


def forget():
    user_mounts._remove(_file())


# The part of each link that decrypts its file. The server doesn't keep it, so this computer
# does, for My links.

def _load_keys():
    try:
        got = json.loads(read_private(_file() + "-links"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_keys(keys):
    write_private(_file() + "-links", json.dumps(keys))


def _with_url(conf, share, secret=None):
    """The share with its "url", "" when it was made on another computer."""
    secret = secret or _load_keys().get(share["id"])
    # A server from before 1.2 only knows one download or no limit
    share = dict(share, limit=share.get("limit", int(share["once"])), old="limit" not in share)
    return dict(share, url="%s%s-%s" % (conf["url"], share["path"], secret) if secret else "")


def normalize(text):
    """"share.example.com" -> "https://share.example.com". Plain http only inside a network."""
    text = text.strip()
    if "://" not in text:
        text = "https://" + text
    u = urllib.parse.urlsplit(text)
    try:
        host = u.hostname if u.port is None or u.port else None
    except ValueError:
        host = None
    if u.scheme not in ("http", "https") or not host or u.username or " " in text:
        raise ServerError("Enter the server's address, like share.example.com.")
    if u.scheme == "http" and not _local(host):
        raise ServerError("Use https:// for a server on the internet: over http, others could "
                          "read your files and the key.")
    return "%s://%s%s" % (u.scheme, u.netloc.lower(), u.path.rstrip("/"))


def _local(host):
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".home.arpa", ".internal"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Following one would hand the key to whatever address it names."""

    def redirect_request(self, *_a):
        return None


def _call(url, key, method, path, body=None, timeout=30, secret=""):
    head = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if secret:
        head["X-Share-Key"] = secret
    if key:
        head["Authorization"] = "Bearer " + key
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        head["Content-Type"] = "application/json"
    elif body is not None:
        head["Content-Type"] = "application/octet-stream"
    elif method in ("POST", "PUT"):
        body = b""
    opener = urllib.request.build_opener(
        _NoRedirect, urllib.request.HTTPSHandler(context=tls.context()))
    try:
        with opener.open(urllib.request.Request(url + path, body, head, method=method),
                         timeout=timeout) as r:
            status, data = r.status, r.read(1 << 20)
    except urllib.error.HTTPError as exc:
        with exc:
            status = exc.code
            try:
                data = exc.read(1 << 16)
            except OSError:         # it hung up right after refusing: the code is enough
                data = b""
        if 300 <= status < 400:
            raise ServerError("%s redirects to another page (%s). The share server can't be "
                              "behind a login page." % (url, urllib.parse.urlsplit(
                                  exc.headers.get("Location") or "").netloc or "no address"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        err = ServerError("Couldn't reach %s: %s" % (url, getattr(exc, "reason", exc)))
        why = getattr(exc, "reason", exc)
        err.cut_off = isinstance(why, ConnectionError) and \
            not isinstance(why, ConnectionRefusedError)
        raise err from None
    try:
        got = json.loads(data)
        if not isinstance(got, dict):
            raise ValueError
    except ValueError:
        got = None
    if status == 200 and got is not None:
        return got
    if got is None and status in (502, 503, 504, 521, 522, 523):
        err = ServerError(
            "%s is set up, but its reverse proxy can't reach the container (HTTP %d). Check that "
            "the container is running, and that the proxy forwards with http (not https): to "
            "caracal-share port 8080 when both are on the same Docker network, or else to your "
            "server's IP address port 8090." % (url, status))
        err.status = status
        raise err
    err = ServerError((got or {}).get("error") or (
        "%s doesn't answer like a Caracal share server (HTTP %d)." % (url, status)))
    err.status, err.data = status, got or {}
    raise err


def _pair(url, **data):
    try:
        return _call(url, "", "POST", "/api/pair", dict(data, name=socket.gethostname()))
    except ServerError as exc:
        if exc.status == 401:       # before 1.3
            raise ServerError(TOO_OLD) from None
        raise


def _ask(url, waiting, cancelled):
    """Wait until a connected computer lets this one in; returns its key."""
    asked = _pair(url)
    waiting(asked["number"])
    while True:
        for _ in range(8):
            if cancelled():
                raise ServerError("Stopped.")
            time.sleep(POLL / 8)
        try:
            key = _pair(url, id=asked["id"]).get("key")
        except ServerError as exc:
            if exc.status and exc.status < 500:
                raise
            continue                # a hiccup on the way; the server ends the wait itself
        if key:
            return key


def allow(on=True):
    """Let other computers ask to be connected, for 10 minutes."""
    return _allow("POST", {"on": on})


def asked():
    """{"open": bool, "waiting": [{"number", "name"}]}"""
    return _allow("GET")


def answer(number, ok):
    return _allow("POST", {"number": number, "ok": ok})


def _allow(method, data=None):
    conf = _conf()
    try:
        return _call(conf["url"], conf["key"], method, "/api/allow", data)
    except ServerError as exc:
        if exc.status == 404 and exc.data.get("error") == "No such command.":
            raise ServerError(TOO_OLD) from None
        raise


def connect(address, key="", waiting=lambda number: None, cancelled=lambda: False):
    """Connect to a server and remember it. Without a key it's claimed, which only works for
    the first Caracal, soon after the container started; later ones have to be allowed on a
    connected computer: waiting(number) is called with the number shown there. `key` can also be
    the short code from the container's log. Returns the server's info."""
    url = normalize(address)
    key = key.strip()
    old = load()
    if not key and old and old["url"] == url:
        key = old["key"]
    if not key:
        try:
            key = _call(url, "", "POST", "/api/claim?name=" + urllib.parse.quote(
                socket.gethostname())).get("key") or ""
        except ServerError as exc:
            if exc.status != 409:
                raise
            key = _ask(url, waiting, cancelled)
        if not key:
            raise ServerError("The server didn't give a key.")
        save(url, key)          # it's only given once: keep it before anything else can fail
    elif SHORT_CODE.match(key):
        key = _pair(url, code=key).get("key") or ""
        save(url, key)
    info = _call(url, key, "GET", "/api/info")
    if info.get("app") != "caracal-share":
        raise ServerError("%s isn't a Caracal share server." % url)
    save(url, key)
    return info


def info():
    conf = _conf()
    return _call(conf["url"], conf["key"], "GET", "/api/info")


def _conf():
    conf = load()
    if conf is None:
        raise ServerError("No share server is set up (Preferences → Sharing).")
    return conf


def shares():
    conf = _conf()
    got = _call(conf["url"], conf["key"], "GET", "/api/shares").get("shares", [])
    keys, there = _load_keys(), {s["id"] for s in got}
    if set(keys) - there:
        _save_keys({k: v for k, v in keys.items() if k in there})
    return [_with_url(conf, s) for s in got]


def delete(sid):
    conf = _conf()
    _call(conf["url"], conf["key"], "DELETE", "/api/shares/" + sid)


class _Upload:
    """File-like: collects what's written and sends it in parts."""

    def __init__(self, conf, sid, secret, cancelled, sent):
        self.conf, self.sid, self.secret = conf, sid, secret
        self.cancelled, self.sent = cancelled, sent
        self.buf, self.offset, self.part = bytearray(), 0, PART

    def write(self, data):
        if self.cancelled():
            raise ServerError("Stopped.")
        self.buf += data
        while len(self.buf) >= self.part:
            self._push(self.part)
        return len(data)

    def flush(self):
        pass

    def finish(self):
        while self.buf:
            self._push(min(len(self.buf), self.part))

    def _push(self, n):
        tries = 0
        while True:
            if self.cancelled():
                raise ServerError("Stopped.")
            n = min(n, self.part)
            try:
                _call(self.conf["url"], self.conf["key"], "PUT", "/api/shares/%s?offset=%d"
                      % (self.sid, self.offset), bytes(self.buf[:n]), timeout=300,
                      secret=self.secret)
                break
            except ServerError as exc:
                # The reverse proxy's limit (nginx: 1 MB unless set). Some say 413, some just
                # hang up in the middle of the part.
                if (exc.status == 413 or exc.cut_off) and self.part > MIN_PART and n > MIN_PART:
                    self.part = max(MIN_PART, self.part // 2)
                    continue
                if exc.status == 409 and exc.data.get("size") == self.offset + n:
                    break                   # it had arrived; only the answer got lost
                tries += 1
                if tries > 4 or exc.status in (400, 401, 403, 404, 411, 413, 507):
                    raise
                time.sleep(2 ** tries / 2)
        del self.buf[:n]
        self.offset += n
        self.sent(self.offset)


def _limits(limit):
    """Downloads allowed (0: no limit) for the server. One from before 1.2 only reads "once"."""
    return {"limit": limit, "once": bool(limit)}


def _check_limit(share, limit):
    if limit > 1 and share.get("old", "limit" not in share):
        raise ServerError("Your share server is too old for a limit of %d downloads. Update the "
                          "caracal-share container, or choose 1 or no limit." % limit)


def set_max_gb(gb):
    conf = _conf()
    return _call(conf["url"], conf["key"], "POST", "/api/settings", {"max_gb": gb})


def change(share, **options):
    """Change a link: password ("" removes it), expires (a time), limit (downloads, 0: any). The address stays."""
    conf = _conf()
    if "limit" in options:
        _check_limit(share, options["limit"])
        options.update(_limits(options["limit"]))
    new = _call(conf["url"], conf["key"], "POST", "/api/shares/%s/options" % share["id"], options)
    return _with_url(conf, new)


def upload(paths, expires=None, limit=1, password="", progress=lambda pct: None, cancelled=lambda: False):
    """Upload a file (or a ZIP of a folder / several items) and return its share, with "url"."""
    conf = _conf()
    paths = [os.path.abspath(p) for p in paths]
    name, as_zip = directshare.download_name(paths)
    try:
        entries = directshare.zip_entries(paths) if as_zip else [(paths[0], name)]
        total = sum(os.path.getsize(p) for p, _n in entries if not os.path.isdir(p))
        secret = "".join(secrets.choice(directshare.ALPHABET) for _ in range(26))
        share = _call(conf["url"], conf["key"], "POST", "/api/shares",
                      dict(_limits(limit), name=name, expires=expires or time.time() + 86400,
                           password=password, key=secret))
        sid = share["id"]
        try:
            _check_limit(share, limit)
            out = _Upload(conf, sid, secret, cancelled,
                          lambda n: progress(min(99, 100 * n // max(total, 1))))
            if as_zip:
                with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as z:
                    for path, inner in entries:
                        z.write(path, inner)
            else:
                with open(paths[0], "rb") as fh:
                    while True:
                        data = fh.read(1 << 20)
                        if not data:
                            break
                        out.write(data)
            out.finish()
            share = _call(conf["url"], conf["key"], "POST", "/api/shares/%s/finish" % sid)
            _save_keys(dict(_load_keys(), **{sid: secret}))
        except BaseException:
            try:
                delete(sid)
            except ServerError:
                pass                    # the server drops unfinished uploads after a day
            raise
    except OSError as exc:
        raise ServerError("Couldn't read %s: %s" % (exc.filename or name, exc.strerror or exc))
    return _with_url(conf, share, secret)
