# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Share link…: web links against a stand-in server that behaves like FileRun (one link per
item, a second is refused), copies uploaded with the real rclone, and direct downloads."""
import http.client
import http.server
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from unittest import mock

from caracal import cloudapi, directshare, user_mounts
from caracal.user_mounts import Location

LID = "a0a8906c-2967-47d4-93b4-aa9cd5c9b865"
HAVE_QT = importlib.util.find_spec("PySide6") is not None
FILES = "/remote.php/dav/files/sam/"


class FakeFileRun(http.server.BaseHTTPRequestHandler):
    """OCS share API; WebDAV requests go on to `rclone serve webdav` when there is one."""
    links, dav, ignore_put = {}, None, False

    def log_message(self, *_a):
        pass

    def _reply(self, code, message, data=None):
        body = json.dumps({"ocs": {"meta": {"statuscode": code, "message": message},
                                   "data": data if data is not None else []}}).encode()
        self.send_response(200 if code == 200 else code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _any(self):
        u = urllib.parse.urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not u.path.startswith("/ocs/"):
            return self._forward(body)
        p = dict(urllib.parse.parse_qsl(body.decode() or u.query, keep_blank_values=True))
        links = self.links
        if self.command == "GET":
            return self._reply(200, "OK", [s for s in links.values() if s["path"] == p["path"]])
        if self.command == "POST":
            if any(s["path"] == p["path"] for s in links.values()):
                return self._reply(403, 'Failed to create web link on the file "x"!\n'
                                        "This file already has a web link!")
            n = str(len(links) + 1)
            links[n] = {"id": n, "share_type": 3, "path": p["path"], "permissions": 1,
                        "url": "https://c.example/wl/?id=" + n, "password": None,
                        "expiration": None}
        else:
            n = u.path.rsplit("/", 1)[1]
            if self.command == "DELETE":
                del links[n]
                return self._reply(200, "OK")
        if self.command == "POST" or not self.ignore_put:
            if "password" in p:
                links[n]["password"] = "***" if p["password"] else None
            if "expireDate" in p:
                links[n]["expiration"] = p["expireDate"] and p["expireDate"] + " 00:00:00"
            if "permissions" in p:
                links[n]["permissions"] = int(p["permissions"])
        self._reply(200, "OK", links[n])

    def _forward(self, body):
        if not self.dav:
            return self._reply(404, "Not found")
        c = http.client.HTTPConnection("127.0.0.1", self.dav, timeout=10)
        c.request(self.command, self.path, body, {k: v for k, v in self.headers.items()
                                                  if k.lower() != "transfer-encoding"})
        r = c.getresponse()
        data = r.read()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("content-length", "transfer-encoding", "connection"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PROPFIND = do_MKCOL = do_MOVE = _any


class WithServer(unittest.TestCase):
    def setUp(self):
        FakeFileRun.links, FakeFileRun.dav, FakeFileRun.ignore_put = {}, None, False
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeFileRun)
        threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.loc = Location({"id": LID, "name": "SpazcatDrive", "type": "cloud",
                             "product": "filerun", "mount_point": "/mnt/Cloud", "user": "sam",
                             "url": "http://127.0.0.1:%d%s" % (self.srv.server_port, FILES)},
                            "connected")
        self.acc = cloudapi.Account(self.loc, password="pw")


class LinkTests(WithServer):
    P = "/mnt/Cloud/Tools/OP_21.exe"

    def test_find_create_change_remove(self):
        self.assertIsNone(self.acc.find_link(self.P))
        made = self.acc.create_link(self.P, password="p", expire="2030-01-05")
        self.assertEqual((made["url"], made["password"], made["expires"], made["edit"]),
                         ("https://c.example/wl/?id=1", True, "2030-01-05", False))
        self.assertEqual(self.acc.find_link(self.P), made)
        with self.assertRaisesRegex(cloudapi.ApiError, "already has a web link"):
            self.acc.create_link(self.P)
        now = self.acc.update_link(self.P, made, password="", expire="")
        self.assertEqual((now["url"], now["password"], now["expires"]), (made["url"], False, ""))
        self.acc.delete_link(now)
        self.assertIsNone(self.acc.find_link(self.P))
        with self.assertRaises(cloudapi.ApiError):
            self.acc.find_link("/elsewhere/a.pdf")

    def test_ignored_password_is_reported(self):
        made = self.acc.create_link(self.P)
        FakeFileRun.ignore_put = True
        with self.assertRaisesRegex(cloudapi.ApiError, "didn't confirm"):
            self.acc.update_link(self.P, made, password="secret")

    def test_other_files_link_is_not_used(self):
        other = {"share_type": 3, "path": "/Tools/other.exe", "url": "https://c.example/x"}
        with mock.patch.object(self.acc, "_ocs", return_value=[other]):
            self.assertIsNone(self.acc.find_link(self.P))


@unittest.skipUnless(shutil.which("rclone"), "needs rclone")
class UploadTests(WithServer):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "server")
        os.makedirs(self.root)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen(["rclone", "serve", "webdav", self.root, "--addr",
                                 "127.0.0.1:%d" % port, "--baseurl", FILES.strip("/"),
                                 "--dir-cache-time", "0"], stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        FakeFileRun.dav = port
        conf = os.path.join(self.tmp, "rclone.conf")
        with open(conf, "w") as fh:
            fh.write("[loc]\ntype = webdav\nurl = %s\nvendor = owncloud\n" % self.loc.spec["url"])
        for name, value in (("rclone_conf", lambda _i: conf), ("rc_call", mock.Mock())):
            p = mock.patch.object(user_mounts, name, value)
            p.start()
            self.addCleanup(p.stop)

    def put(self, rel, data):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_file_and_folder(self):
        src = self.put("pc/a b's #1.bin", b"x" * 100000)
        got = self.acc.upload_copy(src)
        self.assertEqual(got, "/mnt/Cloud/Shared from Caracal/a b's #1.bin")
        on_server = os.path.join(self.root, "Shared from Caracal")
        self.assertEqual(os.listdir(on_server), ["a b's #1.bin"])
        self.put("pc/a b's #1.bin", b"different")       # same name, other contents: kept apart
        self.assertEqual(self.acc.upload_copy(src), "/mnt/Cloud/Shared from Caracal/a b's #1 (2).bin")
        self.assertEqual(os.path.getsize(os.path.join(on_server, "a b's #1.bin")), 100000)
        self.put("pc/dir/sub/f.txt", b"hi")
        self.assertEqual(self.acc.upload_copy(os.path.join(self.tmp, "pc/dir")),
                         "/mnt/Cloud/Shared from Caracal/dir")
        self.assertTrue(os.path.exists(os.path.join(on_server, "dir/sub/f.txt")))

    def test_home_folder_and_failure(self):
        os.makedirs(os.path.join(self.root, "@Home"))
        src = self.put("pc/f.txt", b"hi")
        self.assertEqual(self.acc.upload_copy(src), "/mnt/Cloud/@Home/Shared from Caracal/f.txt")
        with self.assertRaisesRegex(cloudapi.ApiError, "Stopped"):
            self.acc.upload_copy(self.put("pc/g.txt", b"hi"), cancelled=lambda: True)
        with mock.patch.object(self.acc, "free_name", return_value="x/y"), \
                mock.patch.object(user_mounts, "rclone_conf", lambda _i: "/nonexistent"), \
                self.assertRaisesRegex(cloudapi.ApiError, "upload failed"):
            self.acc.upload_copy(src)


class WebAccountTests(UploadTests):
    """The sign-in used on Windows: same links, uploads without rclone."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(user_mounts, "secrets_dir",
                              return_value=os.path.join(self.tmp, "secrets"))
        p.start()
        self.addCleanup(p.stop)
        self.loc.spec["id"] = "webaccount"

    def test_file_and_folder(self):
        src = self.put("pc/a b's #1.bin", os.urandom(3 << 20))
        pct = []
        with mock.patch("subprocess.Popen", side_effect=AssertionError("no rclone here")):
            got = self.acc.upload_copy(src, pct.append)
            self.assertEqual(self.acc.upload_copy(src), got) if self._same_time(src) else None
            self.put("pc/dir/sub/f.txt", b"hi")
            d = self.acc.upload_copy(os.path.join(self.tmp, "pc/dir"))
        self.assertEqual(got, "server:Shared from Caracal/a b's #1.bin")
        self.assertEqual(pct[-1], 99)
        on_server = os.path.join(self.root, "Shared from Caracal")
        with open(os.path.join(on_server, "a b's #1.bin"), "rb") as a, open(src, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertTrue(os.path.exists(os.path.join(on_server, "dir/sub/f.txt")))
        self.assertEqual(d, "server:Shared from Caracal/dir")
        link = self.acc.create_link(got)
        self.assertEqual(self.acc.find_link(got), link)
        self.assertEqual(FakeFileRun.links["1"]["path"], "/Shared from Caracal/a b's #1.bin")

    def _same_time(self, src):
        at = os.path.join(self.root, "Shared from Caracal", os.path.basename(src))
        return abs(os.path.getmtime(at) - os.path.getmtime(src)) < 2

    def test_home_folder_and_failure(self):
        with self.assertRaisesRegex(cloudapi.ApiError, "Stopped"):
            self.acc.upload_copy(self.put("pc/g.txt", b"hi"), cancelled=lambda: True)

    def test_account_and_drive_letter(self):
        from caracal import cloud, webaccount
        self.assertIsNone(webaccount.location())
        with self.assertRaises(cloud.CloudError):
            webaccount.save("filerun", "http://d.example", "sam", "pw")
        with mock.patch.object(cloud, "check_login") as check:
            webaccount.save("filerun", "d.example", "sam@x.com", "pw")
        url = "https://d.example/remote.php/dav/files/sam@x.com/"
        check.assert_called_once_with(url, "sam@x.com", "pw")
        loc = webaccount.location()
        self.assertEqual((loc.spec["url"], cloudapi.Account(loc).password), (url, "pw"))
        self.assertEqual(len(webaccount.with_account([])), 1)
        same = Location({"id": "1", "type": "cloud", "url": url}, "connected")
        self.assertEqual(webaccount.with_account([same]), [same])
        m = webaccount.match_drive
        self.assertEqual(m(url, [("X", r"\\nas\share"), (
            "S", r"\\d.example@SSL\DavWWWRoot\remote.php\dav\files\sam@x.com")]), "S:\\")
        self.assertEqual(m(url, [("S", url)]), "S:\\")
        self.assertEqual(m(url, [("S", r"\\d.example@SSL\DavWWWRoot\other")]), "")
        with mock.patch.object(cloudapi, "_SEPS", "/\\"), \
                mock.patch.object(cloudapi.compat, "WINDOWS", True):
            loc.spec["mount_point"] = "S:\\"
            self.assertEqual(cloudapi.Account(loc, "pw").rel("S:\\Docs\\a.txt"), "Docs/a.txt")


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.events = []
        fn = lambda s, e: self.events.append(e)
        directshare.listeners.append(fn)
        self.addCleanup(directshare.listeners.remove, fn)
        self.addCleanup(lambda: [directshare.stop(s) for s in directshare.active()])
        self.file = os.path.join(self.tmp, "Büro plan.bin")
        self.data = os.urandom(3 << 20)
        with open(self.file, "wb") as fh:
            fh.write(self.data)

    def get(self, url, method="GET"):
        return urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=10)

    def wait(self, fn):
        for _ in range(100):
            if fn():
                return
            time.sleep(0.05)
        self.fail("timed out: %s" % self.events)

    def test_one_download(self):
        s = directshare.start([self.file])
        url = s.url("127.0.0.1")
        self.get(url, "HEAD").close()               # looking doesn't use it up
        with self.assertRaises(urllib.error.HTTPError):
            self.get(url[:-1] + "?")
        with self.get(url) as r:
            self.assertEqual(r.read(), self.data)
            self.assertIn("filename*=UTF-8''B%C3%BCro%20plan.bin",
                          r.headers["Content-Disposition"])
        self.wait(lambda: "done" in self.events)
        self.assertFalse(s.active)
        self.assertIsNone(directshare._server)       # nothing listens any more
        with self.assertRaises(OSError):
            self.get(url)

    def test_interrupted_download_keeps_the_link(self):
        with open(self.file, "ab") as fh:
            fh.truncate(200 << 20)
        s = directshare.start([self.file])
        c = socket.create_connection(("127.0.0.1", s.port))
        c.sendall(b"GET /%s HTTP/1.1\r\nHost: x\r\n\r\n" % s.token.encode())
        c.recv(1000)
        with self.assertRaises(urllib.error.HTTPError) as e:    # someone else, meanwhile
            self.get(s.url("127.0.0.1"))
        self.assertEqual(e.exception.code, 409)
        c.close()
        self.wait(lambda: self.events == ["failed"])
        self.assertTrue(s.active)

    def test_many_downloads_and_expiry(self):
        s = directshare.start([self.file], limit=2)
        for _ in range(2):
            self.assertTrue(s.active)
            with urllib.request.urlopen(s.url("127.0.0.1"), timeout=5) as r:
                r.read()
            for _w in range(200):
                if not s.busy:
                    break
                time.sleep(0.02)
        for _w in range(200):
            if not s.active:
                break
            time.sleep(0.02)
        self.assertFalse(s.active)
        s = directshare.start([self.file], limit=0)
        for _ in range(2):
            self.get(s.url("127.0.0.1")).read()
        self.wait(lambda: s.count == 2)
        self.assertTrue(s.active)
        self.assertIs(directshare.find([self.file]), s)
        s.expires = time.time() - 1
        self.wait(lambda: not s.active)

    def test_folder_is_a_zip_without_outside_links(self):
        d = os.path.join(self.tmp, "Docs")
        os.makedirs(os.path.join(d, "sub", "empty"))
        with open(os.path.join(d, "sub", "a.txt"), "w") as fh:
            fh.write("hi")
        links = os.name == "posix"               # Windows wants extra rights for them
        if links:
            os.symlink(self.file, os.path.join(d, "outside"))
            os.symlink("sub/a.txt", os.path.join(d, "inside"))
        if hasattr(os, "mkfifo"):
            os.mkfifo(os.path.join(d, "pipe"))
        s = directshare.start([d])
        self.assertEqual(s.name, "Docs.zip")
        with zipfile.ZipFile(io.BytesIO(self.get(s.url("127.0.0.1")).read())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(sorted(z.namelist()),
                             ["Docs/inside"] * links + ["Docs/sub/a.txt", "Docs/sub/empty/"])

    @unittest.skipUnless(shutil.which("curl") and os.name == "posix", "needs curl on Linux")
    def test_linux_command(self):
        odd = os.path.join(self.tmp, "it's $HOME `x`.bin")
        os.rename(self.file, odd)
        s = directshare.start([odd])
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        cmd = directshare.commands(s.name, s.url("127.0.0.1"))
        subprocess.run(cmd["linux"], shell=True, cwd=out, check=True, capture_output=True)
        self.assertEqual(os.listdir(out), [os.path.basename(odd)])
        self.assertIn('-o "it_s _HOME _x_.bin"', cmd["windows"])

    @unittest.skipUnless(os.name == "posix" and shutil.which("curl") and directshare.can_encrypt(),
                         "needs curl and cryptography")
    def test_encrypted(self):
        s = directshare.start([self.file], limit=0, encrypt=True)
        plain = directshare.start([self.file], limit=0)     # both kinds on one port
        url = s.url("127.0.0.1")
        self.assertTrue(url.startswith("https://"))
        out = os.path.join(self.tmp, "got")
        cmd = directshare.commands("got", url, pin=s.pin)["linux"]
        subprocess.run(cmd, shell=True, cwd=self.tmp, check=True, capture_output=True)
        with open(out, "rb") as fh:
            self.assertEqual(fh.read(), self.data)
        self.wait(lambda: s.count == 1)
        wrong = "sha256//" + "A" * 43 + "="                    # someone in between
        self.assertNotEqual(subprocess.run(cmd.replace(s.pin, wrong), shell=True, cwd=self.tmp,
                                           capture_output=True).returncode, 0)
        with self.assertRaises(urllib.error.HTTPError):         # never in the clear
            self.get(url.replace("https", "http"))
        with self.get(plain.url("127.0.0.1")) as r:
            self.assertEqual(r.read(), self.data)
        d = os.path.join(self.tmp, "dir")
        os.makedirs(d)
        shutil.copy(self.file, d)
        z = directshare.start([d], encrypt=True)
        subprocess.run(directshare.commands("d.zip", z.url("127.0.0.1"), pin=z.pin)["linux"],
                       shell=True, cwd=self.tmp, check=True, capture_output=True)
        with zipfile.ZipFile(os.path.join(self.tmp, "d.zip")) as f:
            self.assertIsNone(f.testzip())
        self.wait(lambda: not z.active)

    @unittest.skipUnless(os.name == "nt" and shutil.which("curl.exe"), "Windows only")
    def test_windows_command(self):
        for encrypt in (False, True):
            s = directshare.start([self.file], encrypt=encrypt)
            cmd = directshare.commands("got.bin", s.url("127.0.0.1"), pin=s.pin)["windows"]
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd], cwd=self.tmp,
                           check=True, capture_output=True)
            with open(os.path.join(self.tmp, "got.bin"), "rb") as fh:
                self.assertEqual(fh.read(), self.data)
            os.unlink(os.path.join(self.tmp, "got.bin"))

    def test_addresses(self):
        found = [("lo", "127.0.0.1"), ("docker0", "172.17.0.1"), ("tailscale0", "100.101.1.2"),
                 ("eth0", "10.0.1.5"), ("wlan0", "192.168.1.7")]
        self.assertEqual(directshare.rank_addresses(found, "192.168.1.7"),
                         [("192.168.1.7", "this network"), ("10.0.1.5", "this network"),
                          ("100.101.1.2", "Tailscale")])


@unittest.skipUnless(HAVE_QT and os.name == "posix", "needs PySide6; Linux paths")
class DialogTests(WithServer):
    def setUp(self):
        super().setUp()
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.settings = QSettings(os.path.join(self.tmp, "s.ini"), QSettings.IniFormat)
        p = mock.patch.object(cloudapi, "_password", return_value="pw")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: [directshare.stop(s) for s in directshare.active()])

    def until(self, fn):
        for _ in range(300):
            self.app.processEvents()
            if fn():
                return
            time.sleep(0.01)
        self.fail("timed out")

    def dialog(self, paths, notify=None):
        from caracal.explorer import sharelink
        d = sharelink.ShareLinkDialog(None, paths, [self.loc], notify, self.settings)
        self.addCleanup(d.deleteLater)
        return d

    def test_existing_link_is_shown_and_changed(self):
        from caracal import tooltips
        self.acc.create_link("/mnt/Cloud/a.exe")
        d = self.dialog(["/mnt/Cloud/a.exe"])
        c = d.cloud
        self.until(lambda: c.link.text())
        self.assertEqual(c.link.text(), "https://c.example/wl/?id=1")
        self.assertEqual(c.make.text(), "Save changes")
        c.expires.setChecked(True)                   # what used to fail (issue in 11.7)
        c.make.click()
        self.until(lambda: "Copied" in c.note.text())
        self.assertEqual(c.link.text(), "https://c.example/wl/?id=1")
        self.assertEqual(FakeFileRun.links["1"]["expiration"][:10],
                         c.date.date().toString("yyyy-MM-dd"))
        self.assertEqual(tooltips.missing(d), [])

    def test_file_from_elsewhere_is_copied_first(self):
        f = os.path.join(self.tmp, "x.txt")
        open(f, "w").close()
        d = self.dialog([f])
        with mock.patch.object(cloudapi.Account, "upload_copy",
                               return_value="/mnt/Cloud/Shared from Caracal/x.txt") as up:
            d.cloud.make.click()
            self.until(lambda: "Copied" in d.cloud.note.text())
        self.assertEqual(up.call_count, 1)
        self.assertEqual(FakeFileRun.links["1"]["path"], "/Shared from Caracal/x.txt")

    def test_drive_is_not_copied_into_itself(self):
        from caracal.explorer import sharelink
        self.assertEqual(sharelink.clouds(["/mnt/Cloud/a"], [self.loc]), [self.loc])
        for p in ("/mnt/Cloud", "/mnt", "/"):
            self.assertEqual(sharelink.clouds([p], [self.loc]), [])

    def test_direct(self):
        f = os.path.join(self.tmp, "x.txt")
        with open(f, "w") as fh:
            fh.write("hello")
        told = []
        from caracal.explorer import sharelink
        sharelink._relay = None
        d = self.dialog([f], lambda text, *a: told.append(text))
        d.how.setCurrentIndex(d.how.count() - 1)
        p = d.direct
        if not p.address.count():
            p.address.addItem("127.0.0.1", "127.0.0.1")
        p.make.setEnabled(True)
        p.encrypt.setChecked(False)
        p.make.click()
        self.assertIn(p.share.token, p.link.text())
        if directshare.can_encrypt():                # on and off again while it's shared
            p.encrypt.click()
            self.assertTrue(p.link.text().startswith("https://"))
            self.assertEqual(self.app.clipboard().text(), p.link.text())
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(p.share.url("127.0.0.1").replace("https", "http"), timeout=5)
            p.encrypt.click()
            self.assertTrue(p.link.text().startswith("http://"))
        self.assertIs(self.dialog([f]).direct.share, p.share)   # opening it again finds it
        with urllib.request.urlopen(p.share.url("127.0.0.1"), timeout=5) as r:
            self.assertEqual(r.read(), b"hello")
        self.until(lambda: p.share is None and told)
        self.assertIn("Downloaded by 127.0.0.1", p.note.text())
        self.assertEqual(p.link.text(), "")


if __name__ == "__main__":
    unittest.main()
