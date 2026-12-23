# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from caracal import cloudapi, cloudfiles, offline, user_mounts
from caracal.user_mounts import Location

LID = "a0a8906c-2967-47d4-93b4-aa9cd5c9b865"


class CloudFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        p = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache")})
        p.start()
        self.addCleanup(p.stop)
        self.mp = os.path.join(self.tmp, "Cloud")
        self.loc = Location({"id": LID, "name": "Cloud", "type": "cloud", "mount_point": self.mp,
                             "url": "https://c.example/remote.php/dav/files/sam/"}, "connected")

    def put(self, rel, data=b"x" * 10, meta=None):
        d = os.path.join(cloudfiles.data_root(self.loc), rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if data is not None:
            with open(d, "wb") as fh:
                fh.write(data)
        if meta is not None:
            m = os.path.join(cloudfiles.meta_root(self.loc), rel)
            os.makedirs(os.path.dirname(m), exist_ok=True)
            with open(m, "w") as fh:
                json.dump(meta, fh)

    def test_statuses(self):
        self.put("Docs/full.txt", meta={"Size": 10, "Rs": [{"Pos": 0, "Size": 10}]})
        self.put("Docs/part.txt", meta={"Size": 100, "Rs": [{"Pos": 0, "Size": 10}]})
        self.put("Docs/new.txt", meta={"Size": 10, "Rs": [{"Pos": 0, "Size": 10}], "Dirty": True})
        st = cloudfiles.statuses(self.loc, os.path.join(self.mp, "Docs"),
                                 ["full.txt", "part.txt", "new.txt", "remote.txt"])
        self.assertEqual(st, {"full.txt": "local", "part.txt": "partial", "new.txt": "uploading",
                              "remote.txt": "online"})
        self.assertIsNone(cloudfiles.status(self.loc, "/elsewhere/x"))
        self.assertEqual(cloudfiles.uploads(self.loc), [(os.path.join(self.mp, "Docs/new.txt"), 10)])

    def test_free_up_folder(self):
        self.put("Pics/a.jpg", meta={"Size": 10, "Rs": [{"Pos": 0, "Size": 10}]})
        self.put("Keep/b.txt", meta={"Size": 10, "Dirty": True})
        ok = subprocess.CompletedProcess([], 0, "active\n", "")
        with mock.patch.object(user_mounts, "systemctl", return_value=ok) as sc, \
                mock.patch.object(user_mounts, "stop_and_wait", return_value=True):
            cloudfiles.free_up_folder(self.loc, os.path.join(self.mp, "Pics"))
            self.assertFalse(os.path.exists(os.path.join(cloudfiles.data_root(self.loc), "Pics")))
            self.assertIn(mock.call("start", self.loc.unit, check=False), sc.call_args_list)
            with self.assertRaises(user_mounts.LocationError):     # still uploading
                cloudfiles.free_up_folder(self.loc, os.path.join(self.mp, "Keep"))
            with self.assertRaises(user_mounts.LocationError):     # not dirty-safe: single file
                cloudfiles.free_up_folder(self.loc, os.path.join(self.mp, "Keep/b.txt"))
        self.assertTrue(os.path.exists(os.path.join(cloudfiles.data_root(self.loc), "Keep/b.txt")))

    def test_metered(self):
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "u 1\n", "")):
            self.assertTrue(cloudfiles.metered())
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "u 4\n", "")):
            self.assertFalse(cloudfiles.metered())
        with mock.patch("subprocess.run", side_effect=OSError):
            self.assertFalse(cloudfiles.metered())

    def test_room_for_offline_copy(self):
        self.assertEqual(offline.room_verdict(10, 100), "ok")
        self.assertEqual(offline.room_verdict(60, 100), "ask")
        self.assertEqual(offline.room_verdict(99, 100), "no")
        os.makedirs(os.path.join(self.tmp, "src"))
        with open(os.path.join(self.tmp, "src", "f"), "wb") as fh:
            fh.write(b"y" * 123)
        size, free = offline.room_for(os.path.join(self.tmp, "src"), os.path.join(self.tmp, "no", "where"))
        self.assertEqual(size, 123)
        self.assertGreater(free, 0)


VERSIONS = b"""<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">
<d:response><d:href>/remote.php/dav/versions/sam/versions/42/</d:href><d:propstat><d:prop/>
<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>/remote.php/dav/versions/sam/versions/42/1700000000</d:href><d:propstat><d:prop>
<d:getlastmodified>Tue, 14 Nov 2023 22:13:20 GMT</d:getlastmodified><d:getcontentlength>55</d:getcontentlength>
</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>"""

TRASH = b"""<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:nc="http://nextcloud.org/ns">
<d:response><d:href>/remote.php/dav/trashbin/sam/trash/</d:href></d:response>
<d:response><d:href>/remote.php/dav/trashbin/sam/trash/report.odt.d1700000000</d:href><d:propstat><d:prop>
<nc:trashbin-filename>report.odt</nc:trashbin-filename><nc:trashbin-original-location>Docs/report.odt</nc:trashbin-original-location>
<nc:trashbin-deletion-time>1700000000</nc:trashbin-deletion-time><d:getcontentlength>9</d:getcontentlength><d:resourcetype/>
</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>"""


class CloudApiTests(unittest.TestCase):
    def setUp(self):
        self.loc = Location({"id": LID, "name": "Cloud", "type": "cloud", "product": "nextcloud",
                             "mount_point": "/mnt/Cloud", "user": "sam",
                             "url": "https://c.example/remote.php/dav/files/sam/"}, "connected")
        self.acc = cloudapi.Account(self.loc, password="pw")
        self.calls = []

    def fake(self, answers):
        def request(method, url, body=None, headers=None, **_k):
            self.calls.append((method, url, body, headers))
            return answers.pop(0)
        self.acc.request = request

    def test_supported(self):
        self.assertTrue(cloudapi.supported(self.loc))
        self.assertFalse(cloudapi.supported(Location({"id": LID, "type": "sftp"})))
        self.assertEqual(self.acc.server, "https://c.example")
        self.assertEqual(self.acc.dav_user, "sam")

    def test_share_link_reuses_and_creates(self):
        existing = json.dumps({"ocs": {"meta": {"statuscode": 200}, "data": [
            {"share_type": 3, "url": "https://c.example/s/abc"}]}}).encode()
        self.fake([(200, existing)])
        self.assertEqual(self.acc.share_link("/mnt/Cloud/Docs/a.pdf"), "https://c.example/s/abc")
        made = json.dumps({"ocs": {"meta": {"statuscode": 200}, "data": {"url": "https://c.example/s/new"}}}).encode()
        self.fake([(200, made)])
        self.assertEqual(self.acc.share_link("/mnt/Cloud/Docs/a.pdf", password="p", expire="2030-01-01"),
                         "https://c.example/s/new")
        self.assertIn(b"password=p", self.calls[-1][2].encode() if isinstance(self.calls[-1][2], str)
                      else self.calls[-1][2])
        with self.assertRaises(cloudapi.ApiError):
            self.acc.share_link("/elsewhere/a.pdf")

    def test_versions_and_restore(self):
        fileid = b"""<d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:response>
            <d:href>/remote.php/dav/files/sam/a.txt</d:href><d:propstat><d:prop><oc:fileid>42</oc:fileid>
            </d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>"""
        self.fake([(207, fileid), (207, VERSIONS), (204, b"")])
        vs = self.acc.versions("/mnt/Cloud/a.txt")
        self.assertEqual(len(vs), 1)
        self.assertEqual(vs[0]["size"], 55)
        self.assertEqual(int(vs[0]["modified"]), 1700000000)
        self.acc.restore_version(vs[0])
        self.assertEqual(self.calls[-1][0], "MOVE")
        self.assertTrue(self.calls[-1][3]["Destination"].endswith("/versions/sam/restore/target"))

    def test_trash(self):
        self.fake([(207, TRASH), (201, b""), (204, b"")])
        items = self.acc.trash()
        self.assertEqual([(t["name"], t["where"], t["size"], t["dir"]) for t in items],
                         [("report.odt", "Docs/report.odt", 9, False)])
        self.acc.restore_trash(items[0])
        self.assertTrue(self.calls[-1][3]["Destination"].endswith("/trashbin/sam/restore/report.odt.d1700000000"))
        self.acc.delete_trash(items[0])
        self.assertEqual(self.calls[-1][0], "DELETE")

    def test_search(self):
        body = b"""<d:multistatus xmlns:d="DAV:"><d:response><d:href>/remote.php/dav/files/sam/Docs/Plan%20B.txt</d:href>
            <d:propstat><d:prop><d:getcontentlength>7</d:getcontentlength><d:resourcetype/></d:prop>
            <d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>"""
        self.fake([(207, body)])
        self.assertEqual(self.acc.search("plan"), [("/mnt/Cloud/Docs/Plan B.txt", 7, 0, False)])
        self.assertIn(b"%plan%", self.calls[0][2].encode())


if __name__ == "__main__":
    unittest.main()


try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class BadgeTests(unittest.TestCase):
    def test_badges_draw(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QIcon, QPixmap
        from caracal.explorer.model import sync_badge
        QApplication.instance() or QApplication([])
        pm = QPixmap(32, 32)
        pm.fill()
        for st in ("online", "local", "partial", "uploading"):
            self.assertFalse(sync_badge(QIcon(pm), st).pixmap(32, 32).isNull())


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class CloudDialogTests(unittest.TestCase):
    def test_dialogs_open_and_show_results(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QApplication
        from caracal.explorer import cloudui
        QApplication.instance() or QApplication([])
        loc = Location({"id": LID, "name": "Cloud", "type": "cloud", "product": "nextcloud",
                        "mount_point": "/mnt/Cloud", "user": "sam",
                        "url": "https://c.example/remote.php/dav/files/sam/"}, "connected")
        fake = mock.Mock()
        fake.versions.return_value = [{"href": "/v/1", "modified": 1700000000, "size": 5}]
        fake.trash.return_value = [{"href": "/t/1", "name": "a", "where": "D/a", "deleted": 1,
                                    "size": 1, "dir": False}]
        fake.share_link.return_value = "https://c.example/s/x"

        def spin():
            import time
            for _ in range(50):
                QCoreApplication.processEvents()
                time.sleep(0.01)
        with mock.patch.object(cloudapi, "Account", return_value=fake), \
                mock.patch.object(cloudfiles, "uploads", return_value=[("/mnt/Cloud/x", 3)]):
            v = cloudui.VersionsDialog(None, loc, "/mnt/Cloud/a.txt")
            spin()
            self.assertEqual(v.tree.topLevelItemCount(), 1)
            t = cloudui.TrashDialog(None, loc)
            spin()
            self.assertEqual(t.tree.topLevelItemCount(), 1)
            s = cloudui.ShareLinkDialog(None, loc, "/mnt/Cloud/a.txt")
            s._create()
            spin()
            self.assertEqual(s.link.text(), "https://c.example/s/x")
            u = cloudui.UploadsDialog(None, [loc], paused_fn=lambda: True, resume_fn=lambda: None)
            spin()
            self.assertEqual(u.tree.topLevelItemCount(), 1)
            self.assertIn("paused", u.info.text())
            u.timer.stop()
            for d in (v, t, s, u):
                d.deleteLater()
            spin()


class PrivateFolderTests(unittest.TestCase):
    def test_conf_and_create(self):
        from caracal import private
        conf = private.render_conf("[loc]\ntype = webdav\nurl = https://c/x\npass = OBS\n",
                                   "/Private/", "SECRET")
        self.assertIn("[base]\ntype = webdav", conf)
        self.assertIn("[loc]\ntype = crypt\nremote = base:Private\n", conf)
        self.assertIn("password = SECRET", conf)
        self.assertNotIn("password2", conf)
        with self.assertRaises(user_mounts.LocationError):
            private.render_conf("[loc]\n", "../x", "S")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp, "HOME": tmp}):
            base = Location({"id": LID, "name": "Cloud", "type": "cloud",
                             "mount_point": os.path.join(tmp, "Cloud")}, "connected")
            user_mounts._write_private(user_mounts.rclone_conf(LID),
                                       "[loc]\ntype = webdav\nurl = https://c/x\n")
            self.assertTrue(private.can_add(base))
            with mock.patch.object(user_mounts, "obscure", return_value="OBSC"), \
                    mock.patch.object(user_mounts, "save", side_effect=lambda raw, connect: raw) as sv:
                with self.assertRaises(user_mounts.LocationError):
                    private.create(base, "P", "Private", "short")
                raw = private.create(base, "Cloud Private", "Private", "long enough pw")
            self.assertEqual((raw["rclone_type"], raw["private_of"]), ("crypt", LID))
            self.assertEqual(raw["mount_point"], os.path.join(tmp, "Cloud Private"))
            with open(user_mounts.rclone_conf(raw["id"])) as fh:
                self.assertIn("remote = base:Private", fh.read())
            spec = user_mounts.validate(dict(raw))
            self.assertEqual(spec["private_of"], LID)
            self.assertFalse(private.can_add(Location(spec)))


class UploadAdviceTests(unittest.TestCase):
    """9.5: stuck uploads say what they mean; another sync app's files are recognised."""

    def test_sync_app_files(self):
        for name in (".sync_835bf4a133e6.db", ".sync_835bf4a133e6.db-wal", "._sync_ab12.db",
                     ".nextcloudsync.log", ".owncloudsync.log"):
            self.assertEqual(cloudfiles.sync_app_of("/mnt/SpazcatDrive/" + name),
                             "Nextcloud/ownCloud", name)
        self.assertEqual(cloudfiles.sync_app_of("/mnt/SpazcatDrive/sync_notes.db"), "")
        a = cloudfiles.upload_advice("/mnt/SpazcatDrive/.sync_835bf4a133e6.db",
                                     "unchunked simple update failed: Not found!: 404 Not Found")
        self.assertIn("Nextcloud/ownCloud desktop app", a)
        self.assertIn("/mnt/SpazcatDrive", a)
        self.assertIn("Windows", a)                       # the Windows app is fine
        left = cloudfiles.upload_advice("/mnt/SpazcatDrive/.sync_1a.db", "404", users=[])
        self.assertIn("leftovers", left)
        self.assertIn("Nothing on this computer has them open", left)
        busy = cloudfiles.upload_advice("/mnt/SpazcatDrive/.sync_1a.db", "404",
                                        users=[(4242, "nextcloud")])
        self.assertIn("nextcloud", busy)
        self.assertIn("THIS computer", busy)

    def test_who_uses_finds_an_open_file(self):
        d = tempfile.mkdtemp()
        held = os.path.join(d, ".sync_ab12.db")
        free = os.path.join(d, ".nextcloudsync.log")
        for p in (held, free):
            open(p, "w").close()
        fh = open(held)
        try:
            found = cloudfiles.who_uses([held, free])
        finally:
            fh.close()
        self.assertIn(held, found)
        self.assertIn(os.getpid(), [pid for pid, _n in found[held]])
        self.assertNotIn(free, found)

    def test_status_codes(self):
        adv = cloudfiles.upload_advice
        self.assertIn("404", adv("/m/x.txt", "update failed: 404 Not Found"))
        self.assertIn("403", adv("/m/x.txt", "403 Forbidden"))
        self.assertIn("out of space", adv("/m/x.txt", "507 Insufficient Storage"))
        self.assertEqual(adv("/m/x.txt", "connection reset"), "")


class UploadsDialogTests(unittest.TestCase):
    def test_details_delete_and_size(self):
        import tempfile
        if importlib.util.find_spec("PySide6") is None:
            self.skipTest("PySide6 not installed")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from caracal.explorer import cloudui
        d = tempfile.mkdtemp()
        junk = os.path.join(d, ".sync_835bf4a133e6.db")
        open(junk, "w").close()
        loc = mock.Mock(mount_point=d)
        loc.name = "Spazcat Drive"
        problem = "Try #109: unchunked simple update failed: Not found!: 404 Not Found"
        with mock.patch.object(cloudfiles, "uploads", return_value=[]):
            u = cloudui.UploadsDialog(None, [loc])
        u.timer.stop()
        self.assertGreaterEqual(u.width(), 620)
        u._fill([(junk, 0, "Spazcat Drive", problem), (os.path.join(d, "a.txt"), 3,
                                                        "Spazcat Drive", "")], None)
        self.assertIn("Nextcloud/ownCloud", u.details.text())    # first problem explained
        self.assertIn("404 Not Found", u.details.text())
        self.assertFalse(u.delete.isEnabled())
        u.tree.topLevelItem(0).setSelected(True)
        self.assertTrue(u.delete.isEnabled())
        u._fill(u._rows, None)                                     # refresh keeps selection
        self.assertEqual(u.chosen(), [junk])
        with mock.patch.object(cloudui.QMessageBox, "question",
                               return_value=cloudui.QMessageBox.Yes), \
                mock.patch.object(u, "reload"):
            u._delete()
            import time
            from PySide6.QtWidgets import QApplication
            for _ in range(100):
                QApplication.processEvents()
                time.sleep(0.01)
                if not os.path.exists(junk):
                    break
        self.assertFalse(os.path.exists(junk))
        u.done(0)
