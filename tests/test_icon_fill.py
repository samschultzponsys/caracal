# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Large / Extra large icons fill their tile (picture icons and thumbnails are enlarged)."""
import importlib.util
import os
import unittest

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


def _drawn_width(icon, edge, dpr):
    img = QImage(int(edge * dpr), int(edge * dpr), QImage.Format_ARGB32)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    p = QPainter(img)
    from caracal.explorer.ribbon import paint_icon_filled
    paint_icon_filled(p, icon, QRect(0, 0, edge, edge), QIcon.Normal)
    p.end()
    xs = [x for x in range(img.width()) if img.pixelColor(x, img.height() // 2).alpha() > 0]
    return (xs[-1] - xs[0] + 1) if xs else 0


def _icon(px):
    pm = QPixmap(px, px)
    pm.fill(QColor("#336699"))
    return QIcon(pm)


class IconFillTest(unittest.TestCase):
    def test_thumbnail_fills_scaled_tile(self):
        # a 256 px thumbnail in a 256 px tile on a 150 % display: 384 real pixels
        self.assertGreaterEqual(_drawn_width(_icon(256), 256, 1.5), 380)

    def test_small_icon_grows_but_not_to_mush(self):
        w = _drawn_width(_icon(48), 256, 1.0)
        self.assertEqual(w, 120)                  # 2.5 x 48

    def test_big_enough_icon_unchanged(self):
        self.assertEqual(_drawn_width(_icon(256), 96, 1.0), 96)


if __name__ == "__main__":
    unittest.main()
