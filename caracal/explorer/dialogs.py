# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Explorer dialogs: operation progress, replace/skip, properties, network location,
open with."""

import os
import stat
import time

from PySide6.QtCore import QFileInfo, QMimeDatabase, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar,
    QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from caracal import compat
from caracal import paths as pth
from caracal import user_mounts
from caracal.background import run_async
from caracal.explorer import fileops, openwith, theme
from caracal.model import format_size
from caracal.widgets import add_reveal_action

VERBS = {"copy": "Copying", "move": "Moving", "trash": "Moving to Trash", "delete": "Deleting"}


def _flag(key, default=True):
    from PySide6.QtCore import QSettings
    v = QSettings("caracal", "caracal").value(key, default)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


class OperationPanel(QWidget):
    """Progress, pause and cancel for one FileOperation. Used alone in OperationDialog and
    stacked in the Transfers window."""

    def __init__(self, op, dest_label="", parent=None):
        super().__init__(parent)
        self.op = op
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        n = len(op.sources)
        what = "%d item%s" % (n, "" if n == 1 else "s")
        self.title = "%s %s%s" % (VERBS.get(op.kind, ""), what,
                                  (" to " + dest_label) if dest_label else "")
        self.head = QLabel(self.title)
        f = self.head.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.head.setFont(f)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.detail = QLabel("Preparing…")
        self.detail.setWordWrap(True)
        lay.addWidget(self.head)
        lay.addWidget(self.bar)
        lay.addWidget(self.detail)
        row = QHBoxLayout()
        row.addStretch(1)
        self.later_btn = QPushButton("Later…")
        self.later_btn.setToolTip("Pause this and start it again at a time you choose")
        self.later_btn.clicked.connect(self.schedule)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel)
        row.addWidget(self.later_btn)
        row.addWidget(self.pause_btn)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        from caracal import features
        self.later_btn.setVisible(op.kind in ("copy", "move") and
                                  features.on("features/schedule_copies"))
        self._resume_timer = None
        self.pause_btn.setVisible(op.kind in ("copy", "move"))   # once it has a parent
        op.progress.connect(self._progress)
        op.conflict.connect(self._conflict)

    def schedule(self):
        """Later…: pause now, resume at the chosen time (today, or tomorrow if it's passed)."""
        from PySide6.QtCore import QDateTime, QTime
        from PySide6.QtWidgets import QInputDialog
        choices = ["In 1 hour", "Tonight at 22:00", "At 02:00 (overnight)"]
        pick, ok = QInputDialog.getItem(self.window(), "Start later", "Start this copy:",
                                        choices, 1, False)
        if not ok:
            return
        now = QDateTime.currentDateTime()
        if pick == choices[0]:
            when = now.addSecs(3600)
        else:
            t = QTime(22, 0) if pick == choices[1] else QTime(2, 0)
            when = QDateTime(now.date(), t)
            if when <= now:
                when = when.addDays(1)
        self.op.pause(True)
        self.pause_btn.setText("Resume")
        ms = max(1000, now.msecsTo(when))
        if self._resume_timer is not None:
            self._resume_timer.stop()
        self._resume_timer = QTimer(self)
        self._resume_timer.setSingleShot(True)
        self._resume_timer.timeout.connect(lambda: self.op.paused and self.toggle_pause())
        self._resume_timer.start(ms)
        self.waiting_until = when.toString("HH:mm")
        self.detail.setText("Starts at %s" % self.waiting_until)

    def toggle_pause(self):
        if self.op.paused and self._resume_timer is not None:
            self._resume_timer.stop()            # resumed by hand: forget the schedule
        self.op.pause(not self.op.paused)
        self.pause_btn.setText("Resume" if self.op.paused else "Pause")
        if self.op.paused:
            self.detail.setText("Paused")

    def _progress(self, p):
        state = p.get("state", "")
        if state == "waiting":
            self.head.setText(self.title + " — waiting for the drive")
            self.detail.setText("The connection dropped (%s). Caracal keeps what's already "
                                "copied and carries on when the drive answers again."
                                % (p.get("reason") or "network error"))
            return
        if state == "verifying":
            self.detail.setText("Checking that %s arrived intact…" % p["current"])
            return
        if state == "paused" and getattr(self, "waiting_until", "") and \
                self._resume_timer is not None and self._resume_timer.isActive():
            self.head.setText(self.title + " — starts at %s" % self.waiting_until)
            return
        if state == "paused":
            self.head.setText(self.title + " — paused")
            self.detail.setText("Paused · %s of %s" % (format_size(p["bytes"]),
                                                      format_size(p["total_bytes"])))
            return
        if p["total_bytes"]:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * p["bytes"] / p["total_bytes"]))
            left = (p["total_bytes"] - p["bytes"]) / p["rate"] if p["rate"] > 0 else 0
            self.detail.setText("%s · %s of %s · %s/s · about %s left" % (
                p["current"], format_size(p["bytes"]), format_size(p["total_bytes"]),
                format_size(int(p["rate"])), _duration(left)))
            self.head.setText(self.title + " — %d%% complete"
                              % (100 * p["bytes"] // max(1, p["total_bytes"])))
        elif p["total_files"]:
            self.bar.setRange(0, p["total_files"])
            self.bar.setValue(p["files"])
            self.detail.setText(p["current"])
        else:
            self.detail.setText(p["current"] or "Preparing…")

    def _conflict(self, info):
        dlg = ConflictDialog(info, self.window())
        choice, all_ = dlg.ask()
        self.op.answer(choice, all_)

    def cancel(self):
        self.op.cancel()
        self.detail.setText("Cancelling…")


class OperationDialog(QDialog):
    """Small non-modal progress window, like Explorer's copy dialog."""

    def __init__(self, op, dest_label="", parent=None):
        super().__init__(parent)
        _adopt(self, parent)
        self.op = op
        self.setWindowTitle(VERBS.get(op.kind, "Working"))
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        self.panel = OperationPanel(op, dest_label, self)
        lay.addWidget(self.panel)
        # old names, used by tests and callers
        self.head, self.bar, self.detail = self.panel.head, self.panel.bar, self.panel.detail
        op.done.connect(lambda _r: self.accept())

    def _cancel(self):
        self.panel.cancel()

    def closeEvent(self, e):
        self.op.cancel()
        super().closeEvent(e)


class TransferWindow(QWidget):
    """Background tasks: every running copy, move and delete (explorer/transfer_queue) and
    everything else in caracal.tasks."""

    _instance = None

    @classmethod
    def get(cls, parent=None):
        import shiboken6
        if cls._instance is None or not shiboken6.isValid(cls._instance):
            cls._instance = cls()
            if parent is not None:
                cls._instance.setPalette(parent.palette())
        return cls._instance

    def __init__(self):
        super().__init__(None, Qt.Window)
        from PySide6.QtWidgets import QScrollArea
        self.setWindowTitle("Background tasks")
        self.setAttribute(Qt.WA_ShowWithoutActivating)   # don't take focus from Explorer
        self.setMinimumSize(480, 200)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.summary = QLabel("")
        top.addWidget(self.summary, 1)
        self.pause_all = QPushButton("Pause all")
        self.pause_all.setToolTip("Pause every copy and move")
        self.pause_all.clicked.connect(self._pause_all)
        self.cancel_all = QPushButton("Cancel all")
        self.cancel_all.clicked.connect(self._cancel_all)
        top.addWidget(self.pause_all)
        top.addWidget(self.cancel_all)
        lay.addLayout(top)
        area = QScrollArea()
        area.setWidgetResizable(True)
        holder = QWidget()
        self.rows = QVBoxLayout(holder)
        self.rows.addStretch(1)
        area.setWidget(holder)
        lay.addWidget(area, 1)
        self.panels = []
        self.task_rows = {}
        self.asked = False            # opened by the user, not by a copy that started
        from caracal import tasks
        tasks.hub().changed.connect(self._update)
        self._update()
        self.resize(520, 340)

    def add(self, op, dest_label=""):
        panel = OperationPanel(op, dest_label)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: palette(mid);")
        panel.line = line
        at = 2 * len(self.panels)              # copies come first, the other tasks below
        self.rows.insertWidget(at, panel)
        self.rows.insertWidget(at + 1, line)
        self.panels.append(panel)
        op.done.connect(lambda _r, p=panel: self._finished(p))
        self._update()
        return panel

    def _finished(self, panel):
        if panel in self.panels:
            self.panels.remove(panel)
            self.rows.removeWidget(panel)
            self.rows.removeWidget(panel.line)
            panel.hide()
            panel.line.hide()
            panel.line.deleteLater()
            panel.deleteLater()
        self._update()
        if not self.panels and not self.asked:
            self.hide()

    def _update(self):
        from caracal import tasks
        from caracal.explorer import taskui
        taskui.sync_rows(self.task_rows, self.rows, 2 * len(self.panels))
        n = len(self.panels) + sum(t.active for t in tasks.hub().tasks if not t.panelled)
        self.summary.setText("%d task%s running" % (n, "" if n == 1 else "s") if n
                             else "Nothing is running.")
        self.pause_all.setVisible(bool(self.panels))
        self.cancel_all.setVisible(bool(self.panels))
        paused = bool(self.panels) and all(p.op.paused for p in self.panels)
        self.pause_all.setText("Resume all" if paused else "Pause all")

    def _pause_all(self):
        pause = not (self.panels and all(p.op.paused for p in self.panels))
        for p in self.panels:
            if p.op.kind in ("copy", "move") and p.op.paused != pause:
                p.toggle_pause()
        self._update()

    def _cancel_all(self):
        for p in list(self.panels):
            p.cancel()

    def closeEvent(self, e):
        # closing the window doesn't stop anything; it comes back with the next transfer
        e.ignore()
        self.asked = False
        self.hide()


def _adopt(dialog, parent):
    """Use the Explorer window's palette (its light/dark choice) for this dialog."""
    if parent is not None:
        dialog.setPalette(parent.palette())


def _duration(secs):
    secs = int(secs)
    if secs < 60:
        return "%d seconds" % max(secs, 1)
    if secs < 3600:
        return "%d minutes" % (secs // 60)
    return "%d h %d min" % (secs // 3600, (secs % 3600) // 60)


def _conflict_preview(path, edge=96):
    """A thumbnail for the conflict dialog: the freedesktop cache, else a small image read,
    else the file's icon."""
    from PySide6.QtGui import QImageReader, QPixmap
    from caracal.explorer import thumbs
    try:
        st = os.stat(path)
    except OSError:
        st = None
    if st is not None and not stat.S_ISDIR(st.st_mode):
        try:
            img = thumbs._from_cache(thumbs.cache_path(path, edge), int(st.st_mtime))
        except Exception:
            img = None
        if img is None and st.st_size < 20 * 1024 * 1024:
            r = QImageReader(path)
            if r.canRead():
                sz = r.size()
                if sz.isValid() and sz.width() > 0:
                    r.setScaledSize(sz.scaled(edge, edge, Qt.KeepAspectRatio))
                im = r.read()
                if not im.isNull():
                    img = im
        if img is not None and not img.isNull():
            return QPixmap.fromImage(img).scaled(edge, edge, Qt.KeepAspectRatio,
                                                 Qt.SmoothTransformation)
    fi = QFileInfo(path)
    icon = theme.get().icon("folder") if fi.isDir() else theme.get().file_icon(fi)
    return icon.pixmap(edge // 2, edge // 2)


class ConflictDialog(QDialog):
    """Replace / skip / keep both. With explorer/rich_conflicts on (default) the two files
    are shown side by side with a preview, size and date, and which one is newer."""

    def __init__(self, info, parent=None, rich=None):
        super().__init__(parent)
        _adopt(self, parent)
        self.setWindowTitle("Replace or Skip Files")
        self.choice = fileops.SKIP
        self.rich = _flag("explorer/rich_conflicts") if rich is None else rich
        lay = QVBoxLayout(self)
        name = info.get("name", "")
        lab = QLabel("The destination already has a file named “%s”" % name)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        subtle = theme.get().colors()["subtle"]
        has_meta = "src_size" in info
        if self.rich and info.get("src") and info.get("dst"):
            sides = QHBoxLayout()
            for title, key in (("New (from %s)" % os.path.basename(os.path.dirname(info["src"]))
                                or "/", "src"),
                               ("Existing (in %s)" % os.path.basename(os.path.dirname(info["dst"]))
                                or "/", "dst")):
                col = QVBoxLayout()
                t = QLabel("<b>%s</b>" % title)
                col.addWidget(t)
                pic = QLabel()
                pic.setFixedSize(110, 110)
                pic.setAlignment(Qt.AlignCenter)
                pic.setPixmap(_conflict_preview(info[key]))
                col.addWidget(pic)
                if has_meta:
                    size, mtime = info[key + "_size"], info[key + "_mtime"]
                    other = "dst" if key == "src" else "src"
                    notes = []
                    if mtime > info[other + "_mtime"] + 2:
                        notes.append("newer")
                    if size > info[other + "_size"]:
                        notes.append("larger")
                    if size == info[other + "_size"] and abs(mtime - info[other + "_mtime"]) <= 2:
                        notes.append("looks identical")
                    meta = QLabel("%s\n%s%s" % (
                        format_size(size), time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                        ("\n" + ", ".join(notes)) if notes else ""))
                    meta.setStyleSheet("color: %s" % subtle)
                    col.addWidget(meta)
                col.addStretch(1)
                sides.addLayout(col, 1)
            lay.addLayout(sides)
        elif has_meta:
            cmp_ = QLabel("New: %s, %s\nExisting: %s, %s" % (
                format_size(info["src_size"]), time.strftime("%Y-%m-%d %H:%M", time.localtime(info["src_mtime"])),
                format_size(info["dst_size"]), time.strftime("%Y-%m-%d %H:%M", time.localtime(info["dst_mtime"]))))
            cmp_.setStyleSheet("color: %s" % subtle)
            lay.addWidget(cmp_)
        choices = [("✓  Replace the file in the destination", fileops.REPLACE),
                   ("↷  Skip this file", fileops.SKIP),
                   ("⧉  Keep both (the new one gets a number)", fileops.KEEP_BOTH)]
        if self.rich:
            choices.append(("⟳  Replace only if the new one is newer", fileops.NEWER))
        for text, value in choices:
            b = QPushButton(text)
            b.setStyleSheet("text-align: left; padding: 8px;")
            b.clicked.connect(lambda _c=False, v=value: self._pick(v))
            lay.addWidget(b)
        self.all = QCheckBox("Do this for all conflicts")
        lay.addWidget(self.all)
        bottom = QHBoxLayout()
        if self.rich:
            skip_all = QPushButton("Skip all conflicts")
            skip_all.setFlat(True)
            skip_all.clicked.connect(lambda: (self.all.setChecked(True), self._pick(fileops.SKIP)))
            bottom.addWidget(skip_all)
        bottom.addStretch(1)
        cancel = QPushButton("Cancel the whole operation")
        cancel.setFlat(True)
        cancel.clicked.connect(lambda: self._pick(fileops.CANCEL))
        bottom.addWidget(cancel)
        lay.addLayout(bottom)

    def _pick(self, v):
        self.choice = v
        self.accept()

    def ask(self):
        if not self.exec():
            return fileops.CANCEL, False
        return self.choice, self.all.isChecked()


class PropertiesDialog(QDialog):
    def __init__(self, paths, parent=None):
        super().__init__(parent)
        _adopt(self, parent)
        self.paths = paths
        first = QFileInfo(paths[0])
        self.setWindowTitle(("%s Properties" % first.fileName()) if len(paths) == 1
                            else "%d items Properties" % len(paths))
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        gen = QWidget()
        form = QFormLayout(gen)
        icon = QLabel()
        icon.setPixmap((theme.get().icon("folder") if first.isDir()
                        else theme.get().file_icon(first)).pixmap(48, 48))
        name = QLabel(first.fileName() if len(paths) == 1 else "%d items" % len(paths))
        form.addRow(icon, name)
        mt = QMimeDatabase().mimeTypeForFile(paths[0], QMimeDatabase.MatchExtension)
        form.addRow("Type:", QLabel("File folder" if first.isDir() else (mt.comment() or mt.name())))
        form.addRow("Location:", _sel(os.path.dirname(paths[0])))
        self.size = QLabel("Calculating…")
        self.contains = QLabel("")
        form.addRow("Size:", self.size)
        form.addRow("Contains:", self.contains)
        if len(paths) == 1:
            st = os.lstat(paths[0])
            fmt = "%A, %B %d, %Y, %H:%M:%S"
            form.addRow("Modified:", QLabel(time.strftime(fmt, time.localtime(st.st_mtime))))
            form.addRow("Accessed:", QLabel(time.strftime(fmt, time.localtime(st.st_atime))))
            if hasattr(st, "st_birthtime"):
                form.addRow("Created:", QLabel(time.strftime(fmt, time.localtime(st.st_birthtime))))
        tabs.addTab(gen, "General")

        if len(paths) == 1 and not compat.WINDOWS:     # Windows uses ACLs, not mode bits
            perm = QWidget()
            grid = QGridLayout(perm)
            st = os.stat(paths[0])
            owner = compat.user_name(st.st_uid)
            group = compat.group_name(st.st_gid)
            grid.addWidget(QLabel("Owner: %s    Group: %s" % (owner, group)), 0, 0, 1, 4)
            for c, h in enumerate(("", "Read", "Write", "Run / open")):
                grid.addWidget(QLabel(h), 1, c)
            self.bits = {}
            for r, (who, shift) in enumerate((("Owner", 6), ("Group", 3), ("Everyone", 0)), 2):
                grid.addWidget(QLabel(who), r, 0)
                for c, bit in enumerate((4, 2, 1), 1):
                    cb = QCheckBox()
                    cb.setToolTip("%s can %s" % ({"Owner": "The owner (%s)" % owner,
                                                  "Group": "Members of %s" % group,
                                                  "Everyone": "Everyone"}[who],
                                                 {4: "read it", 2: "change it",
                                                  1: "run it (folders: open it)"}[bit]))
                    cb.setChecked(bool(st.st_mode & (bit << shift)))
                    cb.setEnabled(os.access(paths[0], os.W_OK) or st.st_uid == compat.getuid())
                    self.bits[(shift, bit)] = cb
                    grid.addWidget(cb, r, c)
            grid.setRowStretch(6, 1)
            tabs.addTab(perm, "Permissions")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        run_async(self, lambda: self._measure(paths), self._measured)

    @staticmethod
    def _measure(paths):
        files = dirs = size = 0
        for p in paths:
            if os.path.isdir(p) and not os.path.islink(p):
                for root, ds, fs in os.walk(p):
                    dirs += len(ds)
                    for f in fs:
                        files += 1
                        try:
                            size += os.lstat(os.path.join(root, f)).st_size
                        except OSError:
                            pass
            else:
                files += 1
                try:
                    size += os.lstat(p).st_size
                except OSError:
                    pass
        return files, dirs, size

    def _measured(self, result, error):
        if not result:
            self.size.setText("Unknown")
            return
        files, dirs, size = result
        self.size.setText("%s (%s bytes)" % (format_size(size), format(size, ",")))
        self.contains.setText("%s files, %s folders" % (format(files, ","), format(dirs, ",")))

    def _apply(self):
        if hasattr(self, "bits"):
            path = self.paths[0]
            mode = os.stat(path).st_mode
            new = stat.S_IMODE(mode)
            for (shift, bit), cb in self.bits.items():
                if cb.isChecked():
                    new |= bit << shift
                else:
                    new &= ~(bit << shift)
            if new != stat.S_IMODE(mode):
                try:
                    os.chmod(path, new)
                except OSError as exc:
                    QMessageBox.warning(self, "Properties", "Couldn't change permissions: %s"
                                        % exc.strerror)
                    return
        self.accept()


def _sel(text):
    lab = QLabel(text)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    lab.setWordWrap(True)
    return lab


class LocationDialog(QDialog):
    """Add or edit a cloud drive or an SFTP / FTP / FTPS / WebDAV location (per-user mount)."""

    def __init__(self, location=None, kind="sftp", parent=None):
        super().__init__(parent)
        _adopt(self, parent)
        spec = dict(location.spec) if location else {"type": kind}
        self.loc_id = spec.get("id")
        self.editing = location is not None
        self.setWindowTitle("Edit network location" if self.editing else "Add network location")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.kind = QComboBox()
        self._spec0 = spec
        for k, label in user_mounts.KINDS.items():
            if k == "rclone" and spec.get("type") != "rclone":
                continue      # imported remotes come from "Import rclone mounts"
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(spec.get("type", kind))))
        self.name = QLineEdit(spec.get("name", ""))
        self.host = QLineEdit(spec.get("host", ""))
        self.host.setPlaceholderText("server.example.com or 192.168.1.10")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(spec.get("port") or user_mounts.DEFAULT_PORTS.get(spec.get("type", kind), 22))
        self.path = QLineEdit(spec.get("path", ""))
        self.path.setPlaceholderText("folder on the server (empty = your home folder)")
        self.url = QLineEdit(spec.get("url", ""))
        self.url.setPlaceholderText("https://cloud.example.com/remote.php/dav/files/me/")
        self.user = QLineEdit(spec.get("user", ""))
        # cloud drive
        from caracal import cloud
        self.server = QLineEdit(spec.get("server", ""))
        self.server.setPlaceholderText("https://cloud.example.com")
        self.product = QComboBox()
        for key, preset in cloud.PRESETS.items():
            self.product.addItem(preset["label"], key)
        self.product.setCurrentIndex(max(0, self.product.findData(spec.get("product", "nextcloud"))))
        detect = QPushButton("Detect")
        detect.setToolTip("Ask the server what it is (reads its status.php)")
        detect.clicked.connect(self._detect)
        prod_row = QWidget()
        pl = QHBoxLayout(prod_row)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.product, 1)
        pl.addWidget(detect)
        self.signin_btn = QPushButton("Sign in with browser…")
        self.signin_btn.clicked.connect(self._browser_sign_in)
        self.signin_note = QLabel()
        self.signin_note.setWordWrap(True)
        sign_row = QWidget()
        sl = QVBoxLayout(sign_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.signin_btn)
        sl.addWidget(self.signin_note)
        self.server.textChanged.connect(self._suggest)
        self.product.currentIndexChanged.connect(self._update)
        self._flow_cancel = False
        # files on demand (all rclone-based kinds)
        self.vfs = QCheckBox("Files on demand: list everything, download a file when it's "
                             "opened, keep it cached")
        self.vfs.setChecked(spec.get("vfs_full", user_mounts.VFS_DEFAULTS["vfs_full"]))
        self.vfs.setToolTip("Like Windows' Files On-Demand. Any program that reads a file gets "
                            "the real file (it downloads on first read); saves upload in the "
                            "background. Off: files are read straight from the server.")
        self.cache_gb = QSpinBox()
        self.cache_gb.setRange(1, 100000)
        self.cache_gb.setSuffix(" GB")
        self.cache_gb.setValue(spec.get("cache_gb", user_mounts.VFS_DEFAULTS["cache_gb"]))
        self.cache_gb.setToolTip("When the cache is full, the least recently used files are "
                                 "removed from this computer (they stay listed and download "
                                 "again when opened).")
        self.cache_days = QSpinBox()
        self.cache_days.setRange(1, 3650)
        self.cache_days.setSuffix(" days")
        self.cache_days.setValue(spec.get("cache_days", user_mounts.VFS_DEFAULTS["cache_days"]))
        self.cache_days.setToolTip("Files not opened for this long are removed from this "
                                   "computer (they stay listed).")
        cache_row = QWidget()
        cl = QHBoxLayout(cache_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.cache_gb)
        cl.addWidget(QLabel("keep files up to"))
        cl.addWidget(self.cache_days)
        cl.addStretch(1)
        self.verify = QCheckBox("Check each upload with a checksum")
        self.verify.setChecked(spec.get("verify_uploads", True))
        self.verify.setToolTip("After a file uploads, ask the server for its checksum and compare. "
                               "Turn off only if uploads keep failing with a checksum mismatch "
                               "the server causes.")
        self.vfs.toggled.connect(cache_row.setEnabled)
        cache_row.setEnabled(self.vfs.isChecked())
        self.auth = QComboBox()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        add_reveal_action(self.password)
        if self.editing:
            self.password.setPlaceholderText("(unchanged)")
        self.key = QLineEdit(spec.get("key_file", ""))
        self.key.setPlaceholderText("default SSH key / agent")
        kb = QPushButton("Choose…")
        kb.clicked.connect(self._pick_key)
        key_row = QWidget()
        kl = QHBoxLayout(key_row)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.addWidget(self.key, 1)
        kl.addWidget(kb)
        self.mp = QLineEdit(spec.get("mount_point", ""))
        self.mp.textEdited.connect(lambda _t: setattr(self, "_mp_touched", True))
        self.reconnect = QCheckBox("Reconnect when I sign in")
        self.reconnect.setChecked(spec.get("start_at_login", True))
        self.ro = QCheckBox("Read-only")
        self.ro.setChecked(spec.get("read_only", False))
        self.bookmark = QCheckBox("Show in other file managers' sidebar (Dolphin, Files, …)")
        self.bookmark.setChecked(spec.get("bookmark", spec.get("type", kind) in ("cloud", "rclone")))
        self.rows = {}
        for label, w in (("Type:", self.kind), ("Server:", self.server),
                         ("Server type:", prod_row), ("Sign in:", sign_row),
                         ("Name:", self.name), ("Server:", self.host),
                         ("Port:", self.port), ("Address:", self.url), ("Folder:", self.path),
                         ("User name:", self.user), ("Sign in with:", self.auth),
                         ("Password:", self.password), ("SSH key:", key_row),
                         ("Local folder:", self.mp)):
            form.addRow(label, w)
            self.rows[w] = label
        from caracal.netfields import network_fields
        self.wol, self.nets, nets_row = network_fields(self, spec)
        form.addRow("Wake this server:", self.wol)
        form.addRow("Connect only on:", nets_row)
        form.addRow(self.reconnect)
        form.addRow(self.ro)
        form.addRow(self.bookmark)
        form.addRow(self.vfs)
        form.addRow("Cache:", cache_row)
        form.addRow(self.verify)
        self._prod_row, self._sign_row, self._cache_row = prod_row, sign_row, cache_row
        self.form = form
        lay.addLayout(form)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: %s" % theme.get().colors()["subtle"])
        lay.addWidget(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Save" if self.editing else "Connect")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._auth_value = spec.get("auth")
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.auth.currentIndexChanged.connect(self._update)
        self.name.textEdited.connect(lambda _t: setattr(self, "_name_touched", True))
        self.host.textChanged.connect(self._suggest)
        self._name_touched = self.editing
        self._kind_changed(initial=True)

    def _kind_changed(self, *_a, initial=False):
        k = self.kind.currentData()
        self.auth.blockSignals(True)
        self.auth.clear()
        if k == "sftp":
            self.auth.addItem("SSH key or agent (recommended)", "key")
            self.auth.addItem("Password", "password")
        elif k in ("cloud", "rclone"):
            self.auth.addItem("App password", "password")
        else:
            self.auth.addItem("Password", "password")
            self.auth.addItem("Anonymous / no password", "anonymous")
        idx = self.auth.findData(self._auth_value) if initial else 0
        self.auth.setCurrentIndex(max(0, idx))
        self.auth.blockSignals(False)
        if (not initial or not self.editing) and user_mounts.DEFAULT_PORTS.get(k):
            self.port.setValue(user_mounts.DEFAULT_PORTS[k])
        tools = user_mounts.tools_available()
        tool = user_mounts.tool_for(k)
        self.hint.setText(
            ("" if tools.get(tool) else "⚠ %s isn't installed. Install the %s package.\n"
             % (tool, "fuse-sshfs (Fedora) / sshfs (Debian)" if tool == "sshfs" else "rclone"))
            + ("SFTP also covers servers you'd reach with SCP. The server's key is trusted the "
               "first time you connect." if k == "sftp" else
               "Imported from your own rclone setup; its settings were copied as they were."
               if k == "rclone" else
               "Mounted with rclone; the password is stored obscured in a file only you can read."))
        self._update()
        if not initial and not self.editing:
            self._suggest()

    def _update(self, *_):
        k = self.kind.currentData()
        auth = self.auth.currentData()
        plain = k in ("sftp", "ftp", "ftps")
        show = {self.host: plain, self.port: plain, self.path: plain,
                self.url: k == "webdav", self.server: k == "cloud",
                self._prod_row: k == "cloud", self._sign_row: k == "cloud",
                self.auth: k not in ("cloud", "rclone"),
                self.password: auth == "password" and k != "rclone",
                self.key.parentWidget(): k == "sftp" and auth == "key",
                self.user: auth != "anonymous" and k != "rclone",
                self.vfs: k in user_mounts.RCLONE_KINDS,
                self._cache_row: k in user_mounts.RCLONE_KINDS,
                self.verify: k in user_mounts.RCLONE_KINDS}
        for w, vis in show.items():
            self.form.setRowVisible(w, vis)
        if k == "cloud":
            from caracal import cloud
            prod = self.product.currentData()
            self.signin_btn.setVisible(cloud.PRESETS[prod]["flow"])
            if not self.signin_note.property("signed"):
                self.signin_note.setText(cloud.SIGN_IN_HELP[prod])
            self.form.labelForField(self.password).setText(
                "App token:" if prod == "ocis" else "App password:")
        else:
            self.form.labelForField(self.password).setText("Password:")

    def _cloud_name(self):
        from urllib.parse import urlsplit
        from caracal import cloud
        host = urlsplit(cloud.normalize_server(self.server.text())).hostname or ""
        labels = [l for l in host.split(".") if l]
        if not host or ":" in host or all(l.isdigit() for l in labels):
            return "Cloud Drive"                  # an IP address says nothing useful
        if len(labels) < 2:
            return (labels[0].capitalize() + " Drive") if labels else ""
        main, first = labels[-2], labels[0]
        tail = first if first not in (main, "www", "cloud", "nextcloud", "owncloud", "files") \
            else "cloud"
        return "%s %s" % (main.capitalize(), tail.capitalize())

    def _suggest(self, *_):
        cloud_kind = self.kind.currentData() == "cloud"
        if not self._name_touched:
            self.name.setText(self._cloud_name() if cloud_kind else self.host.text().strip())
        if cloud_kind and not self.editing and not getattr(self, "_mp_touched", False):
            import re
            # space-free folder, e.g. /mnt/SpazcatDrive (or ~/SpazcatDrive: Preferences →
            # Network drives → Put new locations in)
            from PySide6.QtCore import QSettings
            leaf = re.sub(r"[^A-Za-z0-9]+", "", self.name.text().title()) or "CloudDrive"
            where = QSettings("caracal", "caracal").value("locations/root", "mnt")
            parent_dir = os.path.expanduser("~") if where == "home" else "/mnt"
            base = mp = os.path.join(parent_dir, leaf)
            n = 2
            while os.path.ismount(mp) or (os.path.isdir(mp) and os.listdir(mp)):
                mp = "%s%d" % (base, n)
                n += 1
            self.mp.setText(mp)
            return
        if not self.editing and not getattr(self, "_mp_touched", False):
            import re
            from PySide6.QtCore import QSettings
            leaf = (self.name.text().strip() or self.host.text().strip() or "location")
            leaf = re.sub(r"[^A-Za-z0-9._-]+", "-", leaf).strip("-.") or "location"
            where = QSettings("caracal", "caracal").value("locations/root", "mnt")
            parent_dir = os.path.expanduser("~") if where == "home" else "/mnt"
            mp = os.path.join(parent_dir, leaf)
            n = 2
            while os.path.ismount(mp) or (os.path.isdir(mp) and os.listdir(mp)):
                mp = os.path.join(parent_dir, "%s-%d" % (leaf, n))
                n += 1
            self.mp.setText(mp)

    def _pick_key(self):
        p, _ = QFileDialog.getOpenFileName(self, "SSH private key", os.path.expanduser("~/.ssh"))
        if p:
            self.key.setText(p)

    def spec(self):
        k = self.kind.currentData()
        s = {"type": k, "name": self.name.text().strip(), "user": self.user.text().strip(),
             "auth": self.auth.currentData(), "mount_point": self.mp.text().strip(),
             "start_at_login": self.reconnect.isChecked(), "read_only": self.ro.isChecked(),
             "bookmark": self.bookmark.isChecked(),
             "key_file": self.key.text().strip()}
        from caracal.netfields import network_values
        s.update(network_values(self.wol, self.nets))
        if self.loc_id:
            s["id"] = self.loc_id
        if k == "webdav":
            s["url"] = self.url.text().strip()
            s["vendor"] = self._spec0.get("vendor", "other")
        elif k == "cloud":
            s.update(server=self.server.text().strip(), product=self.product.currentData(),
                     auth="password")
            if self._spec0.get("server") == s["server"] and self._spec0.get("user") == s["user"] \
                    and self._spec0.get("product") == s["product"]:
                s["url"] = self._spec0.get("url", "")
        elif k == "rclone":
            for key in ("remote_name", "rclone_type", "path", "imported_from"):
                s[key] = self._spec0.get(key, "")
            s["auth"] = "imported"
        else:
            s.update(host=self.host.text().strip(), port=self.port.value(),
                     path=self.path.text().strip())
        if k in user_mounts.RCLONE_KINDS:
            s.update(vfs_full=self.vfs.isChecked(), cache_gb=self.cache_gb.value(),
                     cache_days=self.cache_days.value(), verify_uploads=self.verify.isChecked())
        return s

    # -- cloud drive helpers ---------------------------------------------------------------

    def _detect(self):
        from caracal import cloud
        server = self.server.text().strip()
        if not server:
            return
        self.signin_note.setText("Asking the server…")

        def done(res, err):
            if err is not None:
                self.signin_note.setText("⚠ %s" % err)
                return
            product, status = res
            if product is None:
                self.signin_note.setText("⚠ Unknown server (%s). Choose the kind yourself."
                                         % (status.get("productname") or "no product name"))
                return
            self.product.setCurrentIndex(self.product.findData(product))
            ver = status.get("versionstring") or status.get("version") or ""
            self.signin_note.setText("✓ %s %s found. %s" % (cloud.PRESETS[product]["label"], ver,
                                                          cloud.SIGN_IN_HELP[product]))
        run_async(self, lambda: cloud.detect(server), done)

    def _browser_sign_in(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from caracal import cloud
        server = self.server.text().strip()
        if not server:
            QMessageBox.information(self, self.windowTitle(), "Enter the server address first.")
            return
        self.signin_btn.setEnabled(False)
        self.signin_note.setText("Opening the sign-in page…")
        self._flow_cancel = False

        def started(flow, err):
            if err is not None:
                self.signin_btn.setEnabled(True)
                self.signin_note.setText("⚠ %s" % err)
                return
            QDesktopServices.openUrl(QUrl(flow["login"]))
            self.signin_note.setText("Approve Caracal in your browser, then come back here. "
                                     "Waiting…")
            run_async(self, lambda: cloud.login_flow_poll(
                flow, should_stop=lambda: self._flow_cancel), finished)

        def finished(res, err):
            self.signin_btn.setEnabled(True)
            if err is not None:
                self.signin_note.setText("⚠ %s" % err)
                return
            self.user.setText(res["user"])
            self.password.setText(res["password"])
            self.signin_note.setProperty("signed", True)
            self.signin_note.setText("✓ Signed in as %s. An app password for Caracal was "
                                     "created (you can revoke it in your account's security "
                                     "settings)." % res["user"])
        run_async(self, lambda: cloud.login_flow_start(server), started)

    def done(self, result):
        self._flow_cancel = True        # stop waiting for a browser sign-in
        super().done(result)

    def password_value(self):
        if self.auth.currentData() != "password":
            return None
        return self.password.text() or None

    def _accept(self):
        if not self.mp.text().strip():
            self._suggest()
        try:
            user_mounts.validate(self.spec())
        except user_mounts.LocationError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        k = self.kind.currentData()
        if k != "rclone" and self.auth.currentData() == "password" and \
                not self.password.text() and not self.editing:
            QMessageBox.warning(self, self.windowTitle(),
                                "Sign in with the browser, or enter the app password."
                                if k == "cloud" else "Enter the password.")
            return
        if k == "cloud" and self.password.text():
            # check the credentials before saving (in the background: never freeze)
            from caracal import cloud
            spec = user_mounts.validate(self.spec())
            user, pw = spec["user"], self.password.text()
            self.signin_note.setText("Checking the sign-in…")

            def checked(_ok, err):
                if err is not None:
                    QMessageBox.warning(self, self.windowTitle(), str(err))
                    self.signin_note.setText("⚠ %s" % err)
                    return
                self.accept()
            run_async(self, lambda: cloud.check_login(spec["url"], user, pw), checked)
            return
        self.accept()


class OpenWithDialog(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        _adopt(self, parent)
        self.setWindowTitle("Open with")
        self.setMinimumSize(380, 420)
        self.path = path
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("How do you want to open %s?" % os.path.basename(path)))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Search apps")
        self.filter.textChanged.connect(self._fill)
        lay.addWidget(self.filter)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.list, 1)
        self.always = QCheckBox("Always use this app for this type of file")
        lay.addWidget(self.always)
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)
        mt = QMimeDatabase().mimeTypeForFile(path)
        self.mimetype = mt.name()
        self.suggested = openwith.apps_for([mt.name()] + mt.allAncestors())
        QTimer.singleShot(0, self._fill)

    def _fill(self, *_):
        text = self.filter.text().lower()
        self.list.clear()
        seen = set()
        for group in (self.suggested, openwith.all_apps()):
            for a in group:
                if a.desktop_id in seen or (text and text not in a.name.lower()):
                    continue
                seen.add(a.desktop_id)
                item = QListWidgetItem(theme.get().icon("file") if not a.icon else _app_icon(a.icon),
                                       a.name)
                item.setData(Qt.UserRole, a)
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def chosen(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None


def _app_icon(name):
    from PySide6.QtGui import QIcon
    if os.path.isabs(name):
        return QIcon(name)
    return QIcon.fromTheme(name, theme.get().icon("file"))


class ImportRcloneDialog(QDialog):
    """Rclone mounts set up outside Caracal (systemd user services): take them over."""

    def __init__(self, mounts, parent=None):
        super().__init__(parent)
        _adopt(self, parent)
        self.setWindowTitle("Import rclone mounts")
        self.mounts = mounts
        lay = QVBoxLayout(self)
        intro = QLabel("These rclone mounts run as your own systemd services. Caracal can take "
                       "them over: it copies the remote's settings, mounts it at the same folder "
                       "with files on demand, and turns your old service off (it isn't deleted; "
                       "right-click the location → Hand back to undo).")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.rows = []
        for m in mounts:
            box = QCheckBox("%s  (%s: → %s, %s)" % (m["unit"], m["remote"], m["mount_point"],
                                                   m["section"].get("type")))
            box.setChecked(True)
            name = QLineEdit(user_mounts.nice_name(m["mount_point"]))
            name.setToolTip("Name shown in the navigation pane")
            form.addRow(box)
            form.addRow("    Name:", name)
            note = QLabel("    Cache: %d GB, %d days%s" % (
                m["cache_gb"], m["cache_days"], "" if m["vfs_full"] else
                " · files on demand will be turned on"))
            note.setStyleSheet("color: %s" % theme.get().colors()["subtle"])
            form.addRow(note)
            self.rows.append((m, box, name))
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Take over")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(560)

    def chosen(self):
        out = []
        for m, box, name in self.rows:
            if box.isChecked():
                m = dict(m, vfs_full=True)
                out.append((m, name.text().strip() or user_mounts.nice_name(m["mount_point"])))
        return out


class FolderChoiceDialog(QDialog):
    """Pick where a network location is mounted: /mnt/<Name> (recommended), another
    suggested folder, or any folder. Used by "Move to another folder…" and by merging a
    drive that is mounted twice."""

    def __init__(self, title, text, choices, parent=None, extra_buttons=()):
        """choices: [(path, label)] — the first is preselected."""
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        super().__init__(parent)
        _adopt(self, parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.group = QButtonGroup(self)
        self.radios = []
        for i, (path, label) in enumerate(choices):
            rb = QRadioButton(label)
            rb.setProperty("path", path)
            rb.setChecked(i == 0)
            self.group.addButton(rb)
            self.radios.append(rb)
            lay.addWidget(rb)
        other = QRadioButton("Another folder:")
        self.group.addButton(other)
        self.radios.append(other)
        row = QHBoxLayout()
        row.addWidget(other)
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("/mnt/MyDrive")
        self.custom.textEdited.connect(lambda _t: other.setChecked(True))
        row.addWidget(self.custom, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        lay.addLayout(row)
        note = QLabel("The folder must be new or empty. Folders in /mnt are created for you "
                      "(you'll be asked for your password once).")
        note.setWordWrap(True)
        note.setStyleSheet("color: %s" % theme.get().colors()["subtle"])
        lay.addWidget(note)
        self.result_kind = ""
        buttons = QDialogButtonBox()
        ok = buttons.addButton(QDialogButtonBox.Ok)
        ok.setText("OK")
        for label, kind in extra_buttons:
            b = buttons.addButton(label, QDialogButtonBox.ResetRole)
            b.clicked.connect(lambda _c=False, k=kind: self._finish(k))
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(lambda: self._finish("ok"))
        buttons.rejected.connect(self.reject)
        self.ok_button = ok
        lay.addWidget(buttons)

    def _browse(self):
        p = QFileDialog.getExistingDirectory(self, "Folder", "/mnt")
        if p:
            self.custom.setText(p)
            self.radios[-1].setChecked(True)

    def _finish(self, kind):
        if kind == "ok" and not self.path():
            QMessageBox.information(self, self.windowTitle(), "Enter a full folder path.")
            return
        self.result_kind = kind
        self.accept()

    def path(self):
        b = self.group.checkedButton()
        if b is self.radios[-1]:
            p = self.custom.text().strip()
            return ("/" + p.strip("/")) if pth.is_fs(p) else ""
        return b.property("path") if b is not None else ""


class HealthDialog(QDialog):
    """Drive health: drops and reconnects, response times, and a speed test."""

    def __init__(self, drive, parent=None):
        from caracal import health
        super().__init__(parent)
        _adopt(self, parent)
        self.drive = drive
        self.setWindowTitle("Drive health — %s" % drive.name)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        s = health.summary(drive.id)
        form = QFormLayout()
        state = {"connected": "Connected", "ready": "Connects when opened"}.get(
            drive.state, drive.state.capitalize())
        form.addRow("Now:", QLabel(state))
        form.addRow("Drops in the last day:", QLabel(str(s["drops_24h"])))
        form.addRow("Drops in the last week:", QLabel(str(s["drops_7d"])))
        if s["avg_ms"] is not None:
            form.addRow("Answers in:", QLabel("%.0f ms on average, %.0f ms at worst (last %d checks)"
                                             % (s["avg_ms"], s["max_ms"], s["samples"])))
        else:
            form.addRow("Answers in:", QLabel("not measured yet (checked once a minute while "
                                             "connected)"))
        self.speed = QLabel(self._speed_text(s.get("speed")))
        form.addRow("Speed:", self.speed)
        lay.addLayout(form)
        events = QListWidget()
        for t, st in reversed(s["events"][-30:]):
            events.addItem("%s   %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(t)),
                                        {"not responding": "Stopped answering"}.get(st, st.capitalize())))
        if not s["events"]:
            events.addItem("No drops recorded.")
        events.setMaximumHeight(160)
        lay.addWidget(QLabel("Recent changes:"))
        lay.addWidget(events)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.hide()
        lay.addWidget(self.bar)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.test_btn = buttons.addButton("Test speed", QDialogButtonBox.ActionRole)
        self.test_btn.setToolTip("Writes a 64 MB temporary file to the drive, reads it back and "
                                 "deletes it.")
        self.test_btn.setEnabled(drive.state == "connected" and bool(drive.mount_point))
        self.test_btn.clicked.connect(self._test)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._stop = False

    @staticmethod
    def _speed_text(sp):
        if not sp:
            return "not tested yet"
        parts = []
        if sp.get("write_mbs") is not None:
            parts.append("write %.1f MB/s" % sp["write_mbs"])
        if sp.get("read_mbs") is not None:
            parts.append("read %.1f MB/s" % sp["read_mbs"])
        when = time.strftime(" (%Y-%m-%d %H:%M)", time.localtime(sp["at"])) if sp.get("at") else ""
        return ", ".join(parts) + when

    def _test(self):
        from caracal import health
        from caracal.background import run_async as _run
        self.test_btn.setEnabled(False)
        self.bar.show()
        self.bar.setValue(0)
        self.speed.setText("Testing…")
        prog = {"v": 0}

        def progress(phase, frac):
            prog["v"] = int(50 * frac) + (50 if phase == "read" else 0)

        timer = QTimer(self)
        timer.timeout.connect(lambda: self.bar.setValue(prog["v"]))
        timer.start(200)

        def done(res, err):
            timer.stop()
            self.bar.hide()
            self.test_btn.setEnabled(True)
            if err:
                self.speed.setText("Test failed: %s" % err)
            else:
                self.speed.setText(self._speed_text(dict(res, at=time.time())))
        _run(self, lambda: health.speed_test(self.drive.mount_point, should_stop=lambda: self._stop,
                                             progress=progress, drive_id=self.drive.id), done)

    def reject(self):
        self._stop = True
        super().reject()


class FolderIconsDialog(QDialog):
    """Settings → Explorer → Folder icons: your own picture for Home, This PC, Downloads, …
    (copied into the theme folder's icons/ as <slot>.svg/.png/.ico). Without one, the
    system's icon theme is used (on Windows: Windows' own icons)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Folder icons")
        self.changed = False
        v = QVBoxLayout(self)
        intro = QLabel("These icons show in the navigation pane, on tabs and on the taskbar. "
                       "“System” means the one from your icon theme; choose a picture "
                       "(.svg, .png, .ico) to use your own instead.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.rows = {}
        for r, slot in enumerate(theme.FOLDER_SLOTS):
            pic = QLabel()
            pic.setFixedSize(36, 36)
            pic.setAlignment(Qt.AlignCenter)
            name = QLabel(theme.ICON_SLOTS.get(slot, (slot,))[0])
            src = QLabel()
            src.setObjectName("FolderIconSource")
            choose = QPushButton("Choose…")
            choose.clicked.connect(lambda _=False, s=slot: self._choose(s))
            reset = QPushButton("Use system icon")
            reset.clicked.connect(lambda _=False, s=slot: self._reset(s))
            for c, w in enumerate((pic, name, src, choose, reset)):
                grid.addWidget(w, r, c)
            self.rows[slot] = (pic, src, reset)
        v.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        v.addWidget(bb)
        self._refresh()

    def _refresh(self):
        t = theme.reload()
        for slot, (pic, src, reset) in self.rows.items():
            pic.setPixmap(t.icon(slot).pixmap(32, 32))
            own = theme.custom_icon_file(slot)
            src.setText(os.path.basename(own) if own else "System")
            src.setToolTip(own or "From the icon theme")
            reset.setEnabled(bool(own))

    def _choose(self, slot):
        path, _f = QFileDialog.getOpenFileName(
            self, "Icon for %s" % theme.ICON_SLOTS.get(slot, (slot,))[0],
            os.path.expanduser("~"), "Icons (*.svg *.png *.ico *.xpm)")
        if not path:
            return
        try:
            theme.set_custom_icon(slot, path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Folder icons", str(e))
            return
        self.changed = True
        self._refresh()

    def _reset(self, slot):
        theme.clear_custom_icon(slot)
        self.changed = True
        self._refresh()
