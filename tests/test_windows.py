# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows rules that can be checked on Linux: path handling (ntpath), mapped-drive
addresses, the launcher's arguments and update asset names."""

import importlib.util
import unittest

from caracal import paths as pth


class WindowsPaths(unittest.TestCase):
    def setUp(self):
        pth.use_windows(True)

    def tearDown(self):
        import sys
        pth.use_windows(sys.platform == "win32")

    def test_is_fs(self):
        for p in ("C:\\", "C:\\Users\\sam", "c:/Users", "\\\\nas\\media", "D:"):
            self.assertTrue(pth.is_fs(p), p)
        for p in ("caracal:recent", "search:x", "net:add", "", "/home/sam", "trash:"):
            self.assertFalse(pth.is_fs(p), p)

    def test_native(self):
        self.assertEqual(pth.native("c:/Users/sam/"), "C:\\Users\\sam")
        self.assertEqual(pth.native("D:"), "D:\\")
        self.assertEqual(pth.native("caracal:home"), "caracal:home")

    def test_roots(self):
        self.assertTrue(pth.is_root("C:\\"))
        self.assertTrue(pth.is_root("C:"))
        self.assertTrue(pth.is_root("\\\\nas\\media"))
        self.assertTrue(pth.is_root("\\\\nas\\media\\"))
        self.assertFalse(pth.is_root("C:\\Users"))
        self.assertEqual(pth.parent("C:\\Users\\sam"), "C:\\Users")
        self.assertEqual(pth.parent("C:\\Users"), "C:\\")
        self.assertEqual(pth.parent("C:\\"), "C:\\")
        self.assertEqual(pth.parent("\\\\nas\\media\\tv"), "\\\\nas\\media\\")
        self.assertEqual(pth.name("C:\\Users\\sam\\"), "sam")
        self.assertEqual(pth.name("C:\\"), "")
        self.assertEqual(pth.root_label("C:\\Windows"), "Local Disk (C:)")
        self.assertEqual(pth.root_label("\\\\nas\\media\\x"), "media (\\\\nas)")
        self.assertEqual(pth.root_of("D:\\x\\y"), "D:\\")

    def test_under_ignores_case_and_separators(self):
        self.assertTrue(pth.under("C:\\Users\\Sam\\x", "c:/users/sam"))
        self.assertTrue(pth.under("C:\\Users", "C:\\"))
        self.assertTrue(pth.under("C:\\Users", "C:\\Users\\"))
        self.assertFalse(pth.under("C:\\Users2", "C:\\Users"))
        self.assertFalse(pth.inside("C:\\Users", "c:\\users"))
        self.assertTrue(pth.same("C:\\Users\\", "c:/users"))

    def test_relative_and_parts(self):
        self.assertEqual(pth.relative("C:\\Users\\sam\\Docs", "C:\\Users"), "sam\\Docs")
        self.assertEqual(pth.parts("sam\\Docs/x"), ["sam", "Docs", "x"])
        self.assertEqual(pth.trail("C:\\Users"), "C:\\Users\\")
        self.assertEqual(pth.trail("C:\\"), "C:\\")


class LinuxPaths(unittest.TestCase):
    def setUp(self):
        pth.use_windows(False)

    def tearDown(self):
        import sys
        pth.use_windows(sys.platform == "win32")

    def test_same_as_before(self):
        self.assertTrue(pth.is_root("/"))
        self.assertEqual(pth.parent("/home/sam/"), "/home")
        self.assertEqual(pth.parent("/home"), "/")
        self.assertEqual(pth.name("/home/sam/"), "sam")
        self.assertTrue(pth.under("/mnt/a/b", "/mnt/a/"))
        self.assertFalse(pth.under("/mnt/ab", "/mnt/a"))
        self.assertTrue(pth.under("/x", "/"))
        self.assertEqual(pth.trail("/"), "/")
        self.assertEqual(pth.relative("/mnt/a/b/c", "/mnt/a"), "b/c")
        self.assertEqual(pth.root_label("/x"), "Local Disk (/)")


class MappedDrives(unittest.TestCase):
    def test_unc_for(self):
        from caracal.win import netdrives as n
        self.assertEqual(n.unc_for("smb", "nas", "media/tv"), "\\\\nas\\media\\tv")
        self.assertEqual(n.unc_for("nfs", "nas", "/export/media"), "\\\\nas\\export\\media")
        self.assertEqual(n.unc_for("sftp", "host", "srv", "sam"), "\\\\sshfs.r\\sam@host\\srv")
        self.assertEqual(n.unc_for("sftp", "host", "", "sam"), "\\\\sshfs\\sam@host")
        self.assertEqual(n.unc_for("webdav", "dav.example", "files"),
                         "\\\\dav.example@SSL\\DavWWWRoot\\files")

    def test_parse_unc(self):
        from caracal.win import netdrives as n
        self.assertEqual(n.parse_unc("\\\\nas\\media\\tv"), ("smb", "nas", "media\\tv", ""))
        self.assertEqual(n.parse_unc("\\\\sshfs.r\\sam@host\\srv"), ("sftp", "host", "srv", "sam"))
        self.assertEqual(n.parse_unc("\\\\dav.example@SSL\\DavWWWRoot\\files")[:3],
                         ("webdav", "dav.example", "files"))

    @unittest.skipIf(importlib.util.find_spec("PySide6") is None, "PySide6 not installed")
    def test_map_dialog_addresses(self):
        from caracal.win.mapdialog import remote_from, _guess_kind
        self.assertEqual(remote_from("smb", "smb://nas/media")[0], "\\\\nas\\media")
        self.assertEqual(remote_from("smb", "\\\\nas\\media\\")[0], "\\\\nas\\media")
        self.assertEqual(remote_from("sftp", "sftp://sam@host:22/srv/x"),
                         ("\\\\sshfs.r\\sam@host\\srv\\x", "sam"))
        self.assertEqual(remote_from("webdav", "https://x/dav")[0], "https://x/dav")
        self.assertEqual(remote_from("smb", "")[0], "")
        self.assertEqual(_guess_kind("nas:/export"), "nfs")
        self.assertEqual(_guess_kind("sftp://h"), "sftp")
        self.assertEqual(_guess_kind("\\\\nas\\x"), "smb")

    def test_not_windows_is_harmless(self):
        from caracal.win import netdrives, volumes, shell
        import sys
        if sys.platform == "win32":
            self.skipTest("Linux only")
        self.assertEqual(netdrives.load_drives(), [])
        self.assertEqual(volumes.letters(), [])
        self.assertFalse(shell.folders_enabled())


class Launcher(unittest.TestCase):
    def test_parse(self):
        from caracal.win.app import parse
        self.assertEqual(parse(["Caracal.exe"]), "show")
        self.assertEqual(parse(["Caracal.exe", "--tray"]), "tray")
        self.assertTrue(parse(["Caracal.exe", "--edit", "a.txt"]).startswith("edit\t"))
        self.assertEqual(parse(["Caracal.exe", "--search-window", "cats"]), "search\t\tcats")
        self.assertEqual(parse(["Caracal.exe", "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}"]), "show")
        self.assertTrue(parse(["Caracal.exe", "/tmp"]).startswith("explore\t"))

    def test_update_assets(self):
        from caracal import updater
        self.assertEqual(updater.package_names("win", "4.3"), ["caracal-windows-4.3-setup.exe"])
        rel = {"version": "4.3", "assets": {"SHA256SUMS": "u1",
                                            "caracal-windows-4.3-setup.exe": "u2"}}
        self.assertEqual(updater.pick_assets(rel, "win"),
                         ("caracal-windows-4.3-setup.exe", "u2", "u1"))

    def test_installer_args(self):
        from caracal.win import update
        args = update.installer_args("C:\\x\\setup.exe")
        self.assertIn("/VERYSILENT", args)
        self.assertIn("/CLOSEAPPLICATIONS", args)


if __name__ == "__main__":
    unittest.main()
