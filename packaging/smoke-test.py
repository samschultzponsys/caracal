#!/usr/bin/env python3
# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Start the real app the way a user would (main window with network drives, an Explorer
window, its pages, Preferences, quick look, split view, Notepad) and fail on any Python error.
Release builds run it against the *installed* package (--installed) before publishing, so
a version that can't start never reaches anyone. 3.8 would have been caught here."""

import os
import sys
import tempfile
import traceback

if "--installed" in sys.argv:
    sys.path.insert(0, "/usr/share/caracal")
else:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp(prefix="caracal-smoke-")
for k, sub in (("HOME", ""), ("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
               ("XDG_CACHE_HOME", ".cache"), ("XDG_STATE_HOME", ".local/state")):
    os.environ[k] = os.path.join(tmp, sub) if sub else tmp
os.makedirs(os.path.join(tmp, "Documents"), exist_ok=True)
with open(os.path.join(tmp, "Documents", "notes.md"), "w") as fh:
    fh.write("# Notes\n")

errors = []


def hook(*exc):
    errors.append("".join(traceback.format_exception(*exc)))
    sys.__excepthook__(*exc)


sys.excepthook = hook

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication(["caracal"])
app.setQuitOnLastWindowClosed(False)
# never block on a message box
QMessageBox.exec = lambda self: 0
for name in ("warning", "information", "critical", "question"):
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.No))


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def step(label, fn):
    try:
        fn()
    except Exception:
        errors.append("%s:\n%s" % (label, traceback.format_exc()))


import caracal  # noqa: E402
from caracal import mainwindow  # noqa: E402
from caracal.model import Drive  # noqa: E402
from caracal.user_mounts import Location  # noqa: E402

print("Caracal", caracal.__version__, "from", os.path.dirname(caracal.__file__), flush=True)
drive = Drive({"id": "d1", "name": "Share", "kind": "smb", "server": "nas", "share": "s",
               "mount_point": os.path.join(tmp, "share")}, "mnt-share.mount", state="connected")
loc = Location({"id": "l1", "name": "Cloud", "type": "cloud", "url": "https://cloud.example/dav",
                "mount_point": os.path.join(tmp, "Cloud")}, state="connected")
mainwindow.MainWindow._gather_state = staticmethod(lambda: ([drive], [], [loc]))

win = None


def start():
    global win
    win = mainwindow.MainWindow(start_in_tray=True)


step("main window", start)
if win is not None:
    step("explorer window", lambda: win.open_explorer(os.path.join(tmp, "Documents")))
    spin(1500)
    w = win.explorers[-1] if win.explorers else None
    if w is None:
        errors.append("no Explorer window opened")
    else:
        for page in ("caracal:home", "caracal:thispc", "caracal:network", "caracal:recent",
                     "caracal:tags", tmp, os.path.join(tmp, "Documents")):
            step("go " + page, lambda p=page: w.go(p))
            spin(300)
        step("command list", lambda: w.commands())
        step("split view", lambda: (w.set_split(True), spin(300), w.set_split(False)))
        step("quick look", lambda: (w.select_paths([os.path.join(tmp, "Documents", "notes.md")]),
                                    spin(300), w.quick_look(), spin(500), w.quick_look()))

    def prefs():
        from caracal.dialogs import PreferencesDialog
        d = PreferencesDialog(win.settings, win)
        d.show()
        d.pages.search.setText("copy")
        d.pages.search.setText("")
        d.reject()
    step("preferences", prefs)

    def notepad():
        from caracal.editor import window as notepad_w
        cfg = os.path.join(tmp, "Documents", "config.json")
        with open(cfg, "w") as fh:
            fh.write('{"a": 1,}\n')
        n = notepad_w.open_paths([cfg])
        spin(600)
        doc = n.doc()
        if not doc.problems:
            errors.append("notepad: the trailing comma in config.json wasn't reported")
        doc.fix_all()
        doc.format_document()
        n.findbar.open(True)
        n.close()
    step("notepad", notepad)
    step("refresh", lambda: win.refresh())
    spin(1500)

if errors:
    print("\nSMOKE TEST FAILED (%d problem%s):\n" % (len(errors), "" if len(errors) == 1 else "s"))
    for e in errors:
        print(e)
    os._exit(1)
print("Smoke test passed.", flush=True)
os._exit(0)
