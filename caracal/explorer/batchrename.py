# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Rename many files at once: find and replace (plain or regex), a numbered pattern, or a
change of case, with a live preview that flags clashes before anything is touched.
plan() and apply() are Qt-free; BatchRenameDialog is the window."""

import os
import re
import time
import uuid

FIND, PATTERN, CASE = "find", "pattern", "case"
BAD_CHARS = "/\0"


def split_ext(name, is_dir=False):
    """("photo", ".jpg"); folders and dotfiles have no extension."""
    if is_dir:
        return name, ""
    stem, ext = os.path.splitext(name)
    if not stem:                     # ".bashrc"
        return name, ""
    return stem, ext


def _case(text, how):
    if how == "lower":
        return text.lower()
    if how == "upper":
        return text.upper()
    if how == "title":
        return re.sub(r"[A-Za-z][^\s_\-.]*", lambda m: m.group(0)[:1].upper() + m.group(0)[1:].lower(), text)
    if how == "sentence":
        low = text.lower()
        return low[:1].upper() + low[1:]
    return text


def new_name(name, index, opts, is_dir=False, mtime=None):
    """The new name for one item (index counts from 0 in the list's order).
    opts: mode, keep_ext, find, replace, regex, match_case, pattern, start, step, digits,
    case. Raises re.error for a bad regex."""
    keep_ext = opts.get("keep_ext", True)
    stem, ext = split_ext(name, is_dir) if keep_ext else (name, "")
    mode = opts.get("mode", FIND)
    if mode == FIND:
        find = opts.get("find", "")
        if not find:
            out = stem
        else:
            flags = 0 if opts.get("match_case") else re.IGNORECASE
            pat = find if opts.get("regex") else re.escape(find)
            repl = opts.get("replace", "")
            if not opts.get("regex"):
                repl = repl.replace("\\", "\\\\")
            out = re.sub(pat, repl, stem, flags=flags)
    elif mode == PATTERN:
        num = opts.get("start", 1) + index * opts.get("step", 1)
        digits = max(1, int(opts.get("digits", 1)))
        pattern = opts.get("pattern", "") or "{name}"
        # "#" runs become the counter, padded to the run's length (or digits, if longer)
        out = re.sub(r"#+", lambda m: str(num).zfill(max(len(m.group(0)), digits)), pattern)
        date = time.strftime("%Y-%m-%d", time.localtime(mtime)) if mtime else ""
        out = out.replace("{name}", stem).replace("{n}", str(num).zfill(digits)) \
            .replace("{date}", date).replace("{folder}", opts.get("folder_name", ""))
    else:
        out = _case(stem, opts.get("case", "lower"))
    if mode == CASE and keep_ext and opts.get("case_ext"):
        ext = ext.lower()
    return out + ext


def plan(paths, opts, existing=None):
    """[(path, new_name, problem or "")] for paths in order. problem explains why that row
    can't be renamed (empty, bad character, clash). existing: names already in each
    folder ({folder: set(names)}), read from disk when None."""
    rows = []
    for i, p in enumerate(paths):
        name = os.path.basename(p.rstrip("/"))
        try:
            mtime = os.lstat(p).st_mtime
        except OSError:
            mtime = None
        try:
            nn = new_name(name, i, opts, is_dir=os.path.isdir(p), mtime=mtime)
            problem = ""
        except re.error as exc:
            nn, problem = name, "Bad pattern: %s" % exc
        if not problem:
            if not nn.strip():
                problem = "The name would be empty"
            elif any(c in nn for c in BAD_CHARS) or nn in (".", ".."):
                problem = "Names can't contain /"
            elif len(nn.encode("utf-8", "surrogateescape")) > 255:
                problem = "Name too long"
        rows.append([p, nn, problem])
    # clashes: two items ending up with one name, or a name taken by a file not being renamed
    moving = {os.path.join(os.path.dirname(p), os.path.basename(p.rstrip("/"))) for p in paths}
    seen = {}
    cache = existing if existing is not None else {}
    for row in rows:
        p, nn, problem = row
        if problem:
            continue
        folder = os.path.dirname(p.rstrip("/"))
        target = os.path.join(folder, nn)
        key = target if opts.get("match_case_fs", True) else target.lower()
        if key in seen:
            row[2] = "Same new name as %s" % os.path.basename(seen[key])
            continue
        seen[key] = p
        if folder not in cache:
            try:
                cache[folder] = set(os.listdir(folder))
            except OSError:
                cache[folder] = set()
        if nn in cache[folder] and target not in moving:
            row[2] = "A file with this name is already here"
    return [tuple(r) for r in rows]


def apply(rows):
    """Rename every row that changes and has no problem. Two steps (through temporary
    names) so swaps and shifts like 1→2, 2→3 work. Returns (done [(old, new)], errors)."""
    todo = [(p, os.path.join(os.path.dirname(p.rstrip("/")), nn)) for p, nn, problem in rows
            if not problem and os.path.basename(p.rstrip("/")) != nn]
    tmp, errors = [], []
    tag = ".caracal-rename-%s-" % uuid.uuid4().hex[:8]
    for i, (old, new) in enumerate(todo):
        t = os.path.join(os.path.dirname(old), tag + str(i))
        try:
            os.rename(old, t)
            tmp.append((old, t, new))
        except OSError as exc:
            errors.append("%s: %s" % (os.path.basename(old), exc.strerror or exc))
    done = []
    for old, t, new in tmp:
        try:
            if os.path.lexists(new):
                raise FileExistsError(17, "already exists")
            os.rename(t, new)
            done.append((old, new))
        except OSError as exc:
            errors.append("%s: %s" % (os.path.basename(new), exc.strerror or exc))
            try:
                os.rename(t, old)          # put it back
            except OSError:
                errors.append("%s was left as %s" % (os.path.basename(old), os.path.basename(t)))
    return done, errors


# --------------------------------------------------------------------------- dialog

def _dialog_class():
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                   QFormLayout, QHeaderView, QLabel, QLineEdit, QSpinBox,
                                   QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                                   QWidget)

    class BatchRenameDialog(QDialog):
        def __init__(self, paths, parent=None, settings=None):
            super().__init__(parent)
            self.setWindowTitle("Rename %d items" % len(paths))
            self.paths = list(paths)
            self.settings = settings
            self.rows = []
            self.resize(760, 520)
            v = QVBoxLayout(self)
            self.tabs = QTabWidget()
            # find & replace
            w = QWidget()
            f = QFormLayout(w)
            self.find = QLineEdit()
            self.replace = QLineEdit()
            self.regex = QCheckBox("Regular expression (\\1 in Replace for groups)")
            self.match_case = QCheckBox("Match case")
            f.addRow("Find:", self.find)
            f.addRow("Replace with:", self.replace)
            f.addRow(self.regex)
            f.addRow(self.match_case)
            self.tabs.addTab(w, "Find and replace")
            # pattern
            w = QWidget()
            f = QFormLayout(w)
            self.pattern = QLineEdit("{name} ##")
            self.pattern.setToolTip("# = number (### pads to 3 digits), {name} = current name, "
                                    "{date} = date modified, {folder} = folder name")
            self.start = QSpinBox()
            self.start.setRange(0, 999999)
            self.start.setValue(1)
            self.step = QSpinBox()
            self.step.setRange(1, 1000)
            f.addRow("New name:", self.pattern)
            f.addRow(QLabel("# = number (### = 001), {name} = current name, {date} = date "
                            "modified, {folder} = folder name"))
            f.addRow("Start at:", self.start)
            f.addRow("Count by:", self.step)
            self.tabs.addTab(w, "Numbered")
            # case
            w = QWidget()
            f = QFormLayout(w)
            self.case = QComboBox()
            for key, label in (("lower", "lowercase"), ("upper", "UPPERCASE"),
                               ("title", "Title Case"), ("sentence", "Sentence case")):
                self.case.addItem(label, key)
            self.case_ext = QCheckBox("Also make extensions lowercase")
            f.addRow("Change to:", self.case)
            f.addRow(self.case_ext)
            self.tabs.addTab(w, "Change case")
            v.addWidget(self.tabs)
            self.keep_ext = QCheckBox("Keep extensions (rename only the part before the dot)")
            self.keep_ext.setChecked(True)
            v.addWidget(self.keep_ext)
            self.table = QTreeWidget()
            self.table.setHeaderLabels(["Current name", "New name", ""])
            self.table.setRootIsDecorated(False)
            self.table.header().setSectionResizeMode(0, QHeaderView.Stretch)
            self.table.header().setSectionResizeMode(1, QHeaderView.Stretch)
            self.table.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            v.addWidget(self.table, 1)
            self.summary = QLabel()
            v.addWidget(self.summary)
            self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
            self.ok = self.buttons.addButton("Rename", QDialogButtonBox.AcceptRole)
            self.buttons.accepted.connect(self.accept)
            self.buttons.rejected.connect(self.reject)
            v.addWidget(self.buttons)
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(120)
            self._timer.timeout.connect(self.refresh)
            for wdg in (self.find, self.replace, self.pattern):
                wdg.textChanged.connect(self._timer.start)
            for wdg in (self.regex, self.match_case, self.keep_ext, self.case_ext):
                wdg.toggled.connect(self._timer.start)
            for wdg in (self.start, self.step):
                wdg.valueChanged.connect(self._timer.start)
            self.case.currentIndexChanged.connect(self._timer.start)
            self.tabs.currentChanged.connect(self._timer.start)
            self.refresh()

        def options(self):
            mode = (FIND, PATTERN, CASE)[self.tabs.currentIndex()]
            folder = os.path.basename(os.path.dirname(self.paths[0].rstrip("/"))) if self.paths else ""
            return {"mode": mode, "keep_ext": self.keep_ext.isChecked(),
                    "find": self.find.text(), "replace": self.replace.text(),
                    "regex": self.regex.isChecked(), "match_case": self.match_case.isChecked(),
                    "pattern": self.pattern.text(), "start": self.start.value(),
                    "step": self.step.value(), "digits": 1, "case": self.case.currentData(),
                    "case_ext": self.case_ext.isChecked(), "folder_name": folder}

        def refresh(self):
            self.rows = plan(self.paths, self.options())
            self.table.clear()
            changed = bad = 0
            red = QColor("#d9534f")
            for p, nn, problem in self.rows:
                old = os.path.basename(p.rstrip("/"))
                it = QTreeWidgetItem([old, nn, problem])
                if problem:
                    bad += 1
                    for c in range(3):
                        it.setForeground(c, red)
                    it.setToolTip(2, problem)
                elif nn != old:
                    changed += 1
                    f = it.font(1)
                    f.setBold(True)
                    it.setFont(1, f)
                self.table.addTopLevelItem(it)
            self.summary.setText("%d of %d will be renamed%s." % (
                changed, len(self.rows), ", %d can't be (shown in red)" % bad if bad else ""))
            self.ok.setEnabled(changed > 0 and bad == 0)

    return BatchRenameDialog


def BatchRenameDialog(paths, parent=None, settings=None):
    return _dialog_class()(paths, parent, settings)
