# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Cloud drive windows: share link, previous versions, the server's recycle bin, uploads."""

import os
import time

import shiboken6
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from caracal import cloudapi, cloudfiles
from caracal.background import run_async
from caracal.model import format_size


def _when(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "?"


class ShareLinkDialog(QDialog):
    def __init__(self, parent, loc, path):
        super().__init__(parent)
        self.loc, self.path = loc, path
        self.setWindowTitle("Share link — %s" % os.path.basename(path))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Anyone with the link can open “%s”." % os.path.basename(path)))
        form = QFormLayout()
        self.password = QLineEdit()
        self.password.setPlaceholderText("No password")
        self.password.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        form.addRow("Password:", self.password)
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
        self.edit.setVisible(os.path.isdir(path))
        form.addRow("", self.edit)
        lay.addLayout(form)
        self.link = QLineEdit()
        self.link.setReadOnly(True)
        self.link.setPlaceholderText("The link appears here and is copied")
        lay.addWidget(self.link)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.make = bb.addButton("Create link", QDialogButtonBox.ActionRole)
        self.make.clicked.connect(self._create)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(480, 0)

    def _create(self):
        pw = self.password.text()
        exp = self.date.date().toString("yyyy-MM-dd") if self.expires.isChecked() else ""
        edit = self.edit.isChecked() and self.edit.isVisible()
        self.make.setEnabled(False)
        self.note.setText("Asking the server…")

        def done(url, err):
            if not shiboken6.isValid(self):
                return
            self.make.setEnabled(True)
            if err:
                self.note.setText(str(err))
                return
            self.link.setText(url)
            QGuiApplication.clipboard().setText(url)
            self.note.setText("Copied to the clipboard.")
        run_async(self, lambda: cloudapi.Account(self.loc).share_link(self.path, pw, exp, edit),
                  done)


class _ListDialog(QDialog):
    headers = ()

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        self.info = QLabel("Asking the server…")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(list(self.headers))
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        lay.addWidget(self.tree)
        self.buttons = QHBoxLayout()
        lay.addLayout(self.buttons)
        self.resize(620, 400)

    def button(self, text, fn):
        b = QPushButton(text)
        b.clicked.connect(fn)
        self.buttons.addWidget(b)
        return b

    def close_button(self):
        self.buttons.addStretch(1)
        self.button("Close", self.reject)

    def chosen(self):
        return [i.data(0, Qt.UserRole) for i in self.tree.selectedItems()]

    def work(self, fn, done, busy="Working…"):
        self.info.setText(busy)
        self.setEnabled(False)

        def finish(res, err):
            if not shiboken6.isValid(self):
                return
            self.setEnabled(True)
            if err:
                self.info.setText(str(err))
            else:
                done(res)
        run_async(self, fn, finish)


class VersionsDialog(_ListDialog):
    headers = ("Saved", "Size")

    def __init__(self, parent, loc, path):
        super().__init__(parent, "Previous versions — %s" % os.path.basename(path))
        self.loc, self.path = loc, path
        self.restore_btn = self.button("Restore", self._restore)
        self.button("Save a copy…", self._save_copy)
        self.close_button()
        self.reload()

    def reload(self):
        self.work(lambda: cloudapi.Account(self.loc).versions(self.path), self._show,
                  "Asking the server…")

    def _show(self, versions):
        self.tree.clear()
        for v in versions:
            it = QTreeWidgetItem([_when(v["modified"]), format_size(v["size"])])
            it.setData(0, Qt.UserRole, v)
            self.tree.addTopLevelItem(it)
        self.info.setText("%d earlier version%s on the server. Restoring keeps the current one "
                          "as a version too." % (len(versions), "" if len(versions) == 1 else "s")
                          if versions else "The server has no earlier versions of this file.")
        self.tree.resizeColumnToContents(0)

    def _restore(self):
        sel = self.chosen()[:1]
        if not sel:
            return
        acc = []

        def go():
            a = cloudapi.Account(self.loc)
            a.restore_version(sel[0])
            cloudapi.refresh(self.loc, self.path)
            acc.append(True)
        self.work(go, lambda _r: (self.info.setText("Restored the version from %s."
                                                    % _when(sel[0]["modified"])),
                                  self.reload()), "Restoring…")

    def _save_copy(self):
        sel = self.chosen()[:1]
        if not sel:
            return
        base, ext = os.path.splitext(os.path.basename(self.path))
        stamp = time.strftime("%Y-%m-%d %H%M", time.localtime(sel[0]["modified"]))
        dest, _ = QFileDialog.getSaveFileName(self, "Save a copy", os.path.join(
            os.path.expanduser("~"), "%s (%s)%s" % (base, stamp, ext)))
        if dest:
            self.work(lambda: cloudapi.Account(self.loc).download(sel[0]["href"], dest),
                      lambda _r: self.info.setText("Saved to %s." % dest), "Downloading…")


class TrashDialog(_ListDialog):
    headers = ("Name", "Was in", "Deleted", "Size")

    def __init__(self, parent, loc):
        super().__init__(parent, "Recycle bin on the server — %s" % loc.name)
        self.loc = loc
        self.button("Restore", self._restore)
        self.button("Delete forever…", self._delete)
        self.close_button()
        self.reload()

    def reload(self):
        self.work(lambda: cloudapi.Account(self.loc).trash(), self._show, "Asking the server…")

    def _show(self, items):
        self.tree.clear()
        for t in items:
            it = QTreeWidgetItem([t["name"] + ("/" if t["dir"] else ""),
                                  os.path.dirname(t["where"]) or "/", _when(t["deleted"]),
                                  "" if t["dir"] else format_size(t["size"])])
            it.setData(0, Qt.UserRole, t)
            self.tree.addTopLevelItem(it)
        self.info.setText("%d item%s deleted on any of your devices or the website."
                          % (len(items), "" if len(items) == 1 else "s")
                          if items else "The server's recycle bin is empty.")
        for c in range(3):
            self.tree.resizeColumnToContents(c)

    def _restore(self):
        sel = self.chosen()
        if not sel:
            return

        def go():
            a = cloudapi.Account(self.loc)
            for t in sel:
                a.restore_trash(t)
                cloudapi.refresh(self.loc, os.path.join(self.loc.mount_point, t["where"]))
        self.work(go, lambda _r: self.reload(), "Restoring…")

    def _delete(self):
        sel = self.chosen()
        if not sel or QMessageBox.question(
                self, self.windowTitle(), "Delete %d item%s forever? This can't be undone."
                % (len(sel), "" if len(sel) == 1 else "s")) != QMessageBox.Yes:
            return

        def go():
            a = cloudapi.Account(self.loc)
            for t in sel:
                a.delete_trash(t)
        self.work(go, lambda _r: self.reload(), "Deleting…")


class UploadsDialog(_ListDialog):
    headers = ("File", "Size", "Drive", "Problem")

    def __init__(self, parent, locs, paused_fn=None, resume_fn=None):
        super().__init__(parent, "Uploads")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QAbstractItemView, QHeaderView
        self.locs = locs
        self.paused_fn = paused_fn or (lambda: False)
        self.resume_fn = resume_fn
        self.settings = QSettings("caracal", "caracal")
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setWordWrap(True)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        hdr.setSectionResizeMode(QHeaderView.Interactive)
        self.tree.itemSelectionChanged.connect(self._show_details)
        # the full error and what to do about it, for the selected (or first) problem
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.RichText)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.details.setStyleSheet("padding: 6px; border: 1px solid palette(mid); "
                                   "border-radius: 4px;")
        self.details.hide()
        self.layout().insertWidget(2, self.details)
        self.resume = self.button("Resume uploads now", self._resume)
        self.retry = self.button("Retry now", self._retry)
        self.retry.setVisible(False)
        self.delete = self.button("Delete from the drive (don't upload)", self._delete)
        self.delete.setToolTip("Removes the selected files from this drive, so they stop "
                               "trying to upload. Use it for files you don't need on the "
                               "server, like another sync app's database.")
        self.delete.setEnabled(False)
        self.close_button()
        self._rows = []
        self._fit_screen()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.reload)
        self.timer.start(3000)
        self._busy = False
        self._sized = False
        self.reload()

    def _fit_screen(self):
        """Big enough to read the errors: the size you left it at, else most of the screen."""
        geo = self.settings.value("uploads/geometry")
        if geo is not None and self.restoreGeometry(geo):
            return
        scr = (self.parent().screen() if self.parent() is not None else None) or \
            QGuiApplication.primaryScreen()
        if scr is None:
            return
        a = scr.availableGeometry()
        self.resize(max(620, min(int(a.width() * 0.85), 1600)),
                    max(400, min(int(a.height() * 0.7), 900)))

    def done(self, r):
        self.settings.setValue("uploads/geometry", self.saveGeometry())
        self.timer.stop()
        super().done(r)

    def reload(self):
        if self._busy:
            return
        self._busy = True

        def gather():
            from caracal import user_mounts
            out = []
            for l_ in self.locs:
                ups = cloudfiles.uploads(l_)
                fails = user_mounts.upload_failures(l_) if ups else {}
                for path, size in ups:
                    f = fails.get(os.path.relpath(path, l_.mount_point))
                    problem = "Try #%d: %s" % (f["tries"], f["why"]) if f else ""
                    out.append((path, size, l_.name, problem))
            # another sync app's files: is a program here using them, or are they leftovers?
            synced = [r[0] for r in out if cloudfiles.sync_app_of(r[0])]
            self._users = cloudfiles.who_uses(synced) if synced else {}
            return out

        run_async(self, gather, self._fill)

    def _fill(self, rows, err):
        self._busy = False
        if not shiboken6.isValid(self) or err:
            return
        rows = rows or []
        selected = set(self.chosen())
        self._rows = rows
        self.tree.blockSignals(True)
        self.tree.clear()
        for path, size, name, problem in rows:
            it = QTreeWidgetItem([path, format_size(size), name, problem])
            it.setData(0, Qt.UserRole, path)
            it.setToolTip(0, path)
            it.setToolTip(3, problem)
            self.tree.addTopLevelItem(it)
            it.setSelected(path in selected)
        self.tree.blockSignals(False)
        self.retry.setVisible(any(r[3] for r in rows))
        paused = self.paused_fn()
        self.resume.setVisible(bool(paused and self.resume_fn))
        self.info.setText(("Uploads are paused because this connection is metered. "
                           if paused else "") +
                          ("%d file%s waiting to upload." % (len(rows), "" if len(rows) == 1 else "s")
                           if rows else "Everything is uploaded."))
        if not self._sized and rows:
            self._sized = True
            self.tree.resizeColumnToContents(0)
            for c in (1, 2):
                self.tree.resizeColumnToContents(c)
            w = self.tree.viewport().width()
            if self.tree.columnWidth(0) > w * 0.45:
                self.tree.setColumnWidth(0, int(w * 0.45))
        self._show_details()

    def _show_details(self):
        import html
        picked = set(self.chosen())
        self.delete.setEnabled(bool(picked))
        rows = [r for r in self._rows if r[0] in picked] or [r for r in self._rows if r[3]][:1]
        if not rows:
            self.details.hide()
            return
        path, _size, _name, problem = rows[0]
        users = getattr(self, "_users", None)
        advice = cloudfiles.upload_advice(path, problem,
                                          None if users is None else users.get(path, []))
        same = [r for r in self._rows if cloudfiles.sync_app_of(r[0])]
        parts = ["<b>%s</b>" % html.escape(path)]
        if problem:
            parts.append(html.escape(problem))
        if advice:
            parts.append("<b>What to do:</b> " + html.escape(advice))
        if cloudfiles.sync_app_of(path) and len(same) > 1 and not picked:
            parts.append("<i>%d files here come from that app; select them all with "
                         "Ctrl+A.</i>" % len(same))
        self.details.setText("<br>".join(parts))
        self.details.show()

    def _delete(self):
        paths = self.chosen()
        if not paths:
            return
        if QMessageBox.question(
                self, "Delete from the drive",
                "Delete %s from this drive? %s won't be uploaded, and if an older copy is on "
                "the server it stays there.\n\n%s" % (
                    "these %d files" % len(paths) if len(paths) > 1 else "this file",
                    "They" if len(paths) > 1 else "It",
                    "\n".join(paths[:10]) + ("\n…" if len(paths) > 10 else ""))) \
                != QMessageBox.Yes:
            return

        def work():
            failed = []
            for p in paths:
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    failed.append("%s: %s" % (os.path.basename(p), exc.strerror or exc))
            return failed

        def done(failed, err):
            if not shiboken6.isValid(self):
                return
            if failed or err:
                QMessageBox.warning(self, "Delete from the drive",
                                    "Couldn't delete:\n" + "\n".join(failed or [str(err)]))
            self.reload()
        run_async(self, work, done)

    def _retry(self):
        from caracal import user_mounts
        locs = list(self.locs)
        run_async(self, lambda: [user_mounts.retry_uploads_now(l_.id) for l_ in locs],
                  lambda *_a: self.reload())

    def _resume(self):
        if self.resume_fn:
            self.resume_fn()
        self.reload()


class PrivateFolderDialog(QDialog):
    """Add an encrypted private folder to a cloud drive."""

    def __init__(self, parent, base):
        super().__init__(parent)
        from caracal import private
        self.base = base
        self.setWindowTitle("Private folder on %s" % base.name)
        lay = QVBoxLayout(self)
        intro = QLabel("Files you put in a private folder are encrypted on this computer before "
                       "they upload. The server (and anyone who can see it) gets only scrambled "
                       "names and contents.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.name = QLineEdit("%s Private" % base.name)
        self.folder = QLineEdit("Private")
        self.folder.setToolTip("The folder on the server that holds the encrypted files")
        self.mp = QLineEdit(private.default_mount_point(base, self.name.text()))
        self.name.textEdited.connect(lambda t: self.mp.setText(private.default_mount_point(base, t)))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        form.addRow("Name:", self.name)
        form.addRow("Folder on the server:", self.folder)
        form.addRow("Local folder:", self.mp)
        form.addRow("Password:", self.pw)
        form.addRow("Again:", self.pw2)
        lay.addLayout(form)
        self.ack = QCheckBox("I've stored this password somewhere safe. Without it the files "
                            "can't be opened — not even by the server's owner.")
        lay.addWidget(self.ack)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = bb.addButton("Create", QDialogButtonBox.AcceptRole)
        self.ok.setEnabled(False)
        self.ack.toggled.connect(self.ok.setEnabled)
        bb.accepted.connect(self._create)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(520, 0)
        self.created = None

    def _create(self):
        from caracal import private
        if self.pw.text() != self.pw2.text():
            self.note.setText("The passwords don't match.")
            return
        if len(self.pw.text()) < private.MIN_PASSWORD:
            self.note.setText("Use a password of at least %d characters." % private.MIN_PASSWORD)
            return
        args = (self.base, self.name.text().strip(), self.folder.text(), self.pw.text(),
                self.mp.text().strip())
        self.setEnabled(False)
        self.note.setText("Creating…")

        def done(loc, err):
            if not shiboken6.isValid(self):
                return
            self.setEnabled(True)
            if err:
                self.note.setText(str(err))
                return
            self.created = loc
            self.accept()
        run_async(self, lambda: private.create(*args), done)
