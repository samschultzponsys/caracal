# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Right-click → Share link…: a web link on a Nextcloud/FileRun drive (a file from anywhere
else is copied there first), a link on your own Caracal share server (server/share), or a one-time
download straight from this computer."""

import os
import threading
import time

import shiboken6
from PySide6.QtCore import QDate, QDateTime, QEvent, QObject, QSettings, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
                               QPushButton, QSpinBox, QStackedWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from caracal import cloudapi, cloudfiles, directshare, features, shareserver, webaccount
from caracal.background import run_async
from caracal.explorer.cloudui import _ListDialog
from caracal.model import format_size

SERVER = "server"
DURATIONS = ((10, "10 minutes"), (60, "1 hour"), (24 * 60, "1 day"), (0, "until Caracal closes"))


def clouds(paths, locations):
    """Connected drives that can make a web link for this (one file or folder; not a folder
    the drive itself is in, which would be copied into itself)."""
    if len(paths) != 1 or not features.on("features/share_links"):
        return []
    inside = _slash(paths[0])
    return [l for l in webaccount.with_account(locations)
            if l.state == "connected" and cloudapi.supported(l)
            and not _slash(l.mount_point).startswith(inside)]


def _slash(path):
    return path.rstrip("/" + os.sep) + os.sep


def cloud_of(path, locs):
    return next((l for l in locs if l.mount_point and
                 path.startswith(_slash(l.mount_point))), None)


def available(paths, locations):
    return bool(paths) and (features.on("features/direct_share")
                            or bool(clouds(paths, locations))
                            or shareserver.load() is not None)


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
                    "" if share.active else " The link has stopped working."))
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
        self.password.setToolTip("Optional. Whoever opens the link has to type this first. Send "
                                 "it separately from the link.")
        self.password.textChanged.connect(lambda _t: self._buttons())
        form.addRow("Password (optional):", self.password)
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
                                         else "None: anyone with the link can download")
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
            if remote and loc.id != webaccount.ID and cloudfiles.status(loc, remote) == cloudfiles.UPLOADING:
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


class LimitBox(QWidget):
    """How many downloads a link allows: a number, or no limit (0)."""

    def __init__(self, limit=1):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.count = QSpinBox()
        self.count.setRange(1, 9999)
        self.count.setToolTip("After this many complete downloads the link stops working.")
        self.any = QCheckBox("No limit")
        self.any.setToolTip("The link can be used any number of times until it ends.")
        self.any.toggled.connect(lambda on: self.count.setEnabled(not on))
        row.addWidget(self.count)
        row.addWidget(self.any)
        row.addStretch(1)
        self.set(limit)

    def value(self):
        return 0 if self.any.isChecked() else self.count.value()

    def set(self, limit):
        self.any.setChecked(not limit)
        self.count.setValue(limit or 1)


def _downloads(limit, used=0):
    """", for 3 downloads", or nothing without a limit."""
    left = limit - used
    return "" if not limit else ", for %d%s download%s" % (left, " more" if used else "",
                                                           "" if left == 1 else "s")


SERVER_DURATIONS = ((1, "1 hour"), (24, "1 day"), (7 * 24, "7 days"), (30 * 24, "30 days"),
                    (0, "until a date…"))


class LinkOptions(QWidget):
    """Number of downloads, password and expiry of a link on the share server, new or existing."""

    def __init__(self, hours=24):
        super().__init__()
        self.share = None
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.limit = LimitBox()
        form.addRow("Downloads:", self.limit)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.password.setPlaceholderText("None: anyone with the link can download")
        self.password.setToolTip("Whoever opens the link has to type this first. Send it "
                                 "separately from the link.")
        form.addRow("Password (optional):", self.password)
        self.no_password = QCheckBox("Remove the password")
        self.no_password.setToolTip("Anyone with the link can open it without a password.")
        self.no_password.toggled.connect(lambda on: self.password.setEnabled(not on))
        self.no_password.setVisible(False)
        form.addRow("", self.no_password)
        row = QHBoxLayout()
        self.length = QComboBox()
        for h, label in SERVER_DURATIONS:
            self.length.addItem(label, h)
        self.length.setCurrentIndex(max(0, self.length.findData(hours)))
        self.length.setToolTip("The link stops working after this, used or not.")
        self.date = QDateEdit(QDate.currentDate().addDays(7))
        self.date.setCalendarPopup(True)
        self.date.setMinimumDate(QDate.currentDate())
        self.date.setToolTip("The last day the link works.")
        self.length.currentIndexChanged.connect(lambda _i: self._date())
        row.addWidget(self.length)
        row.addWidget(self.date)
        row.addStretch(1)
        form.addRow("Works for:", row)
        self._date()

    def _date(self):
        self.date.setVisible(self.length.currentData() == 0)

    def show_share(self, share):
        """Start from an existing link's settings (None: a new link)."""
        self.share = share
        has = bool(share and share["password"])
        self.password.clear()
        self.password.setPlaceholderText("Has a password (type a new one to change it)" if has
                                         else "None: anyone with the link can download")
        self.no_password.setChecked(False)
        self.no_password.setVisible(has)
        self.length.removeItem(self.length.findData(-1))
        if share:
            self.limit.set(share["limit"])
            self.length.insertItem(0, "until %s (as now)" % _until(share), -1)
            self.length.setCurrentIndex(0)

    def expires(self):
        kind = self.length.currentData()
        if kind == 0:               # through the end of that day
            return QDateTime(self.date.date().addDays(1), QTime(0, 0)).toSecsSinceEpoch() - 1
        return time.time() + kind * 3600

    def changes(self):
        """What differs from the existing link."""
        out = {}
        if self.limit.value() != self.share["limit"]:
            out["limit"] = self.limit.value()
        if self.no_password.isChecked():
            out["password"] = ""
        elif self.password.text():
            out["password"] = self.password.text()
        if self.length.currentData() != -1:
            out["expires"] = self.expires()
        return out


def _until(share):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(share["expires"]))


class ServerPage(QWidget):
    """A link on your own Caracal share server: works from anywhere, this computer can be off."""

    def __init__(self, paths, settings, host):
        super().__init__()
        self.paths, self.settings = paths, settings
        self.share = None
        self.pct = 0
        self.stop = threading.Event()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(_note(
            "%s is uploaded to %s. The link works from anywhere, also when this computer is off, "
            "and the copy is deleted when the link ends."
            % ("A ZIP" if directshare.download_name(paths)[1] else "The file", host)))
        try:
            hours = int(settings.value("share/hours", 24))
        except (TypeError, ValueError):
            hours = 24
        self.options = LinkOptions(hours)
        lay.addWidget(self.options)
        lay.addWidget(_note(
            "Always encrypted, on the way and on the server, with nothing to type. A password is "
            "extra: the other person has to enter it before the download starts. The file they "
            "get is a normal file that opens as usual."))
        self.link = _link_box("The link appears here and is copied")
        lay.addWidget(self.link)
        row = QHBoxLayout()
        self.copies = _copy_buttons(self._copy)
        for b in self.copies:
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        lay.addWidget(self.bar)
        self.note = _note()
        lay.addWidget(self.note)
        lay.addStretch(1)
        row = QHBoxLayout()
        self.make = _button("Create link", self._start, "Upload, make the link and copy it.")
        self.save = _button("Save changes", self._change, "Change the password, expiry or number "
                                                          "of downloads. The link stays the same.")
        self.cancel = _button("Stop upload", self._cancel, "Stop uploading; nothing is shared.")
        self.remove = _button("Remove link", self._remove,
                              "The link stops working and the server's copy is deleted.")
        self.mine = _button("My links…", self._list, "Every link on the server now, to copy or "
                                                     "remove.")
        for b in (self.make, self.save, self.cancel, self.remove, self.mine):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(lambda: self.bar.setValue(self.pct))
        self._refresh()

    def _refresh(self, busy=False):
        on = self.share is not None
        self.link.setText(self.share["url"] if on else "")
        self.link.setCursorPosition(0)
        for b in self.copies:
            b.setVisible(on)
        self.make.setVisible(not on and not busy)
        self.cancel.setVisible(busy)
        self.cancel.setEnabled(True)
        self.remove.setVisible(on)
        self.save.setVisible(on)
        self.options.setEnabled(not busy)
        self.bar.setVisible(busy)
        self.timer.start() if busy else self.timer.stop()

    def _cancel(self):
        self.stop.set()
        self.cancel.setEnabled(False)

    def _copy(self, kind):
        url = self.share["url"]
        QGuiApplication.clipboard().setText(
            url if kind == "link" else directshare.commands(
                self.share["name"], url, self.share["password"])[kind])
        self.note.setText("Copied to the clipboard. The link works until %s%s%s." % (
            _until(self.share), _downloads(self.share["limit"], self.share["downloads"]),
            ", with its password" if self.share["password"] else ""))

    def _change(self):
        share, changes = self.share, self.options.changes()
        self.save.setEnabled(False)

        def done(new, err):
            if not shiboken6.isValid(self):
                return
            self.save.setEnabled(True)
            if err:
                self.note.setText(str(err))
                return
            self.share = new
            self.options.show_share(new)
            self._refresh()
            self._copy("link")
        run_async(self, lambda: shareserver.change(share, **changes) if changes else share, done)

    def _start(self):
        o = self.options
        self.settings.setValue("share/hours", o.length.currentData())
        expires, limit, password = o.expires(), o.limit.value(), o.password.text()
        self.pct, self.stop = 0, threading.Event()
        stop = self.stop
        self.bar.setValue(0)
        self._refresh(busy=True)
        self.note.setText("Uploading…")

        def progress(pct):
            self.pct = pct

        def done(share, err):
            if not shiboken6.isValid(self):
                return
            self.share = None if err else share
            if share and not err:
                self.options.show_share(share)
            self._refresh()
            if err:
                self.note.setText(str(err))
            else:
                self._copy("link")
        run_async(self, lambda: shareserver.upload(self.paths, expires, limit, password, progress,
                                                   stop.is_set), done)

    def _remove(self):
        sid = self.share["id"]
        self.remove.setEnabled(False)

        def done(_r, err):
            if not shiboken6.isValid(self):
                return
            self.remove.setEnabled(True)
            if not err:
                self.share = None
                self.options.show_share(None)
                self.options.length.setCurrentIndex(1)
                self._refresh()
            self.note.setText(str(err) if err else "The link no longer works.")
        run_async(self, lambda: shareserver.delete(sid), done)

    def _list(self):
        ServerLinksDialog(self).exec()


class ServerLinksDialog(_ListDialog):
    headers = ("Name", "Size", "Works until", "Password", "Downloads")

    def __init__(self, parent):
        super().__init__(parent, "My links")
        self.button("Copy link", self._copy).setToolTip("Copy the selected link.")
        self.button("Change…", self._change).setToolTip(
            "Password, expiry and number of downloads of the selected link.")
        self.button("Remove", self._remove).setToolTip(
            "The selected links stop working and the server's copies are deleted.")
        self.close_button()
        self.reload()

    def reload(self):
        self.work(shareserver.shares, self._show, "Asking the server…")

    def _show(self, shares):
        self.tree.clear()
        for s in shares:
            it = QTreeWidgetItem([s["name"], format_size(s["size"]),
                                  _until(s), "yes" if s["password"] else "",
                                  "still uploading" if not s["ready"] else "%d of %d" %
                                  (s["downloads"], s["limit"]) if s["limit"]
                                  else "%d (no limit)" % s["downloads"]])
            it.setData(0, Qt.UserRole, s)
            self.tree.addTopLevelItem(it)
        self.info.setText("%d link%s. Links disappear once their downloads are used up."
                          % (len(shares), "" if len(shares) == 1 else "s"))
        for c in range(5):
            self.tree.resizeColumnToContents(c)

    def _copy(self):
        urls = [s["url"] for s in self.chosen() if s["url"]]
        if urls:
            QGuiApplication.clipboard().setText("\n".join(urls))
            self.info.setText("Copied to the clipboard.")
        elif self.chosen():
            self.info.setText("This link was made on another computer, and only that one has the "
                              "part that decrypts it.")

    def _change(self):
        sel = self.chosen()[:1]
        if not sel:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Change link — %s" % sel[0]["name"])
        lay = QVBoxLayout(dlg)
        opts = LinkOptions()
        opts.show_share(sel[0])
        lay.addWidget(opts)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_button("Save changes", dlg.accept, "The link stays the same."))
        row.addWidget(_button("Cancel", dlg.reject, "Leave the link as it is."))
        lay.addLayout(row)
        if dlg.exec():
            changes = opts.changes()
            if changes:
                self.work(lambda: shareserver.change(sel[0], **changes),
                          lambda _r: self.reload(), "Saving…")
        dlg.deleteLater()

    def _remove(self):
        ids = [s["id"] for s in self.chosen()]
        if ids:
            self.work(lambda: [shareserver.delete(i) for i in ids], lambda _r: self.reload(),
                      "Removing…")


def _copy_buttons(fn):
    return [
        _button("Copy link", lambda: fn("link"), "Copy the link to the clipboard."),
        _button("Copy Linux command", lambda: fn("linux"),
                "A curl command to paste in a terminal on a Linux computer."),
        _button("Copy Windows command", lambda: fn("windows"),
                "A command to paste in PowerShell or Command Prompt (Windows 10 or later).")]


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
        self.limit = LimitBox()
        form.addRow("Downloads:", self.limit)
        self.length = QComboBox()
        for mins, label in DURATIONS:
            self.length.addItem(label, mins)
        self.length.setCurrentIndex(max(0, self.length.findData(
            int(settings.value("share/minutes", 60) or 0))))
        self.length.setToolTip("The link stops working after this long, used or not.")
        form.addRow("Works for:", self.length)
        self.encrypt = QCheckBox("Encrypt the transfer")
        can = directshare.can_encrypt()
        self.encrypt.setChecked(can and str(settings.value("share/encrypt", True)).lower()
                                in ("true", "1"))
        self.encrypt.setVisible(can)
        self.encrypt.setToolTip("Nobody on the network can read or change the file on its way. "
                                "Off: plain HTTP, and browsers don't show a warning. You "
                                "can switch it while the link is in use.")
        self.encrypt.toggled.connect(self._encrypt)
        form.addRow("", self.encrypt)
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
        self.copies = _copy_buttons(self._copy)
        for b in self.copies:
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.note = _note()
        lay.addWidget(self.note)
        self.safety = _note()
        lay.addWidget(self.safety)
        if shareserver.load() is None:
            lay.addWidget(_note("For links that work over the internet, set up the share container "
                                "(Preferences → Sharing)."))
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
            self.limit.set(self.share.limit)
            self.encrypt.blockSignals(True)
            self.encrypt.setChecked(bool(self.share.pin))
            self.encrypt.blockSignals(False)
            self.note.setText(self._state())
        self._refresh()

    def _state(self):
        s = self.share
        return ("Shared" + (" until %s" % time.strftime("%H:%M", time.localtime(s.expires))
                            if s.expires else " until Caracal closes")
                + _downloads(s.limit, s.count) + "."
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
        self.limit.setEnabled(not on)
        self.safety.setText(
            "Encrypted on the way, with nothing to type; the other person gets a normal file. The "
            "commands check that they're really talking to this computer. A browser "
            "warns about an unknown certificate first: choose Advanced, then continue."
            if self.encrypt.isChecked() else "Not encrypted: use it on networks you trust.")
        self.length.setEnabled(not on)
        others = len([s for s in directshare.active() if s is not self.share])
        self.end_all.setVisible(others > 0)
        self.end_all.setText("Stop %d other share%s" % (others, "" if others == 1 else "s"))

    def _encrypt(self, on):
        """Works on a live link too: it changes to https/http and is copied again."""
        self.settings.setValue("share/encrypt", on)
        if self.share is None or bool(self.share.pin) == on:
            self._refresh()
            return
        directshare.set_encrypted(self.share, on)
        self._refresh()
        self._copy("link")

    def _copy(self, kind):
        url = self.link.text()
        text = url if kind == "link" else directshare.commands(
            self.share.name, url, pin=self.share.pin)[kind]
        QGuiApplication.clipboard().setText(text)
        self.note.setText("Copied to the clipboard. " + self._state())

    def _start(self):
        mins = self.length.currentData()
        self.settings.setValue("share/minutes", mins)
        try:
            self.share = directshare.start(self.paths, mins, self.limit.value(),
                                           self.encrypt.isChecked())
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
                    share.last_peer, " " + self._state() if share.active else
                    " The link has stopped working."))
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
        conf = shareserver.load()
        host = conf["url"].split("://", 1)[1] if conf else ""
        if conf:
            self.how.addItem("%s (link works anywhere)" % host, SERVER)
        if features.on("features/direct_share"):
            self.how.addItem("This computer (direct download)", None)
        row = QFormLayout()
        row.addRow("Share from:", self.how)
        lay.addLayout(row)
        self.stack = QStackedWidget()
        self.cloud = CloudPage(paths[0], locs) if locs else None
        self.direct = DirectPage(paths, self.settings) \
            if features.on("features/direct_share") else None
        self.server = ServerPage(paths, self.settings, host) if conf else None
        for page in (self.cloud, self.server, self.direct):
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
        if self.server is not None and last in ("", SERVER):
            return len(locs)
        return next((i for i, l in enumerate(locs) if l.id == last), 0)

    def _remember(self, _i):
        if self.cloud is None or self.cloud.home is None:
            loc = self.how.currentData()
            self.settings.setValue("share/how", "direct" if loc is None else loc if loc == SERVER
                                   else loc.id)

    def _changed(self, _i=0):
        loc = self.how.currentData()
        self.stack.setCurrentWidget(self.direct if loc is None else self.server
                                    if loc == SERVER else self.cloud)
        if loc is not None and loc != SERVER:
            self.cloud.use(loc)

    def reject(self):
        if self.cloud is not None:
            self.cloud.stop.set()
        if self.server is not None:
            self.server.stop.set()
        super().reject()
