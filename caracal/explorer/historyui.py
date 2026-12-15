# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The file operations history window: what changed, where, and Undo for any entry."""

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from caracal.explorer import history, theme


class HistoryDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("File history")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Changes made in Explorer, newest first. Undo works on any of them, "
                             "as long as the files are still where the change left them."))
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["When", "What", "Where"])
        self.tree.itemSelectionChanged.connect(self._sel)
        self.tree.itemDoubleClicked.connect(lambda *_a: self._open())
        lay.addWidget(self.tree)
        row = QHBoxLayout()
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.clicked.connect(self._undo)
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self._open)
        clear = QPushButton("Clear history…")
        clear.clicked.connect(self._clear)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        for b in (self.undo_btn, self.open_btn, clear):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.resize(760, 440)
        self.reload()

    def reload(self):
        self.tree.clear()
        subtle = QBrush(theme.color("subtle"))
        for e in reversed(history.load()):
            it = QTreeWidgetItem([time.strftime("%Y-%m-%d %H:%M", time.localtime(e["time"])),
                                  e["what"] + ("  (undone)" if e.get("undone") else ""),
                                  e.get("where", "")])
            it.setData(0, Qt.UserRole, e)
            it.setToolTip(2, e.get("where", ""))
            if e.get("undone"):
                for c in range(3):
                    it.setForeground(c, subtle)
            self.tree.addTopLevelItem(it)
        for c in (0, 1):
            self.tree.resizeColumnToContents(c)
        self._sel()

    def _entry(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.UserRole) if it else None

    def _sel(self):
        e = self._entry()
        self.undo_btn.setEnabled(bool(e) and not e.get("undone"))
        self.open_btn.setEnabled(bool(e and e.get("where")))

    def _undo(self):
        e = self._entry()
        if not e:
            return
        errors = history.undo(e["id"])
        for w in getattr(self.win.ctl, "explorers", [self.win]):
            stack = getattr(w, "undo_stack", None)
            if hasattr(stack, "forget"):
                stack.forget(e["id"])
        if errors:
            QMessageBox.warning(self, "Undo", "Some changes couldn't be undone:\n\n"
                                + "\n".join(errors[:10]))
        self.win.refresh()
        self.reload()

    def _open(self):
        e = self._entry()
        if e and e.get("where"):
            self.win.go(e["where"])

    def _clear(self):
        if QMessageBox.question(self, "File history", "Clear the history? Changes can still be "
                                "undone with Ctrl+Z in the window they were made in.") \
                == QMessageBox.Yes:
            history.clear()
            self.reload()
