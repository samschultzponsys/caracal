# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Pressed look for item views (navigation pane, file list, search results): the item under
the pointer darkens while the button is down, and stays dark for a moment even after a
quick click, so it's obvious the click registered before whatever it starts has finished.
Drawn by a small overlay that ignores the mouse, so it works with any view or delegate."""

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

MIN_SHOW_MS = 150


def _enabled():
    from caracal import features
    return features.on("features/press_fx")


class _Overlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def paintEvent(self, _e):
        from caracal.explorer import theme
        dark = theme.get().is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 46) if dark else QColor(0, 0, 0, 34))
        r = int(theme.get().data.get("corner_radius", 4))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), r, r)
        p.end()


class _PressFx(QObject):
    def __init__(self, view, full_row):
        super().__init__(view)
        self.view = view
        self.full_row = full_row
        self.overlay = _Overlay(view.viewport())
        self.down = False
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.timeout.connect(self._maybe_hide)
        view.viewport().installEventFilter(self)

    def _rect(self, idx):
        r = self.view.visualRect(idx)
        if self.full_row:
            r = QRect(0, r.y(), self.view.viewport().width(), r.height())
        return r

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.MouseButtonPress and ev.button() in (Qt.LeftButton, Qt.RightButton) \
                and _enabled():
            idx = self.view.indexAt(ev.position().toPoint())
            if idx.isValid():
                self.down = True
                self.start = ev.position().toPoint()
                self.overlay.setGeometry(self._rect(idx))
                self.overlay.show()
                self.overlay.raise_()
                self.hold.start(MIN_SHOW_MS)
        elif t == QEvent.MouseMove and self.down:
            # a drag starting: Qt won't send the release here, so let go now
            if (ev.position().toPoint() - self.start).manhattanLength() >= \
                    QApplication.startDragDistance():
                self.down = False
                self.hold.stop()
                self.overlay.hide()
        elif t == QEvent.MouseButtonRelease:
            self.down = False
            self._maybe_hide()
        elif t in (QEvent.Leave, QEvent.Wheel, QEvent.Resize) and not self.down:
            self.overlay.hide()
        return False

    def _maybe_hide(self):
        if not self.down and not self.hold.isActive():
            self.overlay.hide()


def install(view, full_row=False):
    """Give `view` (a QAbstractItemView) the pressed look."""
    view._press_fx = _PressFx(view, full_row)
    return view._press_fx
