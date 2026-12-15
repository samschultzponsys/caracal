# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import os
import shutil
import struct
import tempfile
import unittest

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QImageReader  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal.explorer import pictures  # noqa: E402


def exif(orientation=6, date=b"2024:05:06 07:08:09"):
    """A minimal big-endian EXIF APP1 with Orientation and DateTime in IFD0."""
    entries = 2
    ifd_size = 2 + entries * 12 + 4
    date_off = 8 + ifd_size
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8)
    tiff += struct.pack(">H", entries)
    tiff += struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0)
    tiff += struct.pack(">HHII", 0x0132, 2, len(date) + 1, date_off)
    tiff += struct.pack(">I", 0) + date + b"\x00"
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


class PictureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        img = QImage(400, 200, QImage.Format_RGB32)
        img.fill(QColor("red"))
        self.jpg = os.path.join(self.tmp, "photo.jpg")
        img.save(self.jpg, "JPEG")
        with open(self.jpg, "rb") as fh:
            data = fh.read()
        with open(self.jpg, "wb") as fh:          # add EXIF: rotated 90° (orientation 6)
            fh.write(data[:2] + exif(6) + data[2:])

    def test_rotate_keeps_exif_and_resets_orientation(self):
        r = QImageReader(self.jpg)
        r.setAutoTransform(True)
        self.assertEqual(r.read().size().toTuple(), (200, 400))     # orientation applied
        pictures.rotate(self.jpg, 90)
        seg = pictures.exif_segment(self.jpg)
        self.assertIsNotNone(seg)
        self.assertIn(b"2024:05:06 07:08:09", seg)                  # date taken kept
        self.assertEqual(pictures.reset_orientation(seg), seg)      # already normal
        img = QImage(self.jpg)
        self.assertEqual((img.width(), img.height()), (400, 200))   # turned once more, upright
        self.assertFalse([f for f in os.listdir(self.tmp) if "caracal" in f])

    def test_resize_and_convert(self):
        small = pictures.resize(self.jpg, 100)
        self.assertTrue(small.endswith("photo (100 px).jpg"))
        self.assertEqual(max(QImage(small).width(), QImage(small).height()), 100)
        self.assertIn(b"2024:05:06", pictures.exif_segment(small))
        with self.assertRaises(pictures.PictureError):
            pictures.resize(self.jpg, 5000)
        png = pictures.convert(self.jpg, "png")
        self.assertTrue(png.endswith("photo.png"))
        self.assertFalse(QImage(png).isNull())
        again = pictures.convert(self.jpg, "png")
        self.assertTrue(again.endswith("photo (2).png"))
        done, errors = pictures.run_many(pictures.rotate, [self.jpg, os.path.join(self.tmp, "x.jpg")], 90)
        self.assertEqual((len(done), len(errors)), (1, 1))


if __name__ == "__main__":
    unittest.main()
