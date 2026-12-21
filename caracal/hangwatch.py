# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Freeze reports: when the window's thread stops answering for LIMIT seconds, Python's
faulthandler (from its own watchdog thread, so it works while the window is stuck) writes
where every thread is to crashes/hang.log. Once the window answers again, that becomes a
normal crash report ("…-hang-….log") and Caracal offers to send it, so a freeze on a
machine nobody can debug on still says which line it was stuck on. Linux and Windows."""

import faulthandler
import os
import threading
import time

from caracal import crashlog

LIMIT = 5          # seconds without a turn of the event loop before the stacks are written
STUTTER = 0.4      # with "Record short stutters" on: pauses longer than this are logged
STUTTER_LOG_MAX = 256 * 1024
_state = {}


def stutter_log_path():
    return os.path.join(crashlog.crash_dir(), "stutters.log")


def _stutters_wanted():
    try:
        from caracal import features
        return features.on("features/stutter_log")
    except Exception:
        return False


def start(limit=LIMIT):
    """Arm the watchdog (once). Needs a running Qt event loop to keep re-arming it."""
    if _state:
        return
    from PySide6.QtCore import QTimer
    try:
        os.makedirs(crashlog.crash_dir(), mode=0o700, exist_ok=True)
        path = os.path.join(crashlog.crash_dir(), "hang.log")
        fh = open(path, "w+b", buffering=0)
    except OSError:
        return
    timer = QTimer()
    timer.setInterval(1000)
    timer.timeout.connect(_tick)
    _state.update(file=fh, path=path, timer=timer, last=time.monotonic(), limit=limit,
                  shown=False, stutter=False, checked=0.0)
    _check_mode(force=True)
    _arm()
    timer.start()


def _check_mode(force=False):
    """Follow the "Record short stutters" setting (looked at every few seconds)."""
    now = time.monotonic()
    if not force and now - _state.get("checked", 0) < 3:
        return
    _state["checked"] = now
    on = _stutters_wanted()
    if on != _state.get("stutter") or force:
        _state["stutter"] = on
        _state["timer"].setInterval(100 if on else 1000)


def stop():
    if not _state:
        return
    faulthandler.cancel_dump_traceback_later()
    _state["timer"].stop()
    try:
        _state["file"].close()
    except OSError:
        pass
    _state.clear()


def _arm():
    wait = STUTTER if _state.get("stutter") else _state["limit"]
    faulthandler.dump_traceback_later(wait, repeat=False, file=_state["file"], exit=False)


def main_thread_idle(dump):
    """True when the dump shows the main thread just waiting in the event loop (the stacks
    were written because the computer slept, not because the window was stuck)."""
    ident = "0x%016x" % threading.main_thread().ident
    lines = dump.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Thread ") and ident in line.lower():
            for frame in lines[i + 1:]:
                frame = frame.strip()
                if frame.startswith("File "):
                    # the newest frame: in the app's main() (= inside app.exec()) means idle
                    return frame.endswith(" in main") and \
                        ("app.py" in frame or "__main__" in frame)
                if not frame:
                    break
            return False
    return False


def _tick():
    now = time.monotonic()
    gap = now - _state["last"]
    _state["last"] = now
    fh = _state["file"]
    try:
        fh.seek(0)
        dump = fh.read().decode("utf-8", "replace")
        if dump:
            fh.seek(0)
            fh.truncate()
    except OSError:
        dump = ""
    _check_mode()
    _arm()
    if not dump:
        return
    idle = main_thread_idle(dump)
    if _state.get("stutter") and gap > STUTTER:
        log_stutter(dump, gap, idle)
    if gap >= _state["limit"] and not idle:
        report(dump, gap)


def log_stutter(dump, gap, idle):
    """Add one pause to stutters.log (newest last; the file is kept small)."""
    path = stutter_log_path()
    try:
        if os.path.exists(path) and os.path.getsize(path) > STUTTER_LOG_MAX:
            with open(path, encoding="utf-8", errors="replace") as fh:
                keep = fh.read()[-STUTTER_LOG_MAX // 2:]
            keep = keep[keep.find("\n=== ") + 1:] if "\n=== " in keep else ""
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(keep)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("=== %s  paused %.2f s%s\n%s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), gap,
                "  (inside Qt: layout, painting or a system call)" if idle else "",
                main_thread_stack(dump)))
    except OSError:
        pass


def main_thread_stack(dump):
    """Only the window's thread from a faulthandler dump (the part that matters)."""
    ident = "0x%016x" % threading.main_thread().ident
    out, keep = [], False
    for line in dump.splitlines():
        if line.startswith("Thread ") or line.startswith("Current thread "):
            keep = ident in line.lower()
        if keep:
            out.append(line)
    return "\n".join(out) or dump


def recent_stutters(limit=5):
    """The newest `limit` entries of stutters.log, oldest first ("" if none)."""
    try:
        with open(stutter_log_path(), encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    parts = [p for p in text.split("=== ") if p.strip()]
    return "".join("=== " + p for p in parts[-limit:])


def report(dump, gap):
    text = ("The window stopped responding for about %d seconds. Where each thread was "
            "after %d seconds (the window's thread is the one marked with the oldest frames "
            "in main()):\n\n%s" % (round(gap), _state.get("limit", LIMIT), dump))
    path = crashlog.write(text, "hang")
    if _state.get("shown"):
        return path
    try:
        from caracal import features
        if not features.on("features/crash_reports"):
            return path
    except Exception:
        return path
    _state["shown"] = True
    from caracal.crash_ui import CrashDialog
    dlg = CrashDialog(
        text, "It froze",
        "Caracal stopped responding for about %d seconds. Please use Report on GitHub… (or "
        "Copy details) so the cause can be fixed: the details show exactly where it was "
        "stuck. Saved to %s." % (round(gap), path or "the crash folder"))
    dlg.setModal(False)
    dlg.show()
    _state["dlg"] = dlg      # keep it alive
    return path
