# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A big folder filling in mustn't re-sort the whole list every quarter second."""

import os
import unittest

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class BigFolderTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        self.app = QApplication.instance() or QApplication([])
        from caracal.explorer.model import DirModel
        self.m = DirModel(QSettings("caracal", "caracal"))
        self.m.root = "/x"
        self.m._gen = 1
        self.m._refreshing = False
        self.m._next_partial = 0.0

    def entries(self, a, b):
        from caracal.explorer.model import Entry
        return [Entry("f %d" % i, "/x/f %d" % i, False, i, 1.0, False) for i in range(a, b)]

    def test_partial_updates_are_spaced_out(self):
        rebuilds = []
        real = self.m._rebuild
        self.m._rebuild = lambda: (rebuilds.append(1), real())
        self.m._partial(1, "/x", self.entries(0, 5000), 5000)
        self.m._partial(1, "/x", self.entries(5000, 6000), 6000)
        self.assertEqual(len(rebuilds), 1)          # the second waits at least a second
        self.assertEqual(len(self.m.all_entries), 6000)

    def test_name_sort_key_cached_and_follows_renames(self):
        from caracal.explorer import columns as cols
        from caracal.explorer.model import NAME
        e = self.entries(0, 1)[0]
        k = cols.sort_key(NAME, e)
        self.assertIs(cols.sort_key(NAME, e), k)
        e.name = "f 10"
        self.assertNotEqual(cols.sort_key(NAME, e), k)


if __name__ == "__main__":
    unittest.main()
