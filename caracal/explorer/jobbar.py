# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A simple background job of an Explorer window (turning videos…), shown with the other
background tasks. Progress may be reported from any thread (it's passed on by a signal)."""
from PySide6.QtCore import QObject, Signal

from caracal import tasks


class JobBar(QObject):
    _progress = Signal(float, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancelled = False
        self.task = None
        self._progress.connect(self._show)

    @property
    def active(self):
        return self.task is not None

    def start(self, text):
        self.cancelled = False
        self.task = tasks.hub().add(tasks.Task(text, cancel=self.cancel))

    def report(self, fraction, text=""):
        """From any thread: fraction 0–1 (or < 0: unknown), optional new label."""
        try:
            self._progress.emit(float(fraction), text or "")
        except RuntimeError:
            pass

    def _show(self, fraction, text):
        if self.task is not None and not self.cancelled:
            tasks.hub().update(self.task, fraction=fraction, title=text or self.task.title)

    def finish(self):
        if self.task is not None:
            tasks.hub().remove(self.task)
            self.task = None

    def cancel(self):
        self.cancelled = True
        if self.task is not None:
            tasks.hub().update(self.task, detail="Stopping…", fraction=-1.0)
