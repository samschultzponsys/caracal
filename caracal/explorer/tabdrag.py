# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Tabs you can drag to another Explorer window, or out of the window to open it on its own."""

import json

from PySide6.QtCore import QMimeData, QPoint, Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication, QTabBar

from caracal import features

MIME = "application/x-caracal-tab"


class DragTabBar(QTabBar):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self._press = None
        self.setAcceptDrops(True)

    def _on(self):
        return features.on("features/tab_drag")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._press = (ev.position().toPoint(), self.tabAt(ev.position().toPoint()))
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press = None
        super().mouseReleaseEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press and self._press[1] >= 0 and ev.buttons() & Qt.LeftButton and self._on():
            y = ev.position().toPoint().y()
            if y < -self.height() or y > self.height() * 2:
                idx = self._press[1]
                self._press = None
                # end Qt's own in-bar move first
                super().mouseReleaseEvent(ev)
                self.start_drag(idx)
                return
        super().mouseMoveEvent(ev)

    def start_drag(self, idx):
        win = self.win
        if not (0 <= idx < len(win.tabs_state)):
            return
        loc = win.tabs_state[idx].get("loc") or ""
        mime = QMimeData()
        mime.setData(MIME, json.dumps({"win": id(win), "index": idx, "loc": loc}).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.grab(self.tabRect(idx))
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        result = drag.exec(Qt.MoveAction)
        if result == Qt.IgnoreAction and loc:
            # dropped outside any Explorer window: open the tab in a window of its own
            if self.count() > 1:
                win.close_tab(idx)
                win.ctl.open_explorer(loc)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasFormat(MIME) and self._on():
            ev.acceptProposedAction()
        else:
            super().dragEnterEvent(ev)

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasFormat(MIME):
            ev.acceptProposedAction()
        else:
            super().dragMoveEvent(ev)

    def dropEvent(self, ev):
        if not ev.mimeData().hasFormat(MIME):
            return super().dropEvent(ev)
        try:
            info = json.loads(bytes(ev.mimeData().data(MIME)).decode())
        except ValueError:
            return
        source = next((w for w in getattr(self.win.ctl, "explorers", [])
                       if id(w) == info.get("win")), None)
        if source is None or source is self.win:
            ev.ignore()
            return
        idx = int(info.get("index", -1))
        state = source.tabs_state[idx] if 0 <= idx < len(source.tabs_state) else None
        if state is None:
            return
        at = self.tabAt(ev.position().toPoint())
        self.win.adopt_tab(dict(state), at if at >= 0 else self.count())
        ev.setDropAction(Qt.MoveAction)
        ev.accept()
        source.close_tab(idx)
        QApplication.setActiveWindow(self.win) if hasattr(QApplication, "setActiveWindow") else None
