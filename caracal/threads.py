# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""A small ordered thread pool on plain threads (no concurrent.futures), and the
"you're opening a folder" signal background work (the search index) gives way to."""

import threading
import time

_busy_until = 0.0
yield_to_user = True        # index/yield_browse; the index manager keeps it in step
busy_hooks = []             # also tell these (the index worker process): fn(seconds)


def user_busy(seconds=2.0):
    """A folder is being opened: background work should wait for `seconds`."""
    global _busy_until
    _busy_until = max(_busy_until, time.monotonic() + seconds)
    for fn in list(busy_hooks):
        try:
            fn(seconds)
        except Exception:  # noqa: BLE001 - never let a hook break opening a folder
            pass


def wait_while_busy(check=lambda: None, limit=20.0):
    """Called between steps of background work: sleep while a folder is being opened (at
    most `limit` s in one go, so the work still gets done). check() is called as it waits
    (it may raise to stop)."""
    if not yield_to_user:
        return 0.0
    start = time.monotonic()
    while time.monotonic() < _busy_until and time.monotonic() - start < limit:
        check()
        time.sleep(0.05)
    return time.monotonic() - start


class Lister:
    """fn(item) for each item on a few plain threads, results read back in order. (Not
    concurrent.futures: Python 3.15's lazy imports left its ThreadPoolExecutor uncallable
    when imported from a worker thread: "'lazy_import' object is not callable".)"""

    def __init__(self, fn, items, workers):
        self._fn, self._items = fn, items
        self._out = [None] * len(items)
        self._ready = [threading.Event() for _ in items]
        self._next = 0
        self._lock = threading.Lock()
        self._stop = False
        self._threads = [threading.Thread(target=self._work, daemon=True)
                         for _ in range(max(1, min(workers, len(items))))]

    def _work(self):
        while True:
            with self._lock:
                i = self._next
                if self._stop or i >= len(self._items):
                    return
                self._next += 1
            try:
                self._out[i] = (True, self._fn(self._items[i]))
            except BaseException as e:  # noqa: BLE001 - handed to the reader
                self._out[i] = (False, e)
            self._ready[i].set()

    def __enter__(self):
        for t in self._threads:
            t.start()
        return self

    def result(self, i):
        self._ready[i].wait()
        ok, value = self._out[i]
        if not ok:
            raise value
        return value

    def __exit__(self, *exc):
        with self._lock:
            self._stop = True
        for t in self._threads:
            t.join()
        return False


def map_threads(fn, items, workers=8):
    """[fn(item) for item in items], several at a time; an exception is raised in order."""
    items = list(items)
    if not items:
        return []
    with Lister(fn, items, workers) as lister:
        return [lister.result(i) for i in range(len(items))]
