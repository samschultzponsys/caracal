# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal Notepad window: opening, problems bar, fixes, tabs on/off, line endings."""
import importlib.util
import os
import tempfile
import unittest

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal.editor import window as W  # noqa: E402

_TMP = tempfile.TemporaryDirectory()


def _forget_feature_settings():
    # features.on() keeps the QSettings it opened first. When another test module ran first,
    # that one still points at the old settings path, so "editor/tabs" written below would go
    # to a different file than the one Notepad reads. Make it open the file again.
    from caracal import features
    features._settings = None


def setUpModule():
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(_TMP.name, "cfg"))
    _forget_feature_settings()
    unittest.addModuleCleanup(_forget_feature_settings)


class NotepadTest(unittest.TestCase):
    def setUp(self):
        QSettings("caracal", "caracal").setValue("editor/tabs", False)
        self.dir = tempfile.mkdtemp(dir=_TMP.name)

    def tearDown(self):
        for w in W.windows():
            for d in w.docs():
                d.edit.document().setModified(False)
        W.close_all()

    def _file(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def test_json_problems_and_fix(self):
        w = W.open_paths([self._file("a.json", b'{"a": 1,}\n')])
        d = w.doc()
        self.assertEqual(d.lang, "json")
        self.assertEqual(len(d.problems), 1)
        self.assertFalse(d.bar.isHidden())
        d.apply_fix(d.problems[0])
        self.assertEqual(d.edit.toPlainText(), '{"a": 1}\n')
        self.assertEqual(d.problems, [])
        self.assertTrue(d.bar.isHidden())
        d.edit.undo()
        self.assertEqual(d.edit.toPlainText(), '{"a": 1,}\n')

    def test_windows_without_tabs_and_tabs_with(self):
        a = self._file("a.txt", b"one")
        b = self._file("b.txt", b"two")
        w1 = W.open_paths([a])
        w2 = W.open_paths([b])
        self.assertIsNot(w1, w2)
        self.assertIs(W.open_paths([a]), w1)          # already open: just shown
        QSettings("caracal", "caracal").setValue("editor/tabs", True)
        c = self._file("c.txt", b"three")
        w3 = W.open_paths([c], w2)
        self.assertIs(w3, w2)
        self.assertEqual(w2.tabs.count(), 2)

    def test_crlf_and_encoding_kept(self):
        p = self._file("w.txt", "caf\xe9\r\nline\r\n".encode("cp1252"))
        w = W.open_paths([p])
        d = w.doc()
        self.assertEqual((d.eol, d.encoding), ("\r\n", "cp1252"))
        d.edit.moveCursor(QTextCursor.End)
        d.edit.insertPlainText("more\n")
        self.assertTrue(w.save())
        with open(p, "rb") as fh:
            self.assertEqual(fh.read(), "caf\xe9\r\nline\r\nmore\r\n".encode("cp1252"))

    def test_ask_before_closing_unsaved(self):
        w = W.open_paths([])
        w.doc().edit.insertPlainText("draft")
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Cancel)
        try:
            self.assertFalse(W.close_all())
            self.assertIn(w, W.windows())
        finally:
            QMessageBox.question = orig

    def test_is_text_file(self):
        self.assertTrue(W.is_text_file(self._file("x.yaml", b"a: 1")))
        self.assertTrue(W.is_text_file(self._file("notes", b"hi"), "text/plain"))
        self.assertFalse(W.is_text_file(self._file("p.html", b"<html>"), "text/html"))
        self.assertFalse(W.is_text_file(self._file("i.png", b"\x89PNG"), "image/png"))


if __name__ == "__main__":
    unittest.main()


class OwnTaskbarTest(unittest.TestCase):
    def tearDown(self):
        QSettings("caracal", "caracal").remove("features/notepad_own_taskbar")
        W.close_all()

    def test_notepad_id_only_while_first_shown(self):
        from PySide6.QtGui import QGuiApplication
        from caracal.editor import taskbar
        QGuiApplication.setDesktopFileName("com.spazcat.Caracal")
        seen = []
        orig = taskbar.show_as_notepad

        def spy(window, show):
            orig(window, lambda: (seen.append(QGuiApplication.desktopFileName()), show()))
        taskbar.show_as_notepad = spy
        try:
            w = W.new_window()
            w.show()
        finally:
            taskbar.show_as_notepad = orig
        self.assertEqual(seen, [taskbar.APP_ID])
        self.assertEqual(QGuiApplication.desktopFileName(), "com.spazcat.Caracal")
        self.assertTrue(w.isVisible())
        w.hide()
        w.show()                                   # later shows keep the window as it is
        self.assertTrue(w.isVisible())

    def test_off_keeps_caracal_id(self):
        from PySide6.QtGui import QGuiApplication
        from caracal.editor import taskbar
        QSettings("caracal", "caracal").setValue("features/notepad_own_taskbar", False)
        QGuiApplication.setDesktopFileName("com.spazcat.Caracal")
        seen = []
        taskbar.show_as_notepad(None, lambda: seen.append(QGuiApplication.desktopFileName()))
        self.assertEqual(seen, ["com.spazcat.Caracal"])
