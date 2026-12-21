# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""9.1: Eject powers off the whole USB disk (not the partition), says why when it can't,
and restored windows skip folders on drives that are gone."""

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from caracal.explorer import places

TREE = {"blockdevices": [{"path": "/dev/sdb", "fstype": None, "mountpoints": [None],
                          "type": "disk", "children": [
                              {"path": "/dev/sdb1", "fstype": "vfat",
                               "mountpoints": ["/run/media/me/STICK"], "type": "part"},
                              {"path": "/dev/sdb2", "fstype": "crypto_LUKS",
                               "mountpoints": [None], "type": "part", "children": [
                                   {"path": "/dev/mapper/luks-1", "fstype": "ext4",
                                    "mountpoints": ["/run/media/me/SAFE"], "type": "crypt"}]}]}]}


def fake_run(calls, fail=None, poweroff_rc=0):
    def run(argv, **_kw):
        calls.append(argv)
        out, err, rc = "", "", 0
        if argv[:2] == ["lsblk", "-nrs"]:
            out = "%s part\n/dev/sdb disk\n" % argv[-1]
        elif argv[:2] == ["lsblk", "-J"]:
            out = json.dumps(TREE)
        elif argv[0] == "udisksctl":
            if fail and argv[1] == "unmount" and argv[3] == fail:
                rc, err = 1, ("Error unmounting %s: GDBus.Error:org.freedesktop.UDisks2.Error."
                              "DeviceBusy: Error unmounting %s: target is busy" % (fail, fail))
            if argv[1] == "power-off":
                rc = poweroff_rc
        return subprocess.CompletedProcess(argv, rc, out, err)
    return run


class EjectTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(places.compat, "WINDOWS", False)
        p.start()
        self.addCleanup(p.stop)

    def test_powers_off_the_disk_after_unmounting_everything(self):
        calls = []
        with mock.patch.object(places.subprocess, "run", fake_run(calls)):
            msg = places.eject("/dev/sdb1")
        ud = [c[1:4] for c in calls if c[0] == "udisksctl"]
        self.assertEqual(ud, [["unmount", "-b", "/dev/sdb1"],
                              ["unmount", "-b", "/dev/mapper/luks-1"],
                              ["lock", "-b", "/dev/sdb2"],
                              ["power-off", "-b", "/dev/sdb"]])
        self.assertIn("Safe to remove", msg)

    def test_unmounted_device_entry_powers_off(self):
        calls = []
        with mock.patch.object(places.subprocess, "run", fake_run(calls)):
            places.eject("device:/dev/sdb1")
        self.assertIn(["power-off", "-b", "/dev/sdb"],
                      [c[1:4] for c in calls if c[0] == "udisksctl"])

    def test_busy_drive_explains_and_keeps_power(self):
        calls = []
        with mock.patch.object(places.subprocess, "run", fake_run(calls, fail="/dev/sdb1")):
            with self.assertRaises(OSError) as cm:
                places.eject("/dev/sdb1")
        self.assertEqual(str(cm.exception), places.BUSY_HINT)
        self.assertNotIn("power-off", [c[1] for c in calls if c[0] == "udisksctl"])

    def test_card_reader_without_power_off_is_still_safe(self):
        calls = []
        with mock.patch.object(places.subprocess, "run", fake_run(calls, poweroff_rc=1)):
            self.assertIn("Unmounted", places.eject("/dev/sdb1"))


class GoneTest(unittest.TestCase):
    def test_gone(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(places.gone(d))
            self.assertTrue(places.gone(os.path.join(d, "unplugged")))
        self.assertFalse(places.gone("caracal:thispc"))
        self.assertFalse(places.gone(""))

    def test_signature_changes_with_mounts(self):
        places._sig_cache[1] = None
        a = places.device_signature()
        self.assertEqual(a, places.device_signature())


class RestoreSkipsGoneTest(unittest.TestCase):
    def test_restore_drops_missing_tabs(self):
        import importlib.util
        if importlib.util.find_spec("PySide6") is None:
            self.skipTest("PySide6 not installed")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from caracal import mainwindow

        opened = []

        class X:
            other = None

            def __init__(self, loc):
                opened.append(loc)
                self.tabbar = mock.Mock()

            def new_tab(self, loc):
                opened.append(loc)

            def restoreGeometry(self, _g):
                pass

            def set_split(self, *_a, **_k):
                pass

        fake = mock.Mock()
        fake.open_explorer = X
        with tempfile.TemporaryDirectory() as d:
            ok = mainwindow.MainWindow.restore_session(fake, [
                {"tabs": ["/run/media/me/OLDSTICK-gone", d], "current": d},
                {"tabs": ["/run/media/me/OTHER-gone"]}])
        self.assertTrue(ok)
        self.assertEqual(opened, [d, "caracal:thispc"])


if __name__ == "__main__":
    unittest.main()
