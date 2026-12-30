# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Right-click → Share link…: a web link on a Nextcloud/FileRun drive (a file from anywhere
else is copied there first), or a one-time download straight from this computer."""

import os
import threading
import time

import shiboken6
from PySide6.QtCore import QDate, QEvent, QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from caracal import cloudapi, cloudfiles, directshare, features
from caracal.background import run_async

DURATIONS = ((10, "10 minutes"), (60, "1 hour"), (24 * 60, "1 day"), (0, "until Caracal closes"))


def clouds(paths, locations):
    """Connected drives that can make a web link for this (one file or folder; not a folder
    the drive itself is in, which would be copied into itself)."""
    if len(paths) != 1 or not features.on("features/share_links"):
        return []
    inside = paths[0].rstrip("/") + "/"
    return [l for l in locations if l.state == "connected" and cloudapi.supported(l)
            and not (l.mount_point.rstrip("/") + "/").startswith(inside)]


def cloud_of(path, locs):
    return next((l for l in locs if l.mount_point and
                 path.startswith(l.mount_point.rstrip("/") + "/")), None)


def available(paths, locations):
    return bool(paths) and (features.on("features/direct_share")
                            or bool(clouds(paths, locations)))


class _Relay(QObject):
    """Direct-share news from the server's threads, on the UI thread."""
    event = Signal(object, str)


_relay = None


def relay(notify=None):
    """The one relay; `notify` (the controller's) also announces downloads."""
    global _relay
    if _relay is None:
        _relay = _Relay()
        directshare.listeners.append(_relay.event.emit)
    if notify is not None and not getattr(_relay, "announcing", False):
        _relay.announcing = True

        def tell(share, event):
            if event == "done":
                notify("%s was downloaded by %s.%s" % (
                    share.name, share.last_peer,
                    " The one-time link has stopped working." if share.once else ""))
            elif event == "failed":
                notify("Sending %s to %s was interrupted (%s).%s" % (
                    share.name, share.last_peer, share.error,
                    " The link still works." if share.active else ""), True)
        _relay.tell = tell
        _relay.event.connect(tell, Qt.QueuedConnection)
    return _relay


def local_addresses():
    from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
    found = []
    for dev in QNetworkInterface.allInterfaces():
        flags = dev.flags()
        if not flags & QNetworkInterface.IsUp or not flags & QNetworkInterface.IsRunning:
            continue
        for e in dev.addressEntries():
            if e.ip().protocol() == QAbstractSocket.IPv4Protocol:
                found.append((dev.humanReadableName(), e.ip().toString()))
    return directshare.rank_addresses(found, directshare.default_address())


def _link_box(placeholder):
    box = QLineEdit()
    box.setReadOnly(True)
    box.setPlaceholderText(placeholder)
    return box


def _button(text, fn, tip):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(lambda _c=False: fn())
    b.setToolTip(tip)
    return b


def _note(text=""):
    lab = QLabel(text)
    lab.setWordWrap(True)
    return lab


class CloudPage(QWidget):
    """A web link on one drive. Shows the link the item has already, if any."""

    def __init__(self, path, locs):
        super().__init__()
        self.path = path
        self.home = cloud_of(path, locs)      # the drive the item is on, or None
        self.loc = self.home
        self.remote = path if self.home else ""     # the shared item on the drive, once known
        self.current = None                   # its link, as the server last described it
        self.pct = 0
        self.stop = threading.Event()         # set: give up the upload
        self._ticket = 0
        is_dir = os.path.isdir(path)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.head = _note()
        lay.addWidget(self.head)
        form = QFormLayout()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.password.textChanged.connect(lambda _t: self._buttons())
        form.addRow("Password:", self.password)
        self.no_password = QCheckBox("Remove the password")
        self.no_password.setToolTip("Anyone with the link can open it without a password.")
        self.no_password.toggled.connect(lambda on: self.password.setEnabled(not on))
        form.addRow("", self.no_password)
        row = QHBoxLayout()
        self.expires = QCheckBox("Expires on")
        self.date = QDateEdit(QDate.currentDate().addDays(7))
        self.date.setCalendarPopup(True)
        self.date.setMinimumDate(QDate.currentDate().addDays(1))
        self.date.setEnabled(False)
        self.date.setToolTip("The last day the link works.")
        self.expires.toggled.connect(self.date.setEnabled)
        row.addWidget(self.expires)
        row.addWidget(self.date)
        row.addStretch(1)
        form.addRow("", row)
        self.edit = QCheckBox("Allow changes (upload, edit, delete)")
        self.edit.setVisible(is_dir)
        self.is_dir = is_dir
        form.addRow("", self.edit)
        lay.addLayout(form)
        self.link = _link_box("The link appears here and is copied")
        lay.addWidget(self.link)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        lay.addWidget(self.bar)
        self.note = _note()
        lay.addWidget(self.note)
        lay.addStretch(1)
        row = QHBoxLayout()
        self.make = _button("Create link", self._create, "Make the link and copy it.")
        self.copy = _button("Copy link", self._copy, "Copy the link to the clipboard.")
        self.remove = _button("Remove link", self._remove,
                              "The link stops working. The file stays where it is.")
        self.cancel = _button("Stop upload", self._cancel, "Stop copying the file to the drive.")
        for b in (self.make, self.copy, self.remove, self.cancel):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(lambda: self.bar.setValue(self.pct))
        self.cancel.setVisible(False)
        self._show(None)

    def use(self, loc):
        """Switch to a drive (from the dialog's list)."""
        self._ticket += 1
        self.stop.set()                       # an upload to the drive chosen before
        self._idle()
        self._busy(False)
        self.loc = loc
        name = os.path.basename(self.path)
        self._show(None)
        self.note.setText("")
        if self.home is loc:
            self.remote = self.path
            self.head.setText("Anyone with the link can open “%s”." % name)
            self._look()
        else:
            self.remote = ""
            self.head.setText("“%s” isn't on %s, so a copy goes to its “%s” folder first. Anyone "
                              "with the link can open that copy; delete it there when you're "
                              "done." % (name, loc.name, cloudapi.COPIES))

    def _run(self, fn, done):
        """fn in a thread; answers for a drive that's no longer chosen are dropped."""
        self._ticket += 1
        ticket = self._ticket
        self._busy(True)

        def finish(res, err):
            if shiboken6.isValid(self) and ticket == self._ticket:
                self._busy(False)
                done(res, err)
        run_async(self, fn, finish)

    def _busy(self, on):
        for w in (self.make, self.copy, self.remove, self.password, self.no_password,
                  self.expires, self.edit):
            w.setEnabled(not on)
        self.date.setEnabled(not on and self.expires.isChecked())
        self.password.setEnabled(not on and not self.no_password.isChecked())

    def _idle(self):
        self.timer.stop()
        self.bar.setVisible(False)
        self.cancel.setVisible(False)

    def _look(self):
        loc, path = self.loc, self.remote
        self.note.setText("Asking the server…")

        def done(link, err):
            self._show(link)
            self.note.setText("Couldn't check for an existing link: %s" % err if err else
                              "This already has a link." if link else "")
        self._run(lambda: cloudapi.Account(loc).find_link(path), done)

    def _show(self, link):
        self.current = link
        self.link.setText(link["url"] if link else "")
        self.link.setCursorPosition(0)
        self.password.clear()
        self.no_password.setChecked(False)
        has = bool(link and link["password"])
        self.no_password.setVisible(has)
        self.password.setPlaceholderText("Has a password (type a new one to change it)" if has
                                         else "No password")
        exp = QDate.fromString(link["expires"], "yyyy-MM-dd") if link else QDate()
        self.expires.setChecked(exp.isValid())
        if exp.isValid():
            # a link that ends today or has ended keeps its own date until it's changed
            self.date.setMinimumDate(min(exp, QDate.currentDate().addDays(1)))
            self.date.setDate(exp)
        self.edit.setChecked(bool(link and link["edit"]))
        self._buttons()

    def _buttons(self):
        self.make.setText("Save changes" if self.current else "Create link")
        self.copy.setVisible(self.current is not None)
        self.remove.setVisible(self.current is not None)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.link.text())
        self.note.setText("Copied to the clipboard.")

    def _cancel(self):
        self.stop.set()
        self.cancel.setEnabled(False)

    def _create(self):
        loc, path, remote, was = self.loc, self.path, self.remote, self.current
        pw = self.password.text() if not self.no_password.isChecked() else ""
        drop_pw = self.no_password.isChecked()
        exp = self.date.date().toString("yyyy-MM-dd") if self.expires.isChecked() else ""
        edit = self.edit.isChecked() if self.is_dir else None
        self.stop, self.pct = threading.Event(), 0
        stop = self.stop
        uploading = not remote
        if uploading:
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
            self.bar.setVisible(True)
            self.cancel.setEnabled(True)
            self.cancel.setVisible(True)
            self.timer.start()
        self.note.setText("Copying to %s…" % loc.name if uploading else "Asking the server…")

        def progress(pct):
            self.pct = pct

        def work():
            acc = cloudapi.Account(loc)
            if remote and cloudfiles.status(loc, remote) == cloudfiles.UPLOADING:
                raise cloudapi.ApiError("This file is still uploading to %s. Try again when it "
                                        "has finished." % loc.name)
            where = remote or acc.upload_copy(path, progress, stop.is_set)
            link = acc.find_link(where)
            if link is None:
                return where, acc.create_link(where, pw, exp, bool(edit))
            # Only what was asked for: a link that turned up just now keeps settings that
            # couldn't be seen here
            change = {}
            if pw or drop_pw:
                change["password"] = pw
            if exp != link["expires"] and (exp or was):
                change["expire"] = exp
            if edit is not None and edit != link["edit"] and (edit or was):
                change["can_edit"] = edit
            return where, acc.update_link(where, link, **change)

        def done(res, err):
            self._idle()
            if err:
                self.note.setText(str(err))
                return
            self.remote, link = res
            self._show(link)
            QGuiApplication.clipboard().setText(link["url"])
            extra = [t for t in ("needs its password" if link["password"] else "",
                                 "works until %s" % link["expires"] if link["expires"] else "")
                     if t]
            self.note.setText("Copied to the clipboard." + (
                " The link %s." % " and ".join(extra) if extra else ""))
        self._run(work, done)

    def _remove(self):
        if QMessageBox.question(self, "Share link", "Remove this link? Anyone you sent it to can "
                                "no longer open it.") != QMessageBox.Yes:
            return
        loc, link = self.loc, self.current

        def done(_r, err):
            if err:
                self.note.setText(str(err))
                return
            self._show(None)
            self.note.setText("The link no longer works.")
        self._run(lambda: cloudapi.Account(loc).delete_link(link), done)


class DirectPage(QWidget):
    """A download straight from this computer; keeps going after the window closes."""

    def __init__(self, paths, settings):
        super().__init__()
        self.paths, self.settings = paths, settings
        self.share = directshare.find(paths)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(_note(
            "Opening the link on the other computer downloads %s straight from this one. Nothing "
            "to install there. It works for computers that can reach this one: the same network, "
            "or a VPN such as Tailscale. Keep Caracal running until it's done."
            % ("a ZIP" if len(paths) > 1 or os.path.isdir(paths[0]) else "the file")))
        form = QFormLayout()
        self.once = QCheckBox("One download, then the link stops working")
        self.once.setChecked(True)
        self.once.setToolTip("Off: the link can be used any number of times until it ends.")
        form.addRow("", self.once)
        self.length = QComboBox()
        for mins, label in DURATIONS:
            self.length.addItem(label, mins)
        self.length.setCurrentIndex(max(0, self.length.findData(
            int(settings.value("share/minutes", 60) or 0))))
        self.length.setToolTip("The link stops working after this long, used or not.")
        form.addRow("Works for:", self.length)
        self.address = QComboBox()
        for addr, label in local_addresses():
            self.address.addItem("%s (%s)" % (addr, label), addr)
        self.address.setToolTip("Which of this computer's addresses goes in the link. Pick the "
                                "one on the network the other computer is on.")
        self.address.currentIndexChanged.connect(lambda _i: self._refresh())
        form.addRow("Address:", self.address)
        lay.addLayout(form)
        self.link = _link_box("The link appears here and is copied")
        lay.addWidget(self.link)
        row = QHBoxLayout()
        self.copies = [
            _button("Copy link", lambda: self._copy("link"), "Copy the link to the clipboard."),
            _button("Copy Linux command", lambda: self._copy("linux"),
                    "A curl command to paste in a terminal on a Linux computer."),
            _button("Copy Windows command", lambda: self._copy("windows"),
                    "A command to paste in PowerShell or Command Prompt (Windows 10 or later).")]
        for b in self.copies:
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.note = _note()
        lay.addWidget(self.note)
        lay.addWidget(_note("Not encrypted: use it on networks you trust."))
        lay.addStretch(1)
        row = QHBoxLayout()
        self.make = _button("Create link", self._start, "Start sharing and copy the link.")
        self.end = _button("Stop sharing", self._stop, "The link stops working now.")
        self.end_all = _button("", self._stop_all, "Ends every other direct share too.")
        for b in (self.make, self.end, self.end_all):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        relay().event.connect(self._event, Qt.QueuedConnection)
        if self.share is not None:
            self.once.setChecked(self.share.once)
            self.note.setText(self._state())
        self._refresh()

    def _state(self):
        s = self.share
        return ("Shared" + (" until %s" % time.strftime("%H:%M", time.localtime(s.expires))
                            if s.expires else " until Caracal closes")
                + (", for one download." if s.once else ".")
                + " If the other computer can't open it, this computer's firewall has to allow "
                  "TCP port %d." % s.port)

    def _refresh(self):
        on = self.share is not None
        self.link.setText(self.share.url(self.address.currentData() or "localhost") if on else "")
        for b in self.copies:
            b.setVisible(on)
        self.make.setVisible(not on)
        self.make.setEnabled(self.address.count() > 0)
        if not self.address.count():
            self.note.setText("This computer isn't connected to a network.")
        self.end.setVisible(on)
        self.once.setEnabled(not on)
        self.length.setEnabled(not on)
        others = len([s for s in directshare.active() if s is not self.share])
        self.end_all.setVisible(others > 0)
        self.end_all.setText("Stop %d other share%s" % (others, "" if others == 1 else "s"))

    def _copy(self, kind):
        url = self.link.text()
        text = url if kind == "link" else directshare.commands(self.share, url)[kind]
        QGuiApplication.clipboard().setText(text)
        self.note.setText("Copied to the clipboard. " + self._state())

    def _start(self):
        mins = self.length.currentData()
        self.settings.setValue("share/minutes", mins)
        try:
            self.share = directshare.start(self.paths, mins, self.once.isChecked())
        except directshare.ShareError as exc:
            self.note.setText(str(exc))
            return
        self._refresh()
        self._copy("link")

    def _stop(self):
        directshare.stop(self.share)

    def _stop_all(self):
        for s in directshare.active():
            if s is not self.share:
                directshare.stop(s)
        self._refresh()

    def _event(self, share, event):
        if not shiboken6.isValid(self):
            return
        if share is self.share:
            if event == "failed":
                self.note.setText("The download by %s was interrupted (%s). %s" % (
                    share.last_peer, share.error, self._state()))
            elif event == "done":
                self.note.setText("Downloaded by %s.%s" % (
                    share.last_peer, " The link has stopped working." if share.once else ""))
            else:
                self.note.setText("The link has stopped working.")
            if not share.active:
                self.share = None
        self._refresh()


class ShareLinkDialog(QDialog):
    def __init__(self, parent, paths, locations=(), notify=None, settings=None):
        super().__init__(parent)
        self.settings = settings if settings is not None else QSettings("caracal", "caracal")
        what = os.path.basename(paths[0]) if len(paths) == 1 else "%d items" % len(paths)
        self.setWindowTitle("Share link — %s" % what)
        relay(notify)
        lay = QVBoxLayout(self)
        locs = clouds(paths, locations)
        self.how = QComboBox()
        self.how.setToolTip("A web link on one of your cloud drives works from anywhere. This "
                            "computer: the other computer downloads it straight from here.")
        for l in locs:
            self.how.addItem("%s (web link)" % l.name, l)
        if features.on("features/direct_share"):
            self.how.addItem("This computer (direct download)", None)
        row = QFormLayout()
        row.addRow("Share from:", self.how)
        lay.addLayout(row)
        self.stack = QStackedWidget()
        self.cloud = CloudPage(paths[0], locs) if locs else None
        self.direct = DirectPage(paths, self.settings) \
            if features.on("features/direct_share") else None
        for page in (self.cloud, self.direct):
            if page is not None:
                self.stack.addWidget(page)
        lay.addWidget(self.stack)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_button("Close", self.reject, "Close this window. A direct share keeps "
                                                    "running."))
        lay.addLayout(row)
        self.how.setCurrentIndex(self._first(locs))
        self.how.currentIndexChanged.connect(self._changed)
        self.how.activated.connect(self._remember)
        self._changed()
        self.resize(560, 0)

    def event(self, ev):
        """Grow when a longer message or more buttons need the room."""
        res = super().event(ev)
        if ev.type() in (QEvent.LayoutRequest, QEvent.Show) and self.layout() is not None:
            need = self.layout().totalHeightForWidth(self.width())
            if need > self.height():
                self.resize(self.width(), need)
        return res

    def _first(self, locs):
        """An item on a cloud drive starts there, others where the last one was shared."""
        home = self.cloud.home if self.cloud else None
        if home is not None:
            return locs.index(home)
        last = str(self.settings.value("share/how", "") or "")
        if last == "direct" or (self.direct and self.direct.share):
            return self.how.count() - 1
        return next((i for i, l in enumerate(locs) if l.id == last), 0)

    def _remember(self, _i):
        if self.cloud is None or self.cloud.home is None:
            loc = self.how.currentData()
            self.settings.setValue("share/how", loc.id if loc is not None else "direct")

    def _changed(self, _i=0):
        loc = self.how.currentData()
        self.stack.setCurrentWidget(self.direct if loc is None else self.cloud)
        if loc is not None:
            self.cloud.use(loc)

    def reject(self):
        if self.cloud is not None:
            self.cloud.stop.set()
        super().reject()
