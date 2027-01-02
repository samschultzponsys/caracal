# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""11.7: whole rows of icons, search results in the folder's view, Space in results, and
Back / Forward / Up returning to the file that was selected."""
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QKeyEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal.explorer import iconfit, viewprefs  # noqa: E402
from tests.test_gui_nav import _Ctl, spin, wait  # noqa: E402

_TMP = tempfile.TemporaryDirectory()
_home = os.environ.get("HOME")


def setUpModule():
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(_TMP.name, "cfg"))
    os.environ["HOME"] = os.path.join(_TMP.name, "home")
    os.makedirs(os.environ["HOME"], exist_ok=True)


def tearDownModule():
    os.environ["HOME"] = _home or ""


def wheel(view, angle, mods=Qt.NoModifier, pixels=0):
    vp = view.viewport()
    p = QPointF(vp.rect().center())
    QApplication.sendEvent(vp, QWheelEvent(p, QPointF(vp.mapToGlobal(p.toPoint())),
                                           QPoint(0, pixels), QPoint(0, angle), Qt.NoButton, mods,
                                           Qt.NoScrollPhase, False))


class FitMath(unittest.TestCase):
    def test_whole_rows_at_least_two(self):
        for h in range(260, 1500, 37):
            for w in (400, 900, 1900):
                for size in (48, 96, 256):
                    rows, cols, icon, cw, ch = iconfit.fit(w, h, size, 17)
                    self.assertGreaterEqual(rows, 2, (w, h, size))
                    self.assertLess(h - rows * ch, rows)         # only rounding is left over
                    self.assertLessEqual(icon + iconfit.extra_height(17), ch)
                    self.assertLessEqual(cols * cw, w)

    def test_low_window_gives_one_row(self):
        self.assertEqual(iconfit.fit(900, 120, 256, 17)[0], 1)


class _WindowCase(unittest.TestCase):
    def setUp(self):
        QSettings("caracal", "caracal").clear()
        self.root = os.path.realpath(tempfile.mkdtemp(dir=_TMP.name))
        os.makedirs(os.path.join(self.root, "sub", "deep"))
        img = QImage(64, 48, QImage.Format_RGB32)
        img.fill(QColor("#336699"))
        for i in range(60):
            img.save(os.path.join(self.root, "pic%02d.png" % i))
        for i in range(5):
            img.save(os.path.join(self.root, "sub", "other%d.png" % i))
        from caracal.explorer.window import ExplorerWindow
        self.w = ExplorerWindow(_Ctl(), self.root)
        self.addCleanup(self.w.close)
        self.w.resize(1100, 700)
        self.w.show()
        self.assertTrue(wait(lambda: self.listed("pic59.png")))
        spin(50)

    def listed(self, *rel):
        return self.w.model.index_for_path(os.path.join(self.root, *rel)).isValid() and \
            not self.w.model.loading

    def settled(self):
        f = self.w.icon_fit
        return not f._settle.isActive() and not f._moving()

    def assertWholeRows(self, view):
        h = view.viewport().height()
        shown = [view.visualRect(view.model().index(r, 0))
                 for r in range(view.model().rowCount())]
        # the height rarely divides evenly: a few empty pixels of the next row may show
        rest = view.viewport().height() % (view.gridSize().height())
        shown = [r for r in shown if r.bottom() > 0 and r.top() < h - rest]
        self.assertTrue(shown)
        for r in shown:
            self.assertGreaterEqual(r.top(), -6)
            self.assertLessEqual(r.bottom(), h)
        self.assertGreaterEqual(len({r.top() for r in shown}), 2)

    def search(self, text):
        self.w.search.setText(text)
        self.w.run_search()
        self.assertTrue(wait(lambda: self.w.results_model.rowCount() > 0 and
                             not self.w._walk_running))


class RowsTest(_WindowCase):
    def test_rows_never_cut(self):
        w = self.w
        for mode in ("medium", "large", "xl"):
            w.set_view(mode)
            for size in ((1100, 700), (900, 520), (1400, 1000)):
                w.resize(*size)
                spin(60)
                self.assertWholeRows(w.icons)
                sb = w.icons.verticalScrollBar()
                for v in (sb.maximum() // 3, sb.maximum()):
                    sb.setValue(v)               # e.g. the scroll bar let go anywhere
                    self.assertTrue(wait(lambda: self.settled()))
                    self.assertWholeRows(w.icons)

    def test_wheel_moves_one_row(self):
        w = self.w
        w.set_view("xl")
        spin(50)
        sb, cell = w.icons.verticalScrollBar(), w.icon_fit.cell
        wheel(w.icons, -120)
        spin(20)
        self.assertLess(sb.value(), cell)        # on its way, not there in one jump
        spin(350)
        self.assertEqual(sb.value(), cell)
        wheel(w.icons, -120)
        wheel(w.icons, -120)                     # quick turns add up
        spin(400)
        self.assertEqual(sb.value(), 3 * cell)
        wheel(w.icons, -30, pixels=-(cell // 3))   # touchpad: follows, then settles
        self.assertEqual(sb.value(), 3 * cell + cell // 3)
        spin(600)
        self.assertEqual(sb.value(), 3 * cell)

    def test_ctrl_wheel_zooms_by_rows_and_is_remembered(self):
        w = self.w
        w.set_view("large")
        spin(50)
        rows = w.icon_fit.rows
        wheel(w.icons, 120, Qt.ControlModifier)
        self.assertEqual(w.icon_fit.rows, rows - 1)
        for _ in range(10):
            wheel(w.icons, 120, Qt.ControlModifier)
        self.assertEqual((w.icon_fit.rows, w.view_mode), (2, "xl"))
        wheel(w.icons, -120, Qt.ControlModifier)
        self.assertEqual(w.icon_fit.rows, 3)
        size = w._icon_size
        self.assertEqual(viewprefs.icon_size_for(w.settings, self.root), size)
        w.go(os.path.join(self.root, "sub"))
        self.assertEqual(w.view_mode, "details")
        w.back()
        self.assertEqual((w._icon_size, w.icon_fit.rows), (size, 3))
        for _ in range(20):
            wheel(w.current_view(), -120, Qt.ControlModifier)
        self.assertEqual(w.view_mode, "details")
        wheel(w.details, 120, Qt.ControlModifier)
        wheel(w.icons, 120, Qt.ControlModifier)
        self.assertEqual(w.view_mode, "medium")

    def test_off_keeps_fixed_sizes(self):
        w = self.w
        w.settings.setValue(iconfit.KEY, 0)
        w.set_view("xl")
        spin(50)
        self.assertEqual(w.icons.iconSize().width(), 256)
        self.assertFalse(w.icon_fit.active)


class SearchViewTest(_WindowCase):
    def test_results_use_the_folders_view(self):
        w = self.w
        self.search("pic")
        self.assertIs(w.content.currentWidget(), w.results)       # Details folder
        w._end_search(clear_box=True)
        w.set_view("large")
        self.search("pic")
        self.assertIs(w.content.currentWidget(), w.result_icons)
        spin(100)
        self.assertWholeRows(w.result_icons)
        self.assertTrue(wait(lambda: len(w.result_thumbs._thumbs) >= w.result_fit.rows))
        w.set_view("details")                    # another view for these results only
        self.assertIs(w.content.currentWidget(), w.results)
        w._end_search(clear_box=True)
        self.assertEqual(w.view_mode, "large")
        self.assertIs(w.content.currentWidget(), w.icons)

    def test_setting_off_keeps_the_list(self):
        w = self.w
        w.settings.setValue("explorer/search_match_view", False)
        w.set_view("large")
        self.search("pic")
        self.assertIs(w.content.currentWidget(), w.results)

    def test_space_opens_quick_look(self):
        w = self.w
        for mode in ("details", "large"):
            w.set_view(mode)
            self.search("other")
            view = w.current_view()
            idx = w.results_model.index(0, 0)
            view.setCurrentIndex(idx)
            path = idx.data(Qt.UserRole)
            self.assertEqual(w.selected_paths(), [path])
            from caracal.explorer import quicklook
            with mock.patch.object(quicklook.QuickLook, "show_path") as show:
                QApplication.sendEvent(view, QKeyEvent(QEvent.KeyPress, Qt.Key_Space,
                                                       Qt.NoModifier, " "))
                show.assert_called_once_with(path)
            self.assertEqual(w._quick_step(1), w.results_model.index(1, 0).data(Qt.UserRole))
            urls = w.results_model.mimeData([idx]).urls()
            self.assertEqual([u.toLocalFile() for u in urls], [path])
            w._end_search(clear_box=True)


class ReturnTest(_WindowCase):
    def test_back_forward_and_up_select_what_was_selected(self):
        w = self.w
        sub = os.path.join(self.root, "sub")
        for mode in ("details", "large"):
            w.set_view(mode)
            pic = os.path.join(self.root, "pic45.png")
            w.select_paths([pic])
            spin(600)
            top = w.current_view().verticalScrollBar().value()
            self.assertGreater(top, 0)
            w.go(sub)
            self.assertTrue(wait(lambda: self.listed("sub", "other3.png")))
            other = os.path.join(sub, "other3.png")
            w.select_paths([other])
            spin(50)
            w.back()
            self.assertTrue(wait(lambda: w.selected_paths() == [pic]), mode)
            spin(600)
            self.assertEqual(w.current_view().verticalScrollBar().value(), top)
            w.forward()
            self.assertTrue(wait(lambda: w.selected_paths() == [other]), mode)
            w.up()
            self.assertTrue(wait(lambda: w.selected_paths() == [sub]), mode)

    def test_address_bar_folder_selects_the_one_you_came_from(self):
        w = self.w
        sub = os.path.join(self.root, "sub")
        deep = os.path.join(sub, "deeper", "still")
        os.makedirs(deep, exist_ok=True)
        for target, came in ((sub, os.path.join(sub, "deeper")), (self.root, sub)):
            w.go(deep)
            self.assertTrue(wait(lambda: not w.model.loading and w.current_location() == deep))
            w.address.navigate.emit(target)
            self.assertTrue(wait(lambda: w.selected_paths() == [came]), target)

    def test_quick_back_and_forward_keeps_it(self):
        w = self.w
        pic = os.path.join(self.root, "pic45.png")
        w.select_paths([pic])
        spin(50)
        w.go(os.path.join(self.root, "sub"))
        w.back()
        w.forward()                              # left before the listing was in
        w.back()
        self.assertTrue(wait(lambda: w.selected_paths() == [pic]))


class DialogTest(unittest.TestCase):
    def test_open_dialog_search_view_and_back(self):
        QSettings("caracal", "caracal").clear()
        root = os.path.realpath(tempfile.mkdtemp(dir=_TMP.name))
        os.makedirs(os.path.join(root, "sub"))
        for i in range(40):
            open(os.path.join(root, "f%02d.txt" % i), "w").close()
        from caracal import filechooser as fc
        d = fc.FileChooserDialog(fc.Request(
            fc.OPEN, options={"current_folder": os.fsencode(root) + b"\0"}))
        self.addCleanup(d.close)
        d.resize(900, 600)
        d.show()
        f = os.path.join(root, "f30.txt")
        self.assertTrue(wait(lambda: d.model.index_for_path(f).isValid()))
        d.set_view("large")
        spin(50)
        self.assertGreaterEqual(d.icon_fit.rows, 2)
        d.view.selectionModel().setCurrentIndex(
            d.model.index_for_path(f), d.view.selectionCommand(d.model.index_for_path(f)))
        d.go(os.path.join(root, "sub"))
        spin(100)
        d.back()
        self.assertTrue(wait(lambda: d._selected_paths() == [f]))
        d.search.setText("f3")
        d.run_search()
        self.assertTrue(wait(lambda: d.results.topLevelItemCount() == 10))
        self.assertIs(d.content.currentWidget(), d.result_icons)
        d.result_icons.setCurrentIndex(d.results.model().index(0, 0))
        self.assertEqual(len(d._selected_paths()), 1)


if __name__ == "__main__":
    unittest.main()
