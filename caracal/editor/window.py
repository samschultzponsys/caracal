# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal Notepad: a plain editor that works like Windows Notepad (one window per file unless
tabs are turned on), plus colours, mistakes underlined, and one-click fixes for JSON, YAML,
XML, TOML and Python. Settings live in QSettings under editor/*; the on/off ones are also
switches in Preferences → Features → Notepad."""

import codecs
import os
import time

from PySide6.QtCore import QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QFontDatabase, QKeySequence,
                           QPainter, QTextCharFormat, QTextCursor, QTextDocument)
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFontDialog, QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy,
                               QTabWidget, QTextEdit, QToolButton, QToolTip, QVBoxLayout,
                               QWidget)

from caracal import paths as pth
from caracal import APP_NAME, __version__
from caracal.editor import formats, highlight

TITLE = "Caracal Notepad"
DESKTOP_ID = "com.spazcat.Caracal.Notepad.desktop"
BIG = 50 * 1024 * 1024         # ask before opening files larger than this
NO_AUTO_CHECK = 3 * 1024 * 1024
ENCODINGS = (("utf-8", "UTF-8"), ("utf-8-sig", "UTF-8 with BOM"), ("utf-16", "UTF-16"),
             ("cp1252", "Western (Windows-1252)"), ("latin-1", "Latin-1 (ISO-8859-1)"))
EOLS = (("\n", "Linux / macOS (LF)"), ("\r\n", "Windows (CRLF)"), ("\r", "Old Mac (CR)"))
EOL_SHORT = {"\n": "LF", "\r\n": "CRLF", "\r": "CR"}

_windows = []
_last_active = None
controller = None              # MainWindow, for the changelog link (set by mainwindow)


def _settings():
    from PySide6.QtCore import QSettings
    return QSettings("caracal", "caracal")


def _on(key):
    from caracal import features
    return features.on(key)


# -- reading and writing files -----------------------------------------------------------

def decode(data):
    """(text with \\n line ends, encoding, line ending) for the bytes of a file."""
    if data.startswith(codecs.BOM_UTF8):
        text, enc = data[3:].decode("utf-8", "replace"), "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text, enc = data.decode("utf-16", "replace"), "utf-16"
    else:
        try:
            text, enc = data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            try:
                text, enc = data.decode("cp1252"), "cp1252"
            except UnicodeDecodeError:
                text, enc = data.decode("latin-1"), "latin-1"
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    eol = "\r\n" if crlf and crlf >= lf else ("\r" if cr > lf and cr > crlf else "\n")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, enc, eol


def encode(text, enc, eol):
    """Bytes to write. Raises UnicodeEncodeError when a character doesn't fit enc."""
    if eol != "\n":
        text = text.replace("\n", eol)
    return text.encode(enc)


def looks_binary(data):
    head = data[:8192]
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return False
    return b"\0" in head


# -- the text box ----------------------------------------------------------------------------

class _Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_gutter(event)

    def mousePressEvent(self, e):
        block = self.editor.cursorForPosition(e.position().toPoint()).block()
        probs = self.editor.problems_on(block.blockNumber() + 1)
        if probs:
            self.editor.problem_clicked.emit(probs[0])


class TextEdit(QPlainTextEdit):
    problem_clicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.problems = []
        self.lang = ""
        self.indent = 2
        self.show_numbers = False
        self._gutter = _Gutter(self)
        self.blockCountChanged.connect(self._update_margins)
        self.updateRequest.connect(self._update_gutter)
        self.setMouseTracking(True)
        self._update_margins()

    # line numbers ---------------------------------------------------------------------
    def set_line_numbers(self, on):
        self.show_numbers = bool(on)
        self._update_margins()
        self._gutter.update()

    def gutter_width(self):
        marks = 10 if self.problems or self.show_numbers else 0
        if not self.show_numbers:
            return marks
        digits = len(str(max(1, self.blockCount())))
        return 10 + self.fontMetrics().horizontalAdvance("9") * max(digits, 2) + marks

    def _update_margins(self, *_a):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, event):
        p = QPainter(self._gutter)
        pal = self.palette()
        p.fillRect(event.rect(), pal.window().color())
        marks = {}
        for pr in self.problems:
            if pr.severity == "error" or pr.line not in marks:
                marks[pr.line] = pr.severity
        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        h = self.fontMetrics().height()
        dim = pal.placeholderText().color()
        cur = self.textCursor().blockNumber()
        w = self._gutter.width()
        while block.isValid() and top <= event.rect().bottom():
            bottom = top + round(self.blockBoundingRect(block).height())
            if block.isVisible() and bottom >= event.rect().top():
                n = block.blockNumber() + 1
                if self.show_numbers:
                    p.setPen(pal.text().color() if n - 1 == cur else dim)
                    p.drawText(0, top, w - 12, h, Qt.AlignRight | Qt.AlignVCenter, str(n))
                sev = marks.get(n)
                if sev:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor("#dc2626" if sev == "error" else "#d97706"))
                    p.setRenderHint(QPainter.Antialiasing)
                    p.drawEllipse(w - 9, top + h // 2 - 3, 6, 6)
            block = block.next()
            top = bottom

    # problems -------------------------------------------------------------------------
    def set_problems(self, problems):
        self.problems = list(problems)
        sels = []
        doc = self.document()
        n = doc.characterCount()
        for pr in self.problems:
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
            fmt.setUnderlineColor(QColor("#dc2626" if pr.severity == "error" else "#d97706"))
            sel.format = fmt
            c = QTextCursor(doc)
            start = max(0, min(pr.start, n - 1))
            end = max(start + 1, min(pr.start + pr.length, n - 1))
            c.setPosition(start)
            c.setPosition(end, QTextCursor.KeepAnchor)
            if not c.hasSelection():             # at the very end: mark the last character
                c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor)
            sel.cursor = c
            sels.append(sel)
        self.setExtraSelections(sels)
        self._update_margins()
        self._gutter.update()

    def problems_on(self, line):
        return [p for p in self.problems if p.line == line]

    def event(self, e):
        if e.type() == e.Type.ToolTip and self.problems:
            pos = self.cursorForPosition(self.viewport().mapFromGlobal(e.globalPos())).position()
            hits = [p for p in self.problems if p.start <= pos <= p.start + p.length]
            if hits:
                QToolTip.showText(e.globalPos(), "\n".join(
                    ("⛔ " if p.severity == "error" else "⚠ ") + p.message for p in hits), self)
                return True
            QToolTip.hideText()
        return super().event(e)

    # typing ---------------------------------------------------------------------------
    def keyPressEvent(self, e):
        code = self.lang in formats.CHECKED or self.lang in ("js", "ts", "sh", "css", "c",
                                                             "java", "go", "rs", "toml", "ini")
        if e.key() == Qt.Key_Tab and not e.modifiers() and self.lang in ("yaml", "json",
                                                                         "jsonc", "py"):
            c = self.textCursor()
            if not c.hasSelection():
                col = c.positionInBlock()
                c.insertText(" " * (self.indent - col % self.indent))   # YAML forbids tabs
                return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and code and not e.modifiers():
            c = self.textCursor()
            line = c.block().text()[:c.positionInBlock()]
            lead = line[:len(line) - len(line.lstrip(" \t"))]
            tail = line.rstrip()
            if (self.lang == "yaml" and tail.endswith(":")) or \
                    (self.lang in ("json", "jsonc") and tail.endswith(("{", "["))) or \
                    (self.lang == "py" and tail.endswith(":")):
                lead += " " * self.indent
            c.insertText("\n" + lead)
            self.ensureCursorVisible()
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            win = self.window()
            if isinstance(win, NotepadWindow):
                win.zoom(1 if e.angleDelta().y() > 0 else -1)
            return
        super().wheelEvent(e)


# -- one open file -------------------------------------------------------------------------

class ProblemBar(QFrame):
    """"2 problems: Remove the comma after the last item. [Fix] [Fix all] [‹] [›]"."""

    def __init__(self, doc):
        super().__init__(doc)
        self.doc = doc
        self.index = 0
        self.setObjectName("problemBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 4, 3)
        self.icon = QLabel()
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.msg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.prev = QToolButton(text="‹", autoRaise=True, toolTip="Previous problem")
        self.next = QToolButton(text="›", autoRaise=True, toolTip="Next problem")
        self.fix = QPushButton("Fix")
        self.fix_all = QPushButton("Fix all")
        self.close_b = QToolButton(text="✕", autoRaise=True, toolTip="Hide until the next change")
        for w in (self.icon, self.msg, self.prev, self.next, self.fix, self.fix_all, self.close_b):
            lay.addWidget(w)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.fix.clicked.connect(lambda: self.doc.apply_fix(self.current()))
        self.fix_all.clicked.connect(self.doc.fix_all)
        self.close_b.clicked.connect(self.hide)
        self.hide()

    def current(self):
        probs = self.doc.problems
        return probs[min(self.index, len(probs) - 1)] if probs else None

    def step(self, d):
        if self.doc.problems:
            self.index = (self.index + d) % len(self.doc.problems)
            self.refresh()
            self.doc.goto_problem(self.current())

    def show_problem(self, pr):
        if pr in self.doc.problems:
            self.index = self.doc.problems.index(pr)
        self.refresh()
        self.show()

    def refresh(self):
        probs = self.doc.problems
        if not probs:
            self.hide()
            return
        self.index = min(self.index, len(probs) - 1)
        pr = probs[self.index]
        err = pr.severity == "error"
        lang = formats.LANGUAGES.get(self.doc.lang, "")
        count = "%d of %d · " % (self.index + 1, len(probs)) if len(probs) > 1 else ""
        self.icon.setText("⛔" if err else "⚠")
        self.msg.setText("<b>%s%s line %d:</b> %s" % (count, lang + "," if lang else "",
                                                       pr.line, _esc(pr.message)))
        self.fix.setVisible(bool(pr.edits))
        self.fix.setText(pr.fix or "Fix")
        fixable = sum(1 for p in probs if p.edits)
        self.fix_all.setVisible(fixable > 1 or (fixable == 1 and not pr.edits))
        self.fix_all.setText("Fix all (%d)" % fixable)
        self.prev.setVisible(len(probs) > 1)
        self.next.setVisible(len(probs) > 1)
        bg = "rgba(220,38,38,0.14)" if err else "rgba(217,119,6,0.16)"
        self.setStyleSheet("#problemBar { background: %s; border-top: 1px solid %s; }"
                           % (bg, "#dc2626" if err else "#d97706"))


def _esc(s):
    import html
    return html.escape(s)


class Doc(QWidget):
    changed = Signal()          # title, modified state, language or problems changed

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.path = ""
        self.encoding = "utf-8"
        self.eol = "\n"
        self.lang = ""
        self.lang_forced = False
        self.mtime = None
        self.problems = []
        self._hl = None
        self._hidden_until_edit = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.edit = TextEdit(self)
        self.edit.setFrameShape(QFrame.NoFrame)
        self.bar = ProblemBar(self)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.bar)
        self.timer = QTimer(self, singleShot=True, interval=450)
        self.timer.timeout.connect(self.run_check)
        self.edit.textChanged.connect(self._text_changed)
        self.edit.modificationChanged.connect(lambda _m: self.changed.emit())
        self.edit.problem_clicked.connect(self.bar.show_problem)
        self.apply_settings()

    # names ------------------------------------------------------------------------------
    def name(self):
        return os.path.basename(self.path) if self.path else "Untitled"

    def modified(self):
        return self.edit.document().isModified()

    def pristine(self):
        return not self.path and not self.modified() and not self.edit.toPlainText()

    # loading and saving ---------------------------------------------------------------
    def load(self, path, data=None):
        if data is None:
            with open(path, "rb") as fh:
                data = fh.read()
        text, self.encoding, self.eol = decode(data)
        self.path = os.path.abspath(path)
        try:
            self.mtime = os.stat(self.path).st_mtime
        except OSError:
            self.mtime = None
        self.lang_forced = False
        self.lang = formats.detect(self.path, text)
        self.edit.setPlainText(text)
        self.edit.document().setModified(False)
        self._apply_lang()
        self.run_check()
        self.changed.emit()

    def save(self, path=None):
        """True when saved. Asks about characters the encoding can't hold."""
        path = path or self.path
        text = self.edit.toPlainText()
        try:
            data = encode(text, self.encoding, self.eol)
        except UnicodeEncodeError:
            r = QMessageBox.question(self.win, TITLE, "Some characters can't be saved as %s. "
                                     "Save as UTF-8 instead?" % dict(ENCODINGS).get(
                                         self.encoding, self.encoding))
            if r != QMessageBox.Yes:
                return False
            self.encoding = "utf-8"
            data = encode(text, self.encoding, self.eol)
        try:
            with open(path, "wb") as fh:
                fh.write(data)
        except OSError as e:
            QMessageBox.warning(self.win, TITLE, "Couldn't save %s:\n%s\n\nTry File → Save as… "
                                "to save it somewhere else." % (path, e.strerror or e))
            return False
        new_name = path != self.path
        self.path = os.path.abspath(path)
        try:
            self.mtime = os.stat(self.path).st_mtime
        except OSError:
            self.mtime = None
        self.edit.document().setModified(False)
        if new_name and not self.lang_forced:
            self.lang = formats.detect(self.path, text)
            self._apply_lang()
            self.run_check()
        _remember_recent(self.path)
        self.changed.emit()
        return True

    def changed_on_disk(self):
        if not self.path or self.mtime is None:
            return False
        try:
            return os.stat(self.path).st_mtime != self.mtime
        except OSError:
            return False

    def reload(self):
        cur = self.edit.textCursor().position()
        forced, lang = self.lang_forced, self.lang
        self.load(self.path)
        if forced:
            self.set_lang(lang)
        c = self.edit.textCursor()
        c.setPosition(min(cur, len(self.edit.toPlainText())))
        self.edit.setTextCursor(c)

    # language, colours and checking --------------------------------------------------
    def set_lang(self, lang):
        """lang None = detect again."""
        if lang is None:
            self.lang_forced = False
            self.lang = formats.detect(self.path, self.edit.toPlainText())
        else:
            self.lang_forced, self.lang = True, lang
        self._apply_lang()
        self.run_check()
        self.changed.emit()

    def _apply_lang(self):
        if self._hl is not None:
            self._hl.setDocument(None)
            self._hl = None
        self.edit.lang = self.lang
        if self.lang and _on("editor/color"):
            dark = self.edit.palette().base().color().lightness() < 128
            self._hl = highlight.make(self.edit.document(), self.lang, dark)
        mode = str(_settings().value("editor/line_numbers", "auto"))
        self.edit.set_line_numbers(mode == "on" or (mode == "auto" and bool(self.lang)))

    def apply_settings(self):
        s = _settings()
        try:
            self.edit.indent = max(1, min(8, int(s.value("editor/indent", 2))))
        except (TypeError, ValueError):
            self.edit.indent = 2
        wrap = _on("editor/wrap")
        self.edit.setLineWrapMode(QPlainTextEdit.WidgetWidth if wrap else QPlainTextEdit.NoWrap)
        font = QFont()
        spec = str(s.value("editor/font", "") or "")
        if not spec or not font.fromString(spec):
            font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        try:
            zoom = int(s.value("editor/zoom", 0))
        except (TypeError, ValueError):
            zoom = 0
        if font.pointSizeF() > 0:
            font.setPointSizeF(max(5.0, font.pointSizeF() + zoom))
        self.edit.setFont(font)
        self.edit.setTabStopDistance(self.edit.fontMetrics().horizontalAdvance(" ") * 4)
        self._apply_lang()
        self.run_check()

    def _text_changed(self):
        if self._hidden_until_edit:
            self._hidden_until_edit = False
        if not self.lang_forced and not self.path and not self.lang:
            sniffed = formats.sniff(self.edit.toPlainText()[:20000])
            if sniffed:
                self.lang = sniffed
                self._apply_lang()
                self.changed.emit()
        if self.lang in formats.CHECKED and _on("editor/check") and \
                self.edit.document().characterCount() < NO_AUTO_CHECK:
            self.timer.start()
        elif self.problems:
            self.set_problems([])

    def run_check(self, force=False):
        if self.lang not in formats.CHECKED or not (_on("editor/check") or force):
            self.set_problems([])
            return []
        probs = formats.check(self.lang, self.edit.toPlainText())
        self.set_problems(probs)
        return probs

    def set_problems(self, probs):
        old = [(p.line, p.message) for p in self.problems]
        self.problems = probs
        self.edit.set_problems(probs)
        if probs:
            if [(p.line, p.message) for p in probs] != old:
                self.bar.index = 0
            self.bar.refresh()
            if not self._hidden_until_edit:
                self.bar.show()
        else:
            self.bar.hide()
        self.changed.emit()

    def apply_fix(self, pr):
        if pr is None or not pr.edits:
            return
        self._apply_edits(pr.edits)

    def fix_all(self):
        text = self.edit.toPlainText()
        new, n = formats.fix_all(self.lang, text)
        if new != text:
            self._replace_all(new)
            self.win.statusBar().showMessage("Fixed %d problem%s." % (n, "" if n == 1 else "s"),
                                             5000)

    def _apply_edits(self, edits):
        c = QTextCursor(self.edit.document())
        c.beginEditBlock()
        for start, end, new in sorted(edits, key=lambda e: e[0], reverse=True):
            c.setPosition(start)
            c.setPosition(end, QTextCursor.KeepAnchor)
            c.insertText(new)
        c.endEditBlock()
        self.run_check()

    def _replace_all(self, new):
        """Replace the whole text as one undo step, keeping the cursor's line."""
        line = self.edit.textCursor().blockNumber()
        c = QTextCursor(self.edit.document())
        c.beginEditBlock()
        c.select(QTextCursor.Document)
        c.insertText(new)
        c.endEditBlock()
        block = self.edit.document().findBlockByNumber(min(line, self.edit.blockCount() - 1))
        c = QTextCursor(block)
        self.edit.setTextCursor(c)
        self.run_check()

    def format_document(self, indent=None):
        if indent is None:
            indent = self.edit.indent
        try:
            new = formats.format_document(self.lang, self.edit.toPlainText(), indent)
        except formats.FormatError as e:
            QMessageBox.information(self.win, TITLE, "Can't format this yet:\n%s" % e)
            return
        if new != self.edit.toPlainText():
            self._replace_all(new)

    def goto_problem(self, pr):
        if pr is None:
            return
        c = self.edit.textCursor()
        c.setPosition(min(pr.start, self.edit.document().characterCount() - 1))
        self.edit.setTextCursor(c)
        self.edit.centerCursor()
        self.edit.setFocus()

    def hide_bar(self):
        self._hidden_until_edit = True
        self.bar.hide()


# -- find / replace -----------------------------------------------------------------------

class FindBar(QFrame):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        self.find = QLineEdit(placeholderText="Find")
        self.find.setClearButtonEnabled(True)
        self.replace = QLineEdit(placeholderText="Replace with")
        self.case = QCheckBox("Match case")
        self.word = QCheckBox("Whole word")
        prev = QToolButton(text="↑", toolTip="Find previous (Shift+F3)", autoRaise=True)
        nxt = QToolButton(text="↓", toolTip="Find next (F3)", autoRaise=True)
        close = QToolButton(text="✕", toolTip="Close (Esc)", autoRaise=True)
        self.status = QLabel()
        row1.addWidget(self.find, 1)
        for w in (prev, nxt, self.case, self.word, self.status, close):
            row1.addWidget(w)
        self.rep_one = QPushButton("Replace")
        self.rep_all = QPushButton("Replace all")
        row2.addWidget(self.replace, 1)
        row2.addWidget(self.rep_one)
        row2.addWidget(self.rep_all)
        self.row2 = QWidget()
        self.row2.setLayout(row2)
        row2.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row1)
        lay.addWidget(self.row2)
        self.find.returnPressed.connect(lambda: self.go(True))
        self.find.textChanged.connect(lambda _t: self.status.setText(""))
        self.replace.returnPressed.connect(self.replace_one)
        prev.clicked.connect(lambda: self.go(False))
        nxt.clicked.connect(lambda: self.go(True))
        close.clicked.connect(self.close_bar)
        self.rep_one.clicked.connect(self.replace_one)
        self.rep_all.clicked.connect(self.replace_all)
        self.hide()

    def open(self, replace=False):
        doc = self.win.doc()
        if doc is not None:
            sel = doc.edit.textCursor().selectedText()
            if sel and "\u2029" not in sel:
                self.find.setText(sel)
        self.row2.setVisible(replace)
        self.show()
        self.find.setFocus()
        self.find.selectAll()

    def close_bar(self):
        self.hide()
        doc = self.win.doc()
        if doc is not None:
            doc.edit.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(e)

    def _flags(self, forward=True):
        f = QTextDocument.FindFlag(0)
        if not forward:
            f |= QTextDocument.FindBackward
        if self.case.isChecked():
            f |= QTextDocument.FindCaseSensitively
        if self.word.isChecked():
            f |= QTextDocument.FindWholeWords
        return f

    def go(self, forward=True):
        doc = self.win.doc()
        text = self.find.text()
        if doc is None or not text:
            if not self.isVisible():
                self.open()
            return False
        ed = doc.edit
        if ed.find(text, self._flags(forward)):
            self.status.setText("")
            return True
        c = ed.textCursor()                       # wrap around
        c.movePosition(QTextCursor.Start if forward else QTextCursor.End)
        ed.setTextCursor(c)
        if ed.find(text, self._flags(forward)):
            self.status.setText("Wrapped")
            return True
        self.status.setText("Not found")
        return False

    def _matches(self, sel):
        if self.case.isChecked():
            return sel == self.find.text()
        return sel.lower() == self.find.text().lower()

    def replace_one(self):
        doc = self.win.doc()
        if doc is None or not self.find.text():
            return
        c = doc.edit.textCursor()
        if c.hasSelection() and self._matches(c.selectedText()):
            c.insertText(self.replace.text())
        self.go(True)

    def replace_all(self):
        doc = self.win.doc()
        if doc is None or not self.find.text():
            return
        ed = doc.edit
        n = 0
        c = ed.textCursor()
        c.beginEditBlock()
        c.movePosition(QTextCursor.Start)
        flags = self._flags(True)
        while True:
            found = ed.document().find(self.find.text(), c, flags)
            if found.isNull():
                break
            found.insertText(self.replace.text())
            c.setPosition(found.position())
            n += 1
        c.endEditBlock()
        self.status.setText("Replaced %d" % n)


# -- the window ------------------------------------------------------------------------------

class NotepadWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowIcon(QApplication.windowIcon())
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(lambda i: self.close_doc(self.tabs.widget(i)))
        self.tabs.currentChanged.connect(lambda _i: self._update())
        self.findbar = FindBar(self)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.findbar)
        self.setCentralWidget(central)
        self._build_status()
        self._build_menus()
        geo = _settings().value("editor/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(900, 640)
        self._apply_tabs()

    def setVisible(self, visible):
        """The first show gives the window Notepad's own taskbar button (editor.taskbar)."""
        if visible and not getattr(self, "_own_taskbar", False):
            self._own_taskbar = True
            from caracal.editor import taskbar
            taskbar.show_as_notepad(self, lambda: super(NotepadWindow, self).setVisible(True))
            return
        super().setVisible(visible)

    # building -----------------------------------------------------------------------------
    def _build_status(self):
        sb = self.statusBar()
        self.pos_label = QLabel()
        self.problems_btn = QToolButton(autoRaise=True)
        self.problems_btn.clicked.connect(self._show_first_problem)
        self.zoom_label = QLabel()
        self.eol_btn = QToolButton(autoRaise=True, popupMode=QToolButton.InstantPopup)
        self.enc_btn = QToolButton(autoRaise=True, popupMode=QToolButton.InstantPopup)
        self.lang_btn = QToolButton(autoRaise=True, popupMode=QToolButton.InstantPopup)
        self.eol_btn.setToolTip("Line endings (LF for Linux, CRLF for Windows). Click to change.")
        self.enc_btn.setToolTip("Text encoding of the file. Click to reopen or save in another.")
        self.lang_btn.setToolTip("Colour coding language. Click to pick another.")
        self.version = QLabel('<a href="changelog">v%s</a>' % __version__)
        self.version.setToolTip("What's new and check for updates")
        QTimer.singleShot(0, self.refresh_version)
        self.version.linkActivated.connect(lambda _l: version_clicked(self))
        for w in (self.problems_btn, self.pos_label, self.zoom_label, self.eol_btn,
                  self.enc_btn, self.lang_btn, self.version):
            sb.addPermanentWidget(w)
        sb.setVisible(_on("editor/statusbar"))

    def refresh_version(self):
        """Same version link as Explorer's (red flashing dot when an update is waiting)."""
        if controller is not None and hasattr(controller, "version_html"):
            html, tip = controller.version_html()
            self.version.setText(html)
            self.version.setToolTip(tip)

    def _act(self, menu, text, slot, keys=None, checkable=False, checked=False):
        a = QAction(text, self)
        if keys:
            a.setShortcuts(keys if isinstance(keys, list) else [QKeySequence(keys)])
        if checkable:
            a.setCheckable(True)
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        self._act(f, "&New", self.new_doc, QKeySequence.New)
        self._act(f, "New &window", lambda: new_window().show(), "Ctrl+Shift+N")
        self._act(f, "&Open…", self.open_dialog, QKeySequence.Open)
        self.recent_menu = f.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._act(f, "&Save", lambda: self.save(), QKeySequence.Save)
        self._act(f, "Save &as…", lambda: self.save(as_new=True), "Ctrl+Shift+S")
        self.act_save_all = self._act(f, "Save a&ll", self.save_all, "Ctrl+Alt+S")
        self._act(f, "Re&load from disk", self._reload)
        f.addSeparator()
        try:
            from PySide6 import QtPrintSupport  # noqa: F401
            self._act(f, "&Print…", self.print_doc, QKeySequence.Print)
            f.addSeparator()
        except ImportError:
            pass
        self._act(f, "&Close tab", lambda: self.close_doc(self.doc()), "Ctrl+W")
        self._act(f, "E&xit", self.close)

        e = mb.addMenu("&Edit")
        self._act(e, "&Undo", lambda: self._ed("undo"), QKeySequence.Undo)
        self._act(e, "&Redo", lambda: self._ed("redo"), QKeySequence.Redo)
        e.addSeparator()
        self._act(e, "Cu&t", lambda: self._ed("cut"), QKeySequence.Cut)
        self._act(e, "&Copy", lambda: self._ed("copy"), QKeySequence.Copy)
        self._act(e, "&Paste", lambda: self._ed("paste"), QKeySequence.Paste)
        self._act(e, "De&lete", lambda: self.doc() and self.doc().edit.textCursor().removeSelectedText(),
                  "Del").setShortcutContext(Qt.WidgetShortcut)
        e.addSeparator()
        self._act(e, "&Find…", lambda: self.findbar.open(False), QKeySequence.Find)
        self._act(e, "Find &next", lambda: self.findbar.go(True), "F3")
        self._act(e, "Find pre&vious", lambda: self.findbar.go(False), "Shift+F3")
        self._act(e, "R&eplace…", lambda: self.findbar.open(True), "Ctrl+H")
        self._act(e, "&Go to line…", self.goto_line, "Ctrl+G")
        e.addSeparator()
        self._act(e, "Select &all", lambda: self._ed("selectAll"), QKeySequence.SelectAll)
        self._act(e, "Time/&Date", self.insert_time, "F5")

        fm = mb.addMenu("F&ormat")
        self.act_wrap = self._act(fm, "&Word wrap", lambda on: self._set("editor/wrap", on),
                                  checkable=True, checked=_on("editor/wrap"))
        self._act(fm, "&Font…", self.choose_font)
        fm.addSeparator()
        self.lang_menu = fm.addMenu("&Language")
        self.lang_menu.aboutToShow.connect(lambda: self._fill_lang(self.lang_menu))
        self.lang_btn.setMenu(self._lang_popup())
        self.eol_menu = fm.addMenu("Line &endings")
        self.eol_menu.aboutToShow.connect(lambda: self._fill_eol(self.eol_menu))
        self.eol_btn.setMenu(self._popup(self._fill_eol))
        self.enc_menu = fm.addMenu("En&coding")
        self.enc_menu.aboutToShow.connect(lambda: self._fill_enc(self.enc_menu))
        self.enc_btn.setMenu(self._popup(self._fill_enc))
        ind = fm.addMenu("&Indent size")
        grp = QActionGroup(self)
        cur = str(_settings().value("editor/indent", 2))
        for n in (2, 4, 8):
            a = ind.addAction("%d spaces" % n)
            a.setCheckable(True)
            a.setChecked(cur == str(n))
            a.triggered.connect(lambda _c=False, n=n: self._set("editor/indent", n))
            grp.addAction(a)

        t = mb.addMenu("&Tools")
        self._act(t, "&Check for mistakes", self.check_now, "Ctrl+Shift+C")
        self.act_fix_all = self._act(t, "&Fix all mistakes", lambda: self.doc() and self.doc().fix_all(),
                                     "Ctrl+Shift+F")
        self._act(t, "&Next mistake", lambda: self.doc() and self.doc().bar.step(1), "F8")
        self._act(t, "&Previous mistake", lambda: self.doc() and self.doc().bar.step(-1), "Shift+F8")
        t.addSeparator()
        self.act_format = self._act(t, "F&ormat document (tidy indentation)",
                                    lambda: self.doc() and self.doc().format_document(),
                                    "Ctrl+Shift+I")
        self.act_minify = self._act(t, "Put JSON on &one line",
                                    lambda: self.doc() and self.doc().format_document(0))
        t.addSeparator()
        self._act(t, "Make Caracal Notepad the &default for text files…", self.make_default)

        v = mb.addMenu("&View")
        self._act(v, "Zoom &in", lambda: self.zoom(1), [QKeySequence.ZoomIn, QKeySequence("Ctrl+=")])
        self._act(v, "Zoom &out", lambda: self.zoom(-1), QKeySequence.ZoomOut)
        self._act(v, "&Restore default zoom", lambda: self.zoom(0), "Ctrl+0")
        v.addSeparator()
        self._act(v, "&Status bar", lambda on: self._set("editor/statusbar", on), checkable=True,
                  checked=_on("editor/statusbar"))
        ln = v.addMenu("&Line numbers")
        grp = QActionGroup(self)
        cur = str(_settings().value("editor/line_numbers", "auto"))
        for key, label in (("auto", "For code and config files"), ("on", "Always"),
                           ("off", "Never")):
            a = ln.addAction(label)
            a.setCheckable(True)
            a.setChecked(cur == key)
            a.triggered.connect(lambda _c=False, k=key: self._set("editor/line_numbers", k))
            grp.addAction(a)
        v.addSeparator()
        self.act_tabs = self._act(v, "&Tabs (open files in this window)",
                                  lambda on: self._set("editor/tabs", on), checkable=True,
                                  checked=_on("editor/tabs"))
        self._act(v, "&Colour code", lambda on: self._set("editor/color", on), checkable=True,
                  checked=_on("editor/color"))
        self._act(v, "Check for &mistakes as I type", lambda on: self._set("editor/check", on),
                  checkable=True, checked=_on("editor/check"))

        h = mb.addMenu("&Help")
        self._act(h, "What's &new (v%s)" % __version__, lambda: show_changelog(self))
        self._act(h, "&About %s" % TITLE, self.about)

    def _popup(self, filler):
        m = QMenu(self)
        m.aboutToShow.connect(lambda: filler(m))
        return m

    def _lang_popup(self):
        return self._popup(self._fill_lang)

    def _fill_lang(self, m):
        m.clear()
        doc = self.doc()
        grp = QActionGroup(m)
        a = m.addAction("Detect automatically")
        a.setCheckable(True)
        a.setChecked(bool(doc) and not doc.lang_forced)
        a.triggered.connect(lambda: self.doc() and self.doc().set_lang(None))
        grp.addAction(a)
        m.addSeparator()
        for key, name in sorted(formats.LANGUAGES.items(), key=lambda kv: (kv[0] != "", kv[1])):
            a = m.addAction(name + ("  ✓ checked" if key in formats.CHECKED else ""))
            a.setCheckable(True)
            a.setChecked(bool(doc) and doc.lang_forced and doc.lang == key)
            a.triggered.connect(lambda _c=False, k=key: self.doc() and self.doc().set_lang(k))
            grp.addAction(a)

    def _fill_eol(self, m):
        m.clear()
        doc = self.doc()
        grp = QActionGroup(m)
        for eol, name in EOLS:
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(bool(doc) and doc.eol == eol)
            a.triggered.connect(lambda _c=False, e=eol: self._set_doc_attr("eol", e))
            grp.addAction(a)

    def _fill_enc(self, m):
        m.clear()
        doc = self.doc()
        grp = QActionGroup(m)
        for enc, name in ENCODINGS:
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(bool(doc) and doc.encoding == enc)
            a.triggered.connect(lambda _c=False, e=enc: self._set_doc_attr("encoding", e))
            grp.addAction(a)
        if doc and doc.path:
            m.addSeparator()
            reopen = m.addMenu("Reopen with")
            for enc, name in ENCODINGS:
                reopen.addAction(name, lambda e=enc: self._reopen_as(e))

    def _set_doc_attr(self, attr, value):
        doc = self.doc()
        if doc is None or getattr(doc, attr) == value:
            return
        setattr(doc, attr, value)
        doc.edit.document().setModified(True)
        self._update()

    def _reopen_as(self, enc):
        doc = self.doc()
        if doc is None or not doc.path:
            return
        if doc.modified() and QMessageBox.question(
                self, TITLE, "Reopening loses your unsaved changes. Continue?") != QMessageBox.Yes:
            return
        try:
            with open(doc.path, "rb") as fh:
                data = fh.read()
        except OSError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        doc.load(doc.path, data)
        text = data.decode(enc, "replace")
        if text.startswith("\ufeff"):
            text = text[1:]
        doc.edit.setPlainText(text.replace("\r\n", "\n").replace("\r", "\n"))
        doc.encoding = enc
        doc.edit.document().setModified(False)
        doc.run_check()
        self._update()

    def _fill_recent(self):
        self.recent_menu.clear()
        files = _recent()
        for p in files:
            self.recent_menu.addAction(p, lambda p=p: open_paths([p], self))
        if not files:
            self.recent_menu.addAction("(nothing yet)").setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear list",
                                       lambda: _settings().setValue("editor/recent", []))

    # documents ----------------------------------------------------------------------------
    def doc(self):
        return self.tabs.currentWidget()

    def docs(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def add_doc(self, doc=None):
        doc = doc or Doc(self)
        doc.win = self
        doc.setParent(self)
        doc.changed.connect(self._update)
        doc.edit.cursorPositionChanged.connect(self._update_pos)
        self.tabs.addTab(doc, doc.name())
        self.tabs.setCurrentWidget(doc)
        doc.edit.setFocus()
        self._apply_tabs()
        self._update()
        return doc

    def new_doc(self):
        if _on("editor/tabs"):
            return self.add_doc()
        w = new_window()
        w.show()
        return w.doc()

    def open_dialog(self):
        doc = self.doc()
        start = os.path.dirname(doc.path) if doc and doc.path else \
            str(_settings().value("editor/last_dir", "") or os.path.expanduser("~"))
        paths, _f = QFileDialog.getOpenFileNames(self, "Open", start, "Text files (*.txt *.json "
                                                 "*.yaml *.yml *.xml *.toml *.ini *.conf *.md "
                                                 "*.log *.csv *.py *.sh);;All files (*)",
                                                 "All files (*)")
        if paths:
            paths = [pth.native(p) for p in paths]
            _settings().setValue("editor/last_dir", os.path.dirname(paths[0]))
            open_paths(paths, self)

    def load_into(self, path):
        """Open path here: in the current tab if it's an empty Untitled, else a new tab."""
        try:
            size = os.path.getsize(path)
            if size > BIG and QMessageBox.question(
                    self, TITLE, "%s is %.0f MB. Large files are slow to edit. Open it anyway?"
                    % (os.path.basename(path), size / 1048576)) != QMessageBox.Yes:
                return None
            with open(path, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            if QMessageBox.question(self, TITLE, "%s doesn't exist. Create it?" % path) \
                    != QMessageBox.Yes:
                return None
            data = b""
        except OSError as e:
            QMessageBox.warning(self, TITLE, "Couldn't open %s:\n%s" % (path, e.strerror or e))
            return None
        if looks_binary(data) and QMessageBox.question(
                self, TITLE, "%s doesn't look like a text file. Open it anyway? (Saving it "
                "could damage it.)" % os.path.basename(path)) != QMessageBox.Yes:
            return None
        doc = self.doc()
        if doc is None or not doc.pristine():
            doc = self.add_doc()
        doc.load(path, data)
        _remember_recent(doc.path)
        self._update()
        return doc

    def save(self, doc=None, as_new=False):
        doc = doc or self.doc()
        if doc is None:
            return False
        path = doc.path
        if as_new or not path:
            start = path or os.path.join(str(_settings().value("editor/last_dir", "") or
                                             os.path.expanduser("~")), "Untitled.txt")
            path, _f = QFileDialog.getSaveFileName(self, "Save as", start)
            if not path:
                return False
            path = pth.native(path)
            _settings().setValue("editor/last_dir", os.path.dirname(path))
        elif doc.changed_on_disk() and QMessageBox.question(
                self, TITLE, "%s was changed by another program since you opened it. "
                "Replace it with your version?" % doc.name()) != QMessageBox.Yes:
            return False
        ok = doc.save(path)
        self._update()
        return ok

    def save_all(self):
        for d in self.docs():
            if d.modified() and not self.save(d):
                return False
        return True

    def _reload(self):
        doc = self.doc()
        if doc is None or not doc.path:
            return
        if doc.modified() and QMessageBox.question(
                self, TITLE, "Reloading loses your unsaved changes. Continue?") != QMessageBox.Yes:
            return
        doc.reload()

    def ask_save(self, doc):
        """True if doc may close (saved, or changes discarded)."""
        if not doc.modified():
            return True
        self.tabs.setCurrentWidget(doc)
        r = QMessageBox.question(self, TITLE, "Save changes to %s?" % doc.name(),
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                                 QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save(doc)
        return r == QMessageBox.Discard

    def close_doc(self, doc):
        if doc is None:
            return
        if not self.ask_save(doc):
            return
        if self.tabs.count() <= 1:
            doc.edit.document().setModified(False)
            self.close()
            return
        self.tabs.removeTab(self.tabs.indexOf(doc))
        doc.deleteLater()
        self._apply_tabs()

    def closeEvent(self, e):
        for d in self.docs():
            if not self.ask_save(d):
                e.ignore()
                return
        _settings().setValue("editor/geometry", self.saveGeometry())
        if self in _windows:
            _windows.remove(self)
        super().closeEvent(e)

    def changeEvent(self, e):
        global _last_active
        if e.type() == e.Type.ActivationChange and self.isActiveWindow():
            _last_active = self
            QTimer.singleShot(0, self._check_disk)
        super().changeEvent(e)

    def _check_disk(self):
        doc = self.doc()
        if doc is None or not doc.changed_on_disk():
            return
        if not os.path.exists(doc.path):
            return
        if not doc.modified():
            doc.reload()
            self.statusBar().showMessage("Reloaded: %s was changed by another program."
                                         % doc.name(), 6000)
            return
        doc.mtime = os.stat(doc.path).st_mtime       # ask once per change
        if QMessageBox.question(self, TITLE, "%s was changed by another program. Reload it and "
                                "lose your changes here?" % doc.name()) == QMessageBox.Yes:
            doc.reload()

    # editing helpers --------------------------------------------------------------------
    def _ed(self, method):
        doc = self.doc()
        if doc is not None:
            getattr(doc.edit, method)()

    def goto_line(self):
        doc = self.doc()
        if doc is None:
            return
        cur = doc.edit.textCursor().blockNumber() + 1
        n, ok = QInputDialog.getInt(self, "Go to line", "Line number:", cur, 1,
                                    doc.edit.blockCount())
        if ok:
            c = QTextCursor(doc.edit.document().findBlockByNumber(n - 1))
            doc.edit.setTextCursor(c)
            doc.edit.centerCursor()

    def insert_time(self):
        doc = self.doc()
        if doc is not None:
            doc.edit.insertPlainText(time.strftime("%H:%M %d/%m/%Y"))

    def choose_font(self):
        doc = self.doc()
        cur = doc.edit.font() if doc else QFontDatabase.systemFont(QFontDatabase.FixedFont)
        try:
            zoom = int(_settings().value("editor/zoom", 0))
        except (TypeError, ValueError):
            zoom = 0
        base = QFont(cur)
        if base.pointSizeF() > 0:
            base.setPointSizeF(max(5.0, base.pointSizeF() - zoom))
        ok, font = QFontDialog.getFont(base, self, "Font")
        if isinstance(ok, QFont):          # PySide versions differ in the return order
            ok, font = font, ok
        if ok:
            _settings().setValue("editor/font", font.toString())
            _settings().setValue("editor/zoom", 0)
            _refresh_all()

    def zoom(self, step):
        s = _settings()
        try:
            z = int(s.value("editor/zoom", 0))
        except (TypeError, ValueError):
            z = 0
        z = 0 if step == 0 else max(-8, min(40, z + step))
        s.setValue("editor/zoom", z)
        _refresh_all()

    def check_now(self):
        doc = self.doc()
        if doc is None:
            return
        if doc.lang not in formats.CHECKED:
            QMessageBox.information(self, TITLE, "Caracal Notepad checks JSON, YAML, XML, TOML "
                                    "and Python. Pick one under Format → Language if this "
                                    "file is one of those.")
            return
        doc._hidden_until_edit = False
        probs = doc.run_check(force=True)
        if probs:
            doc.bar.index = 0
            doc.bar.refresh()
            doc.bar.show()
            doc.goto_problem(probs[0])
        else:
            self.statusBar().showMessage("No mistakes found in this %s."
                                         % formats.LANGUAGES.get(doc.lang, "file"), 5000)

    def _show_first_problem(self):
        doc = self.doc()
        if doc and doc.problems:
            doc._hidden_until_edit = False
            doc.bar.show_problem(doc.problems[0])
            doc.goto_problem(doc.problems[0])

    def print_doc(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        doc = self.doc()
        if doc is None:
            return
        printer = QPrinter()
        dlg = QPrintDialog(printer, self)
        if dlg.exec():
            doc.edit.print_(printer)

    def make_default(self):
        from caracal import compat
        if compat.WINDOWS:
            self._make_default_windows()
            return
        from caracal.explorer import openwith
        types = ("text/plain", "application/json", "application/x-yaml", "application/yaml",
                 "text/x-yaml", "application/toml", "text/markdown", "text/x-log",
                 "application/xml", "text/xml")
        if QMessageBox.question(self, TITLE, "Open text, JSON, YAML, XML, TOML, Markdown and "
                                "log files with Caracal Notepad everywhere (not just in "
                                "Caracal's Explorer)?") != QMessageBox.Yes:
            return
        failed = []
        for t in types:
            try:
                openwith.set_default(t, DESKTOP_ID)
            except Exception as e:              # xdg-mime missing etc.
                failed.append("%s: %s" % (t, e))
        if failed:
            QMessageBox.warning(self, TITLE, "Some types couldn't be set:\n" + "\n".join(failed))
        else:
            self.statusBar().showMessage("Caracal Notepad now opens text files.", 6000)

    def _make_default_windows(self):
        """Windows lets only the person choose default apps: add Caracal Notepad to the
        Open with lists and to Settings → Default apps, then open that page."""
        from caracal.win import assoc
        try:
            assoc.register_notepad()
        except OSError as e:
            QMessageBox.warning(self, TITLE, "Couldn't register Caracal Notepad:\n%s" % e)
            return
        QMessageBox.information(
            self, TITLE, "Caracal Notepad is now in Windows' Open with lists for text, JSON, "
            "YAML, XML, TOML, Markdown and log files.\n\nWindows only lets you choose "
            "default apps yourself: in Settings → Default apps → Caracal (opening now), "
            "pick the types it should open. Or right-click a file → Open with → Choose "
            "another app → Caracal Notepad → Always.")
        try:
            assoc.open_default_apps_settings()
        except OSError:
            pass

    def about(self):
        QMessageBox.about(self, "About %s" % TITLE, "<b>%s</b> — part of %s %s<br><br>A simple text editor that colours JSON, YAML and "
                          "other code, points out mistakes and offers to fix them."
                          "<br><br>Copyright 2026 Spazcat Enterprises<br>Licensed under the "
                          "Apache License 2.0" % (TITLE, APP_NAME, __version__))

    # settings and display ---------------------------------------------------------------
    def _set(self, key, value):
        _settings().setValue(key, value)
        _refresh_all()

    def apply_settings(self):
        for d in self.docs():
            d.apply_settings()
        self.statusBar().setVisible(_on("editor/statusbar"))
        self.act_wrap.setChecked(_on("editor/wrap"))
        self.act_tabs.setChecked(_on("editor/tabs"))
        self._apply_tabs()
        self._update()

    def _apply_tabs(self):
        self.tabs.tabBar().setVisible(_on("editor/tabs") or self.tabs.count() > 1)
        self.act_save_all.setVisible(self.tabs.count() > 1)

    def _update(self):
        doc = self.doc()
        if doc is None:
            return
        for i, d in enumerate(self.docs()):
            self.tabs.setTabText(i, ("● " if d.modified() else "") + d.name())
            self.tabs.setTabToolTip(i, d.path or "Not saved yet")
        self.setWindowTitle("%s%s — %s" % ("*" if doc.modified() else "", doc.name(), TITLE))
        self.lang_btn.setText(formats.LANGUAGES.get(doc.lang, doc.lang or "Plain text"))
        self.eol_btn.setText(EOL_SHORT.get(doc.eol, "LF"))
        self.enc_btn.setText(dict(ENCODINGS).get(doc.encoding, doc.encoding))
        errs = sum(1 for p in doc.problems if p.severity == "error")
        warns = len(doc.problems) - errs
        if doc.lang in formats.CHECKED and _on("editor/check"):
            if doc.problems:
                parts = []
                if errs:
                    parts.append("⛔ %d error%s" % (errs, "" if errs == 1 else "s"))
                if warns:
                    parts.append("⚠ %d warning%s" % (warns, "" if warns == 1 else "s"))
                self.problems_btn.setText("  ".join(parts))
                self.problems_btn.setToolTip("Show the first problem (F8 for the next)")
            else:
                self.problems_btn.setText("✓ No mistakes")
                self.problems_btn.setToolTip("This %s looks right"
                                             % formats.LANGUAGES.get(doc.lang, ""))
            self.problems_btn.show()
        else:
            self.problems_btn.hide()
        self.act_format.setEnabled(doc.lang in formats.FORMATTABLE)
        self.act_minify.setEnabled(doc.lang in ("json", "jsonc"))
        self.act_fix_all.setEnabled(any(p.edits for p in doc.problems))
        try:
            z = int(_settings().value("editor/zoom", 0))
        except (TypeError, ValueError):
            z = 0
        self.zoom_label.setText("%+d pt" % z if z else "")
        self._update_pos()

    def _update_pos(self):
        doc = self.doc()
        if doc is None:
            return
        c = doc.edit.textCursor()
        sel = len(c.selectedText())
        self.pos_label.setText("Ln %d, Col %d%s" % (c.blockNumber() + 1, c.positionInBlock() + 1,
                                                    " (%d selected)" % sel if sel else ""))


# -- module API (used by app.py, mainwindow and Explorer) ---------------------------------

def _recent():
    v = _settings().value("editor/recent", []) or []
    if isinstance(v, str):
        v = [v]
    return [p for p in v if isinstance(p, str)][:12]


def _remember_recent(path):
    files = [p for p in _recent() if p != path]
    _settings().setValue("editor/recent", [path] + files[:11])


def _refresh_all():
    for w in list(_windows):
        w.apply_settings()


def windows():
    return list(_windows)


def new_window():
    w = NotepadWindow()
    _windows.append(w)
    w.add_doc()
    return w


def find_open(path):
    path = os.path.abspath(path)
    for w in _windows:
        for d in w.docs():
            if d.path == path:
                return w, d
    return None, None


def open_paths(paths=(), near=None):
    """Open files (or a blank window when paths is empty). With tabs on they go into the
    last used window; otherwise each gets its own window, like Notepad. Returns the window
    that was shown last."""
    shown = None
    paths = [p for p in paths if p]
    if not paths:
        shown = new_window()
    for p in paths:
        p = os.path.abspath(os.path.expanduser(p))
        w, d = find_open(p)
        if w is None:
            target = None
            if _on("editor/tabs"):
                target = near if near in _windows else (
                    _last_active if _last_active in _windows else (_windows[-1] if _windows else None))
            elif near in _windows and near.doc() is not None and near.doc().pristine():
                target = near
            if target is None:
                target = new_window()
            d = target.load_into(p)
            w = target
            if d is None:
                if target.tabs.count() == 1 and target.doc().pristine() and not target.isVisible():
                    _windows.remove(target)
                    target.deleteLater()
                continue
        else:
            w.tabs.setCurrentWidget(d)
        shown = w
    if shown is not None:
        shown.show()
        shown.raise_()
        shown.activateWindow()
    return shown


def unsaved():
    """Any Notepad document with unsaved changes?"""
    return any(d.modified() for w in _windows for d in w.docs())


def open_files():
    return [d.path for w in _windows for d in w.docs() if d.path]


def close_all():
    """Close every Notepad window, asking about unsaved changes. False if the user cancelled."""
    for w in list(_windows):
        if not w.close():
            return False
    return True


def version_clicked(parent):
    """The version in the status bar: What's new plus an update check (inside Caracal)."""
    if controller is not None and hasattr(controller, "version_clicked"):
        controller.version_clicked()
    else:
        show_changelog(parent)


def show_changelog(parent):
    if controller is not None and hasattr(controller, "show_changelog"):
        controller.show_changelog()
        return
    from PySide6.QtGui import QDesktopServices
    from caracal import REPO
    QDesktopServices.openUrl(QUrl("https://github.com/%s/blob/main/CHANGELOG.md" % REPO))


# -- what counts as a text file (for Explorer's Enter / double-click) ---------------------

_NOT_TEXT = ("text/html", "application/xhtml+xml", "image/svg+xml", "text/x-vcard",
             "text/calendar", "text/vcard")
_TEXT_TYPES = ("application/json", "application/x-yaml", "application/yaml", "application/toml",
               "application/xml", "application/x-shellscript", "application/x-desktop",
               "application/x-ini", "application/x-subrip", "application/javascript",
               "application/x-wine-extension-ini", "application/x-trash")


def is_text_file(path, mimetype=None, ancestors=()):
    """Should Notepad open this file? mimetype/ancestors from QMimeDatabase when known."""
    if os.path.isdir(path):
        return False
    try:
        if os.path.getsize(path) > BIG:
            return False
    except OSError:
        return False
    name = os.path.basename(path).lower()
    if mimetype in _NOT_TEXT or name.endswith((".html", ".htm", ".svg", ".xhtml")):
        return False
    if formats.from_name(name) or name.endswith((".txt", ".log", ".csv", ".tsv", ".nfo",
                                                 ".text", ".diff", ".patch", ".srt")):
        return True
    types = [mimetype or ""] + list(ancestors or ())
    return any(t == "text/plain" or t in _TEXT_TYPES for t in types)
