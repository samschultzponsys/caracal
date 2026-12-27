# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""10.9: deleting from the Trash fixes your own read-only folders, refuses while a drive is
mounted inside, and offers an administrator delete (helper) for files owned by root."""

import importlib.machinery
import importlib.util
import os
import pwd
import stat
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader(
    "caracal_helper_td", os.path.join(HERE, "..", "helper", "caracal-helper"))
spec_ = importlib.util.spec_from_loader("caracal_helper_td", loader)
helper = importlib.util.module_from_spec(spec_)
loader.exec_module(helper)


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "PySide6 not installed")
class RemoveTest(unittest.TestCase):
    def setUp(self):
        from caracal.explorer import fileops
        self.fileops = fileops

    def test_read_only_folders_of_yours_are_fixed_then_deleted(self):
        d = tempfile.mkdtemp()
        top = os.path.join(d, "Spazcat Drive.2")
        sub = os.path.join(top, "Photos", "2019")
        os.makedirs(sub)
        open(os.path.join(sub, "a.jpg"), "w").close()
        for p in (sub, os.path.dirname(sub), top):
            os.chmod(p, 0o555)                  # copied from a read-only share
        seen = {}
        real = self.fileops.shutil.rmtree

        def check(path, *a, **k):
            for dp, dn, _f in os.walk(path):
                seen[dp] = stat.S_IMODE(os.lstat(dp).st_mode)
            return real(path, *a, **k)
        with mock.patch.object(self.fileops.shutil, "rmtree", side_effect=check):
            self.fileops.remove(top)
        self.assertFalse(os.path.exists(top))
        self.assertTrue(all(m & 0o700 == 0o700 for m in seen.values()), seen)

    def test_refuses_while_a_drive_is_mounted_inside(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(self.fileops, "mounts_inside", return_value=[d + "/x"]):
            with self.assertRaises(OSError) as cm:
                self.fileops.remove(d)
        self.assertIn("mounted", str(cm.exception))
        self.assertTrue(os.path.isdir(d))

    def test_mounts_inside_and_trash_items(self):
        d = tempfile.mkdtemp()
        mi = os.path.join(d, "mountinfo")
        with open(mi, "w") as fh:
            fh.write("36 35 0:31 / /home/me/.local/share/Trash/files/Old\\040Drive rw - fuse.rclone x rw\n"
                     "37 35 0:32 / /mnt/other rw - nfs4 s:/x rw\n")
        self.assertEqual(self.fileops.mounts_inside("/home/me/.local/share/Trash/files/Old Drive",
                                                    mi),
                         ["/home/me/.local/share/Trash/files/Old Drive"])
        self.assertEqual(self.fileops.mounts_inside("/home/me/.local/share/Trash/files/Old", mi), [])
        it = self.fileops.is_trash_item
        self.assertTrue(it("/home/me/.local/share/Trash/files/Spazcat Drive.2"))
        self.assertTrue(it("/run/media/me/USB/.Trash-1000/files/x"))
        self.assertTrue(it("/run/media/me/USB/.Trash/1000/files/x"))
        self.assertFalse(it("/home/me/files/x"))
        self.assertFalse(it("/home/me/.local/share/Trash/files/a/b"))


class HelperTrashDeleteTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.files = os.path.join(self.home, ".local", "share", "Trash", "files")
        self.info = os.path.join(self.home, ".local", "share", "Trash", "info")
        os.makedirs(self.files)
        os.makedirs(self.info)
        self.uid = 4321
        if os.geteuid() == 0:
            for p in (self.files, self.info):
                os.chown(p, self.uid, self.uid)
        else:
            self.uid = os.getuid()
        user = pwd.struct_passwd(("me", "x", self.uid, self.uid, "", self.home, "/bin/sh"))
        p = mock.patch.object(helper, "_caller", return_value=user)
        p.start()
        self.addCleanup(p.stop)

    def _item(self, name):
        path = os.path.join(self.files, name)
        os.makedirs(os.path.join(path, "etc"))
        open(os.path.join(path, "etc", "secret"), "w").close()
        open(os.path.join(self.info, name + ".trashinfo"), "w").close()
        return path

    def test_deletes_only_trash_items(self):
        item = self._item("Spazcat Drive.2")
        outside = tempfile.mkdtemp()
        r = helper.cmd_trash_delete({"paths": [item, outside, self.files + "/../x"]})
        self.assertEqual(r["deleted"], [item])
        self.assertFalse(os.path.exists(item))
        self.assertFalse(os.path.exists(os.path.join(self.info, "Spazcat Drive.2.trashinfo")))
        self.assertIn(outside, r["failed"])
        self.assertTrue(os.path.isdir(outside))
        self.assertEqual(len(r["failed"]), 2)

    def test_symlinked_trash_item_is_not_followed(self):
        victim = tempfile.mkdtemp()
        open(os.path.join(victim, "keep"), "w").close()
        link = os.path.join(self.files, "evil")
        os.symlink(victim, link)
        r = helper.cmd_trash_delete({"paths": [link]})
        self.assertEqual(r["deleted"], [link])
        self.assertTrue(os.path.exists(os.path.join(victim, "keep")))   # only the link went

    def test_refuses_mounted(self):
        item = self._item("Mounted")
        with mock.patch.object(helper, "_mounts_at_or_inside", return_value=[item]):
            r = helper.cmd_trash_delete({"paths": [item]})
        self.assertIn("mounted", r["failed"][item])
        self.assertTrue(os.path.isdir(item))

    def test_bad_requests(self):
        for req in ({}, {"paths": "x"}, {"paths": []}, {"paths": [1]}):
            with self.assertRaises(helper.HelperError):
                helper.cmd_trash_delete(req)


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "PySide6 not installed")
class OfferTest(unittest.TestCase):
    def test_offer_runs_the_helper(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QMessageBox
        QApplication.instance() or QApplication([])
        from tests.test_gui_nav import _Ctl
        from caracal.explorer.window import ExplorerWindow
        ctl = _Ctl()
        calls = []
        ctl.helper = mock.Mock(busy=False)
        ctl._run = lambda cmd, payload, label: calls.append((cmd, payload))
        w = ExplorerWindow(ctl, tempfile.mkdtemp())
        item = "/home/me/.local/share/Trash/files/Spazcat Drive.2"
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            w.offer_admin_trash_delete([item], ["Spazcat Drive.2: Permission denied"])
        self.assertEqual(calls, [("trash-delete", {"paths": [item]})])
        self.assertTrue(callable(ctl._after_helper))
        w.close()


if __name__ == "__main__":
    unittest.main()
