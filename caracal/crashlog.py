# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Crash log, start tracking and safe mode (no Qt).

- Every unexpected Python error is written to ~/.local/state/caracal/crashes/.
- A start is "pending" from launch until the app has run for a little while; a start that
  never finishes (crash, freeze killed by the user, segfault) counts as a failed start.
- After a failed start Caracal offers safe mode (every optional feature off for that run,
  nothing saved) and, after two failed starts of a new version, going back to the version
  that last worked.
"""

import faulthandler
import json
import os
import platform
import sys
import time
import traceback

from caracal import __version__

KEEP = 20                # crash logs kept
SAFE = False             # this run is in safe mode (features.on() answers False)
_fault_file = None


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "caracal")


def crash_dir():
    return os.path.join(state_dir(), "crashes")


def _starts_path():
    return os.path.join(state_dir(), "starts.json")


# -- start tracking -------------------------------------------------------

def load_starts():
    try:
        with open(_starts_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_starts(data):
    try:
        os.makedirs(state_dir(), exist_ok=True)
        tmp = _starts_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, _starts_path())
    except OSError:
        pass


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def begin_start(version=__version__):
    """Called at launch. Returns the record, whose "failed" counts this version's failed
    starts in a row (including the one before this, if it never finished)."""
    data = load_starts()
    pending = data.get("pending")
    crashed = isinstance(pending, dict) and not _alive(pending.get("pid"))
    if data.get("version") != version:
        data.update(version=version, failed=0)
    if crashed:
        data["last_failed"] = pending
        if pending.get("version") == version:
            data["failed"] = int(data.get("failed") or 0) + 1
    data["pending"] = {"version": version, "pid": os.getpid(), "time": time.time()}
    _save_starts(data)
    return data


def start_failed(version=__version__):
    """A start crashed with a Python error (caught in app.main)."""
    data = load_starts()
    data["pending"] = None
    data["version"] = version
    data["failed"] = int(data.get("failed") or 0) + 1
    _save_starts(data)
    return data


def clear_pending():
    """The run ended (or the user quit from the start-problem window) before start_ok:
    don't count it as a failed start."""
    data = load_starts()
    if isinstance(data.get("pending"), dict) and data["pending"].get("pid") == os.getpid():
        data["pending"] = None
        _save_starts(data)


def start_ok(version=__version__):
    """Caracal has been up for a while: this version works."""
    data = load_starts()
    data.update(pending=None, failed=0, version=version, last_good=version,
                last_failed=None)
    _save_starts(data)


def last_good(data=None):
    data = load_starts() if data is None else data
    return str(data.get("last_good") or "")


def _vt(text):
    try:
        a, b = str(text).split(".")[:2]
        return int(a), int(b)
    except ValueError:
        return None


def rollback_target(data=None, version=__version__):
    """The older version to offer going back to, or "" (needs two failed starts in a row
    and a known older version that worked)."""
    data = load_starts() if data is None else data
    good = last_good(data)
    if int(data.get("failed") or 0) < 2 or not _vt(good) or not _vt(version):
        return ""
    return good if _vt(good) < _vt(version) else ""


# -- crash logs -----------------------------------------------------------

def system_summary():
    try:
        os_name = platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except (OSError, AttributeError):
        os_name = platform.system()
    try:
        from PySide6 import __version__ as pyside
    except Exception:
        pyside = "?"
    return ("Caracal %s%s\n%s\nPython %s, PySide6 %s\nDesktop: %s, session: %s"
            % (__version__, " (safe mode)" if SAFE else "", os_name or "Linux",
               platform.python_version(), pyside,
               os.environ.get("XDG_CURRENT_DESKTOP", "?"),
               os.environ.get("XDG_SESSION_TYPE", "?")))


def format_exc(exc_type, exc, tb):
    return "".join(traceback.format_exception(exc_type, exc, tb))


def write(text, kind="error"):
    """Save a crash report; returns its path ("" if it couldn't be written)."""
    try:
        os.makedirs(crash_dir(), mode=0o700, exist_ok=True)
        name = "%s-%s-%d.log" % (time.strftime("%Y%m%d-%H%M%S"), kind, os.getpid())
        path = os.path.join(crash_dir(), name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(system_summary() + "\n\n" + text)
        prune()
        return path
    except OSError:
        return ""


def prune(keep=KEEP):
    try:
        logs = sorted(f for f in os.listdir(crash_dir()) if f.endswith(".log"))
    except OSError:
        return
    for name in logs[:-keep] if keep else logs:
        try:
            os.unlink(os.path.join(crash_dir(), name))
        except OSError:
            pass


def recent(limit=5):
    """Newest crash logs first: [(path, mtime)]."""
    try:
        names = [f for f in os.listdir(crash_dir()) if f.endswith(".log")]
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(crash_dir(), n)
        try:
            out.append((p, os.path.getmtime(p)))
        except OSError:
            pass
    out.sort(key=lambda x: -x[1])
    return out[:limit]


def enable_faulthandler():
    """Hard crashes (segfaults in Qt) leave their traceback in crashes/fault.log."""
    global _fault_file
    try:
        os.makedirs(crash_dir(), mode=0o700, exist_ok=True)
        path = os.path.join(crash_dir(), "fault.log")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            with open(path, encoding="utf-8", errors="replace") as fh:
                old = fh.read()
            write(old, "fault")          # keep the last hard crash as a normal report
        _fault_file = open(path, "w", encoding="utf-8")
        faulthandler.enable(_fault_file)
    except OSError:
        pass


def issue_url(text, title="Caracal crashed"):
    from urllib.parse import quote
    body = "What I was doing:\n\n\n```\n%s\n```\n" % text[-5000:]
    return ("https://github.com/samschultzponsys/caracal/issues/new?title=%s&body=%s"
            % (quote("%s (%s)" % (title, __version__)), quote(body)))


def set_safe(on=True):
    global SAFE
    SAFE = bool(on)


def wants_safe(argv):
    return "--safe-mode" in argv or os.environ.get("CARACAL_SAFE_MODE") == "1"

