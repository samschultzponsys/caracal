# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest

import importlib.util

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

from PySide6.QtCore import QEventLoop, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication

from caracal.explorer import model as m

app = QApplication.instance() or QApplication([])


class BucketTests(unittest.TestCase):
    def test_date_buckets(self):
        # Wednesday 2026-11-18 15:00 local
        now = time.mktime((2026, 11, 18, 15, 0, 0, 0, 0, -1))
        day = 86400
        cases = [(now - 3600, "Today"), (now - day, "Yesterday"), (now - 2 * day + 1, "Earlier this week"),
                 (now - 4 * day, "Last week"), (now - 12 * day, "Earlier this month"),
                 (now - 30 * day, "Last month"), (now - 120 * day, "Earlier this year"),
                 (now - 400 * day, "A long time ago"), (now + 3 * day, "In the future")]
        for ts, label in cases:
            self.assertEqual(m.date_bucket(ts, now)[1], label, label)

    def test_sizes_and_names(self):
        self.assertEqual(m.win_size(0), "0 KB")
        self.assertEqual(m.win_size(1), "1 KB")
        self.assertEqual(m.win_size(159302656), "155,569 KB")
        names = ["file 10.txt", "File 2.txt", "file 1.txt"]
        self.assertEqual(sorted(names, key=m._natural), ["file 1.txt", "File 2.txt", "file 10.txt"])
        e = m.Entry("a", "/a", False, 5 * 1024 ** 3, 0, False)
        self.assertEqual(m.size_bucket(e)[1], "Gigantic (> 4 GB)")
        self.assertEqual(m.name_bucket(m.Entry("Zed", "", False, 0, 0, False))[1], "Q - Z")


class ModelTests(unittest.TestCase):
    def test_load_group_rename(self):
        with tempfile.TemporaryDirectory() as d:
            for name, age in (("b.txt", 0), ("a.txt", 2 * 86400), (".hidden", 0)):
                p = os.path.join(d, name)
                open(p, "w").close()
                t = time.time() - age
                os.utime(p, (t, t))
            os.mkdir(os.path.join(d, "folder"))
            s = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            model = m.DirModel(s)
            loop = QEventLoop()
            model.directoryLoaded.connect(lambda _p: loop.quit())
            model.setRootPath(d)
            QTimer.singleShot(3000, loop.quit)
            loop.exec()
            self.assertEqual([e.name for e in model.entries], ["folder", "a.txt", "b.txt"])
            model.set_show_hidden(True)
            self.assertEqual(model.item_count(), 4)
            model.set_show_hidden(False)
            model.set_group_by("date")
            self.assertTrue(model.grouped())
            labels = [g[0] for g in model.groups]
            self.assertEqual(labels[0], "Today")
            idx = model.index_for_path(os.path.join(d, "b.txt"))
            self.assertTrue(idx.isValid())
            self.assertEqual(model.data(idx.siblingAtColumn(m.SIZE)), "0 KB")
            renamed = []
            model.on_rename = lambda a, b: renamed.append((a, b))
            self.assertTrue(model.setData(idx, "c.txt"))
            self.assertTrue(os.path.exists(os.path.join(d, "c.txt")))
            self.assertEqual(renamed[0][1], os.path.join(d, "c.txt"))
            model.hide_ext = True
            idx = model.index_for_path(os.path.join(d, "c.txt"))
            self.assertEqual(model.data(idx), "c")
            # rename edits the full name, so the extension can be changed from the box
            self.assertEqual(model.data(idx, Qt.EditRole), "c.txt")
            self.assertTrue(model.setData(idx, "d.md"))
            self.assertTrue(os.path.exists(os.path.join(d, "d.md")))
            # feature off: the old way, the hidden extension is kept
            model.settings.setValue("features/rename_keep_ext", False)
            idx = model.index_for_path(os.path.join(d, "d.md"))
            self.assertEqual(model.data(idx, Qt.EditRole), "d")
            self.assertTrue(model.setData(idx, "e"))
            self.assertTrue(os.path.exists(os.path.join(d, "e.md")))
            model.settings.remove("features/rename_keep_ext")


if __name__ == "__main__":
    unittest.main()


class DriveDialogSuggestTests(unittest.TestCase):
    def test_prefilled_address_still_suggests_mount_point(self):
        from caracal.dialogs import DriveDialog
        with tempfile.TemporaryDirectory() as d:
            s = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            dlg = DriveDialog(s, template={"type": "nfs", "server": "nas",
                                           "share": "/mnt/tank/media"})
            self.assertEqual(dlg.mount_point.text(), "/mnt/media")
            dlg = DriveDialog(s, template={"type": "nfs", "server": "nas", "share": "/x/media",
                                           "name": "Media", "mount_point": "/mnt/Media"})
            self.assertEqual(dlg.mount_point.text(), "/mnt/Media")    # kept when given


class FolderSizeTests(unittest.TestCase):
    def test_folder_size_column(self):
        from caracal.explorer import foldersize
        with tempfile.TemporaryDirectory() as d:
            sub = os.path.join(d, "folder", "deeper")
            os.makedirs(sub)
            with open(os.path.join(sub, "x.bin"), "wb") as fh:
                fh.write(b"x" * 5000)
            with open(os.path.join(d, "folder", "y.bin"), "wb") as fh:
                fh.write(b"y" * 3000)
            self.assertEqual(foldersize.measure(os.path.join(d, "folder")), (8000, True))
            foldersize.forget()
            s = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            model = m.DirModel(s)
            model.setRootPath(d)
            idx = None
            end = time.time() + 5
            while time.time() < end:
                QApplication.processEvents()
                idx = model.index_for_path(os.path.join(d, "folder"))
                if idx.isValid() and model.data(idx.siblingAtColumn(m.SIZE)):
                    break
                time.sleep(0.02)
            self.assertEqual(model.data(idx.siblingAtColumn(m.SIZE)), "8 KB")
            s.setValue("explorer/folder_sizes", "off")
            model.reload()
            end = time.time() + 2
            while time.time() < end and model.loading:
                QApplication.processEvents()
            idx = model.index_for_path(os.path.join(d, "folder"))
            self.assertEqual(model.data(idx.siblingAtColumn(m.SIZE)), "")


class FolderSizeFloodTest(unittest.TestCase):
    """Issue #1: thousands of folder sizes arriving froze the window (each did a linear
    search and its own dataChanged, which made the view re-measure the row)."""

    def test_many_sizes_are_cheap(self):
        from PySide6.QtWidgets import QTreeView
        with tempfile.TemporaryDirectory() as d:
            for i in range(1500):
                os.mkdir(os.path.join(d, "f%05d" % i))
            s = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            model = m.DirModel(s)
            loop = QEventLoop()
            model.directoryLoaded.connect(lambda _p: loop.quit())
            model.setRootPath(d)
            QTimer.singleShot(5000, loop.quit)
            loop.exec()
            view = QTreeView()
            view.setModel(model)
            painted = []
            model.repaint.connect(lambda: painted.append(1))
            gen = model._gen
            t = time.perf_counter()
            for e in list(model.entries):
                model._dirsize_ready(gen, e.path, 4096, True)
            model._sizes_timer.stop()
            model._flush_sizes()
            self.assertLess(time.perf_counter() - t, 2.0)
            self.assertEqual(painted, [1])
            self.assertTrue(all(e.dir_size == 4096 for e in model.entries))
            # the path → row table follows changes to the listing
            first = model.entries[0].path
            self.assertEqual(model.index_for_path(first).row(), 0)
            model.entries.reverse()
            self.assertEqual(model.index_for_path(first).row(), len(model.entries) - 1)
            self.assertFalse(model.index_for_path(os.path.join(d, "nope")).isValid())
            view.deleteLater()
