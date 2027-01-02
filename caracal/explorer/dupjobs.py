# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Duplicate checks as background tasks: start, pause, cancel, carry on after an interruption,
and removing the chosen copies. Any number can run at once. The windows are in dupesui.py."""

import contextlib
import os
import threading
import time

from PySide6.QtCore import QCoreApplication, QFile, QObject, Signal

from caracal import compat, dupcheck, dupfiles, fsinfo, tasks
from caracal import paths as pth
from caracal.model import format_size

JOBS = []                   # every check that runs or whose result is still open
_offered = False


def place(options):
    names = [pth.name(r) or r for r in options.roots]
    return names[0] if len(names) == 1 else \
        "%s and %d more" % (names[0], len(names) - 1) if names else "?"


class DupJob(QObject):
    _progress = Signal(dict)
    _ended = Signal(object, object)
    finished = Signal(object)          # this job; groups is set

    def __init__(self, win, options, journal=None):
        super().__init__()
        self.win = win
        self.options, self.journal = options, journal
        self.groups, self.check, self.window = None, None, None
        self.keep_journal = False
        self.undo = []
        self.task = tasks.Task("Duplicates in " + place(options), pause=self.pause, cancel=self.cancel,
                               resume=self.start, dismiss=self.discard)
        self._progress.connect(self._on_progress)
        self._ended.connect(self._on_ended)

    def start(self):
        """Begin, or carry on from the journal of an interrupted check."""
        index = []
        if self.options.use_index:
            with contextlib.suppress(Exception):      # only a shortcut: list the folder then
                index = dupfiles.index_sources(getattr(self.win.ctl, "index", None),
                                               self.options.roots)
        if self not in JOBS:
            JOBS.append(self)
        self.started = time.monotonic()
        self.task.open = None
        tasks.hub().add(self.task)
        tasks.hub().update(self.task, state=tasks.RUNNING, fraction=-1.0, detail="Starting…")
        path, self.journal = self.journal, None
        self.keep_journal = False

        def work():
            groups = err = j = None
            try:
                try:
                    if path:
                        loaded = dupcheck.Journal.load(path)
                        if loaded:
                            j = loaded[0]
                    if j is None:
                        j = dupcheck.Journal.create(self.options)
                except OSError:
                    j = dupcheck.Journal(None)          # can't be resumed, works otherwise
                self.journal_path = j.path
                self.check = dupcheck.Check(self.options, index, j, self._emit)
                if self._cancelled:
                    self.check.stop()
                groups = self.check.run()
            except dupcheck.Stopped:
                err = "stopped"
            except Exception as exc:  # noqa: BLE001 - shown in the task list
                err = exc
            failed = err is not None and err != "stopped"
            if j is not None:
                j.close(delete=not (failed or self.keep_journal))
            with contextlib.suppress(RuntimeError):     # Caracal is closing
                self._ended.emit(groups, err)
        self._cancelled = False
        threading.Thread(target=work, daemon=True, name="caracal-dupcheck").start()

    def _emit(self, d):
        with contextlib.suppress(RuntimeError):
            self._progress.emit(d)

    def _on_progress(self, d):
        if self.groups is not None or not self.task.active or self._cancelled:
            return
        bits = ["Step %d of %d: %s" % (d["step"], d["steps"], d["phase"]) if d["step"]
                else d["phase"]]
        if d["detail"]:
            bits.append(d["detail"])
        if d["rate"] > 50_000 and d["state"] == "running":
            bits.append(format_size(int(d["rate"])) + "/s")
        if d["errors"]:
            bits.append("%d couldn't be read" % d["errors"])
        text = " · ".join(bits)
        if d["state"] == "waiting":
            text = "%s doesn't answer. The check carries on when it's back." % d["waiting_for"]
        tasks.hub().update(self.task, state=d["state"], fraction=d["fraction"], detail=text)

    def _on_ended(self, groups, err):
        hub = tasks.hub()
        if err == "stopped":
            if not self.keep_journal:
                self.discard()
            return
        if err is not None:
            self.journal = self.journal_path
            hub.update(self.task, state=tasks.FAILED, detail="%s. Resume tries again from where "
                       "it was." % err)
            return
        self.groups = groups
        secs = int(time.monotonic() - self.started)
        self.took = "%d s" % secs if secs < 120 else "%d min" % (secs // 60)
        n = len(groups)
        text = "%s group%s of duplicates in %s" % (
            format(n, ","), "" if n == 1 else "s", place(self.options)) if n else \
            "No duplicates in %s" % place(self.options)
        self.task.open, self.task.open_text = self.show, "Show results"
        hub.update(self.task, state=tasks.DONE, title=text, fraction=1.0,
                   detail="Took %s. The result isn't saved: it's gone once you discard it or "
                          "exit Caracal." % self.took)
        self.finished.emit(self)
        self.show(quiet=True)
        self._notify(text)

    def _notify(self, text):
        from PySide6.QtWidgets import QApplication
        fn = getattr(self.win.ctl, "notify", None)
        if fn is not None and QApplication.activeWindow() is None:
            with contextlib.suppress(Exception):
                # no folder names in the kept notification: a check leaves no records
                n = len(self.groups)
                fn("The duplicate check is done: %s." % (
                    "%s group%s found" % (format(n, ","), "" if n == 1 else "s") if n
                    else "no duplicates found"), action=("Show results", self.show))

    def show(self, quiet=False):
        import shiboken6
        if self.groups is None:
            return
        if self.window is None or not shiboken6.isValid(self.window):
            from caracal.explorer.dupesui import ResultsWindow
            self.window = ResultsWindow(self)
        from PySide6.QtCore import Qt
        self.window.setAttribute(Qt.WA_ShowWithoutActivating, quiet)
        self.window.show()
        self.window.raise_()
        if not quiet:
            self.window.activateWindow()

    def pause(self, on=True):
        if self.check is not None:
            self.check.pause(on)

    def cancel(self):
        self._cancelled = True
        tasks.hub().update(self.task, detail="Stopping…", fraction=-1.0)
        if self.check is not None:
            self.check.stop()

    def suspend(self):
        """Caracal is closing: stop, and keep what's been worked out."""
        self.keep_journal = True
        if self.check is not None:
            self.check.journal.flush()
            self.check.stop()

    def discard(self):
        """Forget the check, its result and its journal."""
        if self.journal:
            with contextlib.suppress(OSError):
                os.unlink(self.journal)
            self.journal = None
        self.groups = None
        tasks.hub().remove(self.task)
        if self in JOBS:
            JOBS.remove(self)
        w, self.window = self.window, None
        if w is not None:
            w.forget()

    @property
    def busy(self):
        return self.groups is not None and len(self.groups) > 0 or \
            self.task.state == tasks.RUNNING


def start(win, options):
    job = DupJob(win, options)
    _hook_exit()
    job.start()
    return job


def busy():
    """Would a restart (for an update) get in the way? Paused checks carry on afterwards."""
    return any(j.busy for j in JOBS) or any(r.running for r in REMOVALS)


def suspend_all():
    for j in list(JOBS):
        j.suspend()


_hooked = False


def _hook_exit():
    global _hooked
    app = QCoreApplication.instance()
    if not _hooked and app is not None:
        _hooked = True
        app.aboutToQuit.connect(suspend_all)


def offer_leftovers(win):
    """Once per start: list checks that a crash, shutdown or exit interrupted."""
    global _offered
    if _offered:
        return
    _offered = True
    _hook_exit()
    for path, options, started in dupcheck.leftovers():
        job = DupJob(win, options, path)
        JOBS.append(job)
        job.task.state = tasks.STOPPED
        job.task.detail = "Interrupted (started %s). Resume carries on with what was already " \
            "compared; Discard forgets it." % time.strftime("%Y-%m-%d %H:%M", time.localtime(started))
        tasks.hub().add(job.task)


# -- removing ------------------------------------------------------------------------------

REMOVALS = []


def _trash(path):
    if compat.WINDOWS:
        ok, where = QFile.moveToTrash(path), None
        if isinstance(ok, tuple):
            ok, where = ok
        if not ok:
            raise NoTrash()
        return None
    from caracal.explorer import fileops
    try:
        return fileops.trash_item(path)
    except OSError:
        if not os.path.lexists(path):
            raise
        raise NoTrash() from None


class NoTrash(Exception):
    """This drive has no Trash / Recycle Bin."""


class RemoveJob(QObject):
    """Removes [(extra file, keeper file, exact, compare)] in the background."""
    _step = Signal(object)
    _end = Signal()
    removed = Signal(str)               # path, as each goes
    finished = Signal(object)           # this job

    def __init__(self, plan, permanent):
        super().__init__()
        self.plan, self.permanent = plan, permanent
        self.trashed, self.kept, self.no_trash, self.freed, self.count = [], [], [], 0, 0
        self.running = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._next = 0
        n = len(plan)
        self.task = tasks.Task("%s %d duplicate%s" % (
            "Deleting" if permanent else "Moving to the Trash:", n, "" if n == 1 else "s"),
            cancel=self._stop.set)
        self._step.connect(self._on_step)
        self._end.connect(self._on_end)

    def start(self):
        self.running = True
        REMOVALS.append(self)
        tasks.hub().add(self.task)
        remote = any(f.remote for f, *_ in self.plan)
        crew = 1 if compat.WINDOWS and not self.permanent else 4 if remote else 2
        crew = max(1, min(crew, len(self.plan)))
        left = [crew]

        def work():
            while not self._stop.is_set():
                with self._lock:
                    i = self._next
                    self._next += 1
                if i >= len(self.plan):
                    break
                self._step.emit((self.plan[i][0], *self._one(*self.plan[i])))
            with self._lock:
                left[0] -= 1
                last = left[0] == 0
            if last:
                self._end.emit()
        for _ in range(crew):
            threading.Thread(target=work, daemon=True, name="caracal-dupremove").start()

    def _check(self):
        if self._stop.is_set():
            raise dupcheck.Stopped()

    def _one(self, f, keeper, exact, compare):
        from caracal.explorer import fileops
        while True:
            try:
                return dupcheck.remove(f, keeper, self.permanent, exact, compare, _trash,
                                       fileops.remove, self._check)
            except NoTrash:
                return None, NoTrash
            except dupcheck.Stopped:
                return None, "cancelled"
            except OSError as exc:
                if exc.errno in dupcheck.NET_ERRNOS and f.remote and not fsinfo.call(
                        os.stat, os.path.dirname(f.path), timeout=6.0, mark_dead=False):
                    if self._stop.wait(dupcheck.RETRY_EVERY):       # the share went away: wait
                        return None, "cancelled"
                    continue
                return None, exc.strerror or str(exc)

    def _on_step(self, r):
        f, where, why = r
        if why is NoTrash:
            self.no_trash.append(f.path)
        elif why:
            self.kept.append((f.path, why))
        else:
            self.count += 1
            self.freed += f.size
            if where:
                self.trashed.append((f.path, where))
            self.removed.emit(f.path)
        done = self.count + len(self.kept) + len(self.no_trash)
        tasks.hub().update(self.task, fraction=done / max(1, len(self.plan)),
                           detail=pth.name(f.path))

    def _on_end(self):
        self.running = False
        tasks.hub().remove(self.task)
        if self in REMOVALS:
            REMOVALS.remove(self)
        self.finished.emit(self)
