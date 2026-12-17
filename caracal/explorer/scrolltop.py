# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A wide up-arrow bar across the top of a scrolled list (navigation pane, file views): it
appears once the list is scrolled down and jumps back to the top when clicked.
Preferences → Features → "Jump-to-top button on scrolled lists"."""

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QToolButton

FEATURE = "features/scroll_top"
MIN_SCROLL = 1          # rows/pixels scrolled before it shows


class _Top(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        b = self.btn = QToolButton(view)
        b.setObjectName("ScrollTop")
        from caracal.explorer import theme
        icon = theme.get().icon("up")
        if icon.isNull():
            b.setText("⌃")
        else:
            b.setIcon(icon)
            b.setIconSize(QSize(14, 14))
        b.setToolTip("Back to the top")
        b.setAccessibleName("Back to the top")
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.setFixedHeight(20)
        b.setStyleSheet(
            "QToolButton#ScrollTop { background: palette(button); color: palette(button-text);"
            " border: 1px solid palette(mid); border-radius: 4px; font-size: 11pt;"
            " padding: 0px; }"
            "QToolButton#ScrollTop:hover { background: palette(highlight);"
            " color: palette(highlighted-text); border-color: palette(highlight); }")
        b.clicked.connect(self.to_top)
        b.hide()
        sb = view.verticalScrollBar()
        sb.valueChanged.connect(self.update)
        sb.rangeChanged.connect(lambda *_: self.update())
        view.installEventFilter(self)
        self.update()

    def to_top(self):
        self.view.verticalScrollBar().setValue(0)
        self.view.scrollToTop()

    def update(self, *_):
        from caracal import features
        sb = self.view.verticalScrollBar()
        show = features.on(FEATURE) and sb.value() >= max(MIN_SCROLL, sb.minimum() + 1) \
            and self.view.isVisible()
        if show:
            self.place()
            self.btn.raise_()
        self.btn.setVisible(show)

    def place(self):
        vp = self.view.viewport().geometry()       # below a header, left of the scroll bar
        self.btn.setFixedWidth(max(40, vp.width() - 8))
        self.btn.move(vp.left() + 4, vp.top() + 3)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
            self.place()
            if ev.type() == QEvent.Show:
                self.update()
        return False


def install(view):
    """Give a QAbstractScrollArea (tree, list) the jump-to-top button."""
    if getattr(view, "_scroll_top", None) is None:
        view._scroll_top = _Top(view)
    return view._scroll_top
