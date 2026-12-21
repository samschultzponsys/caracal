# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""8.9: network drives switch between NFS and SMB both ways, remembering the other side."""

import importlib.util
import os
import tempfile
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import mainwindow  # noqa: E402


class _Drive:
    def __init__(self, kind, share, user=""):
        self.id, self.name, self.kind = "d1", "ultratemp", kind
        self.mount_point = "/mnt/ultratemp"
        self.spec = {"id": "d1", "type": kind, "server": "10.0.1.7", "share": share,
                     "automount": True, "read_only": False}
        if kind == "smb":
            self.spec["smb"] = {"username": user, "domain": ""}


class _Helper:
    busy = False


class _Win:
    """Just what switch_protocol needs from MainWindow."""
    other_address = mainwindow.MainWindow.other_address
    _remember_address = mainwindow.MainWindow._remember_address
    switch_protocol = mainwindow.MainWindow.switch_protocol
    explorers = []
    _switched = mainwindow.MainWindow._switched
    drives = []

    def __init__(self, settings):
        self.settings, self.helper, self.faster, self.ran = settings, _Helper(), {}, []

    def _taken(self):
        return ["/mnt/ultratemp"]

    def dialog_parent(self):
        return None

    def _run(self, cmd, args, label, *_a):
        self.ran.append((cmd, args))
        cb, self._after_helper = getattr(self, "_after_helper", None), None
        if cb:
            cb({})


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = QSettings(os.path.join(self.tmp.name, "s.ini"), QSettings.IniFormat)
        self.w = _Win(self.s)
        self.templates = []
        test = self

        class Dlg:
            def __init__(self, settings, taken, parent, template, title):
                test.templates.append((template, title))
                self.t = template

            def exec(self):
                return True

            def request(self):
                spec = dict(self.t, id="d2")
                return spec, "secret"
        self.p = mock.patch.object(mainwindow, "DriveDialog", Dlg)
        self.p.start()
        self.q = mock.patch.object(mainwindow.QTimer, "singleShot", lambda ms, fn: fn())
        self.q.start()

    def tearDown(self):
        self.p.stop()
        self.q.stop()
        self.tmp.cleanup()

    def test_nfs_to_smb_and_back(self):
        self.w.switch_protocol(_Drive("nfs", "/mnt/user/ultratemp"), "smb")
        t, title = self.templates[-1]
        self.assertEqual((t["type"], t["server"], t["share"]), ("smb", "10.0.1.7", "ultratemp"))
        self.assertEqual(t["mount_point"], "/mnt/ultratemp")
        self.assertIn("SMB", title)
        self.assertEqual([c for c, _a in self.w.ran], ["remove", "apply"])
        self.assertEqual(self.w.ran[0][1]["remove_folder"], False)
        # and back: the NFS export comes from what it was, the SMB user is remembered
        self.w.ran.clear()
        self.w.switch_protocol(_Drive("smb", "ultratemp", user="sam"), "nfs")
        t, title = self.templates[-1]
        self.assertEqual((t["type"], t["share"]), ("nfs", "/mnt/user/ultratemp"))
        self.assertIn("NFS", title)
        self.w.switch_protocol(_Drive("nfs", "/mnt/user/ultratemp"), "smb")
        self.assertEqual(self.templates[-1][0]["smb"]["username"], "sam")

    def test_same_kind_or_busy_does_nothing(self):
        self.w.switch_protocol(_Drive("smb", "x"), "smb")
        self.w.helper.busy = True
        self.w.switch_protocol(_Drive("smb", "x"), "nfs")
        self.assertEqual(self.templates, [])


if __name__ == "__main__":
    unittest.main()
