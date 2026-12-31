# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal Share (server/share/server.py) and its client, talking over real sockets."""
import contextlib
import gc
import importlib.util
import io
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

from caracal import shareserver, user_mounts

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "caracal_share_server", os.path.join(HERE, "server", "share", "server.py"))
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0"


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.store = server.Store(os.path.join(self.tmp, "data"))
        self.addCleanup(self._close)
        self.srv = server.make_server(self.store, 0, "127.0.0.1")
        threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        p = mock.patch.object(user_mounts, "secrets_dir",
                              return_value=os.path.join(self.tmp, "secrets"))
        p.start()
        self.addCleanup(p.stop)

    def _close(self):
        """Not under a request that's still ending: SQLite can crash then."""
        for _ in range(200):
            if not self.store.busy and not self.store.parts:
                break
            time.sleep(0.02)
        with self.store.lock:
            self.store.db.close()

    def put(self, name, data):
        p = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def get(self, url, agent="curl/8.0", method="GET", data=None):
        return urllib.request.urlopen(urllib.request.Request(
            url, data, {"User-Agent": agent}, method=method), timeout=10)

    def code(self, *a, **k):
        try:
            with self.get(*a, **k) as r:
                r.read()            # hanging up without reading isn't a complete download
                return r.status
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code

    def wait(self, fn):
        for _ in range(500):
            if fn():
                return
            time.sleep(0.03)
        self.fail("timed out")


class ConnectTests(ServerCase):
    def test_first_one_gets_the_key(self):
        info = shareserver.connect(self.url)
        self.assertEqual(info["used"], 0)
        conf = shareserver.load()
        self.assertEqual(conf["url"], self.url)
        if os.name == "posix":
            self.assertEqual(os.stat(shareserver._file()).st_mode & 0o777, 0o600)
        shareserver.connect(self.url)                 # again: keeps its key
        self.assertEqual(shareserver.load(), conf)
        shareserver.forget()
        with self.assertRaisesRegex(shareserver.ServerError, "connected to this server already"):
            shareserver.connect(self.url)
        with self.assertRaisesRegex(shareserver.ServerError, "key isn't right"):
            shareserver.connect(self.url, "wrong")
        self.assertIsNone(shareserver.load())
        shareserver.connect(self.url, conf["key"])    # a second computer
        with open(os.path.join(self.tmp, "data", "shares.sqlite"), "rb") as fh:
            self.assertNotIn(conf["key"].encode(), fh.read())

    def test_code_from_the_log(self):
        with self.assertRaisesRegex(shareserver.ServerError, "no code is needed"):
            shareserver.connect(self.url, self.store.code)
        shareserver.connect(self.url)
        first = shareserver.load()["key"]
        shareserver.forget()
        with self.assertRaisesRegex(shareserver.ServerError, "isn't right"):
            shareserver.connect(self.url, "AAAA-AAAA")
        self.assertIsNone(shareserver.load())
        shareserver.connect(self.url, " %s " % self.store.code.lower().replace("-", ""))
        second = shareserver.load()["key"]
        self.assertNotEqual(first, second)
        # A restart: a new code, and both computers stay connected
        again = server.Store(os.path.join(self.tmp, "data"))
        self.addCleanup(again.db.close)
        self.assertNotEqual(again.code, self.store.code)
        self.assertTrue(again.key_ok(first) and again.key_ok(second))
        self.assertTrue(again.key_ok(again.use_code(again.code, "PC")))
        self.assertFalse(again.key_ok(again.code) or again.key_ok(""))
        again.started -= server.CODE_SECONDS + 1
        with self.assertRaises(server.Refused):
            again.use_code(again.code, "PC")

    def test_restart_prints_the_code(self):
        shareserver.connect(self.url)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"DATA_DIR": os.path.join(self.tmp, "data"),
                                          "PORT": "0"}), \
                mock.patch.object(server, "_drop_root"), mock.patch.object(os, "umask"), \
                mock.patch.object(server.sys, "argv", ["server.py"]), \
                mock.patch.object(server.Server, "serve_forever", lambda s: s.server_close()), \
                mock.patch.object(server.threading, "Thread"), \
                contextlib.redirect_stdout(out):
            server.main()
        self.assertRegex(out.getvalue(), r"Code: [A-Z0-9]{4}-[A-Z0-9]{4}\n")
        gc.collect()            # its database

    def test_open_on_start(self):
        shareserver.connect(self.url)
        first = shareserver.load()["key"]
        shareserver.forget()
        self.store.open_on_start = True
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(shareserver.socket, "gethostname", return_value="WIN PC"):
            shareserver.connect(self.url)               # just Connect
        self.assertIn("Connected: WIN PC", out.getvalue())
        second = shareserver.load()["key"]
        self.assertTrue(first != second and self.store.key_ok(first) and self.store.key_ok(second))
        shareserver.forget()
        self.store.started -= server.CODE_SECONDS + 1
        with self.assertRaisesRegex(shareserver.ServerError, "connected to this server already"):
            shareserver.connect(self.url)

    def ask(self):
        """Connect like a second computer; [number, key or error] fills in as it goes on."""
        got = []

        def run():
            try:
                got.append(shareserver._ask(self.url, got.append, lambda: False))
            except shareserver.ServerError as exc:
                got.append(str(exc))
        t = threading.Thread(target=run)
        t.start()
        self.addCleanup(t.join, 10)
        self.wait(lambda: got)
        return got

    def test_allow_another_computer(self):
        shareserver.connect(self.url)
        with mock.patch.object(shareserver, "POLL", 0.05):
            shareserver.allow()
            a, b = self.ask(), self.ask()
            self.assertEqual({w["number"] for w in shareserver.asked()["waiting"]}, {a[0], b[0]})
            shareserver.answer(a[0], True)
            shareserver.allow(False)            # the window is closed right after
            self.wait(lambda: len(a) == 2 and len(b) == 2)
        self.assertTrue(self.store.key_ok(a[1]))
        self.assertIn("wasn't allowed", b[1])
        self.assertFalse(shareserver.asked()["open"])
        with mock.patch.object(shareserver, "POLL", 0.05):
            shareserver.allow()
            c = self.ask()
            shareserver.answer(c[0], False)
            self.wait(lambda: len(c) == 2)
        self.assertIn("refused", c[1])
        with self.assertRaisesRegex(shareserver.ServerError, "isn't waiting"):
            shareserver.answer("0000", True)

    def test_asking_is_limited(self):
        with self.assertRaises(server.Refused):
            self.store.ask("PC")
        self.store.allow(True)
        for _ in range(server.MAX_WAITING):
            self.store.ask("<b>\nPC")
        self.assertEqual(self.store.asked()["waiting"][0]["name"], "bPC")
        with self.assertRaises(server.Refused):
            self.store.ask("PC")
        self.store.allow_until = 0
        self.assertEqual(self.store.asked(), {"open": False, "waiting": []})

    def test_claim_window(self):
        self.store.started -= server.CLAIM_SECONDS + 1
        with self.assertRaisesRegex(shareserver.ServerError, "Restart the container"):
            shareserver.connect(self.url)

    def test_fixed_key(self):
        self.store.fixed_key = "from-the-compose-file"
        with self.assertRaises(shareserver.ServerError):
            shareserver.connect(self.url)
        shareserver.connect(self.url, "from-the-compose-file")

    def test_api_needs_the_key(self):
        for method, path in (("GET", "/api/info"), ("GET", "/api/allow"), ("POST", "/api/allow"), ("GET", "/api/shares"),
                             ("POST", "/api/shares"), ("DELETE", "/api/shares/" + "a" * 12)):
            self.assertEqual(self.code(self.url + path, method=method), 401, path)

    def test_addresses(self):
        n = shareserver.normalize
        self.assertEqual(n(" Share.Example.com/ "), "https://share.example.com")
        self.assertEqual(n("http://192.168.1.5:8090"), "http://192.168.1.5:8090")
        for bad in ("http://share.example.com", "", "ftp://x", "https://a b", "http://8.8.8.8"):
            with self.assertRaises(shareserver.ServerError, msg=bad):
                n(bad)


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "needs cryptography")
class ShareTests(ServerCase):
    def setUp(self):
        super().setUp()
        shareserver.connect(self.url)

    def test_one_download_in_parts(self):
        data = os.urandom(2_500_000)
        pct = []
        with mock.patch.object(shareserver, "PART", 1 << 20):
            s = shareserver.upload([self.put("Büro & plan.bin", data)], progress=pct.append)
        self.assertEqual(pct, [41, 83, 99])
        # a browser, or a chat app's preview, doesn't use it up
        for method in ("GET", "HEAD"):
            self.assertEqual(self.code(s["url"], BROWSER, method), 200)
        self.assertEqual(self.code(s["url"], "Slackbot-LinkExpanding 1.0"), 200)
        with self.get(s["url"], BROWSER) as r:
            page = r.read().decode()
        self.assertIn("Büro &amp; plan.bin", page)
        with self.get(s["url"], BROWSER, "POST", b"") as r:      # what the page does
            self.assertEqual(r.read(), data)
            self.assertIn("filename*=UTF-8''B%C3%BCro%20%26%20plan.bin",
                          r.headers["Content-Disposition"])
        self.wait(lambda: not self.store.all())
        self.assertEqual(os.listdir(self.store.files), [])
        self.assertEqual(self.code(s["url"]), 404)

    def test_interrupted_download_keeps_the_link(self):
        s = shareserver.upload([self.put("big.bin", bytes(40 << 20))])
        c = socket.create_connection(("127.0.0.1", self.srv.server_port))
        c.sendall(b"GET %s HTTP/1.1\r\nHost: x\r\nUser-Agent: curl/8\r\n\r\n" % s["url"].replace(self.url, "").encode())
        c.recv(1000)
        self.assertEqual(self.code(s["url"]), 409)
        c.close()
        self.wait(lambda: not self.store.busy)
        with self.get(s["url"]) as r:
            self.assertEqual(len(r.read()), 40 << 20)

    def test_folder_many_downloads_list_delete(self):
        self.put("Docs/sub/a.txt", b"hi")
        s = shareserver.upload([os.path.join(self.tmp, "Docs")], limit=0)
        self.assertEqual(s["name"], "Docs.zip")
        for _ in range(2):
            with self.get(s["url"]) as r, zipfile.ZipFile(io.BytesIO(r.read())) as z:
                self.assertEqual(z.read("Docs/sub/a.txt"), b"hi")
        self.wait(lambda: shareserver.shares()[0]["downloads"] == 2)
        self.assertEqual(shareserver.shares()[0]["url"], s["url"])
        shareserver.delete(s["id"])
        self.assertEqual((shareserver.shares(), self.code(s["url"])), ([], 404))

    def test_proxy_limit_full_server_and_stop(self):
        f = self.put("f.bin", os.urandom(3 << 20))
        with mock.patch.object(server, "MAX_PART", 1 << 20), \
                mock.patch.object(shareserver, "PART", 3 << 20):
            s = shareserver.upload([f])                # 413: goes on in smaller parts
        self.assertEqual(s["size"], 3 << 20)
        self.store.fixed_gb = (4 << 20) / 1e9
        with self.assertRaisesRegex(shareserver.ServerError, "full"):
            shareserver.upload([f])
        with self.assertRaisesRegex(shareserver.ServerError, "Stopped"):
            shareserver.upload([f], cancelled=lambda: True)
        self.assertEqual([x["id"] for x in shareserver.shares()], [s["id"]])   # nothing left over

    def test_proxy_that_hangs_up(self):
        f = self.put("f.bin", os.urandom(8 << 20))
        with mock.patch.object(server, "MAX_PART", 1 << 20), \
                mock.patch.object(server.Handler, "_drain", lambda _s: None), \
                mock.patch.object(shareserver, "PART", 8 << 20):
            s = shareserver.upload([f])
        with self.get(s["url"]) as r, open(f, "rb") as fh:
            self.assertEqual(r.read(), fh.read())

    def test_hang_up_while_reading_the_refusal(self):
        f = self.put("f.bin", os.urandom(3 << 20))
        with mock.patch.object(server, "MAX_PART", 1 << 20), \
                mock.patch.object(shareserver, "PART", 3 << 20), \
                mock.patch.object(urllib.error.HTTPError, "read", create=True,
                                  side_effect=ConnectionAbortedError(10053, "aborted")):
            s = shareserver.upload([f])
        with self.get(s["url"]) as r, open(f, "rb") as fh:
            self.assertEqual(r.read(), fh.read())

    def test_download_limit(self):
        s = shareserver.upload([self.put("a.txt", b"hello")], limit=2)
        self.assertEqual((s["limit"], s["once"]), (2, True))
        self.assertEqual(self.code(s["url"]), 200)
        self.wait(lambda: shareserver.shares()[0]["downloads"] == 1)
        with self.assertRaisesRegex(shareserver.ServerError, "1 time already"):
            shareserver.change(s, limit=1)
        s = shareserver.change(s, limit=3)
        for left in (2, 1):
            self.assertEqual(self.code(s["url"]), 200)
            if left == 2:
                self.wait(lambda: shareserver.shares()[0]["downloads"] == 2)
        self.wait(lambda: not shareserver.shares())
        self.assertEqual(self.code(s["url"]), 404)

    def test_downloads_at_the_same_time_count(self):
        s = shareserver.upload([self.put("a.txt", b"hello")], limit=2)
        a = self.store.begin(s["id"])
        self.store.begin(s["id"])
        with self.assertRaises(server.Refused):
            self.store.begin(s["id"])
        self.store.end(a, False)                    # broken off: that one is free again
        c = self.store.begin(s["id"])
        self.store.end(c, True)
        self.store.end(c, True)
        self.assertIsNone(self.store.get(s["id"]))

    def test_older_server_and_older_caracal(self):
        real = server._public

        def old(s):
            d = real(s)
            del d["limit"]
            return d
        f = self.put("a.txt", b"hello")
        with mock.patch.object(server, "_public", old):
            with self.assertRaisesRegex(shareserver.ServerError, "too old"):
                shareserver.upload([f], limit=5)
            self.assertEqual(self.store.all(), [])
            s = shareserver.upload([f])
            self.assertEqual(s["limit"], 1)
            with self.assertRaisesRegex(shareserver.ServerError, "too old"):
                shareserver.change(s, limit=5)
        self.assertEqual((server._limit({"once": True}), server._limit({"once": False})), (1, 0))

    def test_storage_limit(self):
        self.assertEqual(shareserver.info()["max_gb"], 50)
        self.assertEqual(shareserver.set_max_gb(200)["max_bytes"], 200 * 10 ** 9)
        self.assertEqual(shareserver.info()["max_gb"], 200)
        with self.assertRaises(shareserver.ServerError):
            shareserver.set_max_gb(0)
        self.store.fixed_gb = 10.0
        self.assertTrue(shareserver.info()["max_gb_locked"])
        with self.assertRaisesRegex(shareserver.ServerError, "MAX_GB"):
            shareserver.set_max_gb(20)

    def test_lost_answer_is_not_sent_twice(self):
        f = self.put("f.bin", b"0123456789")
        real, lost = shareserver._call, []

        def call(url, key, method, path, *a, **k):
            res = real(url, key, method, path, *a, **k)
            if method == "PUT" and not lost:
                lost.append(1)
                raise shareserver.ServerError("Couldn't reach it")
            return res
        with mock.patch.object(shareserver, "_call", call), mock.patch.object(time, "sleep"):
            s = shareserver.upload([f])
        with self.get(s["url"]) as r:
            self.assertEqual(r.read(), b"0123456789")

    def test_encrypted_on_disk(self):
        text = b"top secret " * 200_000
        with mock.patch.object(shareserver, "PART", 1 << 20):
            s = shareserver.upload([self.put("f.txt", text)], limit=0)
        with open(self.store.path(s["id"]), "rb") as fh:
            stored = fh.read()
        self.assertEqual(len(stored), len(text))
        self.assertNotIn(b"secret", stored)
        key = s["url"].rsplit("-", 1)[1]
        for f in os.listdir(os.path.join(self.tmp, "data")):
            p = os.path.join(self.tmp, "data", f)
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    self.assertNotIn(key.encode(), fh.read())
        self.assertEqual(self.code(s["url"][:-1] + ("a" if key[-1] != "a" else "b")), 404)
        self.assertEqual(self.code(s["url"].rsplit("-", 1)[0]), 404)
        with self.get(s["url"]) as r:
            self.assertEqual(r.read(), text)
        os.unlink(shareserver._file() + "-links")            # like on another computer
        self.assertEqual(shareserver.shares()[0]["url"], "")

    def test_password_and_expiry(self):
        day = time.time() + 86400
        s = shareserver.upload([self.put("secret name.txt", b"hello")], day, password="pä ss&1")
        self.assertTrue(s["password"])
        self.assertAlmostEqual(s["expires"], day, delta=2)
        with self.get(s["url"], BROWSER) as r:
            page = r.read().decode()
        self.assertIn('type="password"', page)
        self.assertNotIn("secret name", page)
        self.assertNotIn("<script", page)
        self.assertEqual(self.code(s["url"]), 401)
        self.assertEqual(self.code(s["url"], BROWSER, "POST", b"password=no"), 403)
        s2 = shareserver.change(s, password="new", expires=time.time() + 400 * 86400)
        self.assertEqual(s2["url"], s["url"])
        self.assertLess(s2["expires"], time.time() + 31 * 86400)      # MAX_DAYS
        self.assertEqual(self.code(s["url"], BROWSER, "POST",
                                   "password=pä ss%261".encode()), 403)
        with self.get(s["url"], BROWSER, "POST", b"password=new") as r:
            self.assertEqual(r.read(), b"hello")
        with open(os.path.join(self.tmp, "data", "shares.sqlite"), "rb") as fh:
            self.assertNotIn("pä ss&1".encode(), fh.read())

    def test_password_guessing_pauses(self):
        s = shareserver.upload([self.put("f", b"x")], password="right")
        codes = [self.code(s["url"], BROWSER, "POST", b"password=no") for _ in range(6)]
        self.assertEqual(codes, [403] * 5 + [429])
        self.assertEqual(self.code(s["url"], BROWSER, "POST", b"password=right"), 429)
        with mock.patch.object(server, "WRONG_PAUSE", 0):
            self.assertEqual(self.code(s["url"], BROWSER, "POST", b"password=right"), 200)

    @unittest.skipUnless(shutil.which("curl"), "needs curl")
    def test_curl_with_password(self):
        import subprocess
        from caracal import directshare
        s = shareserver.upload([self.put("f.txt", b"x")], password="right")
        cmd = directshare.commands("f.txt", s["url"], True)["linux"]
        self.assertIn(" -u x ", cmd)
        got = subprocess.run(["curl", "-sf", "-u", "x:right", s["url"]], capture_output=True)
        self.assertEqual(got.stdout, b"x")

    def test_tidy(self):
        s = shareserver.upload([self.put("f", b"x")])
        self.store.tidy()
        self.assertEqual(self.code(s["url"], method="HEAD"), 200)
        half = self.store.create("half", time.time() + 999, True, "", "a" * 26)
        with self.store.db:
            self.store.db.execute("UPDATE shares SET expires = 1 WHERE id = ?", (s["id"],))
            self.store.db.execute("UPDATE shares SET touched = 1 WHERE id = ?", (half["id"],))
        self.assertEqual(self.code(self.url + "/s/%s-%s" % (half["id"], "a" * 26)), 404)
        self.store.tidy()
        self.assertEqual(os.listdir(self.store.files), [])

    def test_proxy_without_container(self):
        with mock.patch.object(server.Handler, "_api",
                               lambda h, _p: h._send(502, b"<html>Bad Gateway</html>", "text/html")), \
                self.assertRaisesRegex(shareserver.ServerError, "can't reach the container"):
            shareserver.connect(self.url, "k")

    def test_redirect_never_gets_the_key(self):
        import http.server

        class Login(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "https://auth.example.com/")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Login)
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with self.assertRaisesRegex(shareserver.ServerError, "auth.example.com.*login page"):
            shareserver.connect("http://127.0.0.1:%d" % srv.server_port, "k")


@unittest.skipUnless(importlib.util.find_spec("PySide6") and
                     importlib.util.find_spec("cryptography"), "needs PySide6, cryptography")
class UiTests(ServerCase):
    def until(self, fn):
        for _ in range(300):
            self.app.processEvents()
            if fn():
                return
            time.sleep(0.01)
        self.fail("timed out")

    def test_connect_share_and_list(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QDialog
        from caracal import prefs_ui, tooltips
        from caracal.explorer import sharelink
        self.app = QApplication.instance() or QApplication([])
        settings = QSettings(os.path.join(self.tmp, "s.ini"), QSettings.IniFormat)
        parent = QDialog()
        page = prefs_ui.SharingPage(parent)
        page.address.setText(self.url)
        page.buttons["connect"].click()
        self.until(lambda: "Connected" in page.status.text())
        f = self.put("x.txt", b"hello")
        d = sharelink.ShareLinkDialog(None, [f], [], None, settings)
        self.assertIs(d.stack.currentWidget(), d.server)     # offered first once it's set up
        d.server.make.click()
        self.until(lambda: "Copied" in d.server.note.text())
        o = d.server.options
        o.password.setText("pw")
        o.length.setCurrentIndex(o.length.findData(0))       # until a date
        d.server.save.click()
        self.until(lambda: "with its password" in d.server.note.text())
        got = self.store.all()[0]
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.localtime(got["expires"])),
                         o.date.date().toString("yyyy-MM-dd") + " 23:59")
        with self.get(d.server.link.text(), BROWSER, "POST", b"password=pw") as r:
            self.assertEqual(r.read(), b"hello")
        self.wait(lambda: not self.store.all())
        self.store.finish(self.store.create("other.zip", time.time() + 999, True, "", "a" * 26)["id"])
        lst = sharelink.ServerLinksDialog(d)
        self.until(lambda: lst.tree.topLevelItemCount() == 1)
        for w in (d, lst):
            self.assertEqual(tooltips.missing(w), [])
        for w in (lst, d, parent):
            w.deleteLater()


if __name__ == "__main__":
    unittest.main()
