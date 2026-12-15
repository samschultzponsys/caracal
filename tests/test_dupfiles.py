import os
import tempfile
import time
import unittest

from caracal import dupfiles, indexdb


class FindTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a = os.path.join(self.tmp.name, "a")
        self.b = os.path.join(self.tmp.name, "b")
        os.makedirs(os.path.join(self.a, "sub"))
        os.makedirs(self.b)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, data):
        with open(path, "wb") as f:
            f.write(data)

    def test_same_content_across_folders(self):
        big = os.urandom(300 * 1024)
        self.put(os.path.join(self.a, "sub", "x.bin"), big)
        self.put(os.path.join(self.b, "renamed.bin"), big)
        # same size and same edges, different middle: not a duplicate
        other = bytearray(big)
        other[150 * 1024] ^= 0xFF
        self.put(os.path.join(self.b, "near.bin"), bytes(other))
        self.put(os.path.join(self.a, "small1"), b"hello")
        self.put(os.path.join(self.a, "small2"), b"hello")
        self.put(os.path.join(self.a, ".hidden"), b"hello")
        groups = dupfiles.find([self.a, self.b], min_size=1)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["size"], len(big))
        self.assertEqual([os.path.basename(p) for p in groups[0]["paths"]], ["x.bin", "renamed.bin"]
                         if groups[0]["paths"][0].startswith(self.a) else ["renamed.bin", "x.bin"])
        self.assertEqual(groups[0]["wasted"], len(big))
        self.assertEqual(sorted(os.path.basename(p) for p in groups[1]["paths"]), ["small1", "small2"])
        # min_size leaves out the small ones; overlapping roots don't double-count
        self.assertEqual(len(dupfiles.find([self.a, self.b, self.tmp.name], min_size=1000)), 1)

    def test_stop(self):
        self.put(os.path.join(self.a, "f"), b"x")
        with self.assertRaises(dupfiles.Stopped):
            dupfiles.find([self.a], should_stop=lambda: True)

    def test_from_index(self):
        db = os.path.join(self.tmp.name, "idx.sqlite")
        conn = indexdb.connect(db)
        indexdb.upsert_drive(conn, "d1", "Share", self.a)
        did = indexdb.add_dir(conn, "d1", "sub", 0)
        self.put(os.path.join(self.a, "sub", "one"), b"same")
        self.put(os.path.join(self.a, "sub", "two"), b"same")
        indexdb.add_file(conn, "d1", did, "one", False, 4, 0)
        indexdb.add_file(conn, "d1", did, "two", False, 4, 0)
        indexdb.add_file(conn, "d1", did, "gone", False, 4, 0)   # stale row: skipped
        conn.commit()
        conn.close()
        by = dupfiles.gather([self.a], index=[(self.a, db, "d1", self.a)])
        self.assertEqual(len(by[4]), 3)
        groups = dupfiles.find([self.a], index=[(self.a, db, "d1", self.a)])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["paths"]), 2)


class SpaceTest(unittest.TestCase):
    def test_tree(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "x", "y"))
            for p, n in (("x/y/a", 100), ("x/b", 50), ("c", 10)):
                with open(os.path.join(d, p), "wb") as f:
                    f.write(b"0" * n)
            t = dupfiles.tree(d)
            self.assertEqual(t["size"], 160)
            self.assertEqual(t["files"], 3)
            self.assertEqual(t["children"][0]["name"], "x")
            self.assertEqual(t["children"][0]["size"], 150)
            self.assertIsNone(t["children"][1]["children"])
            flat = dupfiles.tree(d, max_depth=1)
            self.assertEqual(flat["children"][0]["size"], 150)
            self.assertEqual(flat["children"][0]["children"], [])

    def test_squarify_fills_area(self):
        sizes = [500, 300, 120, 50, 20, 10, 0]
        rects = dupfiles.squarify(sizes, 0, 0, 400, 300)
        total = sum(w * h for _x, _y, w, h in rects)
        self.assertAlmostEqual(total, 400 * 300, delta=1)
        for (x, y, w, h), s in zip(rects, sizes):
            self.assertAlmostEqual(w * h, s / sum(sizes) * 400 * 300, delta=1)
            self.assertGreaterEqual(x, -0.01)
            self.assertLessEqual(x + w, 400.01)
            self.assertLessEqual(y + h, 300.01)
        self.assertEqual(rects[-1][2:], (0.0, 0.0))


_APP = None


class DialogSmokeTest(unittest.TestCase):
    def test_dialogs_build(self):
        try:
            from PySide6.QtWidgets import QApplication, QWidget
        except ImportError:
            self.skipTest("no Qt")
        from PySide6.QtCore import QSettings
        from caracal.explorer import spacetools
        global _APP
        app = _APP = QApplication.instance() or QApplication([])   # keep it alive for later tests
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "f"), "wb") as f:
                f.write(b"1" * 2000)

            class W(QWidget):
                settings = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
                ctl = None

                def current_location(self):
                    return d
            w = W()
            dd = spacetools.DuplicatesDialog(w, [d])
            dd._done([{"size": 2000, "paths": [os.path.join(d, "f"), os.path.join(d, "g")],
                       "wasted": 2000}], None, 1)
            dd._tick("first")
            self.assertEqual(len(dd.ticked()), 1)
            sm = spacetools.SpaceMapDialog(w, d)
            sm._done(dupfiles.tree(d), None, 0)
            sm.resize(600, 400)
            sm.map.resize(500, 300)
            sm.map._layout()
            self.assertTrue(sm.map.rects)
            for x in (dd, sm):
                x.close()
            for _ in range(50):       # let the measuring thread finish before the temp dir goes
                app.processEvents()
                if not spacetools._LIVE:
                    break
                time.sleep(0.02)
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
