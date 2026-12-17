# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Render the app icon SVG to a multi-size .ico for Caracal.exe and the installer.
Usage: make-ico.py <svg> <out.ico>  (needs PySide6 and Pillow; build machine only)"""
import io
import sys

from PIL import Image
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QGuiApplication, QIcon

app = QGuiApplication([])
icon = QIcon(sys.argv[1])
buf = QByteArray()
qb = QBuffer(buf)
qb.open(QIODevice.WriteOnly)
icon.pixmap(256, 256).save(qb, "PNG")
img = Image.open(io.BytesIO(bytes(buf))).convert("RGBA")
img.save(sys.argv[2], format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                          (64, 64), (128, 128), (256, 256)])
print("wrote", sys.argv[2])
