# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QColor, QPainter, QPdfWriter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal.explorer import thumbs  # noqa: E402


@unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm not installed")
class PdfThumbTest(unittest.TestCase):
    def test_first_page_and_cache(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(d, "cache")}):
            p = os.path.join(d, "doc.pdf")
            w = QPdfWriter(p)
            painter = QPainter(w)
            painter.fillRect(0, 0, 5000, 5000, QColor("red"))
            painter.end()
            img = thumbs.pdf_page(p, 256)
            self.assertIsNotNone(img)
            self.assertEqual(max(img.width(), img.height()), 256)
            self.assertEqual(img.pixelColor(5, 5).name(), "#ff0000")
            self.assertTrue(os.listdir(os.path.join(d, "cache", "thumbnails", "large")))
            self.assertIsNone(thumbs.pdf_page(os.path.join(d, "missing.pdf"), 256))
