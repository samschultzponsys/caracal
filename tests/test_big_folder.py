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

    def test_untagged_batches_dont_repaint_and_repaints_merge(self):
        """8.4: every tags/details batch told the view that all rows changed, and the
        details view re-measured every row each time (Downloads stuttered on Linux)."""
        from PySide6.QtCore import QEventLoop, QTimer
        self.m.entries = self.m.all_entries = self.entries(0, 50)
        self.m._by_path = {e.path: e for e in self.m.entries}
        seen = []
        # 10.5: a repaint signal, not dataChanged over every row (Qt re-measured each row)
        self.m.dataChanged.connect(lambda a, b, r: seen.append((a.row(), b.row())))
        self.m.repaint.connect(lambda: seen.append("repaint"))
        self.m._tags_ready(1, [(e.path, []) for e in self.m.entries])
        for _ in range(5):
            self.m._emit_all_changed()
        loop = QEventLoop()
        QTimer.singleShot(400, loop.quit)
        loop.exec()
        self.assertEqual(seen, ["repaint"])    # one repaint for five requests, none for tags
        self.m._tags_ready(1, [(self.m.entries[3].path, ["red"])])
        loop = QEventLoop()
        QTimer.singleShot(400, loop.quit)
        loop.exec()
        self.assertEqual(len(seen), 2)
        self.assertEqual(self.m.entries[3].tags, ["red"])


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class ShareListingTest(unittest.TestCase):
    """8.8: on a network share each item's details are fetched 8 at a time (an NFS folder
    showed two files for a long while before its subfolders appeared)."""

    def test_share_listing_is_parallel_and_complete(self):
        import tempfile
        import time
        from unittest import mock
        from PySide6.QtCore import QEventLoop, QTimer
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication.instance() or QApplication([])
        from caracal import threads
        from caracal.explorer import model as M
        used = []
        real = threads.Lister

        class Spy(real):
            def __init__(self, fn, items, workers):
                used.append((len(items), workers))
                super().__init__(fn, items, workers)
        with tempfile.TemporaryDirectory() as d:
            for i in range(40):
                os.makedirs(os.path.join(d, "dir%02d" % i))
                open(os.path.join(d, "f%02d.jpg" % i), "w").close()
            with mock.patch.object(M.fsinfo, "is_remote", lambda p: True), \
                    mock.patch.object(threads, "Lister", Spy):
                m = M.DirModel(QSettings("caracal", "caracal"))
                m.setRootPath(d)
                end = time.monotonic() + 10
                while m.loading and time.monotonic() < end:
                    loop = QEventLoop()
                    QTimer.singleShot(30, loop.quit)
                    loop.exec()
            self.assertEqual(used, [(80, 8)])
            self.assertEqual(len(m.all_entries), 80)
            self.assertEqual(sum(e.is_dir for e in m.all_entries), 40)


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class WindowsOwnIconsTest(unittest.TestCase):
    """8.1: a Downloads full of installers froze Windows for a minute, because each
    program's own icon was read on the window's thread. Now it's looked up in the
    background and the type icon shows meanwhile."""

    def test_own_icons_dont_block(self):
        import time
        from unittest import mock
        from PySide6.QtCore import QEventLoop, Qt, QTimer
        from PySide6.QtGui import QIcon, QPixmap
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication.instance() or QApplication([])
        from caracal import paths as pth
        from caracal.explorer.model import DirModel, Entry
        from caracal.win import look
        pix = QPixmap(16, 16)
        pix.fill(Qt.red)
        own = QIcon(pix)

        def slow_index(path):
            time.sleep(0.3)
            return 7
        look._icons.clear()
        with mock.patch.object(pth, "WINDOWS", True), \
                mock.patch.object(look, "windows_icons_on", lambda: True), \
                mock.patch.object(look, "own_icon_target",
                                  lambda p, d: p if p.endswith(".exe") else None), \
                mock.patch.object(look, "own_icon_index", slow_index), \
                mock.patch.object(look, "_index_icon", lambda i: own):
            m = DirModel(QSettings("caracal", "caracal"))
            m.entries = [Entry("setup%d.exe" % i, "/x/setup%d.exe" % i, False, 1, 1.0, False)
                         for i in range(20)]
            start = time.monotonic()
            first = [m.data(m.index(i, 0), Qt.DecorationRole) for i in range(20)]
            self.assertLess(time.monotonic() - start, 0.25)     # 20 × 0.3 s if it waited
            self.assertTrue(all(i is not own for i in first))
            changed = []
            m.repaint.connect(lambda: changed.append("repaint"))
            end = time.monotonic() + 8
            while time.monotonic() < end and not (changed and not m._own_pending):
                loop = QEventLoop()
                QTimer.singleShot(50, loop.quit)
                loop.exec()
            self.assertFalse(m._own_pending)
            self.assertIn("repaint", changed)
            icon = m.data(m.index(3, 0), Qt.DecorationRole)
            self.assertEqual(icon.pixmap(16, 16).toImage().pixelColor(8, 8).name(), "#ff0000")
        look._icons.clear()


if __name__ == "__main__":
    unittest.main()
