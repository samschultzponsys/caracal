# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Preferences window's frame: a category list on the left, one scrolling page per
category on the right, and a search box that filters every option on every page (rows
that don't match hide, categories show how many matches they hold). Also builds the
Features page (a switch for every feature in caracal.features) and Backup & sync."""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)


def form():
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    f.setVerticalSpacing(8)
    return f


def group(title, rows, note=""):
    """A titled box of rows: (label, widget), (None, widget) for a full-width row."""
    box = QGroupBox(title)
    f = form()
    if note:
        n = QLabel(note)
        n.setWordWrap(True)
        n.setProperty("subtle", True)
        f.addRow(n)
    for label, w in rows:
        if w is None:
            continue
        if label:
            f.addRow(label, w)
        else:
            f.addRow(w)
    box.setLayout(f)
    return box


def _texts(w):
    """Everything a search should match for a widget and its children."""
    out = []
    for x in [w] + w.findChildren(QWidget):
        if isinstance(x, (QAbstractButton, QLabel)):
            out.append(x.text())
        elif isinstance(x, QGroupBox):
            out.append(x.title())
        elif isinstance(x, QComboBox):
            out += [x.itemText(i) for i in range(x.count())]
        elif isinstance(x, QLineEdit):
            out.append(x.placeholderText())
        if x.toolTip():
            out.append(x.toolTip())
    return " ".join(out).replace("&", "").lower()


class SettingsPages(QWidget):
    """Sidebar + pages + search. add_page(title, icon, widgets) builds one page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings  (e.g. thumbnails, tray, copy, tags)")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(QIcon.fromTheme("edit-find"), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.filter)
        outer.addWidget(self.search)
        body = QHBoxLayout()
        self.side = QListWidget()
        self.side.setFixedWidth(200)
        self.side.setIconSize(self.side.iconSize() * 1.2)
        self.side.setSpacing(1)
        self.side.setStyleSheet("QListWidget::item { padding: 6px 8px; }")
        self.stack = QStackedWidget()
        self.side.currentRowChanged.connect(self.stack.setCurrentIndex)
        body.addWidget(self.side)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.none_label = QLabel("No settings match your search.")
        self.none_label.setAlignment(Qt.AlignCenter)
        self.none_label.hide()
        outer.addWidget(self.none_label)
        self.pages = []      # [(title, item, rows)] rows: [(form, row, text, groupbox)]

    def add_page(self, title, icon, parts, blurb=""):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 8, 16, 16)
        lay.setSpacing(12)
        head = QLabel(title)
        f = head.font()
        f.setPointSizeF(f.pointSizeF() * 1.5)
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        if blurb:
            b = QLabel(blurb)
            b.setWordWrap(True)
            lay.addWidget(b)
        for p in parts:
            lay.addWidget(p)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        self.stack.addWidget(scroll)
        item = QListWidgetItem(QIcon.fromTheme(icon), title)
        self.side.addItem(item)
        if self.side.count() == 1:
            self.side.setCurrentRow(0)
        rows = []
        for f_ in page.findChildren(QFormLayout):
            box = f_.parentWidget() if isinstance(f_.parentWidget(), QGroupBox) else None
            for r in range(f_.rowCount()):
                ws = []
                for role in (QFormLayout.LabelRole, QFormLayout.FieldRole, QFormLayout.SpanningRole):
                    it = f_.itemAt(r, role)
                    if it is None:
                        continue
                    if it.widget() is not None:
                        ws.append(it.widget())
                    elif it.layout() is not None:
                        lo = it.layout()
                        for i in range(lo.count()):
                            if lo.itemAt(i).widget() is not None:
                                ws.append(lo.itemAt(i).widget())
                # a nested group box's rows are searched on their own
                ws = [w for w in ws if not isinstance(w, QGroupBox)]
                if not ws:
                    continue
                rows.append((f_, r, " ".join(_texts(w) for w in ws), box))
        self.pages.append((title, item, rows))
        return page

    def filter(self, text):
        words = text.lower().split()
        first = None
        total = 0
        for i, (title, item, rows) in enumerate(self.pages):
            n = 0
            boxes = {}
            title_hit = bool(words) and all(w in title.lower() for w in words)
            for f_, r, txt, box in rows:
                box_title = box.title().lower() if box is not None else ""
                hit = not words or title_hit or all(w in txt or w in box_title for w in words)
                f_.setRowVisible(r, hit)
                if box is not None:
                    boxes[box] = boxes.get(box, False) or hit
                n += hit
            for box, any_hit in boxes.items():
                box.setVisible(any_hit)
            item.setHidden(bool(words) and n == 0)
            item.setText(title if not words else "%s  (%d)" % (title, n))
            if n and first is None:
                first = i
            total += n
        self.none_label.setVisible(bool(words) and not total)
        if words and first is not None and self.side.item(self.side.currentRow()).isHidden():
            self.side.setCurrentRow(first)

    def show_page(self, title):
        for i, (t, _item, _rows) in enumerate(self.pages):
            if t == title:
                self.side.setCurrentRow(i)


# -- Features -----------------------------------------------------------------------------

def features_page(settings):
    """Group boxes of switches, one per section of caracal.features. Returns (parts, boxes)
    where boxes maps key -> QCheckBox."""
    from caracal import features
    boxes = {}
    parts = []
    top = QWidget()
    tl = QHBoxLayout(top)
    tl.setContentsMargins(0, 0, 0, 0)
    all_on = QPushButton("Turn everything on")
    all_off = QPushButton("Turn everything off")
    tl.addWidget(all_on)
    tl.addWidget(all_off)
    tl.addStretch(1)
    parts.append(top)
    for section in features.SECTIONS:
        rows = []
        for f in features.FEATURES:
            if f.section != section:
                continue
            cb = QCheckBox(f.title)
            cb.setChecked(features.on(f.key, settings))
            if f.help:
                cb.setToolTip(f.help)
            boxes[f.key] = cb
            if f.help:
                holder = QWidget()
                hl = QVBoxLayout(holder)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.setSpacing(0)
                hl.addWidget(cb)
                h = QLabel(f.help)
                h.setWordWrap(True)
                h.setIndent(24)
                h.setProperty("subtle", True)
                h.setStyleSheet("color: palette(placeholder-text);")
                hl.addWidget(h)
                rows.append((None, holder))
            else:
                rows.append((None, cb))
        if rows:
            parts.append(group(section, rows))
    all_on.clicked.connect(lambda: [cb.setChecked(True) for cb in boxes.values() if cb.isVisible()])
    all_off.clicked.connect(lambda: [cb.setChecked(False) for cb in boxes.values() if cb.isVisible()])
    return parts, boxes


def save_features(settings, boxes):
    from caracal import features
    for key, cb in boxes.items():
        features.set_on(key, cb.isChecked(), settings)


# -- Backup & sync ------------------------------------------------------------------------

class BackupPage:
    """Export / import settings to a file, and an optional sync file on a share."""

    def __init__(self, settings, dialog):
        from caracal import settings_io
        self.settings, self.dialog = settings, dialog
        self.groups = {}
        rows = []
        for key, label in settings_io.GROUPS:
            cb = QCheckBox(label)
            cb.setChecked(True)
            self.groups[key] = cb
            rows.append((None, cb))
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        exp = QPushButton("Export settings…")
        exp.clicked.connect(self.export)
        imp = QPushButton("Import settings…")
        imp.clicked.connect(self.import_)
        bl.addWidget(exp)
        bl.addWidget(imp)
        bl.addStretch(1)
        rows.append((None, btns))
        self.what = group("Export and import", rows,
                          "Save your settings to a file to move them to another computer or "
                          "keep a copy. Window positions, open windows, recent files and the "
                          "search index stay on this computer.")
        self.sync = QLineEdit(settings_io.sync_path(settings))
        self.sync.setPlaceholderText("Off. Pick a file on a network drive or synced folder")
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._pick_sync)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.sync, 1)
        rl.addWidget(browse)
        self.sync_groups = {}
        chosen = settings_io.sync_groups(settings)
        sg_rows = [("Sync file:", row)]
        for key, label in settings_io.GROUPS:
            cb = QCheckBox(label)
            cb.setChecked(key in chosen)
            self.sync_groups[key] = cb
            sg_rows.append((None, cb))
        self.sync_box = group("Keep settings in sync", sg_rows,
                              "Every computer that points at the same file shares these "
                              "settings: Caracal reads the file when it starts (if it changed) "
                              "and writes it when you click OK here and when Caracal quits.")
        self.parts = [self.what, self.sync_box]

    def _chosen(self, boxes):
        return [k for k, cb in boxes.items() if cb.isChecked()]

    def _pick_sync(self):
        p, _f = QFileDialog.getSaveFileName(
            self.dialog, "Sync file", self.sync.text() or os.path.expanduser("~/caracal-settings.json"),
            "Caracal settings (*.json)", options=QFileDialog.DontConfirmOverwrite)
        if p:
            self.sync.setText(p)

    def export(self):
        from caracal import settings_io
        groups = self._chosen(self.groups)
        if not groups:
            QMessageBox.information(self.dialog, "Export settings", "Tick at least one group.")
            return
        p, _f = QFileDialog.getSaveFileName(self.dialog, "Export settings",
                                            os.path.expanduser("~/caracal-settings.json"),
                                            "Caracal settings (*.json)")
        if not p:
            return
        self.dialog.save_without_closing()
        try:
            n = settings_io.export(self.settings, p, groups)
        except OSError as exc:
            QMessageBox.warning(self.dialog, "Export settings", "Couldn't write it: %s" % exc)
            return
        QMessageBox.information(self.dialog, "Export settings", "Saved %d settings to %s." % (n, p))

    def import_(self):
        from caracal import settings_io
        p, _f = QFileDialog.getOpenFileName(self.dialog, "Import settings", os.path.expanduser("~"),
                                            "Caracal settings (*.json);;All files (*)")
        if not p:
            return
        try:
            data = settings_io.read(p)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.dialog, "Import settings", "Couldn't read it: %s" % exc)
            return
        groups = [g for g in self._chosen(self.groups) if g in data.get("groups", [])]
        if not groups:
            QMessageBox.information(self.dialog, "Import settings",
                                    "That file has none of the ticked groups.")
            return
        n = settings_io.apply(self.settings, data, groups)
        self.settings.sync()
        QMessageBox.information(self.dialog, "Import settings",
                                "Imported %d settings. Preferences will close so they take "
                                "effect; some apply to new windows." % n)
        self.dialog.imported = True
        self.dialog.reject()

    def save(self):
        self.settings.setValue("settings/sync_file", self.sync.text().strip())
        self.settings.setValue("settings/sync_groups", ",".join(self._chosen(self.sync_groups)))
        if self.sync.text().strip():
            from caracal import settings_io
            settings_io.bounded(settings_io.sync_out, self.settings)
