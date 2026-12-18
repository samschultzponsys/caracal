# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Run a blocking function in a thread and get the result back on the UI thread.

Jobs started this way are also counted per window, so the window can show it's working
(busy cursor, status-bar bar) right after a click instead of looking like nothing happened."""

import itertools
import threading
import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
import shiboken6

BUSY_DELAY_MS = 200      # quick jobs finish before the cursor would flicker
STALE_AFTER = 30.0       # a job stuck this long (dead share) stops counting as "working"
_ids = itertools.count(1)


class _Relay(QObject):
    done = Signal(object, object)  # result, exception


def _window_of(parent):
    try:
        w = parent.window()
    except (AttributeError, RuntimeError):
        return None
    return w


def busy_cursor_enabled():
    v = QSettings("caracal", "caracal").value("explorer/busy_cursor", True)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def jobs_active(win):
    """True if `win` has background jobs younger than STALE_AFTER seconds."""
    jobs = getattr(win, "_caracal_jobs", None)
    if not jobs:
        return False
    now = time.monotonic()
    return any(now - t0 < STALE_AFTER for t0 in jobs.values())


def _changed(win):
    hook = getattr(win, "background_jobs_changed", None)
    if hook is not None:
        hook()
        return
    # default: a busy cursor over the window while something it started is running
    sync_cursor(win, jobs_active(win))


def sync_cursor(win, busy):
    """Show the busy cursor (arrow + spinner: the window still works) over `win` while
    `busy`, after a short delay so instant clicks don't flicker."""
    want = busy and busy_cursor_enabled()
    if not want:
        win._caracal_cursor_pending = False
        if getattr(win, "_caracal_cursor", False):
            win._caracal_cursor = False
            win.unsetCursor()
        return
    if getattr(win, "_caracal_cursor", False) or getattr(win, "_caracal_cursor_pending", False):
        return
    win._caracal_cursor_pending = True

    def show():
        if not shiboken6.isValid(win) or not getattr(win, "_caracal_cursor_pending", False):
            return
        win._caracal_cursor_pending = False
        win._caracal_cursor = True
        win.setCursor(Qt.BusyCursor)
    QTimer.singleShot(BUSY_DELAY_MS, show)


def _track(win, job_id, start):
    if win is None:
        return
    if not shiboken6.isValid(win):
        return
    jobs = getattr(win, "_caracal_jobs", None)
    if jobs is None:
        jobs = win._caracal_jobs = {}
    if start:
        jobs[job_id] = time.monotonic()
        # re-check once it would go stale, so a job stuck on a dead share can't leave the
        # window looking busy forever
        QTimer.singleShot(int(STALE_AFTER * 1000) + 50,
                          lambda: shiboken6.isValid(win) and _changed(win))
    else:
        jobs.pop(job_id, None)
    _changed(win)


def run_async(parent, fn, callback, busy=True):
    """Call fn() in a worker thread; callback(result, error) runs on the UI thread.
    busy=True: the parent's window shows it's working until the job ends (use False for
    background polling the user didn't ask for)."""
    relay = _Relay(parent)
    win = _window_of(parent) if busy else None
    job_id = next(_ids)

    def finished(result, error):
        _track(win, job_id, False)
        callback(result, error)

    relay.done.connect(finished)
    relay.done.connect(lambda *_: relay.deleteLater())
    if win is not None:
        _track(win, job_id, True)

    def work():
        try:
            result, error = fn(), None
        except Exception as exc:  # report to the UI instead of dying silently
            result, error = None, exc
        relay.done.emit(result, error)

    threading.Thread(target=work, daemon=True).start()
    return relay


_disposing = {}


def dispose_later(obj):
    """obj.deleteLater(), safely for an object with no parent: Python could free it before
    Qt's deferred delete runs, and that delete then crashed Caracal. It's kept alive here
    until Qt has deleted it."""
    if obj is None:
        return
    if obj.parent() is None:
        key = id(obj)
        _disposing[key] = obj
        obj.destroyed.connect(lambda *_a, k=key: _disposing.pop(k, None))
    obj.deleteLater()
