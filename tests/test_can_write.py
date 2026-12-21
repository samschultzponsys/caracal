# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""8.4: the Save dialog checks it can write by trying, not by the permission bits (which on
a share can say no while the server allows it)."""

import errno
import importlib.util
import os
import tempfile
import unittest
from unittest import mock


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "needs PySide6")
class CanWriteTest(unittest.TestCase):
    def test_tries_instead_of_reading_bits(self):
        from caracal import filechooser
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(filechooser.os, "access", return_value=False):
                self.assertTrue(filechooser.can_write(d))      # the bits said no: it works
            self.assertEqual(os.listdir(d), [])                # nothing left behind
            target = os.path.join(d, "photo.png")
            self.assertTrue(filechooser.can_write(d, target))
            self.assertFalse(os.path.exists(target))           # tried with the real name, removed
            with open(target, "w") as fh:
                fh.write("keep")
            self.assertTrue(filechooser.can_write(d, target))  # existing file: opened, kept
            with open(target) as fh:
                self.assertEqual(fh.read(), "keep")
            real_open = os.open

            def deny(path, flags, *a):
                if path.startswith(d):
                    raise OSError(errno.EACCES, "Permission denied")
                return real_open(path, flags, *a)
            with mock.patch.object(filechooser.os, "open", side_effect=deny):
                self.assertEqual(filechooser.write_problem(d, os.path.join(d, "new.png")),
                                 "Permission denied")

            def full(path, flags, *a):
                raise OSError(errno.ENOSPC, "No space")
            with mock.patch.object(filechooser.os, "open", side_effect=full):
                self.assertTrue(filechooser.can_write(d))      # the app reports that itself

    def test_read_only_explanation(self):
        from caracal import filechooser, fsinfo
        with mock.patch.object(fsinfo, "mount_options",
                               return_value=("/mnt/s", "cifs", "ro,relatime", "rw")):
            self.assertIn("mounted read-only", filechooser.why_read_only("/mnt/s/a"))
        with mock.patch.object(fsinfo, "mount_options",
                               return_value=("/mnt/s", "cifs", "rw,relatime", "rw,vers=3.1.1")):
            self.assertIn("server refused", filechooser.why_read_only("/mnt/s/a"))
        with mock.patch.object(fsinfo, "mount_options", return_value=(
                "/mnt/s", "cifs", "rw", "rw,vers=3.1.1,cache=strict,username=bob,domain=HOME,uid=1000")):
            msg = filechooser.why_read_only("/mnt/s/a")
            self.assertIn("“HOME\\bob”", msg)
            self.assertIn("same user name", msg)
        with mock.patch.object(fsinfo, "mount_options", return_value=(
                "/mnt/u", "nfs4", "rw,relatime", "rw,vers=4.2,addr=10.0.1.7")):
            self.assertIn("exports it read-only", filechooser.why_read_only("/mnt/u/x"))
        self.assertEqual(filechooser.smb_account("rw,sec=none,uid=0"), "a guest (no account)")
        self.assertEqual(filechooser.smb_account("rw,vers=3"), "")
        mp, fstype, opts, _s = fsinfo.mount_options("/")
        self.assertEqual(mp, "/")
        self.assertTrue(opts)


if __name__ == "__main__":
    unittest.main()
