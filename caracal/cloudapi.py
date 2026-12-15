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

from caracal import user_mounts

USER_AGENT = "Caracal (Linux file manager)"
NS = {"d": "DAV:", "oc": "http://owncloud.org/ns", "nc": "http://nextcloud.org/ns"}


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
            return exc.code, exc.read(64 * 1024) if exc.fp else b""
        except (urllib.error.URLError, OSError) as exc:
            raise ApiError("Couldn't reach the server: %s" % getattr(exc, "reason", exc))

    def rel(self, path):
        mp = (self.loc.mount_point or "").rstrip("/")
        if not (path == mp or path.startswith(mp + "/")):
            raise ApiError("That isn't on %s." % self.loc.name)
        return path[len(mp):].lstrip("/")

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
        if status == 404:
            raise ApiError("This server doesn't offer that to apps.")
        try:
            ocs = json.loads(data.decode("utf-8"))["ocs"]
        except (ValueError, KeyError, UnicodeDecodeError):
            raise ApiError("The server sent an unexpected answer (HTTP %s)." % status)
        if not 200 <= int(ocs.get("meta", {}).get("statuscode", 200)) < 300 and \
                ocs.get("meta", {}).get("statuscode") != 100:
            raise ApiError(ocs.get("meta", {}).get("message") or "The server said no.")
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

    def share_link(self, path, password="", expire="", can_edit=False):
        """A public link to a file or folder (an existing one is reused). Returns the URL."""
        rel = "/" + self.rel(path)
        if not password and not expire and not can_edit:
            for s in self._ocs("GET", "apps/files_sharing/api/v1/shares",
                               {"path": rel, "reshares": "false"}) or []:
                if str(s.get("share_type")) == "3" and s.get("url") and not s.get("password") \
                        and not s.get("expiration"):
                    return s["url"]
        params = {"path": rel, "shareType": 3, "permissions": 15 if can_edit else 1}
        if password:
            params["password"] = password
        if expire:
            params["expireDate"] = expire
        data = self._ocs("POST", "apps/files_sharing/api/v1/shares", params)
        if not isinstance(data, dict) or not data.get("url"):
            raise ApiError("The server didn't return a link.")
        return data["url"]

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
