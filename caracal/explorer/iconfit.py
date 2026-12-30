# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Whole rows of icons (11.7): in the Medium / Large / Extra large views the icons are scaled
so that a whole number of rows fills the window's height, at least two by default. No row is
ever cut in half: the wheel moves row by row (animated), and anything else that scrolls
(touchpad, scroll bar, keys) settles on the nearest row. Ctrl+wheel (window.py) zooms by
showing one row more or fewer.

explorer/icon_fit_rows: the fewest rows to show (default 2); 0 = off (fixed icon sizes)."""

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, QPropertyAnimation, \
    QSize, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView

KEY = "explorer/icon_fit_rows"
DEFAULT_ROWS = 2
MIN_ICON = 32               # never scaled below this: a very low window gets fewer rows
MEDIUM = 48                 # the smallest icon view; zooming out from here goes to Small icons
SCROLL_MS = 170
SETTLE_MS = 180


def min_rows(settings):
    try:
        return max(0, min(6, int(settings.value(KEY, DEFAULT_ROWS))))
    except (TypeError, ValueError):
        return DEFAULT_ROWS


def mode_for(size):
    """The view (as in the View menu) an icon size belongs to."""
    return "medium" if size < 72 else "large" if size < 176 else "xl"


def extra_height(line_height):
    """What a cell needs besides the icon: two lines of name and the space around them."""
    return line_height * 2 + 32


def fit(width, height, size, line_height, least=DEFAULT_ROWS):
    """(rows, columns, icon size, cell width, cell height) for icons of about `size` px in a
    width x height area, so that whole rows fill the height."""
    extra = extra_height(line_height)
    most = max(1, height // (MIN_ICON + extra))
    rows = min(most, max(least, int(height / float(size + extra) + 0.5)))
    widest = max(MIN_ICON, width - 40)
    while rows < most and height // rows - extra > widest:
        rows += 1                      # a narrow window: the width decides
    icon = max(MIN_ICON, min(height // rows - extra, widest))
    cols = max(1, width // max(icon + 40, 100))
    return rows, cols, icon, max(1, width // cols), max(1, height // rows)


class IconFit(QObject):
    """Sizes the icons of a QListView, and scrolls it by whole rows."""

    def __init__(self, view, settings, on_size=None):
        super().__init__(view)
        self.view = view
        self.settings = settings
        self.on_size = on_size          # called with the icon size actually shown
        self.nominal = 0                # wanted icon size; 0 = not an icon view
        self.rows = self.cols = self.cell = 0
        self._key = None
        self._wheel = 0.0
        self._target = 0
        self._anim = QPropertyAnimation(view.verticalScrollBar(), b"value", self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self._snap)
        sb = view.verticalScrollBar()
        sb.valueChanged.connect(self._scrolled)
        sb.sliderReleased.connect(self._settle.start)
        view.viewport().installEventFilter(self)

    @property
    def active(self):
        return bool(self.nominal and self.cell)

    def on(self):
        return min_rows(self.settings) > 0

    # -- sizes ------------------------------------------------------------------------------

    def set_size(self, size):
        """Show icons of about `size` px (0: a list view that sets its own grid)."""
        self.nominal = size
        self._key = None
        self.refresh()

    def refresh(self):
        v, least = self.view, min_rows(self.settings)
        if not self.nominal or not least:
            self._stop()
            self.rows = self.cols = self.cell = 0
            self._key = None
            v.resetVerticalScrollMode()
            v.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            if self.nominal:            # fixed sizes
                s, line = self.nominal, v.fontMetrics().height()
                v.setIconSize(QSize(s, s))
                v.setGridSize(QSize(max(s + 40, 100), s + extra_height(line)))
                if self.on_size:
                    self.on_size(s)
            return
        line = v.fontMetrics().height()
        area = v.maximumViewportSize()   # as if there were no scroll bar: it can't flicker
        w = area.width() - v.verticalScrollBar().sizeHint().width() - v.spacing() - 1
        h = area.height()
        key = (w, h, self.nominal, least, line)
        if key == self._key or w < 40 or h < 40:
            return
        self._key = key
        first = self._anchor()
        self._stop()
        self.rows, self.cols, icon, cw, self.cell = fit(w, h, self.nominal, line, least)
        v.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        v.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.setIconSize(QSize(icon, icon))
        v.setGridSize(QSize(cw, self.cell))
        if first is not None:
            v.executeDelayedItemsLayout()
            row, offset = first
            self._go(max(0, row // self.cols - offset), animate=False)
        if self.on_size:
            self.on_size(icon)

    def _anchor(self):
        """(item, rows from the top) to keep in place while the size changes: the current
        item if it's on screen, else the first one shown. None: nothing laid out yet."""
        if not self.cell or not self.cols:
            return None
        top = int(self.view.verticalScrollBar().value() / float(self.cell) + 0.5)
        cur = self.view.currentIndex()
        if cur.isValid() and top <= cur.row() // self.cols < top + self.rows:
            return cur.row(), min(cur.row() // self.cols - top, max(0, self.rows - 2))
        return top * self.cols, 0

    def zoom(self, step):
        """The icon size for one row fewer (step > 0: bigger) or more (smaller). The same size
        when it can't grow; 0 when smaller than Medium icons."""
        if not self.active:
            return self.nominal
        least = min_rows(self.settings)
        h, line = self.view.maximumViewportSize().height(), self.view.fontMetrics().height()
        extra = extra_height(line)
        rows = self.rows + (-1 if step > 0 else 1)
        if step > 0 and rows < max(1, least):
            return self.nominal
        size = h // max(1, rows) - extra
        if step < 0 and size < min(MEDIUM, self.nominal) * 0.9:
            return 0
        return max(MIN_ICON, size)

    # -- scrolling by whole rows --------------------------------------------------------------

    def _stop(self):
        self._anim.stop()
        self._settle.stop()
        self._wheel = 0.0

    def _go(self, row, animate=True):
        sb = self.view.verticalScrollBar()
        y = max(0, min(sb.maximum(), row * self.cell))
        self._target = row
        self._anim.stop()
        if not animate or y == sb.value():
            sb.setValue(y)
            return
        self._anim.setDuration(SCROLL_MS)
        self._anim.setStartValue(sb.value())
        self._anim.setEndValue(y)
        self._anim.start()

    def _moving(self):
        return self._anim.state() == QAbstractAnimation.Running

    def _scrolled(self, _v):
        if self.active and not self._moving():
            self._settle.start()

    def _snap(self):
        if not self.active or self._moving():
            return
        sb, v = self.view.verticalScrollBar(), self.view
        if sb.isSliderDown():
            return                      # sliderReleased starts it again
        if v.state() in (QAbstractItemView.DragSelectingState, QAbstractItemView.DraggingState):
            self._settle.start()        # still scrolling with the pointer at the edge
            return
        row = int(sb.value() / float(self.cell) + 0.5)
        if sb.value() != min(sb.maximum(), row * self.cell):
            self._go(row)

    def _on_wheel(self, e):
        sb = self.view.verticalScrollBar()
        angle, pixels = e.angleDelta().y(), e.pixelDelta().y()
        if not angle and not pixels:
            return False
        if angle and angle % 120 == 0:  # a mouse wheel's notches
            step = max(1, self.rows // 3)
            last = -(-sb.maximum() // self.cell)
            start = self._target if self._moving() else int(sb.value() / float(self.cell) + 0.5)
            self._go(max(0, min(last, start - angle // 120 * step)))
            return True
        # touchpad / free-spinning wheel: follow the finger, then settle on a row
        self._anim.stop()
        self._wheel += pixels if pixels else angle / 120.0 * self.cell
        move = int(self._wheel)
        self._wheel -= move
        sb.setValue(sb.value() - move)
        self._settle.start()
        return True

    def eventFilter(self, _obj, e):
        t = e.type()
        if t in (QEvent.Resize, QEvent.Show, QEvent.FontChange):
            self.refresh()
        elif t == QEvent.Wheel and self.active and \
                not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return self._on_wheel(e)
        return False


def list_mode(view, mode, size):
    """Set a QListView up for one of the views that aren't Details (sizes come from IconFit
    for the icon views)."""
    from PySide6.QtWidgets import QListView
    if mode == "list":
        view.setViewMode(QListView.ListMode)
        view.setFlow(QListView.TopToBottom)
    else:
        view.setViewMode(QListView.IconMode if size > 24 else QListView.ListMode)
        view.setFlow(QListView.LeftToRight)
    view.setWrapping(True)
    if size <= 24:
        view.setIconSize(QSize(size, size))
        view.setGridSize(QSize() if mode == "list" else QSize(220, 28))
