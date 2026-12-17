# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Preferences → Backup and sync → Desktop look: save this computer's look, and the window
that compares a saved look with this computer and applies the ticked settings."""

import os
import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QProgressDialog, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from caracal import desktop_look as dl

STATUS_TEXT = {dl.SAME: "Same", dl.DIFFERENT: "Different", dl.ONLY_THERE: "Not set here",
               dl.ONLY_HERE: "Only here", dl.OTHER_DESKTOP: "Other desktop"}


def busy(parent, text, fn):
    """Run fn() off the GUI thread behind a busy dialog; returns its result or raises."""
    box = {}

    def work():
        try:
            box["r"] = fn()
        except Exception as exc:        # noqa: BLE001 - shown to the user
            box["e"] = exc
    t = threading.Thread(target=work, daemon=True)
    t.start()
    dlg = None
    start = time.monotonic()
    while t.is_alive():
        if dlg is None and time.monotonic() - start > 0.4:
            dlg = QProgressDialog(text, None, 0, 0, parent)
            dlg.setWindowTitle("Desktop look")
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.show()
        QApplication.processEvents()
        t.join(0.03)
    if dlg:
        dlg.close()
    if "e" in box:
        raise box["e"]
    return box.get("r")


def _mb(n):
    return "%.1f MB" % (n / 1048576.0) if n >= 104858 else "%d KB" % max(1, n // 1024)


def save_look(parent, include_themes=True):
    """Ask where, then save this computer's look. Returns the path or None."""
    if dl.desktop() == "other":
        QMessageBox.information(parent, "Save desktop look",
                                "Caracal can read the look of KDE Plasma and GNOME. This "
                                "desktop isn't one of them.")
        return None
    import socket
    name = "desktop-look-%s.zip" % (socket.gethostname().split(".")[0] or "computer")
    p, _f = QFileDialog.getSaveFileName(parent, "Save this computer's desktop look",
                                        os.path.join(os.path.expanduser("~"), name),
                                        "Desktop look (*.zip)")
    if not p:
        return None
    if not p.lower().endswith(".zip"):
        p += ".zip"
    try:
        prof = busy(parent, "Reading this computer's look…", lambda: dl.capture(packages=True))
        size = busy(parent, "Saving themes and pictures…",
                    lambda: dl.save(prof, p, bundle=include_themes))
    except (OSError, ValueError) as exc:
        QMessageBox.warning(parent, "Save desktop look", "Couldn't save it: %s" % exc)
        return None
    n = len(prof["items"])
    QMessageBox.information(
        parent, "Save desktop look",
        "Saved %d settings (%s) to %s.\n\nOn the other computer: Preferences → Backup and "
        "sync → Compare or apply a saved look…. LOOK.md inside the file lists everything "
        "in plain words." % (n, _mb(size), p))
    return p


def open_look(parent, path=None, title="Compare or apply a saved look"):
    if not path:
        path, _f = QFileDialog.getOpenFileName(parent, title, os.path.expanduser("~"),
                                               "Desktop look (*.zip *.json);;All files (*)")
    if not path:
        return None
    try:
        saved, zf = dl.load(path)
    except (OSError, ValueError, KeyError) as exc:
        QMessageBox.warning(parent, title, "Couldn't read it: %s" % exc)
        return None
    d = LookDialog(saved, zf, path, parent)
    d.exec()
    if zf:
        zf.close()
    return d


class LookDialog(QDialog):
    def __init__(self, saved, zf, path, parent=None):
        super().__init__(parent)
        self.saved, self.zf, self.path = saved, zf, path
        self.setWindowTitle("Desktop look — %s" % os.path.basename(path))
        lay = QVBoxLayout(self)
        when = time.strftime("%d %b %Y %H:%M", time.localtime(saved.get("saved", 0) or 0))
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.head.setText("<b>Saved look:</b> %s — %s, %s, %s" % (
            saved.get("computer") or "?", saved.get("desktop_name", ""), saved.get("os", ""), when))
        lay.addWidget(self.head)
        self.here_label = QLabel()
        self.here_label.setWordWrap(True)
        lay.addWidget(self.here_label)
        self.only_diff = QCheckBox("Show only what's different")
        self.only_diff.setChecked(True)
        self.only_diff.toggled.connect(self.fill)
        lay.addWidget(self.only_diff)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Setting", "Saved look", "This computer", ""])
        self.tree.setRootIsDecorated(False)
        self.tree.setWordWrap(True)
        self.tree.setUniformRowHeights(False)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.Interactive)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        h.resizeSection(0, 230)
        lay.addWidget(self.tree, 1)
        self.needs = QLabel()
        self.needs.setWordWrap(True)
        self.needs.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.needs)
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        copy = QPushButton("Copy as text")
        copy.clicked.connect(self.copy)
        sheet = QPushButton("Save reference sheet…")
        sheet.clicked.connect(self.save_sheet)
        self.apply_btn = QPushButton("Apply ticked")
        self.apply_btn.clicked.connect(self.apply)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        for b in (copy, sheet):
            bl.addWidget(b)
        bl.addStretch(1)
        bl.addWidget(self.apply_btn)
        bl.addWidget(close)
        lay.addWidget(btns)
        self.resize(900, 620)
        self.refresh()

    def refresh(self):
        self.here = dl.capture()
        self.rows = dl.compare(self.saved, self.here, zf=self.zf)
        same_desktop = self.saved.get("desktop") == self.here.get("desktop")
        self.here_label.setText(
            "<b>This computer:</b> %s, %s." % (self.here.get("desktop_name", ""), self.here.get("os", ""))
            + ("" if same_desktop else " <i>A different desktop, so the saved look is shown "
               "for reference only.</i>"))
        self.fill()

    def fill(self):
        self.tree.clear()
        self.items = {}
        only = self.only_diff.isChecked()
        bold = self.tree.font()
        bold.setBold(True)
        for section in dl.SECTIONS:
            rows = [r for r in self.rows if r["section"] == section and
                    (not only or r["status"] not in (dl.SAME, dl.ONLY_HERE))]
            if not rows:
                continue
            top = QTreeWidgetItem([section])
            top.setFirstColumnSpanned(True)
            top.setFont(0, bold)
            top.setFlags(Qt.ItemIsEnabled)
            self.tree.addTopLevelItem(top)
            for r in rows:
                it = QTreeWidgetItem([r["label"], r["there"] or "—", r["here"] or "—",
                                      STATUS_TEXT.get(r["status"], r["status"])])
                tip = r.get("note", "")
                if r["needs"]:
                    tip += ("\n" if tip else "") + "Needs: " + ", ".join(
                        "%s %s" % (dl.ASSET_NAMES.get(k, k), n) for k, n, _p in r["needs"])
                    it.setText(3, it.text(3) + " ⚠")
                for c in range(4):
                    it.setToolTip(c, tip or it.text(c))
                if r["applicable"]:
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    it.setCheckState(0, Qt.Checked if r["default"] else Qt.Unchecked)
                    self.items[r["id"]] = it
                else:
                    it.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(it)
        needs = [n for r in self.rows for n in r["needs"]]
        hints = dl.asset_hint(needs)
        self.needs.setText(("<b>Missing themes:</b> " + "<br>".join(hints)) if hints else "")
        self.needs.setVisible(bool(hints))
        self.apply_btn.setEnabled(bool(self.items))
        if not self.tree.topLevelItemCount():
            self.tree.addTopLevelItem(QTreeWidgetItem(["This computer already looks the same."]))

    def ticked(self):
        return [i for i, it in self.items.items() if it.checkState(0) == Qt.Checked]

    def copy(self):
        QGuiApplication.clipboard().setText(dl.reference(self.saved, self.rows))

    def save_sheet(self):
        base = os.path.splitext(self.path)[0] + ".md"
        p, _f = QFileDialog.getSaveFileName(self, "Save reference sheet", base,
                                            "Markdown (*.md);;Text (*.txt)")
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(dl.reference(self.saved, self.rows))
        except OSError as exc:
            QMessageBox.warning(self, "Save reference sheet", "Couldn't write it: %s" % exc)

    def apply(self):
        ids = self.ticked()
        if not ids:
            QMessageBox.information(self, "Apply", "Tick the settings to apply.")
            return
        names = [dl.SPEC[i].label for i in ids]
        if QMessageBox.question(
                self, "Apply desktop look",
                "Apply %d settings to this computer?\n\n• %s\n\nThis computer's current look is "
                "saved first, so Undo last apply can put it back." % (len(ids), "\n• ".join(names))
        ) != QMessageBox.Yes:
            return
        try:
            done, msgs = busy(self, "Applying…", lambda: dl.apply(self.saved, self.zf, ids))
        except OSError as exc:
            QMessageBox.warning(self, "Apply desktop look", "Stopped: %s" % exc)
            return
        failed = [dl.SPEC[i].label for i in ids if i not in done]
        text = "Applied %d of %d settings." % (len(done), len(ids))
        if failed:
            text += "\nNot applied: " + ", ".join(failed) + "."
        text += "\n\nSome changes (fonts, GTK apps, extensions) show fully after logging out " \
                "and back in."
        box = QMessageBox(QMessageBox.Information, "Apply desktop look", text, QMessageBox.Ok, self)
        if msgs:
            box.setDetailedText("\n".join(msgs))
        box.exec()
        self.refresh()


def undo_last(parent):
    files = dl.backups()
    if not files:
        QMessageBox.information(parent, "Undo last apply", "There's no saved look from before "
                                "an apply on this computer.")
        return None
    return open_look(parent, files[0], "Undo last apply")
