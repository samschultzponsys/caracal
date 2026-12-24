# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A background job's progress in the Explorer's status bar: "Turning clip.avi" ▓▓▓░░ 42 % ✕.

The window stays fully usable while the job runs; ✕ cancels it. Progress may be reported
from any thread (it's passed on through a signal)."""
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QToolButton, QWidget


class _Relay(QObject):
    progress = Signal(float, str)


class JobBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("JobBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(6)
        self.label = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(120, 10)
        self.pct = QLabel()
        self.cancel_btn = QToolButton()
        self.cancel_btn.setText("✕")
        self.cancel_btn.setAutoRaise(True)
        self.cancel_btn.setToolTip("Stop this job (what's done so far is kept; a half-made "
                                   "copy is removed)")
        self.cancel_btn.clicked.connect(self._cancel)
        for w in (self.label, self.bar, self.pct, self.cancel_btn):
            lay.addWidget(w, 0, Qt.AlignVCenter)
        self.cancelled = False
        self._relay = _Relay()
        self._relay.progress.connect(self._show)
        self.hide()

    def start(self, text):
        self.cancelled = False
        self.cancel_btn.setEnabled(True)
        self.bar.setRange(0, 0)               # moving until the first real number
        self.label.setText(text)
        self.pct.setText("")
        self.show()

    def report(self, fraction, text=""):
        """From any thread: fraction 0–1 (or < 0: unknown), optional new label."""
        try:
            self._relay.progress.emit(float(fraction), text or "")
        except RuntimeError:
            pass

    def _show(self, fraction, text):
        if text:
            self.label.setText(text)
        if fraction < 0:
            self.bar.setRange(0, 0)
            self.pct.setText("")
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(max(0.0, min(1.0, fraction)) * 1000))
        self.pct.setText("%d %%" % int(fraction * 100))

    def finish(self):
        self.hide()

    def _cancel(self):
        self.cancelled = True
        self.cancel_btn.setEnabled(False)
        self.label.setText(self.label.text() + " — stopping…")
