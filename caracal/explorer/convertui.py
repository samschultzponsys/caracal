# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Right-click → Convert to: the menu, the options dialog and the progress window.

The work itself is in caracal.convert. Several pictures or songs convert at once (up to four,
half the processors); videos one at a time, since FFmpeg already uses every core."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

import shiboken6
from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QRadioButton, QVBoxLayout)

from caracal import convert

KIND_WORDS = {"image": ("picture", "pictures"), "audio": ("music file", "music files"),
              "video": ("video", "videos")}
QUALITY_LABELS = (("small", "Smaller files"), ("balanced", "Balanced (recommended)"),
                  ("high", "Best quality"))


def _settings():
    return QSettings()


def _bool(v, default):
    if v is None:
        return default
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def load_options(remove=None):
    s = _settings()
    o = convert.Options(
        quality=str(s.value("convert/quality", "balanced") or "balanced"),
        remove_to_trash=str(s.value("convert/remove_how", "trash")) != "delete",
        keep_dates=_bool(s.value("convert/keep_dates"), True),
        full_check=_bool(s.value("convert/full_check"), True),
        jxl_lossless_jpeg=_bool(s.value("convert/jxl_lossless"), True))
    if remove is not None:
        o.remove_original = remove
    return o


def menu_icon():
    for name in ("view-refresh", "document-save-as", "edit-copy"):
        icon = QIcon.fromTheme(name)
        if not icon.isNull():
            return icon
    return QIcon()


def kinds(paths):
    return {convert.kind_of(p) for p in paths} - {None}


def wanted(paths):
    """Is there anything here the Convert menu could work on?"""
    return bool(kinds(paths[:2000]))


def _sections(paths):
    ks = kinds(paths)
    out = []
    if "image" in ks:
        out.append(("Pictures", convert.IMAGE_TARGETS))
    if "video" in ks:
        out.append(("Video", convert.VIDEO_TARGETS))
    if "audio" in ks or "video" in ks:
        out.append(("Music" if "audio" in ks else "Sound only", convert.AUDIO_TARGETS))
    return out


def _fill_targets(win, m, paths, remove):
    secs = _sections(paths)
    m.setToolTipsVisible(True)
    for title, targets in secs:
        if len(secs) > 1:
            m.addSection(title)
        for t in targets:
            todo, _skip = convert.plan(paths, t)
            ok, why, hint = convert.availability(t, todo)
            text = t.label + ("  —  " + t.note if t.note else "")
            a = m.addAction(text, lambda tt=t: start(win, paths, tt, remove))
            if not todo:
                a.setEnabled(False)
                a.setToolTip("Already %s." % t.label)
            elif not ok:
                a.setEnabled(False)
                a.setText(t.label + "  —  not available")
                a.setToolTip(why + ("\n" + hint if hint else ""))


def fill(win, m, paths):
    """Add Convert to ▸ to a right-click menu."""
    paths = [p for p in paths if convert.kind_of(p)]
    if not paths:
        return
    sub = m.addMenu(menu_icon(), "Convert to")
    _fill_targets(win, sub, paths, remove=False)
    sub.addSeparator()
    many = len(paths) > 1
    rm = sub.addMenu("Convert and remove original%s" % ("s" if many else ""))
    _fill_targets(win, rm, paths, remove=True)
    sub.addAction("More options…", lambda: options_dialog(win, paths))


# -- running ----------------------------------------------------------------------------

def start(win, paths, target, remove, opts=None):
    opts = opts or load_options(remove)
    opts.remove_original = remove
    todo, skipped = convert.plan(paths, target)
    if not todo:
        QMessageBox.information(win, "Convert", "Nothing here to convert to %s." % target.label)
        return None
    if remove and not _confirm_remove(win, todo, target, opts):
        return None
    dlg = ProgressWindow(win, todo, target, opts, skipped)
    dlg.show()
    dlg.begin()
    return dlg


def _confirm_remove(win, todo, target, opts):
    s = _settings()
    if _bool(s.value("convert/dont_ask_remove"), False):
        return True
    n = len(todo)
    word = KIND_WORDS[convert.kind_of(todo[0]) or "image"][0 if n == 1 else 1]
    where = "move each original to the Trash" if opts.remove_to_trash else \
        "delete each original for good"
    box = QMessageBox(QMessageBox.Question, "Convert and remove original",
                      "Convert %s to %s, then %s?" % (
                          ("“%s”" % os.path.basename(todo[0])) if n == 1 else "%d %s" % (n, word),
                          target.label, where), parent=win)
    if target.kind == "image":
        how = "same size in pixels" + (", every pixel decoded" if opts.full_check else "")
    else:
        how = "same length and tracks" + (", every frame decoded" if opts.full_check else "")
    box.setInformativeText("Each new file is opened and checked against its original first "
                           "(%s). If anything doesn't match, the original is kept." % how)
    cb = QCheckBox("Don't ask again")
    box.setCheckBox(cb)
    box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
    box.button(QMessageBox.Ok).setText("Convert")
    if box.exec() != QMessageBox.Ok:
        return False
    if cb.isChecked():
        s.setValue("convert/dont_ask_remove", True)
    return True


class _Relay(QObject):
    progress = Signal(int, float)
    one_done = Signal(int, object)
    all_done = Signal()


def _trash(path):
    from caracal.explorer import fileops
    fileops.trash_item(path)


class ProgressWindow(QDialog):
    """Converts a list of files in the background; shows how far it's got and what happened."""

    def __init__(self, win, paths, target, opts, skipped=()):
        super().__init__(win)
        self.win, self.paths, self.target, self.opts = win, list(paths), target, opts
        self.skipped = list(skipped)
        self.job = convert.Job()
        self.results = [None] * len(self.paths)
        self.fractions = [0.0] * len(self.paths)
        self.running = False
        self.setWindowFlag(Qt.Window, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        n = len(self.paths)
        verb = "Converting and checking" if opts.remove_original else "Converting"
        self.setWindowTitle("%s to %s" % (verb, target.label))
        lay = QVBoxLayout(self)
        self.head = QLabel("%s %d file%s to %s…" % (verb, n, "" if n == 1 else "s", target.label))
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.now = QLabel("")
        self.now.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.now)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        self.log.setVisible(False)
        lay.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.details = QPushButton("Details")
        self.details.setCheckable(True)
        self.details.toggled.connect(self.log.setVisible)
        row.addWidget(self.details)
        row.addStretch(1)
        self.btn = QPushButton("Cancel")
        self.btn.clicked.connect(self._button)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.resize(460, 160)
        self.relay = _Relay(self)
        self.relay.progress.connect(self._progress)
        self.relay.one_done.connect(self._one_done)
        self.relay.all_done.connect(self._all_done)
        for p, why in self.skipped:
            self._line("Skipped %s: %s" % (os.path.basename(p), why))

    def _line(self, text):
        self.log.appendPlainText(text)

    def begin(self):
        self.running = True
        workers = convert.workers_for(self.target, len(self.paths))
        relay, job, target, opts = self.relay, self.job, self.target, self.opts
        trash = _trash if opts.remove_original and opts.remove_to_trash else None

        def one(i, path):
            if job.cancelled:
                res = convert.Result(path, error="Cancelled.")
            else:
                try:
                    res = convert.convert_one(path, target, opts, job,
                                              progress=lambda f: relay.progress.emit(i, f),
                                              trash=trash)
                except Exception as exc:  # report, don't lose the rest of the batch
                    res = convert.Result(path, error="%s: %s" % (exc.__class__.__name__, exc))
            relay.one_done.emit(i, res)

        def run():
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for i, p in enumerate(self.paths):
                    pool.submit(one, i, p)
            relay.all_done.emit()

        threading.Thread(target=run, daemon=True).start()
        self._started = [False] * len(self.paths)

    def _progress(self, i, f):
        if not shiboken6.isValid(self):
            return
        self.fractions[i] = max(self.fractions[i], f)
        if not self._started[i]:
            self._started[i] = True
            self.now.setText(os.path.basename(self.paths[i]))
        self._update_bar()

    def _update_bar(self):
        total = sum(1.0 if r is not None else f for r, f in zip(self.results, self.fractions))
        self.bar.setValue(int(1000 * total / max(1, len(self.paths))))
        done = sum(r is not None for r in self.results)
        self.head.setText("%s: %d of %d done" % (self.windowTitle(), done, len(self.paths)))

    def _one_done(self, i, res):
        if not shiboken6.isValid(self):
            return
        self.results[i] = res
        name = os.path.basename(res.source)
        if res.error:
            self._line("✗ %s: %s" % (name, res.error))
        else:
            extra = []
            if res.removed:
                extra.append("original %s" % ("moved to the Trash" if self.opts.remove_to_trash
                                              else "deleted"))
            elif self.opts.remove_original:
                extra.append("ORIGINAL KEPT: %s" % (res.kept_reason or "not checked"))
            extra += res.notes
            self._line("✓ %s → %s%s" % (name, os.path.basename(res.output),
                                         (" (%s)" % "; ".join(extra)) if extra else ""))
        self._update_bar()

    def _all_done(self):
        self.running = False
        if not shiboken6.isValid(self):
            return
        res = [r for r in self.results if r is not None]
        made = [r.output for r in res if r.output]
        failed = [r for r in res if r.error and r.error != "Cancelled."]
        kept = [r for r in res if r.output and self.opts.remove_original and not r.removed]
        removed = [r for r in res if r.removed]
        cancelled = self.job.cancelled
        parts = ["Converted %d of %d." % (len(made), len(self.paths))]
        if removed:
            parts.append("%d original%s %s." % (len(removed), "" if len(removed) == 1 else "s",
                                                "moved to the Trash" if self.opts.remove_to_trash
                                                else "deleted"))
        if kept:
            parts.append("%d original%s kept because the check didn't pass — see Details."
                         % (len(kept), "" if len(kept) == 1 else "s"))
        if failed:
            parts.append("%d couldn't be converted — see Details." % len(failed))
        if cancelled:
            parts.append("Cancelled.")
        if self.skipped:
            parts.append("%d skipped." % len(self.skipped))
        text = " ".join(parts)
        self.head.setText(text)
        self.now.setText("")
        self.bar.setValue(1000)
        self.btn.setText("Close")
        if failed or kept:
            self.details.setChecked(True)
        self._tell_window(text, made, removed)
        if not (failed or kept or cancelled):
            QTimer.singleShot(1500, self, self._auto_close)

    def _auto_close(self):
        if shiboken6.isValid(self) and not self.details.isChecked() and \
                _bool(_settings().value("convert/auto_close"), True):
            self.close()

    def _tell_window(self, text, made, removed):
        win = self.win
        if win is None or not shiboken6.isValid(win):
            return
        if hasattr(win, "status") and shiboken6.isValid(win.status):
            win.status.setText(text)
        if hasattr(win, "undo_stack") and not self.opts.remove_original:
            for p in made:
                win.undo_stack.append({"kind": "create", "path": p})
        if hasattr(win, "refresh"):
            win.refresh()
        if made and hasattr(win, "select_paths"):
            QTimer.singleShot(400, win, lambda: win.select_paths(made))

    def _button(self):
        if self.running:
            self.job.cancel()
            self.btn.setEnabled(False)
            self.head.setText("Stopping…")
        else:
            self.close()

    def closeEvent(self, ev):
        if self.running:
            if QMessageBox.question(self, "Convert", "Stop converting?") != QMessageBox.Yes:
                ev.ignore()
                return
            self.job.cancel()
        super().closeEvent(ev)


# -- options ----------------------------------------------------------------------------

class OptionsDialog(QDialog):
    def __init__(self, parent, paths):
        super().__init__(parent)
        self.paths = paths
        self.setWindowTitle("Convert")
        s = _settings()
        lay = QVBoxLayout(self)
        n = len(paths)
        intro = QLabel("Convert %s." % (("“%s”" % os.path.basename(paths[0])) if n == 1
                                        else "%d files" % n))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.fmt = QComboBox()
        last = str(s.value("convert/last_target", "") or "")
        for title, targets in _sections(paths):
            for t in targets:
                todo, _ = convert.plan(paths, t)
                ok, why, hint = convert.availability(t, todo)
                label = "%s: %s" % (title, t.label) if len(_sections(paths)) > 1 else t.label
                if not ok:
                    label += " (not available)"
                elif not todo:
                    label += " (already)"
                self.fmt.addItem(label, t)
                i = self.fmt.count() - 1
                if not ok or not todo:
                    self.fmt.model().item(i).setEnabled(False)
                    self.fmt.setItemData(i, why + ("\n" + hint if hint else ""), Qt.ToolTipRole)
                elif "%s/%s" % (t.kind, t.key) == last:
                    self.fmt.setCurrentIndex(i)
        if not self.fmt.model().item(self.fmt.currentIndex()).isEnabled():
            for i in range(self.fmt.count()):
                if self.fmt.model().item(i).isEnabled():
                    self.fmt.setCurrentIndex(i)
                    break
        form.addRow("Format:", self.fmt)
        self.quality = QComboBox()
        for key, label in QUALITY_LABELS:
            self.quality.addItem(label, key)
        q = str(s.value("convert/quality", "balanced"))
        self.quality.setCurrentIndex(max(0, [k for k, _ in QUALITY_LABELS].index(q)
                                         if q in dict(QUALITY_LABELS) else 1))
        form.addRow("Quality:", self.quality)
        where = QHBoxLayout()
        self.out = QLineEdit()
        self.out.setPlaceholderText("Next to each original")
        self.out.setClearButtonEnabled(True)
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._browse)
        where.addWidget(self.out, 1)
        where.addWidget(browse)
        form.addRow("Save to:", where)
        lay.addLayout(form)

        lay.addWidget(QLabel("<b>After converting</b>"))
        self.keep = QRadioButton("Keep the originals")
        self.trash = QRadioButton("Move the originals to the Trash once each new file checks out")
        self.delete = QRadioButton("Delete the originals for good once each new file checks out")
        grp = QButtonGroup(self)
        for b in (self.keep, self.trash, self.delete):
            grp.addButton(b)
            lay.addWidget(b)
        how = str(s.value("convert/after", "keep"))
        {"trash": self.trash, "delete": self.delete}.get(how, self.keep).setChecked(True)
        self.full = QCheckBox("Thorough check before removing: open every frame of the new file")
        self.full.setChecked(_bool(s.value("convert/full_check"), True))
        lay.addWidget(self.full)
        self.dates = QCheckBox("Give the new files the originals' dates")
        self.dates.setChecked(_bool(s.value("convert/keep_dates"), True))
        lay.addWidget(self.dates)
        self.jxl = QCheckBox("JPEG → JPEG XL: repack without any loss (can be turned back into "
                             "the exact JPEG)")
        self.jxl.setChecked(_bool(s.value("convert/jxl_lossless"), True))
        lay.addWidget(self.jxl)
        self.fmt.currentIndexChanged.connect(self._fmt_changed)
        self._fmt_changed()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Convert")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _fmt_changed(self, *_):
        t = self.fmt.currentData()
        self.jxl.setVisible(bool(t) and t.kind == "image" and t.key == "jxl" and
                            any(convert.ext_of(p) in ("jpg", "jpeg", "jpe", "jfif")
                                for p in self.paths))
        self.quality.setEnabled(bool(t) and t.key not in ("png", "tiff", "bmp", "flac", "wav",
                                                           "mkv", "gif"))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save converted files in",
                                             self.out.text() or os.path.dirname(self.paths[0]))
        if d:
            self.out.setText(d)

    def target(self):
        return self.fmt.currentData()

    def options(self):
        o = convert.Options(quality=self.quality.currentData(), out_dir=self.out.text().strip(),
                            remove_original=not self.keep.isChecked(),
                            remove_to_trash=not self.delete.isChecked(),
                            keep_dates=self.dates.isChecked(), full_check=self.full.isChecked(),
                            jxl_lossless_jpeg=self.jxl.isChecked())
        return o

    def save(self):
        s = _settings()
        t = self.target()
        if t:
            s.setValue("convert/last_target", "%s/%s" % (t.kind, t.key))
        s.setValue("convert/quality", self.quality.currentData())
        s.setValue("convert/after", "keep" if self.keep.isChecked() else
                   "trash" if self.trash.isChecked() else "delete")
        if not self.keep.isChecked():
            s.setValue("convert/remove_how", "trash" if self.trash.isChecked() else "delete")
        s.setValue("convert/full_check", self.full.isChecked())
        s.setValue("convert/keep_dates", self.dates.isChecked())
        s.setValue("convert/jxl_lossless", self.jxl.isChecked())


def options_dialog(win, paths):
    dlg = OptionsDialog(win, paths)
    if dlg.exec() != QDialog.Accepted or dlg.target() is None:
        return None
    dlg.save()
    opts = dlg.options()
    if opts.out_dir and not os.path.isdir(opts.out_dir):
        QMessageBox.warning(win, "Convert", "“%s” isn't a folder." % opts.out_dir)
        return None
    return start(win, paths, dlg.target(), opts.remove_original, opts)

