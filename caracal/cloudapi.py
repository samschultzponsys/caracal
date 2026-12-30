# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Server features of Nextcloud-style cloud drives (no Qt, standard library only):
share links (OCS sharing API), previous versions and the server's trash (WebDAV), server
search and server thumbnails. Uses the location's own sign-in (its app password, read from
its private rclone config with `rclone reveal`); secrets are never logged or kept."""

import base64
import email.utils
import json
import os
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from caracal import compat, user_mounts

USER_AGENT = "Caracal (Linux file manager)"
NS = {"d": "DAV:", "oc": "http://owncloud.org/ns", "nc": "http://nextcloud.org/ns"}

SERVER_PATH = "server:"
_SEPS = "/\\" if compat.WINDOWS else "/"
COPIES = "Shared from Caracal"      # folder on the drive for copies of files from elsewhere


class ApiError(Exception):
    pass


def supported(loc):
    """Nextcloud and FileRun (which speaks the same APIs) cloud drives, and WebDAV
    locations set to the Nextcloud vendor."""
    s = loc.spec
    return (s.get("type") == "cloud" and s.get("product") in ("nextcloud", "filerun")) or \
        (s.get("type") == "webdav" and s.get("vendor") == "nextcloud")


class Account:
    def __init__(self, loc, password=None):
        if not supported(loc):
            raise ApiError("%s isn't a Nextcloud drive." % loc.name)
        self.loc = loc
        url = loc.spec.get("url", "")
        if "/remote.php/" not in url:
            raise ApiError("Couldn't work out %s's server address." % loc.name)
        self.server = url.split("/remote.php/", 1)[0].rstrip("/")
        self.files_url = url if url.endswith("/") else url + "/"
        self.user = loc.spec.get("user", "")
        # the DAV user id is the part after .../dav/files/ (it can differ from the login)
        parts = [p for p in urllib.parse.urlparse(self.files_url).path.split("/") if p]
        self.dav_user = self.user
        if "files" in parts[:-1]:
            self.dav_user = urllib.parse.unquote(parts[parts.index("files") + 1])
        self.password = password if password is not None else _password(loc)

    # -- plumbing ---------------------------------------------------------------

    def _auth(self):
        tok = base64.b64encode(("%s:%s" % (self.user, self.password)).encode()).decode()
        return "Basic " + tok

    def request(self, method, url, body=None, headers=None, timeout=20, limit=4 << 20):
        h = {"User-Agent": USER_AGENT, "Authorization": self._auth()}
        h.update(headers or {})
        if isinstance(body, str):
            body = body.encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=ssl.create_default_context()) as r:
                return r.status, r.read(limit)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise ApiError("The server didn't accept %s's sign-in." % self.loc.name)
            if exc.code == 429:
                raise ApiError("The server is limiting requests right now. Try again in a minute.")
            try:
                return exc.code, exc.read(64 * 1024) if exc.fp else b""
            except OSError:         # it hung up right after refusing: the code is enough
                return exc.code, b""
        except (urllib.error.URLError, OSError) as exc:
            raise ApiError("Couldn't reach the server: %s" % getattr(exc, "reason", exc))

    def rel(self, path):
        if path.startswith(SERVER_PATH):          # a copy on a server without a drive here
            return path[len(SERVER_PATH):]
        mp = (self.loc.mount_point or "").rstrip("/\\")
        rest = path[len(mp):]
        if not mp or not path.startswith(mp) or (rest and rest[0] not in _SEPS):
            raise ApiError("That isn't on %s." % self.loc.name)
        return (rest.replace("\\", "/") if compat.WINDOWS else rest).lstrip("/")

    def file_url(self, rel):
        return self.files_url + urllib.parse.quote(rel)

    def _ocs(self, method, endpoint, params=None):
        url = self.server + "/ocs/v2.php/" + endpoint
        body = None
        if method == "GET" and params:
            url += "?" + urllib.parse.urlencode(params)
        elif params:
            body = urllib.parse.urlencode(params)
        status, data = self.request(method, url + ("&" if "?" in url else "?") + "format=json",
                                    body, {"OCS-APIRequest": "true", "Accept": "application/json",
                                           "Content-Type": "application/x-www-form-urlencoded"})
        try:
            ocs = json.loads(data.decode("utf-8"))["ocs"]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            if status == 404:
                raise ApiError("This server doesn't offer that to apps.")
            raise ApiError("The server sent an unexpected answer (HTTP %s)." % status)
        code = _int(ocs.get("meta", {}).get("statuscode", 200))
        if not 200 <= code < 300 and code != 100:
            exc = ApiError(ocs.get("meta", {}).get("message") or "The server said no.")
            exc.status = code
            raise exc
        return ocs.get("data")

    def propfind(self, url, props, depth=1):
        body = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns" '
                'xmlns:nc="http://nextcloud.org/ns"><d:prop>%s</d:prop></d:propfind>'
                % "".join("<%s/>" % p for p in props))
        status, data = self.request("PROPFIND", url, body, {"Depth": str(depth),
                                                            "Content-Type": "application/xml"})
        if status == 404:
            return []
        if status != 207:
            raise ApiError("The server answered HTTP %s." % status)
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise ApiError("The server sent an unreadable answer.")
        out = []
        for resp in root.findall("d:response", NS):
            href = urllib.parse.unquote(resp.findtext("d:href", "", NS))
            got = {}
            for ps in resp.findall("d:propstat", NS):
                if "200" not in (ps.findtext("d:status", "", NS) or ""):
                    continue
                prop = ps.find("d:prop", NS)
                for el in list(prop) if prop is not None else []:
                    tag = el.tag.split("}", 1)[-1]
                    got[tag] = el if tag == "resourcetype" else (el.text or "")
            out.append((href, got))
        return out

    def href_url(self, href):
        u = urllib.parse.urlparse(self.server)
        return "%s://%s%s" % (u.scheme, u.netloc, urllib.parse.quote(href))

    # -- share links ---------------------------------------------------------------

    SHARES = "apps/files_sharing/api/v1/shares"

    def find_link(self, path):
        """The public link a file or folder has already, or None: {"id", "url", "password"
        (bool), "expires" ("yyyy-mm-dd" or ""), "edit"}. With several, a plain one first."""
        rel = "/" + self.rel(path)
        try:
            data = self._ocs("GET", self.SHARES, {"path": rel, "reshares": "true"})
        except ApiError as exc:
            if getattr(exc, "status", 0) == 404:      # nothing shared (or not uploaded yet)
                return None
            raise
        if isinstance(data, dict):
            data = [data] if "share_type" in data else list(data.values())
        name = os.path.basename(rel)
        links = []
        for s in data or []:
            if not isinstance(s, dict) or str(s.get("share_type")) != "3":
                continue
            where = str(s.get("path") or "").rstrip("/")
            if where and os.path.basename(where) != name:
                continue                              # a server that ignores the path filter
            link = self._link(s)
            if link["url"]:
                links.append(link)
        links.sort(key=lambda k: (k["password"], bool(k["expires"])))
        return links[0] if links else None

    def _link(self, s):
        url = s.get("url") or ""
        if not url and s.get("token"):
            tail = "/wl/?id=" if self.loc.spec.get("product") == "filerun" else "/index.php/s/"
            url = self.server + tail + urllib.parse.quote(str(s["token"]))
        return {"id": str(s.get("id") or ""), "url": url,
                "password": bool(s.get("password") or s.get("share_with")),
                "expires": str(s.get("expiration") or "")[:10],
                "edit": bool(_int(s.get("permissions")) & 2)}

    def create_link(self, path, password="", expire="", can_edit=False):
        """Make a public link; returns it like find_link()."""
        params = {"path": "/" + self.rel(path), "shareType": 3,
                  "permissions": 15 if can_edit else 1}
        if password:
            params["password"] = password
        if expire:
            params["expireDate"] = expire
        try:
            data = self._ocs("POST", self.SHARES, params)
        except ApiError as exc:
            if "already" in str(exc).lower():
                raise ApiError("This already has a web link, but the server didn't tell Caracal "
                               "what it is. Open the drive's website to see or remove it.")
            raise
        link = self._link(data) if isinstance(data, dict) else {"url": ""}
        if not link["url"]:
            raise ApiError("The server didn't return a link.")
        return link

    def update_link(self, path, link, password=None, expire=None, can_edit=None):
        """Change an existing link; the address stays the same. None leaves a setting alone,
        "" removes the password or the expiry date. Returns the link as the server has it."""
        params = {}
        if password is not None:
            params["password"] = password
        if expire is not None:
            params["expireDate"] = expire
        if can_edit is not None:
            params["permissions"] = 15 if can_edit else 1
        if not params:
            return link
        if not link.get("id"):
            raise ApiError("The server didn't say how to change this link.")
        self._ocs("PUT", "%s/%s" % (self.SHARES, urllib.parse.quote(link["id"])), params)
        now = self.find_link(path)
        if now is None:
            raise ApiError("The link is gone from the server.")
        # never let someone believe a link is protected when the server ignored the change
        if (password is not None and now["password"] != bool(password)) or \
                (expire is not None and now["expires"] != expire) or \
                (can_edit is not None and now["edit"] != can_edit):
            raise ApiError("The server didn't confirm every change. Check the link's settings on "
                           "its website before you send it.")
        return now

    def delete_link(self, link):
        if not link.get("id"):
            raise ApiError("The server didn't say how to remove this link.")
        self._ocs("DELETE", "%s/%s" % (self.SHARES, urllib.parse.quote(link["id"])))

    # -- copies of files from elsewhere, to share them ------------------------------------

    def share_folder(self):
        """The folder on the drive that copies go in. FileRun can show "@Home", "@Shares"…
        at the top, where nothing can be created: then it's inside @Home."""
        home = self.propfind(self.file_url("@Home"), ["d:resourcetype"], depth=0) \
            if self.loc.spec.get("product") == "filerun" else []
        return ("@Home/" if home else "") + COPIES

    def free_name(self, folder, src):
        """Where a copy of src goes in `folder` on the drive: its own name, unless something
        different has that name (an older link would then serve the wrong file)."""
        name = os.path.basename(src.rstrip("/"))
        base, ext = (name, "") if os.path.isdir(src) else os.path.splitext(name)
        st = os.stat(src)
        for n in range(1, 1000):
            rel = "%s/%s" % (folder, name if n == 1 else "%s (%d)%s" % (base, n, ext))
            got = self.propfind(self.file_url(rel), ["d:getcontentlength", "d:getlastmodified",
                                                     "d:resourcetype"], depth=0)
            if not got:
                return rel
            p = got[0][1]
            if not os.path.isdir(src) and _int(p.get("getcontentlength")) == st.st_size and \
                    abs(_http_time(p.get("getlastmodified")) - st.st_mtime) < 2:
                return rel                            # the same file, shared before
        raise ApiError("Too many copies of %s are on the drive already." % name)

    def upload_copy(self, src, progress=lambda pct: None, cancelled=lambda: False):
        """Copy a file or folder from this computer straight to the server (not through the
        mounted drive, so it has arrived when this returns). Returns its path on the drive."""
        rel = self.free_name(self.share_folder(), src)
        if self.loc.id == "webaccount":
            self._upload_http(src, rel, progress, cancelled)
            return SERVER_PATH + rel
        cmd = ["rclone", "--config", user_mounts.rclone_conf(self.loc.id),
               "copy" if os.path.isdir(src) else "copyto", "--stats", "1s", "--use-json-log",
               "--stats-log-level", "NOTICE", "--retries", "2", "--", src, "loc:" + rel]
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, text=True, errors="replace")
        except OSError:
            raise ApiError("rclone isn't available to upload the file.")
        error = ""
        try:
            for line in proc.stderr:              # at least one line a second (--stats)
                if cancelled():
                    raise ApiError("Stopped.")
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                st = msg.get("stats")
                if isinstance(st, dict) and st.get("totalBytes"):
                    progress(min(99, int(100 * (st.get("bytes") or 0) / st["totalBytes"])))
                elif msg.get("level") in ("error", "critical") and msg.get("msg"):
                    error = str(msg["msg"]).strip()
        finally:
            if proc.poll() is None and cancelled():
                proc.terminate()
            proc.stderr.close()
            code = proc.wait()
        if code != 0:
            raise ApiError("The upload failed: %s" % (error or "rclone stopped (%d)" % code))
        path = os.path.join(self.loc.mount_point, rel)
        refresh(self.loc, path)
        return path

    def _upload_http(self, src, rel, progress, cancelled):
        """upload_copy without rclone (Windows): plain WebDAV."""
        parts = rel.split("/")
        for n in range(1, len(parts)):
            self._mkcol("/".join(parts[:n]))
        try:
            if os.path.isdir(src):
                self._mkcol(rel)
                files = []
                for d, _dirs, names in os.walk(src):
                    sub = os.path.relpath(d, src).replace(os.sep, "/")
                    to = rel if sub == "." else rel + "/" + sub
                    if sub != ".":
                        self._mkcol(to)
                    files += [(os.path.join(d, f), to + "/" + f) for f in names
                              if os.path.isfile(os.path.join(d, f))]
            else:
                files = [(src, rel)]
            total, before = max(1, sum(os.path.getsize(p) for p, _t in files)), 0
            for path, to in files:
                with open(path, "rb") as fh:
                    st = os.fstat(fh.fileno())
                    body = _Body(fh, st.st_size, cancelled, lambda n, b=before: progress(
                        min(99, 100 * (b + n) // total)))
                    status, _d = self.request("PUT", self.file_url(to), body, {
                        "Content-Length": str(st.st_size), "X-OC-Mtime": str(int(st.st_mtime)),
                        "Content-Type": "application/octet-stream"}, timeout=600)
                if status not in (200, 201, 204):
                    raise ApiError("The upload failed: %s" % {
                        413: "the server doesn't accept files this big.",
                        507: "the drive is full.", 403: "the server doesn't allow it."}.get(
                            status, "the server answered HTTP %d." % status))
                before += st.st_size
        except OSError as exc:
            raise ApiError("Couldn't read %s: %s" % (src, exc.strerror or exc))

    def _mkcol(self, rel):
        status, _d = self.request("MKCOL", self.file_url(rel))
        if status not in (201, 405):              # 405: it's there already
            raise ApiError("Couldn't make the folder %s (HTTP %d)." % (rel, status))

    # -- previous versions ------------------------------------------------------------

    def file_id(self, path):
        res = self.propfind(self.file_url(self.rel(path)), ["oc:fileid"], depth=0)
        fid = res[0][1].get("fileid") if res else ""
        if not fid:
            raise ApiError("The server doesn't know that file.")
        return fid

    def versions(self, path):
        """Earlier versions, newest first: [{"href", "modified", "size"}]."""
        fid = self.file_id(path)
        url = "%s/remote.php/dav/versions/%s/versions/%s" % (
            self.server, urllib.parse.quote(self.dav_user), fid)
        out = []
        for href, p in self.propfind(url, ["d:getlastmodified", "d:getcontentlength"]):
            if href.rstrip("/").endswith("/versions/" + fid):
                continue
            out.append({"href": href, "modified": _http_time(p.get("getlastmodified")),
                        "size": _int(p.get("getcontentlength"))})
        out.sort(key=lambda v: -v["modified"])
        return out

    def restore_version(self, version):
        dest = "%s/remote.php/dav/versions/%s/restore/target" % (
            self.server, urllib.parse.quote(self.dav_user))
        status, _ = self.request("MOVE", self.href_url(version["href"]), None,
                                 {"Destination": dest})
        if status not in (201, 204):
            raise ApiError("The server couldn't restore that version (HTTP %s)." % status)

    def download(self, href, dest, limit=2 << 30):
        status, data = self.request("GET", self.href_url(href), timeout=120, limit=limit)
        if status != 200:
            raise ApiError("Download failed (HTTP %s)." % status)
        with open(dest, "wb") as fh:
            fh.write(data)
        return dest

    # -- server trash ----------------------------------------------------------------

    def trash(self):
        """Deleted items on the server: [{"href", "name", "where", "deleted", "size", "dir"}]."""
        url = "%s/remote.php/dav/trashbin/%s/trash" % (self.server,
                                                       urllib.parse.quote(self.dav_user))
        out = []
        for href, p in self.propfind(url, ["nc:trashbin-filename", "nc:trashbin-original-location",
                                           "nc:trashbin-deletion-time", "d:getcontentlength",
                                           "d:resourcetype", "oc:size"]):
            if href.rstrip("/").endswith("/trash"):
                continue
            rt = p.get("resourcetype")
            is_dir = rt is not None and not isinstance(rt, str) and \
                rt.find("d:collection", NS) is not None
            out.append({"href": href, "name": p.get("trashbin-filename") or href.rsplit("/", 1)[-1],
                        "where": p.get("trashbin-original-location", ""),
                        "deleted": _int(p.get("trashbin-deletion-time")),
                        "size": _int(p.get("getcontentlength") or p.get("size")), "dir": is_dir})
        out.sort(key=lambda t: -t["deleted"])
        return out

    def restore_trash(self, item):
        name = item["href"].rstrip("/").rsplit("/", 1)[-1]
        dest = "%s/remote.php/dav/trashbin/%s/restore/%s" % (
            self.server, urllib.parse.quote(self.dav_user), urllib.parse.quote(name))
        status, _ = self.request("MOVE", self.href_url(item["href"]), None, {"Destination": dest})
        if status not in (201, 204):
            raise ApiError("The server couldn't restore %s (HTTP %s)." % (item["name"], status))

    def delete_trash(self, item):
        status, _ = self.request("DELETE", self.href_url(item["href"]))
        if status not in (200, 204):
            raise ApiError("The server couldn't delete %s (HTTP %s)." % (item["name"], status))

    # -- search and thumbnails ---------------------------------------------------------

    def search(self, term, limit=200):
        """Names matching term anywhere on the server (WebDAV SEARCH): [(path, size, mtime, dir)]."""
        root = "/files/%s" % self.dav_user
        body = ('<?xml version="1.0"?><d:searchrequest xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
                '<d:basicsearch><d:select><d:prop><d:getlastmodified/><d:getcontentlength/>'
                '<d:resourcetype/></d:prop></d:select><d:from><d:scope><d:href>%s</d:href>'
                '<d:depth>infinity</d:depth></d:scope></d:from><d:where><d:like><d:prop>'
                '<d:displayname/></d:prop><d:literal>%%%s%%</d:literal></d:like></d:where>'
                '<d:orderby/><d:limit><d:nresults>%d</d:nresults></d:limit></d:basicsearch>'
                '</d:searchrequest>' % (_xml(root), _xml(term.replace("%", "")), limit))
        status, data = self.request("SEARCH", self.server + "/remote.php/dav/", body,
                                    {"Content-Type": "text/xml"}, timeout=30)
        if status == 405 or status == 501:
            raise ApiError("This server doesn't support searching.")
        if status != 207:
            raise ApiError("Search failed (HTTP %s)." % status)
        try:
            tree = ET.fromstring(data)
        except ET.ParseError:
            raise ApiError("The server sent an unreadable answer.")
        base = urllib.parse.unquote(urllib.parse.urlparse(self.files_url).path)
        out = []
        for resp in tree.findall("d:response", NS):
            href = urllib.parse.unquote(resp.findtext("d:href", "", NS))
            if not href.startswith(base):
                continue
            rel = href[len(base):].strip("/")
            if not rel:
                continue
            prop = resp.find("d:propstat/d:prop", NS)
            size = _int(prop.findtext("d:getcontentlength", "", NS)) if prop is not None else 0
            mtime = _http_time(prop.findtext("d:getlastmodified", "", NS)) if prop is not None else 0
            is_dir = prop is not None and prop.find("d:resourcetype/d:collection", NS) is not None
            out.append((os.path.join(self.loc.mount_point, rel), size, mtime, is_dir))
        return out

    def thumbnail(self, path, edge=256):
        """PNG/JPEG bytes of the server's preview of a file, or None."""
        rel = self.rel(path)
        url = "%s/index.php/core/preview.png?%s" % (self.server, urllib.parse.urlencode(
            {"file": "/" + rel, "x": edge, "y": edge, "a": 1}))
        status, data = self.request("GET", url, timeout=15, limit=4 << 20)
        return data if status == 200 and data[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0",
                                                      b"\xff\xd8\xff\xe1", b"\xff\xd8\xff\xdb") \
            else None


class _Body:
    """A file as a request body, with progress and a way to stop."""

    def __init__(self, fh, size, cancelled, sent):
        self.fh, self.left, self.cancelled, self.sent, self.done = fh, size, cancelled, sent, 0

    def read(self, n=-1):
        if self.cancelled():
            raise ApiError("Stopped.")
        data = self.fh.read(min(self.left, 1 << 20 if n < 0 else max(n, 1 << 16)))
        self.left -= len(data)
        self.done += len(data)
        self.sent(self.done)
        return data


def _xml(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _int(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _http_time(text):
    try:
        return email.utils.parsedate_to_datetime(text).timestamp() if text else 0
    except (TypeError, ValueError):
        return 0


def _password(loc):
    """The location's password from its private rclone config (stored obscured)."""
    if loc.id == "webaccount":
        from caracal import webaccount
        conf = webaccount.load()
        if conf is None:
            raise ApiError("You're signed out: see Preferences → Sharing.")
        return conf["password"]
    try:
        with open(user_mounts.rclone_conf(loc.id), encoding="utf-8") as fh:
            conf = dict(l.split(" = ", 1) for l in fh.read().splitlines() if " = " in l)
    except OSError:
        raise ApiError("%s's settings couldn't be read." % loc.name)
    obscured = conf.get("pass", "").strip()
    if not obscured:
        raise ApiError("%s has no saved password." % loc.name)
    try:
        proc = subprocess.run(["rclone", "reveal", obscured], capture_output=True, text=True,
                              timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise ApiError("rclone isn't available to read the saved password.")
    if proc.returncode != 0:
        raise ApiError("The saved password couldn't be read.")
    return proc.stdout.rstrip("\n")


def refresh(loc, path):
    """Tell rclone a file or folder changed on the server (after a restore)."""
    try:
        rel = os.path.relpath(path, loc.mount_point)
        parent = os.path.dirname(rel)
        user_mounts.rc_call(loc.id, "vfs/forget", {"dir": parent} if parent and parent != "."
                            else {}, timeout=5)
        user_mounts.rc_call(loc.id, "vfs/refresh", {"dir": parent if parent != "." else ""},
                            timeout=15)
    except user_mounts.LocationError:
        pass
