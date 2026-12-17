# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Preferences window's frame: a category list on the left, one scrolling page per
category on the right, and a search box that filters every option on every page (rows
that don't match hide, categories show how many matches they hold). Also builds the
Features page (a switch for every feature in caracal.features) and Backup & sync."""

import os

from PySide6.QtCore import Qt, QTimer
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
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        self.seen_btn = QPushButton("Mark all as seen")
        self.seen_btn.setToolTip("Settings you haven't looked at yet are highlighted until "
                                 "they've been on screen for a moment, and commands you've "
                                 "never hovered or used have a dot. This clears them all at "
                                 "once; anything added in later versions is highlighted again.")
        self.seen_btn.clicked.connect(self.mark_all_seen)
        top.addWidget(self.seen_btn)
        outer.addLayout(top)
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
        self.pages = []      # [(title, item, rows)] rows: [(form, row, text, groupbox, widgets)]
        self._marked = {}    # widget -> (font, palette) before it was highlighted
        self._new = {}       # page index -> [(key, widget)] rows new to the user
        self._seen_timer = QTimer(self)
        self._seen_timer.setSingleShot(True)
        self._seen_timer.timeout.connect(self._mark_visible_seen)
        self.side.currentRowChanged.connect(lambda _r: self._seen_timer.start(1200))
        self.seen_btn.hide()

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
                rows.append((f_, r, " ".join(_texts(w) for w in ws), box, ws))
        self.pages.append((title, item, rows))
        self._highlight_new(len(self.pages) - 1, title, rows, scroll)
        return page

    # -- new to you ---------------------------------------------------------------------

    def _highlight_new(self, i, title, rows, scroll):
        """Tint the rows of settings the user hasn't looked at yet (caracal.seen)."""
        from caracal import seen
        if not seen.enabled():
            return
        new = []
        for _f, _r, _txt, box, ws in rows:
            key_w = _key_widget(ws)
            if key_w is None:
                continue
            key = "%s|%s|%s" % (title, box.title() if box is not None else "", _text_of(key_w))
            if seen.is_new("settings", key):
                key_w.setStyleSheet("background: rgba(%d,%d,%d,60); border-radius: 3px;"
                                    % _accent(key_w))
                key_w.setProperty("newToYou", True)
                new.append((key, key_w))
        self._new[i] = new
        scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._seen_timer.start(800))
        self._label_page(i)
        self.seen_btn.setVisible(True)
        if i == self.side.currentRow():
            self._seen_timer.start(1200)

    def _label_page(self, i, search_count=None):
        title, item, _rows = self.pages[i]
        n_new = len(self._new.get(i, ()))
        text = title if search_count is None else "%s  (%d)" % (title, search_count)
        if n_new and search_count is None:
            text += "  · %d new" % n_new
        item.setText(text)
        f = item.font()
        f.setBold(bool(n_new))
        item.setFont(f)

    def _mark_visible_seen(self):
        """Rows on screen for a moment count as looked at (highlight stays until reopened)."""
        from caracal import seen
        i = self.side.currentRow()
        scroll = self.stack.widget(i)
        if scroll is None or not self.isVisible():
            return
        vp = scroll.viewport()
        area = vp.rect()
        for key, w in self._new.get(i, ()):
            if not w.isVisible():
                continue
            top_left = w.mapTo(vp, w.rect().topLeft())
            if area.intersects(w.rect().translated(top_left)):
                seen.mark("settings", key)

    def mark_all_seen(self):
        from caracal import seen
        seen.mark_all("settings", [k for rows in self._new.values() for k, _w in rows])
        seen.mark_all_commands()
        for i, rows in self._new.items():
            for _k, w in rows:
                w.setStyleSheet("")
                w.setProperty("newToYou", False)
            rows.clear()
            self._label_page(i)
        self.seen_btn.hide()

    def filter(self, text):
        words = text.lower().split()
        first = None
        total = 0
        for i, (title, item, rows) in enumerate(self.pages):
            n = 0
            boxes = {}
            title_hit = bool(words) and all(w in title.lower() for w in words)
            for f_, r, txt, box, ws in rows:
                box_title = box.title().lower() if box is not None else ""
                hit = not words or title_hit or all(w in txt or w in box_title for w in words)
                f_.setRowVisible(r, hit)
                direct = bool(words) and all(w in txt for w in words)
                for w in ws:
                    self._mark(w, direct and hit)
                if box is not None:
                    boxes[box] = boxes.get(box, False) or hit
                n += hit
            for box, any_hit in boxes.items():
                box.setVisible(any_hit)
            item.setHidden(bool(words) and n == 0)
            self._label_page(i, n if words else None)
            if n and first is None:
                first = i
            total += n
        self.none_label.setVisible(bool(words) and not total)
        if words and first is not None and self.side.item(self.side.currentRow()).isHidden():
            self.side.setCurrentRow(first)

    def _mark(self, w, on):
        """Bold, accent-coloured text on the settings a search found (labels and switches)."""
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QAbstractButton
        if not isinstance(w, (QLabel, QAbstractButton)):
            return
        if on and w not in self._marked:
            self._marked[w] = (w.font(), w.palette())
            f = w.font()
            f.setBold(True)
            w.setFont(f)
            pal = w.palette()
            accent = pal.color(QPalette.Highlight)
            for role in (QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
                pal.setColor(role, accent)
            w.setPalette(pal)
        elif not on and w in self._marked:
            font, pal = self._marked.pop(w)
            w.setFont(font)
            w.setPalette(pal)

    def show_page(self, title):
        for i, (t, _item, _rows) in enumerate(self.pages):
            if t == title:
                self.side.setCurrentRow(i)


def _text_of(w):
    return w.title() if isinstance(w, QGroupBox) else w.text()


def _key_widget(ws):
    """The widget that names a settings row: its label, or its first switch/label."""
    for w in ws:
        for x in [w] + w.findChildren(QWidget):
            if isinstance(x, (QLabel, QAbstractButton)) and not isinstance(x, QPushButton) \
                    and x.text().strip() and not x.property("subtle"):
                return x
    return None


def _accent(w):
    from PySide6.QtGui import QPalette
    c = w.palette().color(QPalette.Highlight)
    return c.red(), c.green(), c.blue()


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
        from caracal import compat, features
        if not compat.WINDOWS and features.on("features/desktop_look", settings):
            self.parts.append(self._look_group())

    def _look_group(self):
        from caracal import desktop_look as dl
        dk = dl.desktop()
        here = QLabel("This computer: %s%s" % (
            dl.DESKTOP_NAMES.get(dk, dk),
            "" if dk != "other" else " — only KDE Plasma and GNOME can be saved and applied; "
            "saved looks can still be opened for reference"))
        here.setWordWrap(True)
        self.look_themes = QCheckBox("Include themes and pictures from my home folder")
        self.look_themes.setChecked(True)
        self.look_themes.setToolTip("Icon packs, colour schemes, title bar themes, wallpaper and "
                                    "the start button image, so the other computer gets them "
                                    "too. Themes installed with the system are listed by "
                                    "package name instead.")
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        save = QPushButton("Save this computer's look…")
        save.clicked.connect(self._look_save)
        cmp_ = QPushButton("Compare or apply a saved look…")
        cmp_.clicked.connect(self._look_open)
        undo = QPushButton("Undo last apply…")
        undo.clicked.connect(self._look_undo)
        undo.setEnabled(bool(dl.backups()))
        self.look_undo = undo
        save.setEnabled(dk != "other")
        for b in (save, cmp_, undo):
            bl.addWidget(b)
        bl.addStretch(1)
        return group("Desktop look (themes, icons, title bars, start button)",
                     [(None, here), (None, self.look_themes), (None, btns)],
                     "Save how this desktop looks — global theme, colours, Plasma or GTK theme, "
                     "icons, mouse pointer, fonts, title bar theme, buttons and clicks, start "
                     "button image, wallpaper and, if you want, the whole panel layout — then "
                     "open the file on another computer to see what differs and apply what "
                     "you tick. Nothing changes until you press Apply.")

    def _look_save(self):
        from caracal import look_ui
        look_ui.save_look(self.dialog, self.look_themes.isChecked())

    def _look_open(self):
        from caracal import desktop_look as dl, look_ui
        look_ui.open_look(self.dialog)
        self.look_undo.setEnabled(bool(dl.backups()))

    def _look_undo(self):
        from caracal import look_ui
        look_ui.undo_last(self.dialog)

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


# -- Keyboard shortcuts -------------------------------------------------------------------

class ShortcutEditor(QWidget):
    """One row per Explorer command; double-click (or Record…) to set its keys. Several keys
    for one command are separated by “;”. Clashes are shown in red."""

    def __init__(self, settings, parent=None):
        from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QPushButton, QTableWidget, \
            QTableWidgetItem
        from caracal import shortcuts
        super().__init__(parent)
        self.settings = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(len(shortcuts.CATALOG), 2)
        self.table.setHorizontalHeaderLabels(["Command", "Keys"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(360)
        for r, (cid, label, _d) in enumerate(shortcuts.CATALOG):
            a = QTableWidgetItem(label)
            a.setFlags(a.flags() & ~Qt.ItemIsEditable)
            a.setData(Qt.UserRole, cid)
            self.table.setItem(r, 0, a)
            self.table.setItem(r, 1, QTableWidgetItem("; ".join(shortcuts.keys(settings, cid))))
        self.table.itemChanged.connect(lambda *_: self._check())
        lay.addWidget(self.table)
        row = QHBoxLayout()
        rec = QPushButton("Record keys…")
        rec.clicked.connect(self.record)
        row.addWidget(rec)
        reset = QPushButton("Default for this command")
        reset.clicked.connect(self.reset_selected)
        row.addWidget(reset)
        row.addStretch(1)
        self.clash = QLabel()
        self.clash.setStyleSheet("color: #d93025;")
        row.addWidget(self.clash)
        lay.addLayout(row)
        self._check()

    def mapping(self):
        from caracal import shortcuts
        from PySide6.QtGui import QKeySequence
        out = {}
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            seqs = []
            for k in shortcuts._split(self.table.item(r, 1).text()):
                q = QKeySequence(k)
                if not q.isEmpty():
                    seqs.append(q.toString())
            out[cid] = tuple(seqs)
        return out

    def _check(self):
        from PySide6.QtGui import QBrush, QColor
        from caracal import shortcuts
        clashes = shortcuts.conflicts(self.mapping())
        bad = {cid for ids in clashes.values() for cid in ids}
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            self.table.item(r, 1).setForeground(QBrush(QColor("#d93025")) if cid in bad else QBrush())
        self.table.blockSignals(False)
        self.clash.setText("%s is used twice" % ", ".join(sorted(clashes)) if clashes else "")

    def record(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QKeySequenceEdit
        r = self.table.currentRow()
        if r < 0:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Record keys — %s" % self.table.item(r, 0).text())
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Press the keys, then OK. Add keeps the current ones as well."))
        ed = QKeySequenceEdit()
        v.addWidget(ed)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        add = bb.addButton("Add", QDialogButtonBox.ActionRole)
        add.clicked.connect(lambda: (setattr(dlg, "adding", True), dlg.accept()))
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        ed.setFocus()
        if dlg.exec() and not ed.keySequence().isEmpty():
            k = ed.keySequence().toString()
            cur = self.table.item(r, 1).text().strip()
            self.table.item(r, 1).setText("%s; %s" % (cur, k) if getattr(dlg, "adding", False)
                                          and cur else k)

    def reset_selected(self):
        from caracal import shortcuts
        for r in {i.row() for i in self.table.selectedItems()} or {self.table.currentRow()}:
            if r >= 0:
                cid = self.table.item(r, 0).data(Qt.UserRole)
                self.table.item(r, 1).setText("; ".join(shortcuts.DEFAULTS[cid]))

    def reset_all(self):
        from caracal import shortcuts
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            self.table.item(r, 1).setText("; ".join(shortcuts.DEFAULTS[cid]))

    def save(self):
        from caracal import shortcuts
        for cid, seqs in self.mapping().items():
            shortcuts.set_keys(self.settings, cid, seqs)
