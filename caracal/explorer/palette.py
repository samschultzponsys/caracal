# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Command search (Ctrl+Shift+P): type a few letters of any command, place or setting."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QDialog, QLineEdit, QListWidget, QListWidgetItem, QStyledItemDelegate,
                               QVBoxLayout)

from caracal import commands, seen


KEYS = Qt.UserRole + 1
NEW = Qt.UserRole + 2
PLAIN_GROUPS = ("Go to", "Tags")     # places and tags, not commands: never "new"


class _Delegate(QStyledItemDelegate):
    """Draws the shortcut, if any, at the right edge in a dimmer colour."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.data(NEW):
            painter.save()
            f = painter.font()
            f.setPointSizeF(max(6.0, f.pointSizeF() * 0.8))
            f.setBold(True)
            painter.setFont(f)
            fm = painter.fontMetrics()
            w = fm.horizontalAdvance("NEW") + 10
            keys_w = painter.fontMetrics().horizontalAdvance(index.data(KEYS) or "") + 16
            r = option.rect.adjusted(0, 4, -keys_w - (8 if index.data(KEYS) else 0), -4)
            r.setLeft(r.right() - w)
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(option.palette.highlight())
            painter.drawRoundedRect(r, 4, 4)
            painter.setPen(option.palette.highlightedText().color())
            painter.drawText(r, Qt.AlignCenter, "NEW")
            painter.restore()
        keys = index.data(KEYS)
        if keys:
            painter.save()
            c = option.palette.text().color()
            c.setAlpha(140)
            painter.setPen(c)
            painter.drawText(option.rect.adjusted(0, 0, -8, 0), Qt.AlignRight | Qt.AlignVCenter, keys)
            painter.restore()


class CommandPalette(QDialog):
    def __init__(self, cmds, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("CommandPalette")
        self.cmds = cmds
        self.setAttribute(Qt.WA_DeleteOnClose)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Type a command, folder, tag or setting…")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.fill)
        self.edit.installEventFilter(self)
        lay.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setItemDelegate(_Delegate(self.list))
        self.list.itemActivated.connect(self._run)
        self.list.itemClicked.connect(self._run)
        lay.addWidget(self.list)
        self.resize(560, 420)
        if parent is not None:
            g = parent.window().geometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 60)
        self.fill("")
        self.edit.setFocus()

    def fill(self, text):
        self.list.clear()
        for c in commands.rank(text, self.cmds):
            label = c.title if not c.group else "%s: %s" % (c.group, c.title)
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, c)
            it.setData(KEYS, c.keys)
            it.setData(NEW, c.group not in PLAIN_GROUPS and seen.is_new("commands", c.title))
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp):
                row = self.list.currentRow()
                step = {Qt.Key_Down: 1, Qt.Key_Up: -1, Qt.Key_PageDown: 10, Qt.Key_PageUp: -10}[k]
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row + step)))
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it is not None:
                    self._run(it)
                return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _run(self, item):
        c = item.data(Qt.UserRole)
        if c is not None and c.group not in PLAIN_GROUPS:
            seen.mark("commands", c.title)
        self.close()
        if c is not None:
            c.run()
