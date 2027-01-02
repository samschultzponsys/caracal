import os
import tempfile
import time
import unittest

from caracal import dupfiles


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
    def test_dialog_builds(self):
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
            sm = spacetools.SpaceMapDialog(w, d)
            sm._done(dupfiles.tree(d), None, 0)
            sm.resize(600, 400)
            sm.map.resize(500, 300)
            sm.map._layout()
            self.assertTrue(sm.map.rects)
            sm.close()
            for _ in range(50):       # let the measuring thread finish before the temp dir goes
                app.processEvents()
                if not spacetools._LIVE:
                    break
                time.sleep(0.02)
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
