# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest

from caracal import model
from caracal.model import Drive, parse_address, suggest_mount_point


class AddressTests(unittest.TestCase):
    def check(self, text, kind, server, share, default="smb", **extra):
        a = parse_address(text, default)
        self.assertTrue(a.valid, (text, a.errors))
        self.assertEqual((a.kind, a.server, a.share), (kind, server, share), text)
        for k, v in extra.items():
            self.assertEqual(getattr(a, k), v)

    def test_smb_forms(self):
        self.check(r"\\nas\media", "smb", "nas", "media")
        self.check(r"\\nas\media\movies", "smb", "nas", "media/movies")
        self.check("smb://nas.local/media/", "smb", "nas.local", "media")
        self.check("//192.168.1.5/share", "smb", "192.168.1.5", "share")
        self.check("smb://WORK;sam@nas/home", "smb", "nas", "home", username="sam", domain="WORK")
        self.check("nas/media", "smb", "nas", "media")

    def test_nfs_forms(self):
        self.check("nas:/srv/export", "nfs", "nas", "/srv/export")
        self.check("nfs://nas/srv/export", "nfs", "nas", "/srv/export")
        self.check("[fd00::5]:/data", "nfs", "[fd00::5]", "/data")
        self.check("nas/srv/x", "nfs", "nas", "/srv/x", default="nfs")

    def test_invalid(self):
        self.assertFalse(parse_address(r"\\nas").valid)
        self.assertFalse(parse_address("").valid)
        self.assertFalse(parse_address(r"\\bad host\x").valid)
        self.assertFalse(parse_address(r"\\nas\..\x").valid)

    def test_suggest(self):
        a = parse_address(r"\\nas\My Media")
        self.assertEqual(suggest_mount_point("/mnt", a), "/mnt/My-Media")
        self.assertEqual(suggest_mount_point("/mnt/", a, {"/mnt/My-Media"}), "/mnt/My-Media-2")


class StatusTests(unittest.TestCase):
    def test_parse_show_and_state(self):
        out = ("Id=mnt-x.automount\nActiveState=active\nSubState=waiting\n"
               "UnitFileState=enabled\n\nId=mnt-x.mount\nActiveState=inactive\n"
               "SubState=dead\nUnitFileState=static\n")
        info = model.parse_systemctl_show(out)
        d = Drive(spec={}, mount_unit="mnt-x.mount", automount_unit="mnt-x.automount")
        self.assertEqual(model.drive_state(d, info), ("ready", True))
        info["mnt-x.mount"]["ActiveState"] = "active"
        self.assertEqual(model.drive_state(d, info)[0], "connected")
        info["mnt-x.mount"]["ActiveState"] = "failed"
        self.assertEqual(model.drive_state(d, info)[0], "failed")


class FstabTests(unittest.TestCase):
    def test_load(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as fh:
            fh.write("# comment\nUUID=abc / ext4 defaults 0 1\n"
                     "//nas/My\\040Share /mnt/my\\040share cifs credentials=/x 0 0\n"
                     "nas:/srv /srv/nfs nfs4 defaults 0 0\n")
        try:
            entries = model.load_fstab(fh.name)
        finally:
            os.unlink(fh.name)
        self.assertEqual([(e.source, e.target, e.kind) for e in entries],
                         [("//nas/My Share", "/mnt/my share", "SMB"),
                          ("nas:/srv", "/srv/nfs", "NFS")])


class ExtraModelTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(model.format_size(512), "512 B")
        self.assertEqual(model.format_size(1_500_000_000), "1.5 GB")
        self.assertEqual(model.format_size(2_000_000_000_000), "2 TB")
        self.assertEqual(model.format_usage(1_000_000_000, 4_000_000_000), "3 GB free of 4 GB")

    def test_fstab_template(self):
        e = model.FstabEntry("//nas/media", "/mnt/media", "cifs",
                             "credentials=/root/.c,vers=3.0,ro,username=sam,noperm,_netdev")
        t = model.fstab_to_template(e)
        self.assertEqual((t["type"], t["server"], t["share"]), ("smb", "nas", "media"))
        self.assertNotEqual(t["mount_point"], "/mnt/media")
        self.assertTrue(t["read_only"])
        self.assertEqual(t["smb"]["username"], "sam")
        self.assertEqual(t["smb"]["version"], "3.0")
        self.assertEqual(t["extra_options"], "noperm")
        n = model.fstab_to_template(model.FstabEntry("srv:/data", "/data", "nfs4", "defaults"))
        self.assertEqual((n["type"], n["share"], n["nfs"]["version"]), ("nfs", "/data", "4"))


if __name__ == "__main__":
    unittest.main()


class SpaceTest(unittest.TestCase):
    def test_placeholder_free_space_is_hidden(self):
        from collections import namedtuple
        from caracal.model import space
        St = namedtuple("St", "f_blocks f_frsize f_bavail")
        self.assertIsNone(space(St(1 << 40, 1024, (1 << 40) - 5)))     # rclone's 1 PiB
        self.assertIsNone(space(St(1 << 31, 4096, 1 << 31)))           # 8 TB, all free
        self.assertIsNone(space(St(0, 4096, 0)))
        self.assertIsNone(space(None))
        self.assertEqual(space(St(1000, 4096, 250)), (4096000, 1024000))
        self.assertEqual(space(St(1 << 28, 4096, 1 << 27)), (1 << 40, 1 << 39))
