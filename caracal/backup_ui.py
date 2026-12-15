# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Backups window: list of backup jobs, add/edit/remove, run now, open the backups."""

import os
import time

from PySide6.QtCore import Qt, QTime, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QTimeEdit, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from caracal import backup

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def describe(job):
    sched = job.get("schedule")
    if sched == "hourly":
        when = "Every hour"
    elif sched == "weekly":
        when = "%ss at %s" % (DAYS[int(job.get("weekday") or 0)], job.get("time", "12:00"))
    else:
        when = "Every day at %s" % job.get("time", "12:00")
    return when + ("" if job.get("enabled", True) else " (paused)")


def _path_row(text):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    edit = QLineEdit(text)
    btn = QPushButton("Browse…")
    h.addWidget(edit, 1)
    h.addWidget(btn)
    btn.clicked.connect(lambda: (lambda p: p and edit.setText(p))(
        QFileDialog.getExistingDirectory(w, "Choose a folder", edit.text() or os.path.expanduser("~"))))
    return w, edit


class JobDialog(QDialog):
    def __init__(self, parent, job):
        super().__init__(parent)
        self.job = dict(job)
        self.setWindowTitle("Backup")
        form = QFormLayout(self)
        self.name = QLineEdit(job.get("name", ""))
        form.addRow("Name:", self.name)
        w, self.source = _path_row(job.get("source", ""))
        form.addRow("Back up:", w)
        w, self.dest = _path_row(job.get("dest", ""))
        form.addRow("To:", w)
        self.mode = QComboBox()
        self.mode.addItem("Dated copies (browse any earlier day)", "snapshots")
        self.mode.addItem("One copy that matches the folder", "mirror")
        self.mode.setCurrentIndex(0 if job.get("mode") != "mirror" else 1)
        form.addRow("Keep:", self.mode)
        self.keep = QSpinBox()
        self.keep.setRange(1, 365)
        self.keep.setValue(int(job.get("keep") or 10))
        self.keep.setSuffix(" copies")
        form.addRow("How many:", self.keep)
        self.mode.currentIndexChanged.connect(
            lambda: self.keep.setEnabled(self.mode.currentData() == "snapshots"))
        self.keep.setEnabled(self.mode.currentData() == "snapshots")
        self.schedule = QComboBox()
        for key, label in (("hourly", "Every hour"), ("daily", "Every day"), ("weekly", "Every week")):
            self.schedule.addItem(label, key)
        self.schedule.setCurrentIndex(max(0, backup.SCHEDULES.index(job.get("schedule", "daily"))))
        form.addRow("When:", self.schedule)
        self.day = QComboBox()
        self.day.addItems(DAYS)
        self.day.setCurrentIndex(int(job.get("weekday") or 0))
        form.addRow("Day:", self.day)
        self.time = QTimeEdit(QTime.fromString(job.get("time", "12:00"), "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        form.addRow("Time:", self.time)
        self.schedule.currentIndexChanged.connect(self._sched)
        self._sched()
        self.enabled = QCheckBox("Run on schedule")
        self.enabled.setChecked(job.get("enabled", True))
        form.addRow("", self.enabled)
        note = QLabel("Backups run while Caracal is running (it starts in the tray at login). "
                      "A backup missed while the computer was off runs at the next chance.")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.resize(560, 0)

    def _sched(self):
        s = self.schedule.currentData()
        self.day.setEnabled(s == "weekly")
        self.time.setEnabled(s != "hourly")

    def _ok(self):
        self.job.update(name=self.name.text().strip() or os.path.basename(self.source.text().rstrip("/")),
                        source=self.source.text().strip(), dest=self.dest.text().strip(),
                        mode=self.mode.currentData(), keep=self.keep.value(),
                        schedule=self.schedule.currentData(), weekday=self.day.currentIndex(),
                        time=self.time.time().toString("HH:mm"), enabled=self.enabled.isChecked())
        try:
            backup.validate(self.job)
        except backup.BackupError as exc:
            QMessageBox.warning(self, "Backup", str(exc))
            return
        self.accept()


class BackupsDialog(QDialog):
    def __init__(self, ctl, parent=None, source=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Backups")
        lay = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Backup", "Folder", "When", "Last run"])
        self.tree.itemDoubleClicked.connect(lambda *_a: self._edit())
        lay.addWidget(self.tree)
        row = QHBoxLayout()
        for text, fn in (("Add…", self._add), ("Edit…", self._edit), ("Remove…", self._remove),
                         ("Back up now", self._run), ("Open backups", self._open)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.resize(820, 360)
        self.reload()
        if source:
            self._add(source)

    def jobs(self):
        return backup.load(self.ctl.settings)

    def reload(self):
        self.tree.clear()
        running = getattr(self.ctl, "backups_running", set())
        for j in self.jobs():
            last = ("Running…" if j["id"] in running else
                    "%s — %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(j["last_run"])),
                                 j.get("last_result", "")) if j.get("last_run") else
                    j.get("last_result") or "Not yet")
            it = QTreeWidgetItem([j["name"], j["source"], describe(j), last])
            it.setToolTip(1, "%s → %s" % (j["source"], j["dest"]))
            it.setToolTip(3, last)
            it.setData(0, Qt.UserRole, j["id"])
            self.tree.addTopLevelItem(it)
        for c in range(3):
            self.tree.resizeColumnToContents(c)

    def _current(self):
        it = self.tree.currentItem()
        jid = it.data(0, Qt.UserRole) if it else None
        return next((j for j in self.jobs() if j["id"] == jid), None)

    def _store(self, job):
        jobs = [j for j in self.jobs() if j["id"] != job["id"]] + [job]
        backup.save(self.ctl.settings, jobs)
        self.reload()

    def _add(self, source=None):
        src = source if isinstance(source, str) else ""
        dlg = JobDialog(self, backup.new_job(src, "") if src else dict(backup.new_job("", ""), name=""))
        if dlg.exec():
            self._store(dlg.job)

    def _edit(self):
        j = self._current()
        if j:
            dlg = JobDialog(self, j)
            if dlg.exec():
                self._store(dlg.job)

    def _remove(self):
        j = self._current()
        if j and QMessageBox.question(self, "Backups", "Remove the backup “%s”? Copies already "
                                      "made stay in %s." % (j["name"], j["dest"])) == QMessageBox.Yes:
            backup.save(self.ctl.settings, [x for x in self.jobs() if x["id"] != j["id"]])
            self.reload()

    def _run(self):
        j = self._current()
        if j and hasattr(self.ctl, "run_backup"):
            self.ctl.run_backup(j["id"], done_cb=lambda *_a: self.reload())
            self.reload()

    def _open(self):
        j = self._current()
        if j:
            if hasattr(self.ctl, "open_explorer") and os.path.isdir(j["dest"]):
                self.ctl.open_explorer(j["dest"])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(j["dest"]))
