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
              "video": ("video", "videos"), "pdf": ("PDF", "PDFs"),
              "document": ("document", "documents"), "spreadsheet": ("spreadsheet", "spreadsheets"),
              "presentation": ("presentation", "presentations"), "ebook": ("e-book", "e-books")}
EDGES = ((0, "Keep their size"), (3840, "3840 px (4K)"), (2560, "2560 px"), (1920, "1920 px"),
         (1280, "1280 px"), (800, "800 px"))
HEIGHTS = ((0, "Keep their size"), (2160, "2160p (4K)"), (1080, "1080p (Full HD)"),
           (720, "720p (HD)"), (480, "480p"))
QUALITY_LABELS = (("small", "Smaller files"), ("balanced", "Balanced (recommended)"),
                  ("high", "Best quality"))


def _settings():
    return QSettings()


def _bool(v, default):
    if v is None:
        return default
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


AFTER_CHOICES = (("trash", "Move the originals to the Trash (they're checked first)"),
                 ("delete", "Delete the originals for good (they're checked first)"),
                 ("keep", "Keep the originals"))


def _prefs():
    """Caracal's main settings (Preferences), where "After converting" is kept."""
    from PySide6.QtCore import QCoreApplication
    return QSettings() if QCoreApplication.organizationName() else QSettings("caracal",
                                                                             "caracal")


def default_after(s=None):
    """Preferences → Explorer → "After converting": "trash" (the default), "delete" or
    "keep". Convert to ▸ does this; its submenu offers the other way."""
    v = str((s or _prefs()).value("convert/default_after", "trash") or "trash")
    return v if v in ("trash", "delete", "keep") else "trash"


def load_options(remove=None):
    s = _settings()
    after = default_after()
    o = convert.Options(
        quality=str(s.value("convert/quality", "balanced") or "balanced"),
        remove_to_trash=(after != "delete") if after != "keep" else
        str(s.value("convert/remove_how", "trash")) != "delete",
        keep_dates=_bool(s.value("convert/keep_dates"), True),
        full_check=_bool(s.value("convert/full_check"), True),
        jxl_lossless_jpeg=_bool(s.value("convert/jxl_lossless"), True),
        office_tool=_office_tool(s))
    if remove is not None:
        o.remove_original = remove
    return o


OFFICE_LABELS = (("auto", "Automatic: the best one installed for each format"),
                 ("craft", "WordCraft first"),
                 ("pandoc", "Pandoc first"),
                 ("libreoffice", "LibreOffice first"),
                 ("calibre", "Calibre first"))


def _office_tool(s):
    v = str(s.value("convert/office_tool", "auto") or "auto")
    return v if v in convert.OFFICE_TOOLS else "auto"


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


def _sections(paths, remove=False):
    ks = kinds(paths)
    out = []
    if "image" in ks:
        out.append(("Pictures", convert.IMAGE_TARGETS))
    if "video" in ks:
        out.append(("Video", convert.VIDEO_TARGETS))
    if "audio" in ks or ("video" in ks and not remove):   # never remove a video for its sound
        out.append(("Music" if "audio" in ks else "Sound only", convert.AUDIO_TARGETS))
    if "pdf" in ks:
        out.append(("PDF", convert.PDF_TARGETS))
    for kind, title, targets in (("document", "Documents", convert.DOCUMENT_TARGETS),
                                 ("spreadsheet", "Spreadsheets", convert.SPREADSHEET_TARGETS),
                                 ("presentation", "Presentations", convert.PRESENTATION_TARGETS),
                                 ("ebook", "E-books", convert.EBOOK_TARGETS)):
        if kind in ks:
            out.append((title, targets))
    if remove:
        out = [(title, tuple(t for t in ts if t.removable)) for title, ts in out]
        out = [(title, ts) for title, ts in out if ts]
    return out


def _fill_targets(win, m, paths, remove, act=None):
    """List the targets for `paths` (only removable ones when `remove`); choosing one
    converts and removes the originals when `act` (default: `remove`)."""
    secs = _sections(paths, remove)
    remove = remove if act is None else act
    m.setToolTipsVisible(True)
    for title, targets in secs:
        if len(secs) > 1:
            m.addSection(title)
        extras = False
        for t in targets:
            if not t.removable and not extras and not remove and t.kind not in ("pdf",):
                extras = True
                m.addSeparator()          # the sharing copies and other extras
            todo, _skip = convert.plan(paths, t)
            ok, why, hint = convert.availability(t, todo)
            text = t.label + ("  —  " + t.note if t.note else "")
            get = installable(t, todo) if todo and not ok else []
            if get:
                a = m.addAction(text, lambda tt=t, g=get: install_then(
                    win, g, lambda: start(win, paths, tt, remove)))
            else:
                a = m.addAction(text, lambda tt=t: start(win, paths, tt, remove))
            if not todo:
                a.setEnabled(False)
                a.setToolTip("Already %s." % t.label)
            elif get:
                a.setText(t.label + "  —  install %s first…" % convert.describe(get))
                a.setToolTip(why + "\nCaracal can install it for you now.")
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
    after = default_after()
    many = len(paths) > 1
    if after != "keep" and _sections(paths, remove=True):
        sub.addSection("Originals go to the Trash" if after == "trash" else
                       "Originals are deleted")
    _fill_targets(win, sub, paths, remove=False, act=after != "keep")
    sub.addSeparator()
    pdfable = [p for p in paths if convert.kind_of(p) in ("image", "pdf")]
    if pdfable:
        a = sub.addAction("Combine into one PDF…" if len(pdfable) > 1 else "Make a PDF…",
                          lambda: combine_dialog(win, pdfable))
        if any(convert.kind_of(p) == "pdf" for p in pdfable) and len(pdfable) > 1 \
                and not convert.which("pdfunite"):
            a.setEnabled(False)
            a.setToolTip("Needs pdfunite (Poppler).")
    if _sections(paths, remove=True):
        if after != "keep":
            keep = sub.addMenu("Convert and keep original%s" % ("s" if many else ""))
            _fill_targets(win, keep, paths, remove=True, act=False)
        else:
            rm = sub.addMenu("Convert and remove original%s" % ("s" if many else ""))
            _fill_targets(win, rm, paths, remove=True)
    sub.addAction("More options…", lambda: options_dialog(win, paths))


# -- running ----------------------------------------------------------------------------

def start(win, paths, target, remove, opts=None):
    opts = opts or load_options(remove)
    opts.remove_original = remove and target.removable
    todo, skipped = convert.plan(paths, target)
    if opts.remove_original and target.kind == "audio" and \
            any(convert.kind_of(p) == "video" for p in todo):
        opts.remove_original = False      # a video is never removed for its sound
    if not todo:
        QMessageBox.information(win, "Convert", "Nothing here to convert to %s." % target.label)
        return None
    # moving to the Trash can be undone: only deleting for good asks first
    if opts.remove_original and not opts.remove_to_trash and \
            not _confirm_remove(win, todo, target, opts):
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
    if os.name == "nt":
        from PySide6.QtCore import QFile
        ok = QFile.moveToTrash(path)
        if not (ok[0] if isinstance(ok, tuple) else ok):
            raise OSError("couldn't move it to the Recycle Bin")
        return
    from caracal.explorer import fileops
    fileops.trash_item(path)


class ProgressWindow(QDialog):
    """Converts a list of files in the background; shows how far it's got and what happened."""

    def __init__(self, win, paths, target, opts, skipped=(), runner=None, title=None):
        super().__init__(win)
        self.runner = runner        # runner(path, job, progress) -> Result, instead of convert_one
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
        self.setWindowTitle(title or "%s to %s" % (verb, target.label))
        lay = QVBoxLayout(self)
        self.head = QLabel(title or "%s %d file%s to %s…" % (verb, n, "" if n == 1 else "s",
                                                               target.label))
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
        runner = self.runner

        def one(i, path):
            if job.cancelled:
                res = convert.Result(path, error="Cancelled.")
            else:
                try:
                    prog = lambda f: relay.progress.emit(i, f)  # noqa: E731
                    if runner:
                        res = runner(path, job, prog)
                    else:
                        res = convert.convert_one(path, target, opts, job, progress=prog,
                                                  trash=trash)
                except Exception as exc:  # report, don't lose the rest of the batch
                    res = convert.Result(path, error="%s: %s" % (exc.__class__.__name__, exc))
            relay.one_done.emit(i, res)

        def run():
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for i, p in enumerate(self.paths):
                    pool.submit(one, i, p)
            job.close()
            relay.all_done.emit()

        from caracal import tasks
        self.task = tasks.hub().add(tasks.Task(self.windowTitle(), cancel=self._button,
                                               open=lambda: (self.show(), self.raise_())))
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
        from caracal import tasks
        tasks.hub().update(self.task, fraction=total / max(1, len(self.paths)))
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
        from caracal import tasks
        tasks.hub().remove(self.task)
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
            from caracal import tasks
            tasks.hub().remove(self.task)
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
                get = installable(t, todo) if todo and not ok else []
                if get:
                    label += " (installs %s)" % convert.describe(get)
                    ok = True
                elif not ok:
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
        ks = kinds(paths)
        self.edge = QComboBox()
        for v, label in EDGES:
            self.edge.addItem(label, v)
        self.edge.setCurrentIndex(max(0, self.edge.findData(int(s.value("convert/max_edge", 0) or 0))))
        if "image" in ks:
            form.addRow("Pictures:", self.edge)
        self.height = QComboBox()
        for v, label in HEIGHTS:
            self.height.addItem(label, v)
        self.height.setCurrentIndex(max(0, self.height.findData(int(s.value("convert/max_height", 0)
                                                                    or 0))))
        if "video" in ks:
            form.addRow("Videos:", self.height)
        lay.addLayout(form)
        self.office = QComboBox()
        for key, label in OFFICE_LABELS:
            self.office.addItem(label, key)
        self.office.setCurrentIndex(max(0, self.office.findData(_office_tool(s))))
        if ks & {"document", "ebook", "spreadsheet", "presentation"}:
            form.addRow("Documents with:", self.office)
            have = [n for e, n in convert.ENGINE_NAMES.items()
                    if (convert.craft("wordcraft") if e == "craft" else convert.which(
                        {"pandoc": "pandoc", "libreoffice": "soffice",
                         "calibre": "ebook-convert"}[e]))]
            self.office.setToolTip("Installed: %s. If the first one can't do a conversion, the "
                                   "next one that can is used." % (", ".join(have) or "none"))
        self.strip = QCheckBox("Leave out location, camera and other hidden details")
        self.strip.setChecked(_bool(s.value("convert/strip"), False))
        self.strip.setVisible(bool(ks & {"image", "audio", "video"}))
        lay.addWidget(self.strip)
        self.norm = QCheckBox("Even out the volume (music and sound)")
        self.norm.setChecked(_bool(s.value("convert/normalize"), False))
        self.norm.setVisible(bool(ks & {"audio", "video"}))
        lay.addWidget(self.norm)

        lay.addWidget(QLabel("<b>After converting</b>"))
        self.keep = QRadioButton("Keep the originals")
        self.trash = QRadioButton("Move the originals to the Trash once each new file checks out")
        self.delete = QRadioButton("Delete the originals for good once each new file checks out")
        grp = QButtonGroup(self)
        for b in (self.keep, self.trash, self.delete):
            grp.addButton(b)
            lay.addWidget(b)
        how = default_after()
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
        removable = bool(t) and t.removable
        for b in (self.trash, self.delete, self.full):
            b.setEnabled(removable)
        if not removable:
            self.keep.setChecked(True)
        self.edge.setEnabled(bool(t) and t.kind == "image" and not t.preset)
        self.height.setEnabled(bool(t) and t.kind == "video" and not t.preset
                               and t.key not in ("mkv", "nosound", "frame", "gif"))
        self.jxl.setVisible(bool(t) and t.kind == "image" and t.key == "jxl" and
                            any(convert.ext_of(p) in ("jpg", "jpeg", "jpe", "jfif")
                                for p in self.paths))
        self.quality.setEnabled(bool(t) and not t.preset and t.key not in (
            "png", "tiff", "bmp", "flac", "wav", "mkv", "gif", "nosound", "frame", "split", "txt",
            "docx", "odt", "rtf", "xlsx", "ods", "csv", "pptx", "odp", "pdf"))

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
                            jxl_lossless_jpeg=self.jxl.isChecked(),
                            max_edge=self.edge.currentData() or 0,
                            max_height=self.height.currentData() or 0,
                            strip=self.strip.isChecked() and self.strip.isVisibleTo(self),
                            normalize=self.norm.isChecked() and self.norm.isVisibleTo(self),
                            office_tool=self.office.currentData() or "auto")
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
        s.setValue("convert/max_edge", self.edge.currentData() or 0)
        s.setValue("convert/max_height", self.height.currentData() or 0)
        s.setValue("convert/strip", self.strip.isChecked())
        s.setValue("convert/normalize", self.norm.isChecked())
        s.setValue("convert/office_tool", self.office.currentData() or "auto")


def options_dialog(win, paths):
    dlg = OptionsDialog(win, paths)
    if dlg.exec() != QDialog.Accepted or dlg.target() is None:
        return None
    dlg.save()
    opts = dlg.options()
    if opts.out_dir and not os.path.isdir(opts.out_dir):
        QMessageBox.warning(win, "Convert", "“%s” isn't a folder." % opts.out_dir)
        return None
    target = dlg.target()
    todo, _ = convert.plan(paths, target)
    get = installable(target, todo)
    if get:
        return install_then(win, get, lambda: start(win, paths, target, opts.remove_original, opts))
    return start(win, paths, target, opts.remove_original, opts)


# -- installing missing converters --------------------------------------------------------

def installable(target, todo):
    """Converters Caracal could install so target works (empty when the feature is off)."""
    from caracal import features
    if not features.on("features/convert_install"):
        return []
    if os.name != "nt" and not os.path.exists(_helper_path()):
        return []
    return convert.needs(target, todo)


def _helper_path():
    from caracal import helper_client
    return helper_client.HELPER


def install_then(win, converters, then):
    """Ask, install the converters (polkit password on Linux, winget on Windows), then go on."""
    what = convert.describe(converters)
    how = ("winget will download and install it." if os.name == "nt" else
           "It's installed with your system's package manager (%s), so you'll be asked for your "
           "password." % ("dnf" if _fedora() else "apt"))
    if QMessageBox.question(win, "Install %s?" % what,
                            "This conversion needs %s, which isn't installed.\n\n%s\n\n"
                            "Install it now and then convert?" % (what, how),
                            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes) \
            != QMessageBox.Yes:
        return None
    dlg = InstallWindow(win, converters, then)
    dlg.show()
    dlg.begin()
    return dlg


def _fedora():
    from caracal import deps
    return deps.is_fedora_like()


class InstallWindow(QDialog):
    _done = Signal(bool, str)

    def __init__(self, win, converters, then):
        super().__init__(win)
        self.win, self.converters, self.then = win, list(converters), then
        self.setWindowTitle("Installing %s" % convert.describe(converters))
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        self.label = QLabel("Installing %s… This can take a few minutes."
                            % convert.describe(converters))
        self.label.setWordWrap(True)
        lay.addWidget(self.label)
        bar = QProgressBar()
        bar.setRange(0, 0)
        lay.addWidget(bar)
        self._done.connect(self._finished)
        self._helper = None

    def begin(self):
        if os.name == "nt":
            def run():
                job = convert.Job()
                try:
                    convert.winget_install(self.converters, job)
                    self._done.emit(True, "")
                except Exception as e:     # noqa: BLE001 - shown to the user
                    self._done.emit(False, str(e))
                finally:
                    job.close()
            threading.Thread(target=run, daemon=True).start()
            return
        from caracal.helper_client import HelperClient
        self._helper = HelperClient(self)
        self._helper.finished.connect(lambda ok, err, _data: self._done.emit(ok, err))
        self._helper.run("install-converters", {"converters": self.converters})

    def closeEvent(self, ev):
        if self.isVisible() and self.label.isEnabled():
            ev.ignore()          # wait for the package manager; it can't be stopped halfway
            return
        super().closeEvent(ev)

    def _finished(self, ok, err):
        self.label.setEnabled(False)
        self.close()
        convert.forget_tools()
        if not ok:
            QMessageBox.warning(self.win, "Couldn't install %s" % convert.describe(self.converters),
                                err or "The installation didn't finish.")
            return
        still = [c for c in self.converters
                 if not any(convert.which(t) for t in convert.CONVERTERS[c][1])]
        if still:
            QMessageBox.warning(self.win, "Convert",
                                "%s was installed, but Caracal still can't find it. Try again "
                                "after restarting Caracal." % convert.describe(still))
            return
        self.then()


# -- combine into one PDF -----------------------------------------------------------------

class CombineDialog(QDialog):
    PAGES = (("fit", "Same size as each picture"), ("a4", "A4"), ("letter", "Letter"))

    def __init__(self, parent, paths):
        super().__init__(parent)
        self.setWindowTitle("Combine into one PDF" if len(paths) > 1 else "Make a PDF")
        s = _settings()
        lay = QVBoxLayout(self)
        n = len(paths)
        lab = QLabel(("%d files, one after another in name order (1, 2, … 10)." % n) if n > 1
                     else os.path.basename(paths[0]))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        form = QFormLayout()
        self.name = QLineEdit(self.default_name(paths))
        form.addRow("Name:", self.name)
        self.page = QComboBox()
        for key, label in self.PAGES:
            self.page.addItem(label, key)
        self.page.setCurrentIndex(max(0, self.page.findData(str(s.value("convert/pdf_page", "fit")))))
        if any(convert.kind_of(p) == "image" for p in paths):
            form.addRow("Page size for pictures:", self.page)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Make PDF")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(420, 10)

    @staticmethod
    def default_name(paths):
        if len(paths) == 1:
            return os.path.splitext(os.path.basename(paths[0]))[0] + ".pdf"
        folder = os.path.basename(os.path.dirname(paths[0]).rstrip("/\\")) or "Combined"
        return folder + ".pdf"


def combine_dialog(win, paths):
    paths = sorted(paths, key=lambda p: _natural(os.path.basename(p)))
    dlg = CombineDialog(win, paths)
    if dlg.exec() != QDialog.Accepted:
        return None
    name = dlg.name.text().strip() or CombineDialog.default_name(paths)
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    name = name.replace("/", "-").replace("\\", "-")
    page = dlg.page.currentData()
    _settings().setValue("convert/pdf_page", page)
    dest = os.path.join(os.path.dirname(paths[0]), name)
    target = convert.Target("combine", "pdf", "PDF", "pdf", removable=False)

    def runner(_path, job, progress):
        return convert.combine_pdf(paths, dest, job, page=page, progress=progress)
    dlg = ProgressWindow(win, [dest], target, convert.Options(), runner=runner,
                         title="Making “%s”" % os.path.basename(dest))
    dlg.show()
    dlg.begin()
    return dlg


def _natural(name):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]
