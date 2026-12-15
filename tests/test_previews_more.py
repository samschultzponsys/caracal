import importlib.util
import io
import os
import struct
import tempfile
import unittest
import zipfile

from caracal.explorer import archview


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "no Qt (extracting uses fileops)")
class ArchiveViewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = os.path.join(self.tmp.name, "cache")
        self.zip = os.path.join(self.tmp.name, "photos.zip")
        with zipfile.ZipFile(self.zip, "w") as zf:
            zf.writestr("a.txt", "hello")
            zf.writestr("sub/b.txt", "x" * 1000)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self._old
        archview.cleanup(days=-1)
        self.tmp.cleanup()

    def test_open_reuse_and_cleanup(self):
        folder = archview.open_view(self.zip)
        self.assertTrue(folder.startswith(archview.cache_root()))
        self.assertEqual(open(os.path.join(folder, "sub", "b.txt")).read(), "x" * 1000)
        self.assertFalse(os.access(os.path.join(folder, "a.txt"), os.W_OK) and os.getuid() != 0)
        self.assertEqual(archview.source_of(os.path.join(folder, "sub")), (self.zip, folder))
        self.assertIsNone(archview.source_of(self.tmp.name))
        self.assertEqual(archview.open_view(self.zip), folder)          # reused
        with self.assertRaises(archview.TooBig):
            os.utime(self.zip, (1, 1))                                   # changed → unpack again
            archview.open_view(self.zip, max_bytes=100)
        self.assertEqual(archview.cleanup(days=-1), 1)
        self.assertEqual(os.listdir(archview.cache_root()), [])

    def test_size(self):
        self.assertEqual(archview.unpacked_size(self.zip), 1005)


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "no Qt")
class ThumbTest(unittest.TestCase):
    def test_stl_and_obj_render(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.instance() or QGuiApplication([])
        from caracal.explorer import thumbs
        with tempfile.TemporaryDirectory() as d:
            tri = [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 0, 0), (0, 1, 0), (0, 0, 1)),
                   ((0, 0, 0), (0, 0, 1), (1, 0, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
            stl = os.path.join(d, "t.stl")
            buf = io.BytesIO()
            buf.write(b"\0" * 80 + struct.pack("<I", len(tri)))
            for t in tri:
                buf.write(struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0))
            open(stl, "wb").write(buf.getvalue())
            self.assertEqual(len(thumbs.load_mesh(stl)), 4)
            ascii_stl = os.path.join(d, "a.stl")
            with open(ascii_stl, "w") as fh:
                fh.write("solid x\n")
                for t in tri:
                    fh.write("facet normal 0 0 0\nouter loop\n")
                    for v in t:
                        fh.write("vertex %f %f %f\n" % v)
                    fh.write("endloop\nendfacet\n")
                fh.write("endsolid x\n")
            self.assertEqual(len(thumbs.load_mesh(ascii_stl)), 4)
            obj = os.path.join(d, "q.obj")
            with open(obj, "w") as fh:
                fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1/1 2/2 3/3 4/4\n")
            self.assertEqual(len(thumbs.load_mesh(obj)), 2)
            os.environ["XDG_CACHE_HOME"] = os.path.join(d, "cache")
            try:
                img = thumbs.other_thumb(stl, 128)
            finally:
                os.environ.pop("XDG_CACHE_HOME", None)
            self.assertIsNotNone(img)
            self.assertFalse(img.isNull())
            # something got drawn
            self.assertTrue(any(img.pixelColor(x, y).alpha() for x in range(0, 128, 8)
                                for y in range(0, 128, 8)))

    def test_highlighter(self):
        from PySide6.QtGui import QGuiApplication, QTextDocument
        QGuiApplication.instance() or QGuiApplication([])
        from caracal.explorer import codeview
        doc = QTextDocument()
        doc.setPlainText("def f():  # note\n    return 'x' /* not c */\n")
        h = codeview.Highlighter(doc, "py")
        h.rehighlight()
        fmts = doc.firstBlock().layout().formats()
        self.assertTrue(fmts)
        doc2 = QTextDocument()
        doc2.setPlainText("int a; /* one\ntwo */ int b;")
        codeview.Highlighter(doc2, "c").rehighlight()
        self.assertEqual(doc2.firstBlock().userState(), 1)      # comment runs on
        self.assertEqual(codeview.language("README.md"), "md")


if __name__ == "__main__":
    unittest.main()
