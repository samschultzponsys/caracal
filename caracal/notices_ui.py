# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The notification center window and the 🔔 bell that opens it (Explorer's status bar,
the drive manager, the tray menu)."""

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QStyle, QToolButton, QVBoxLayout, QWidget)

BELL = "\U0001F514"


def when_text(t, now=None):
    now = time.time() if now is None else now
    lt, ln = time.localtime(t), time.localtime(now)
    clock = time.strftime("%H:%M", lt)
    if lt.tm_yday == ln.tm_yday and lt.tm_year == ln.tm_year:
        return clock
    if now - t < 2 * 86400 and (ln.tm_yday - lt.tm_yday) % 366 == 1:
        return "Yesterday " + clock
    return time.strftime("%d %b ", lt) + clock


def bell_text(center):
    n = len(center.unread())
    return BELL if not n else "%s %d" % (BELL, n)


class BellButton(QToolButton):
    """A small bell; shows how many notifications are unread, red when one is a warning."""

    def __init__(self, center, open_fn, parent=None):
        super().__init__(parent)
        self.center = center
        self.setAutoRaise(True)
        self.setObjectName("NoticeBell")
        self.clicked.connect(lambda: open_fn(self))
        center.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        unread = self.center.unread()
        warn = self.center.unread_warnings()
        self.setText(bell_text(self.center))
        style = "padding: 0px 4px;"
        if warn:
            style += " color: #d93025; font-weight: bold;"
        elif unread:
            style += " color: palette(highlight); font-weight: bold;"
        self.setStyleSheet(style)
        self.setToolTip("Notifications: %d unread%s. Click to see them all." % (
            len(unread), " (%d warning%s)" % (len(warn), "" if len(warn) == 1 else "s")
            if warn else "") if unread else "Notifications")


class NoticesDialog(QDialog):
    """Every notification from this session, newest first, with its suggested step."""

    def __init__(self, center, parent=None):
        super().__init__(parent)
        self.center = center
        self.setWindowTitle("Notifications")
        self.resize(520, 480)
        lay = QVBoxLayout(self)
        self.empty = QLabel("No notifications yet.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color: palette(placeholder-text); padding: 24px;")
        lay.addWidget(self.empty)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        self.clear_btn = QPushButton("Clear all")
        self.clear_btn.clicked.connect(center.clear)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)
        center.changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self):
        holder = QWidget()
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 0, 0)
        st = self.style()
        warn_icon = st.standardIcon(QStyle.SP_MessageBoxWarning)
        info_icon = st.standardIcon(QStyle.SP_MessageBoxInformation)
        for n in self.center.items:
            v.addWidget(self._row(n, warn_icon if n.warning else info_icon))
        v.addStretch(1)
        self.scroll.setWidget(holder)
        self.empty.setVisible(not self.center.items)
        self.scroll.setVisible(bool(self.center.items))
        self.clear_btn.setEnabled(bool(self.center.items))
        self.rows = len(self.center.items)

    def _row(self, n, icon: QIcon):
        f = QFrame()
        f.setFrameShape(QFrame.StyledPanel)
        f.setProperty("notice_id", n.id)
        h = QHBoxLayout(f)
        pic = QLabel()
        pic.setPixmap(icon.pixmap(24, 24))
        pic.setAlignment(Qt.AlignTop)
        h.addWidget(pic, 0, Qt.AlignTop)
        body = QVBoxLayout()
        head = QLabel(("<b>%s</b>" if not n.read else "%s") % when_text(n.when))
        head.setStyleSheet("color: palette(placeholder-text);")
        body.addWidget(head)
        text = QLabel(n.text)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(text)
        if n.action_label and callable(n.action):
            b = QPushButton(n.action_label)
            b.setObjectName("NoticeAction")
            b.clicked.connect(lambda _=False, i=n.id: self.center.run(i))
            br = QHBoxLayout()
            br.addWidget(b)
            br.addStretch(1)
            body.addLayout(br)
        h.addLayout(body, 1)
        x = QToolButton()
        x.setText("✕")
        x.setAutoRaise(True)
        x.setToolTip("Dismiss")
        x.clicked.connect(lambda _=False, i=n.id: self.center.dismiss(i))
        h.addWidget(x, 0, Qt.AlignTop)
        return f

    def showEvent(self, e):
        super().showEvent(e)
        self.center.mark_read()

    def closeEvent(self, e):
        self.center.mark_read()
        super().closeEvent(e)


class NoticeHub:
    """What a controller (Linux tray app, Windows controller) needs: keep every
    notification, pop it up (Linux: notify-send with buttons, warnings kept on screen;
    else the tray balloon), and open the notification center from a click anywhere."""

    def __init__(self, owner, settings, tray_fn, app_name="Caracal"):
        from caracal import compat
        from caracal.notices import DesktopNotifier, NoticeCenter
        self.owner, self.settings, self.tray_fn = owner, settings, tray_fn
        self.app_name = app_name
        self.center = NoticeCenter(owner)
        self.desktop = None if compat.WINDOWS else DesktopNotifier(
            app_name, "com.spazcat.Caracal", self._action, owner)
        self.dialog = None
        self.last_tray_notice = None

    def keep_warnings(self):
        v = self.settings.value("notify/keep_warnings", True)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")

    def post(self, message, warning=False, timeout=6000, action=None):
        n = self.center.add(message, warning, action)
        persistent = warning and self.keep_warnings()

        def balloon():
            from PySide6.QtWidgets import QSystemTrayIcon
            tray = self.tray_fn()
            if tray is not None:
                self.last_tray_notice = n.id
                tray.showMessage(self.app_name, message, QSystemTrayIcon.Warning if warning
                                 else QSystemTrayIcon.Information,
                                 max(timeout, 15000) if persistent else timeout)
        if self.desktop is not None and self.desktop.ok:
            self.desktop.show(n, timeout, persistent, fallback=balloon)
        else:
            balloon()
        return n

    def tray_message_clicked(self):
        """The tray balloon was clicked: show everything (its step is a click away)."""
        self.show()

    def _action(self, nid, key):
        if key == "act":
            self.center.run(nid)
        elif key in ("default", "center"):
            self.show()

    def show(self, parent=None):
        if self.dialog is None:
            self.dialog = NoticesDialog(self.center, None)
            self.dialog.setAttribute(Qt.WA_DeleteOnClose, False)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        return self.dialog

    def stop(self):
        if self.desktop is not None:
            self.desktop.stop()
