# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Light / dark / follow-system theme handling."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

THEMES = (("system", "Follow system"), ("light", "Light"), ("dark", "Dark"),
          ("contrast", "High contrast"))

_original = {}


def _dark_palette():
    p = QPalette()
    base, alt, text = QColor(30, 30, 30), QColor(45, 45, 45), QColor(230, 230, 230)
    window = QColor(37, 37, 38)
    accent = QColor(64, 128, 220)
    for group in (QPalette.Active, QPalette.Inactive):
        p.setColor(group, QPalette.Window, window)
        p.setColor(group, QPalette.WindowText, text)
        p.setColor(group, QPalette.Base, base)
        p.setColor(group, QPalette.AlternateBase, alt)
        p.setColor(group, QPalette.ToolTipBase, alt)
        p.setColor(group, QPalette.ToolTipText, text)
        p.setColor(group, QPalette.Text, text)
        p.setColor(group, QPalette.Button, alt)
        p.setColor(group, QPalette.ButtonText, text)
        p.setColor(group, QPalette.BrightText, Qt.red)
        p.setColor(group, QPalette.Link, QColor(110, 165, 255))
        p.setColor(group, QPalette.Highlight, accent)
        p.setColor(group, QPalette.HighlightedText, Qt.white)
        p.setColor(group, QPalette.PlaceholderText, QColor(140, 140, 140))
    disabled = QColor(120, 120, 120)
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, disabled)
    p.setColor(QPalette.Disabled, QPalette.Base, window)
    p.setColor(QPalette.Disabled, QPalette.Button, window)
    return p


def high_contrast_palette():
    black, white = QColor("#000000"), QColor("#FFFFFF")
    yellow, cyan = QColor("#FFFF00"), QColor("#1AEBFF")
    p = QPalette()
    for group in (QPalette.Active, QPalette.Inactive):
        for role in (QPalette.Window, QPalette.Base, QPalette.AlternateBase, QPalette.Button,
                     QPalette.ToolTipBase):
            p.setColor(group, role, black)
        for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText,
                     QPalette.ToolTipText, QPalette.BrightText, QPalette.PlaceholderText):
            p.setColor(group, role, white)
        p.setColor(group, QPalette.Highlight, cyan)
        p.setColor(group, QPalette.HighlightedText, black)
        p.setColor(group, QPalette.Link, yellow)
        p.setColor(group, QPalette.LinkVisited, yellow)
        for role in (QPalette.Light, QPalette.Midlight, QPalette.Mid, QPalette.Dark, QPalette.Shadow):
            p.setColor(group, role, white)
    green = QColor("#3FF23F")       # disabled: still readable, clearly different
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, green)
    for role in (QPalette.Window, QPalette.Base, QPalette.Button):
        p.setColor(QPalette.Disabled, role, black)
    return p


def apply_theme(mode):
    app = QApplication.instance()
    if not _original:
        _original["style"] = app.style().name()
        _original["palette"] = QPalette(app.palette())
    if mode == "contrast":
        _original["contrast"] = True
    hints = app.styleHints()
    if mode == "contrast":
        # Fusion draws focus frames and borders clearly; colours from the palette below
        app.setStyle(QStyleFactory.create("Fusion"))
        app.setPalette(high_contrast_palette())
        if hasattr(hints, "setColorScheme"):
            hints.setColorScheme(Qt.ColorScheme.Dark)
        return
    if _original.get("contrast"):
        _original.pop("contrast")
        app.setStyle(QStyleFactory.create(_original["style"]))
        app.setPalette(_original["palette"])
    if hasattr(hints, "setColorScheme"):  # Qt 6.8+
        scheme = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(
            mode, Qt.ColorScheme.Unknown)
        hints.setColorScheme(scheme)
        return
    # Older Qt: switch to Fusion with an explicit palette.
    if mode == "system":
        app.setStyle(QStyleFactory.create(_original["style"]))
        app.setPalette(_original["palette"])
    else:
        app.setStyle(QStyleFactory.create("Fusion"))
        app.setPalette(_dark_palette() if mode == "dark" else app.style().standardPalette())
