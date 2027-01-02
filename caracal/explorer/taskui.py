# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The status bar's task button and the rows of the Background tasks window."""

import shiboken6
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from caracal import tasks


class TaskButton(QToolButton):
    """"⟳ Duplicates in Photos · 42%  (+1 more)" with a thin progress bar under it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskStatus")
        self.setAutoRaise(True)
        self.setStyleSheet("font-weight: bold; padding: 0px 6px 2px 6px; "
                           "color: palette(highlight);")
        self._fraction, self._phase = None, 0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)
        self.clicked.connect(lambda: show_tasks(self.window()))
        tasks.hub().changed.connect(self.refresh)
        self.hide()
        self.refresh()

    def refresh(self):
        shown = tasks.hub().shown()
        self.setVisible(bool(shown))
        if not shown:
            self._timer.stop()
            return
        t = shown[0]
        more = "  (+%d more)" % (len(shown) - 1) if len(shown) > 1 else ""
        line = self.fontMetrics().elidedText(t.line(), Qt.ElideMiddle, 420)
        self.setText(line + more)
        self.setToolTip("\n".join(x.line() + ("\n    " + x.detail if x.detail else "")
                                  for x in shown[:8]) + "\n\nClick to see all background tasks.")
        self._fraction = t.fraction if t.active else None
        busy = self._fraction is not None and self._fraction < 0 and t.state == tasks.RUNNING
        if busy != self._timer.isActive():
            self._timer.start() if busy else self._timer.stop()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 2) % 100
        self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self._fraction is None:
            return
        p = QPainter(self)
        r = QRectF(6, self.height() - 3, self.width() - 12, 2)
        c = self.palette().highlight().color()
        back = type(c)(c)
        back.setAlpha(60)
        p.fillRect(r, back)
        if self._fraction >= 0:
            p.fillRect(QRectF(r.x(), r.y(), r.width() * min(1.0, self._fraction), 2), c)
        else:
            w = r.width() * 0.3
            p.fillRect(QRectF(r.x() + (r.width() - w) * abs(self._phase - 50) / 50, r.y(), w, 2), c)
        p.end()


def show_tasks(parent=None):
    from caracal.explorer.dialogs import TransferWindow
    w = TransferWindow.get(parent)
    w.asked = True
    w.show()
    w.raise_()
    w.activateWindow()
    return w


class TaskRow(QWidget):
    """One task in the window: title, bar, a line of detail and its buttons."""

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.head = QLabel()
        self.head.setWordWrap(True)
        f = self.head.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.head.setFont(f)
        self.bar = QProgressBar()
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        row = QHBoxLayout()
        row.addStretch(1)
        self.open_btn = QPushButton()
        self.open_btn.clicked.connect(lambda: self.task.open())
        self.resume_btn = QPushButton("Resume")
        self.resume_btn.clicked.connect(lambda: self.task.resume())
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(
            lambda: self.task.pause(self.task.state != tasks.PAUSED))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(lambda: self.task.cancel())
        self.dismiss_btn = QPushButton("Discard")
        self.dismiss_btn.clicked.connect(lambda: self.task.dismiss())
        for b in (self.open_btn, self.resume_btn, self.pause_btn, self.cancel_btn, self.dismiss_btn):
            row.addWidget(b)
        for w in (self.head, self.bar, self.detail):
            lay.addWidget(w)
        lay.addLayout(row)
        self.line = QFrame()
        self.line.setFrameShape(QFrame.HLine)
        self.line.setStyleSheet("color: palette(mid);")
        lay.addWidget(self.line)
        self.refresh()

    def refresh(self):
        t = self.task
        self.head.setText(t.line())
        self.detail.setText(t.detail)
        self.detail.setVisible(bool(t.detail))
        self.bar.setVisible(t.active)
        if t.fraction < 0:
            self.bar.setRange(0, 0 if t.state == tasks.RUNNING else 1)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * min(1.0, t.fraction)))
        self.pause_btn.setText("Resume" if t.state == tasks.PAUSED else "Pause")
        self.open_btn.setText(t.open_text)
        for b, on in ((self.open_btn, t.open), (self.resume_btn, t.resume and
                                                            t.state in (tasks.STOPPED, tasks.FAILED)),
                      (self.pause_btn, t.pause and t.active),
                      (self.cancel_btn, t.cancel and t.active),
                      (self.dismiss_btn, t.dismiss and not t.active)):
            b.setVisible(bool(on))


def sync_rows(rows, layout, at):
    """Make `rows` ({task id: TaskRow}) match the running tasks, in `layout` from index `at`."""
    want = [t for t in tasks.hub().shown() if not t.panelled]
    ids = {t.id for t in want}
    for i in [i for i in rows if i not in ids]:
        r = rows.pop(i)
        if shiboken6.isValid(r):
            r.hide()
            r.deleteLater()
    for n, t in enumerate(want):
        r = rows.get(t.id)
        if r is None:
            r = rows[t.id] = TaskRow(t)
            layout.insertWidget(at + n, r)
        elif layout.indexOf(r) != at + n:
            layout.removeWidget(r)
            layout.insertWidget(at + n, r)
        r.refresh()
    return len(want)
