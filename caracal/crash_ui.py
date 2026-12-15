# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows for when something goes wrong: a report (copy / report on GitHub), safe mode,
and going back to the previous version."""

import os
import sys

from PySide6.QtCore import QEventLoop, QProcess, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from caracal import APP_NAME, __version__, crashlog


class CrashDialog(QDialog):
    """choice after exec(): "safe", "rollback", "normal" or "" (quit / close)."""

    def __init__(self, text, title, message, parent=None, safe=False, rollback="",
                 normal=False):
        super().__init__(parent)
        self.setWindowTitle("%s — %s" % (APP_NAME, title))
        self.choice = ""
        self.text = crashlog.system_summary() + "\n\n" + text if text else ""
        lay = QVBoxLayout(self)
        msg = QLabel(message)
        msg.setWordWrap(True)
        lay.addWidget(msg)
        self.details = QPlainTextEdit(self.text)
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(160)
        self.details.setVisible(bool(text))
        lay.addWidget(self.details)
        row = QHBoxLayout()
        if text:
            copy = QPushButton("Copy details")
            copy.clicked.connect(self._copy)
            report = QPushButton("Report on GitHub…")
            report.clicked.connect(lambda: QDesktopServices.openUrl(
                QUrl(crashlog.issue_url(self.text))))
            row.addWidget(copy)
            row.addWidget(report)
        row.addStretch(1)
        self.buttons = {}
        for key, label, show in (("rollback", "Go back to %s" % rollback, bool(rollback)),
                                 ("safe", "Start in safe mode", safe),
                                 ("normal", "Start normally", normal)):
            if show:
                b = QPushButton(label)
                b.clicked.connect(lambda _c=False, k=key: self._pick(k))
                row.addWidget(b)
                self.buttons[key] = b
        close = QPushButton("Close" if normal or not (safe or rollback) else "Quit")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        if "normal" in self.buttons:
            self.buttons["normal"].setDefault(True)
        lay.addLayout(row)
        self.resize(640, 420 if text else 160)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.text)

    def _pick(self, key):
        self.choice = key
        self.accept()


def relaunch(*args):
    launcher = "/usr/bin/caracal"
    if os.path.exists(launcher):
        return QProcess.startDetached(launcher, list(args))[0]
    return QProcess.startDetached(sys.executable, ["-m", "caracal"] + list(args))[0]


def run_rollback(parent, version):
    """Download (if needed) and install `version`; returns (ok, message). Blocks with a
    small progress window while it works."""
    from caracal.rollback import Rollback
    box = QDialog(parent)
    box.setWindowTitle(APP_NAME)
    lab = QLabel("Going back to Caracal %s…" % version)
    lab.setMinimumWidth(320)
    QVBoxLayout(box).addWidget(lab)
    rb = Rollback(box)
    result = []
    loop = QEventLoop()
    rb.status.connect(lab.setText)
    rb.finished.connect(lambda ok, msg: (result.append((ok, msg)), loop.quit()))
    box.show()
    QTimer.singleShot(0, lambda: rb.start(version))
    loop.exec()
    box.close()
    return result[0] if result else (False, "Cancelled.")


def offer_after_failed_start(starts, error_text=""):
    """At launch after a start that failed (or right after this one crashed). Returns
    "normal", "safe", "quit" (rollback done / user quit)."""
    from PySide6.QtWidgets import QMessageBox
    from caracal import rollback
    target = crashlog.rollback_target(starts)
    if target:
        target = rollback.available(target)
    n = int(starts.get("failed") or 0)
    if error_text:
        message = ("Caracal %s couldn't start because of an error. You can start it with every "
                   "optional feature off for now (safe mode)%s." % (
                       __version__, ", or go back to %s, which worked" % target if target else ""))
    else:
        message = ("Caracal didn't finish starting last time%s. Start it normally, or in safe mode "
                   "(every optional feature off for this run)%s?" % (
                       " (%d times)" % n if n > 1 else "",
                       ", or go back to %s, which worked" % target if target else ""))
        recent = crashlog.recent(1)
        if recent:
            try:
                with open(recent[0][0], encoding="utf-8", errors="replace") as fh:
                    error_text = fh.read().split("\n\n", 1)[-1]
            except OSError:
                pass
    dlg = CrashDialog(error_text, "Start problem", message, safe=True, rollback=target,
                      normal=not bool(error_text and "couldn't start" in message))
    dlg.exec()
    if dlg.choice == "rollback":
        ok, msg = run_rollback(None, target)
        if ok:
            relaunch()
            return "quit"
        QMessageBox.warning(None, APP_NAME, msg)
        return "safe"
    return dlg.choice or "quit"


_shown = []


def install_excepthook():
    """Log every uncaught error; show the first one of a run (if the feature is on)."""
    def hook(exc_type, exc, tb):
        text = crashlog.format_exc(exc_type, exc, tb)
        sys.stderr.write(text)
        path = crashlog.write(text)
        if issubclass(exc_type, KeyboardInterrupt) or _shown:
            return
        try:
            from caracal import features
            if not features.on("features/crash_reports"):
                return
        except Exception:
            return
        _shown.append(path)
        QTimer.singleShot(0, lambda: _show_runtime(text, path))
    sys.excepthook = hook
    return hook


def _show_runtime(text, path):
    dlg = CrashDialog(
        text, "Something went wrong",
        "Something went wrong in Caracal. It's still running, but what you were doing may not "
        "have finished. The details were saved to %s." % (path or "the crash folder"))
    dlg.setModal(False)
    dlg.show()
    _shown.append(dlg)          # keep it alive
