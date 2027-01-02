# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Everything Caracal is busy with in the background, in one list: copies, moves, duplicate
checks, conversions, merges, backups. Explorer's status bar shows the first one with a small
progress bar; clicking it opens the Background tasks window (explorer/taskui.py).

Use it from the UI thread only. Nothing here is saved."""

import itertools

from PySide6.QtCore import QObject, QTimer, Signal

RUNNING, PAUSED, WAITING, DONE, STOPPED, FAILED = \
    "running", "paused", "waiting", "done", "stopped", "failed"
_ids = itertools.count(1)


class Task:
    """title: what it is ("Duplicates in Photos"); status: short, for the status bar ("42 %" is
    added); detail: a line for the window; fraction: 0–1, or below 0 when it can't be told.
    The functions, all optional, become buttons: pause(on), cancel(), open() with open_text,
    resume() and dismiss()."""

    def __init__(self, title, pause=None, cancel=None, open=None, open_text="Show",
                 resume=None, dismiss=None, panelled=False, icon="⟳"):
        self.id = next(_ids)
        self.title, self.detail, self.fraction, self.state = title, "", -1.0, RUNNING
        self.pause, self.cancel, self.open, self.open_text = pause, cancel, open, open_text
        self.resume, self.dismiss = resume, dismiss
        self.panelled = panelled       # the window shows it with a panel of its own (copies)
        self.icon = icon
        self.ended = False

    @property
    def active(self):
        return self.state in (RUNNING, PAUSED, WAITING)

    def line(self):
        """One line for the status bar."""
        mark = {PAUSED: "⏸", WAITING: "⌛", DONE: "✓", STOPPED: "↻", FAILED: "⚠"}.get(
            self.state, self.icon)
        end = {PAUSED: " · paused", WAITING: " · waiting for the drive",
               STOPPED: " · can be resumed", FAILED: " · stopped by a problem"}.get(self.state, "")
        if not end and self.state == RUNNING and self.fraction >= 0:
            end = " · %d%%" % int(100 * min(1.0, self.fraction))
        return "%s %s%s" % (mark, self.title, end)


class Hub(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.tasks = []

    def add(self, task, delay_ms=0):
        """delay_ms: only show it if it's still going by then."""
        task.ended = False
        if delay_ms:
            QTimer.singleShot(delay_ms, self, lambda: task.ended or self.add(task))
            return task
        if task not in self.tasks:
            self.tasks.append(task)
        self.changed.emit()
        return task

    def update(self, task, **kw):
        if any(getattr(task, k) != v for k, v in kw.items()):
            for k, v in kw.items():
                setattr(task, k, v)
            if task in self.tasks:
                self.changed.emit()

    def remove(self, task):
        task.ended = True
        if task in self.tasks:
            self.tasks.remove(task)
            self.changed.emit()

    def shown(self):
        """Running ones first, then results waiting to be looked at, then interrupted ones."""
        order = {DONE: 1, FAILED: 1, STOPPED: 2}
        return sorted(self.tasks, key=lambda t: order.get(t.state, 0))


_hub = None


def hub():
    global _hub
    if _hub is None:
        _hub = Hub()
    return _hub
