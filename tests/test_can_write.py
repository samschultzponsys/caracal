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
            denied = OSError(errno.EACCES, "Permission denied")
            with mock.patch("tempfile.mkstemp", side_effect=denied):
                self.assertFalse(filechooser.can_write(d))
            full = OSError(errno.ENOSPC, "No space")
            with mock.patch("tempfile.mkstemp", side_effect=full):
                self.assertTrue(filechooser.can_write(d))      # the app reports that itself


if __name__ == "__main__":
    unittest.main()
