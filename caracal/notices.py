# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Notification center: every notification Caracal shows is also kept here, so a pop-up
that vanished after a few seconds can still be read, and its suggested step ("Show
uploads", "Import rclone mounts…") done with one click, with or without a tray icon.

Desktop pop-ups on Linux go through notify-send with buttons (the suggested step, Open,
All notifications) and, for warnings, stay on screen until closed (Preferences →
General); the tray's balloon is the fallback."""

import itertools
import shutil
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from caracal import compat

KEEP = 50
_ids = itertools.count(1)


@dataclass
class Notice:
    text: str
    warning: bool = False
    action_label: str = ""
    action: object = None          # callable, run on the UI thread
    when: float = field(default_factory=time.time)
    id: int = field(default_factory=lambda: next(_ids))
    read: bool = False


class NoticeCenter(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def add(self, text, warning=False, action=None):
        """action: (label, callable) or None. Returns the Notice."""
        label, fn = action if action else ("", None)
        n = Notice(text, warning, label, fn)
        self.items.insert(0, n)
        del self.items[KEEP:]
        self.changed.emit()
        return n

    def get(self, nid):
        return next((n for n in self.items if n.id == nid), None)

    def unread(self):
        return [n for n in self.items if not n.read]

    def unread_warnings(self):
        return [n for n in self.items if not n.read and n.warning]

    def mark_read(self):
        if any(not n.read for n in self.items):
            for n in self.items:
                n.read = True
            self.changed.emit()

    def dismiss(self, nid):
        before = len(self.items)
        self.items = [n for n in self.items if n.id != nid]
        if len(self.items) != before:
            self.changed.emit()

    def clear(self):
        if self.items:
            self.items = []
            self.changed.emit()

    def run(self, nid):
        """Do a notice's suggested step; it counts as read."""
        n = self.get(nid)
        if n is None or not callable(n.action):
            return False
        n.read = True
        self.changed.emit()
        n.action()
        return True


# -- desktop pop-ups (Linux) -------------------------------------------------------------

def popup_args(app_name, icon, notice, persistent, timeout, buttons=True):
    """notify-send arguments. With buttons, notify-send (libnotify 0.7.10+) waits and
    prints the key of the button pressed ("default" = the pop-up itself was clicked).
    The waiting process is the one that showed it, which KDE Plasma requires (it sends
    the click only to that program)."""
    argv = ["notify-send", "-a", app_name, "-i", icon,
            "-u", "critical" if (notice.warning and persistent) else "normal"]
    if not persistent:
        argv += ["-t", str(int(timeout))]
    if buttons:
        argv += ["-A", "default=Open"]
        if notice.action_label:
            argv += ["-A", "act=" + notice.action_label]
        argv += ["-A", "center=All notifications", "-w"]
    return argv + [app_name, notice.text]


class DesktopNotifier(QObject):
    """Linux pop-ups through notify-send, with buttons when it supports them (an older
    notify-send without --action gets a plain pop-up). on_action(notice_id, key) runs when
    a button or the pop-up is clicked."""

    MAX_WAITING = 20

    def __init__(self, app_name, icon, on_action, parent=None):
        super().__init__(parent)
        self.app_name, self.icon, self.on_action = app_name, icon, on_action
        self.buttons = True
        self.waiting = []
        self.procs = []
        self.ok = not compat.WINDOWS and bool(shutil.which("notify-send"))

    def show(self, notice, timeout=6000, persistent=False, fallback=None):
        if not self.ok:
            return False
        from PySide6.QtCore import QProcess, QTimer
        argv = popup_args(self.app_name, self.icon, notice, persistent, timeout, self.buttons)
        p = QProcess()                    # no parent: lives in self.procs until it ends
        p.setProcessChannelMode(QProcess.SeparateChannels)
        buttons = self.buttons
        self.procs.append(p)

        def forget():
            if p in self.procs:
                self.procs.remove(p)
            if p in self.waiting:
                self.waiting.remove(p)

        def done(code, _status):
            killed = bool(p.property("killed"))
            out = bytes(p.readAllStandardOutput()).decode("utf-8", "replace").strip()
            err = bytes(p.readAllStandardError()).decode("utf-8", "replace").lower()
            forget()
            p.deleteLater()
            if killed:
                return
            if code != 0 and buttons and ("unknown option" in err or "action" in err):
                self.buttons = False             # old notify-send: plain pop-ups from now on
                QTimer.singleShot(0, lambda: self.show(notice, timeout, persistent, fallback))
                return
            if code != 0:
                if fallback:
                    fallback()
                return
            key = out.splitlines()[-1].strip() if out else ""
            if key:
                self.on_action(notice.id, key)

        def failed(err):
            if err == QProcess.FailedToStart:
                forget()
                p.deleteLater()
                self.ok = False
                if fallback:
                    fallback()
        p.finished.connect(done)
        p.errorOccurred.connect(failed)
        p.start(argv[0], argv[1:])
        if buttons:
            self.waiting.append(p)
            while len(self.waiting) > self.MAX_WAITING:     # pop-ups nobody answered
                old = self.waiting.pop(0)
                old.setProperty("killed", True)
                old.kill()
        return True

    def stop(self):
        for p in list(self.procs):
            p.setProperty("killed", True)
            p.kill()
            p.waitForFinished(1000)
        self.procs, self.waiting = [], []
