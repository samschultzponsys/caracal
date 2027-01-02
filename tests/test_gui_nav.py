# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Headless checks of the navigation pane, address bar and Open/Save dialog behaviour
(3.4–3.6): following into slow shares, pins, Enter on folders, preview, Name width."""
import importlib.util
import os
import tempfile
import time
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (QEvent, QEventLoop, QItemSelectionModel, QMimeData, QPoint, QPointF,
                            QModelIndex, QSettings, Qt, QTimer, QUrl)
from PySide6.QtGui import QColor, QDropEvent, QImage, QKeyEvent
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from caracal import fsinfo  # noqa: E402
from caracal.explorer import navpane, pins, places, widgets  # noqa: E402

_TMP = tempfile.TemporaryDirectory()
_saved = {}


def setUpModule():
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(_TMP.name, "cfg"))
    for k in ("HOME",):
        _saved[k] = os.environ.get(k)
    os.environ["HOME"] = os.path.join(_TMP.name, "home")
    os.makedirs(os.environ["HOME"], exist_ok=True)
    _saved["volumes"] = (places.mounted_volumes, places.unmounted_devices)


def tearDownModule():
    for k, v in _saved.items():
        if k == "volumes":
            places.mounted_volumes, places.unmounted_devices = v
        elif v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, ms=4000):
    end = time.time() + ms / 1000
    while time.time() < end:
        if cond():
            return True
        spin(30)
    return cond()


class _Vol:
    def __init__(self, label, path):
        self.label, self.path, self.removable = label, path, False


def _fake_drive(path, label="Spazcat Drive (cloud)"):
    places.mounted_volumes = lambda: [_Vol(label, path)]
    places.unmounted_devices = lambda: []


def _find(nav, loc, pinned=None):
    m = nav.model_

    def walk(parent):
        for r in range(m.rowCount(parent)):
            i = m.index(r, 0, parent)
            if i.data(navpane.LOC) == loc and (pinned is None or bool(i.data(navpane.PINNED)) == pinned):
                return i
            f = walk(i)
            if f is not None:
                return f
        return None
    return walk(m.index(-1, -1))


class NavPaneTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir=_TMP.name)
        self.deep = os.path.join(self.root, "@Home", "Work Share", "Sites", "Demo")
        os.makedirs(self.deep)
        os.makedirs(os.path.join(self.root, "@Shares", "x"))
        _fake_drive(self.root)

    def test_reveal_waits_for_slow_share(self):
        orig = fsinfo.listdirs

        def slow(p, **kw):
            time.sleep(0.15)
            return orig(p, **kw)
        fsinfo.listdirs = slow
        try:
            n = navpane.NavPane()
            n.rebuild()
            self.assertTrue(n.reveal(self.deep))
            self.assertTrue(wait(lambda: n.currentIndex().data(navpane.LOC) == self.deep))
        finally:
            fsinfo.listdirs = orig

    def test_collapse_branches_left(self):
        n = navpane.NavPane()
        n.rebuild()
        n.reveal(os.path.join(self.root, "@Shares", "x"))
        self.assertTrue(wait(lambda: n.currentIndex().data(navpane.LOC) ==
                             os.path.join(self.root, "@Shares", "x")))
        n.reveal(self.deep)
        self.assertTrue(wait(lambda: n.currentIndex().data(navpane.LOC) == self.deep))
        self.assertFalse(n.isExpanded(_find(n, os.path.join(self.root, "@Shares"))))

    def test_pane_never_scrolls_by_itself(self):
        for i in range(60):
            os.makedirs(os.path.join(self.root, "@Shares", "f%02d" % i))
        n = navpane.NavPane()
        n.resize(220, 200)
        n.rebuild()
        n.show()
        target = os.path.join(self.root, "@Shares", "f45")
        n.reveal(target)
        self.assertTrue(wait(lambda: n.currentIndex().data(navpane.LOC) == target))
        spin(50)
        bar = n.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum() // 3)
        n.horizontalScrollBar().setValue(0)
        before = (bar.value(), n.indexAt(QPoint(1, 1)).data(navpane.LOC))
        n.reveal(os.path.join(self.root, "@Shares", "f50"))          # navigating elsewhere
        n.setCurrentIndex(_find(n, os.path.join(self.root, "@Shares", "f02")))  # Qt's own
        spin(50)
        self.assertEqual((bar.value(), n.indexAt(QPoint(1, 1)).data(navpane.LOC)), before)
        self.assertEqual(n.horizontalScrollBar().value(), 0)
        # with the old behaviour switched on, it scrolls to the open folder
        QSettings("caracal", "caracal").setValue("explorer/nav_scroll", True)
        try:
            bar.setValue(0)
            n.reveal(os.path.join(self.root, "@Shares", "f55"))
            spin(50)
            self.assertGreater(bar.value(), 0)
        finally:
            QSettings("caracal", "caracal").remove("explorer/nav_scroll")
        n.close()

    def test_address_bar_uses_drive_name(self):
        n = navpane.NavPane()
        n.rebuild()
        a = widgets.AddressBar()
        a.nav = n
        labels = [s[0] for s in a._segments(self.deep)]
        self.assertEqual(labels[:3], ["This PC", "Spazcat Drive (cloud)", "@Home"])
        a.pc_crumb = False
        self.assertEqual(a._segments(self.deep)[0][0], "Spazcat Drive (cloud)")

    def test_pins_moved(self):
        self.assertEqual(pins.moved(["a", "b", "c"], "c", "a", False), ["c", "a", "b"])
        self.assertEqual(pins.moved(["a", "b", "c"], "a", "c", True), ["b", "c", "a"])
        self.assertEqual(pins.moved(["a", "b", "c"], "b", None, False), ["b", "a", "c"])

    def test_pin_drag_reorder_and_drop_to_pin(self):
        a, b = (os.path.join(self.root, x) for x in ("@Home", "@Shares"))
        n = navpane.NavPane()
        n.pinned = [a, b]
        got = []
        n.on_pins_reordered = got.append
        n.on_pin = got.append
        n.rebuild()
        n.show()
        r = n.visualRect(_find(n, a, pinned=True))
        mime = QMimeData()
        mime.setData(navpane.PIN_MIME, b.encode())
        n.dropEvent(QDropEvent(QPointF(r.center().x(), r.top() + 2), Qt.MoveAction, mime,
                               Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(got[-1], [b, a])
        hr = n.visualRect(_find(n, "caracal:home"))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(self.deep)])
        ev = QDropEvent(QPointF(hr.center()), Qt.CopyAction | Qt.LinkAction, mime,
                        Qt.LeftButton, Qt.NoModifier)
        n.dropEvent(ev)
        self.assertEqual(got[-1], [self.deep])
        self.assertNotEqual(ev.dropAction(), Qt.MoveAction)

    def test_pins_expand(self):
        a = os.path.join(self.root, "@Home")
        n = navpane.NavPane()
        n.pinned = [a]
        n.rebuild()
        idx = _find(n, a, pinned=True)
        n.expand(idx)
        self.assertTrue(wait(lambda: n.model_.rowCount(idx) == 1 and
                             n.model_.index(0, 0, idx).data() == "Work Share"))


class FileChooserTest(unittest.TestCase):
    def setUp(self):
        from caracal import filechooser as fc
        self.fc = fc
        self.dir = tempfile.mkdtemp(dir=_TMP.name)
        os.makedirs(os.path.join(self.dir, "Folder"))
        img = QImage(32, 32, QImage.Format_RGB32)
        img.fill(QColor("red"))
        img.save(os.path.join(self.dir, "a.png"))
        _fake_drive(self.dir)

    def _dialog(self, **opts):
        d = self.fc.FileChooserDialog(self.fc.Request(self.fc.OPEN, options=opts))
        d.resize(1400, 600)
        d.show()
        d.go(self.dir)
        self.assertTrue(wait(lambda: d.model.rowCount() >= (1 if opts.get("directory") else 2)))
        return d

    def _select(self, d, name):
        for r in range(d.model.rowCount()):
            i = d.model.index(r, 0)
            if d.model.filePath(i) == os.path.join(self.dir, name):
                d.view.selectionModel().select(
                    i, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
                return
        self.fail(name)

    def test_enter_opens_folder(self):
        d = self._dialog(directory=True)
        self._select(d, "Folder")
        d.eventFilter(d.view, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        self.assertEqual(d.folder, os.path.join(self.dir, "Folder"))
        self.assertTrue(d.isVisible())
        d.reject()

    def test_preview_pane(self):
        d = self._dialog()
        self._select(d, "a.png")
        self.assertTrue(wait(lambda: d.preview.title.text() == "a.png" and
                             not d.preview.image.pixmap().isNull()))
        d.preview_btn.toggle()
        self.assertFalse(d.preview.isVisible())
        d.preview_btn.toggle()
        d.reject()

    def test_name_column_fills(self):
        from caracal.explorer.columns import NAME
        d = self._dialog()
        spin(100)
        h = d.view.header()
        total = sum(h.sectionSize(i) for i in range(h.count()) if not h.isSectionHidden(i))
        self.assertEqual(total, d.view.viewport().width())
        self.assertGreater(h.sectionSize(NAME), 300)
        d.reject()

    def test_drag_out_copy_only(self):
        d = self._dialog()
        for mode in ("large", "list", "details"):
            d.set_view(mode, save=False)
            self.assertTrue(d.icons.dragEnabled())
        self.assertTrue(d.view.dragEnabled())
        self.assertFalse(d.model.supportedDragActions() & Qt.MoveAction)
        i = d.model.index_for_path(os.path.join(self.dir, "a.png"))
        urls = d.model.mimeData([i]).urls()
        self.assertEqual([u.toLocalFile() for u in urls], [os.path.join(self.dir, "a.png")])
        d.reject()

    def test_pin_from_dialog(self):
        d = self._dialog()
        target = os.path.join(self.dir, "Folder")
        d._set_pins(d.nav.pinned + [target])
        self.assertIn(target, pins.load(d.settings))
        self.assertIsNotNone(_find(d.nav, target, pinned=True))
        d.reject()


class _Ctl:
    """Just enough of the tray app for an Explorer window."""

    def __init__(self):
        self.settings = QSettings("caracal", "caracal")
        self.drive_listeners, self.locations, self.drives = [], [], []
        self.faster, self.index, self.explorers, self.stuck_mounts = {}, None, [], []

    def version_html(self):
        return "v", "v"

    def __getattr__(self, name):
        return lambda *a, **k: None


class TagsTest(unittest.TestCase):
    def test_tag_column_tint_and_menu(self):
        from caracal.explorer import columns, tags
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        f = os.path.join(root, "f.txt")
        with open(f, "w") as fh:
            fh.write("x")
        if not tags.supported(root):
            self.skipTest("no user xattrs here")
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.resize(1000, 600)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(f).isValid()))
        w.set_tag([f], "red", True)
        w.set_tag([f], "project x", True)
        self.assertEqual(tags.get(f), ["red", "project x"])
        e = w.model._by_path[f]
        self.assertEqual(e.tags, ["red", "project x"])
        tcol = columns.index_of("tags")
        idx = w.model.index_for_path(f)
        self.assertEqual(w.model.data(idx.siblingAtColumn(tcol)), "red, project x")
        self.assertIsNotNone(w.model.data(idx.siblingAtColumn(tcol), Qt.DecorationRole))
        bg = w.model.data(idx, Qt.BackgroundRole)
        self.assertEqual(bg.name(), QColor(tags.DEFAULT_COLORS["red"]).name())
        self.assertIn("Tags: red, project x", w.model.data(idx, Qt.ToolTipRole))
        # the menu ticks what's set; unticking removes it
        from PySide6.QtWidgets import QMenu
        m = QMenu()
        w._tags_menu(m, [f])
        checked = [a.text() for a in m.actions() if a.isChecked()]
        self.assertEqual(sorted(checked), ["Red", "project x"])
        w.set_tag([f], "red", False)
        self.assertEqual(tags.get(f), ["project x"])
        self.assertIsNone(w.model.data(idx, Qt.BackgroundRole))   # no coloured tag left
        # a fresh load reads tags in the background (tint on, local disk)
        w.model.reload() if hasattr(w.model, "reload") else w.refresh()
        self.assertTrue(wait(lambda: (w.model._by_path.get(f) or e).tags == ["project x"]))
        w.clear_tags([f])
        self.assertEqual(tags.get(f), [])
        # turned off: no menu, no reads
        w.settings.setValue("explorer/tags", False)
        self.assertFalse(w.model.tags_wanted())
        w.settings.setValue("explorer/tags", True)
        w.close()

    def test_tags_nav_and_page(self):
        from caracal.explorer import tags
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        f = os.path.join(root, "plan.txt")
        open(f, "w").close()
        if not tags.supported(root):
            self.skipTest("no user xattrs here")
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        w.set_tag([f], "green", True)
        self.assertIsNotNone(_find(w.nav, "caracal:tags"))
        self.assertIsNotNone(_find(w.nav, "caracal:tag:green"))
        shown = []
        orig = w.tiles.set_sections
        w.tiles.set_sections = lambda secs, **kw: (shown.append(secs), orig(secs, **kw))
        w.go("caracal:tag:green")
        self.assertTrue(wait(lambda: shown and shown[-1][0][1]))
        self.assertEqual([t.key for t in shown[-1][0][1]], [f])
        self.assertEqual(w.tabbar.tabText(w.tabbar.currentIndex()), "Tag: green")
        # untagged outside Caracal: the page forgets it
        tags.set_tags(f, [])
        w.go("caracal:tags")
        w.go("caracal:tag:green")
        self.assertTrue(wait(lambda: "Nothing tagged" in shown[-1][0][0]))
        self.assertEqual(tags.in_use(w.settings), [])
        w.close()


class ArchiveFolderTest(unittest.TestCase):
    def test_open_zip_as_folder(self):
        import zipfile
        from caracal.explorer import archview
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        z = os.path.join(root, "pack.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("inside.txt", "hi")
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(z).isValid()))
        w.activate(w.model.index_for_path(z))
        self.assertTrue(wait(lambda: w.current_location().startswith(archview.cache_root())))
        self.assertTrue(w.arch_bar.isVisible())
        self.assertIn("pack.zip", w.arch_label.text())
        w._close_archive()
        self.assertEqual(w.current_location(), root)
        self.assertFalse(w.arch_bar.isVisible())
        archview.cleanup(days=-1)
        w.close()


class QuickLookRichTest(unittest.TestCase):
    def test_markdown_and_code(self):
        from caracal.explorer.quicklook import QuickLook
        root = tempfile.mkdtemp(dir=_TMP.name)
        md = os.path.join(root, "README.md")
        with open(md, "w") as fh:
            fh.write("# Title\n\nSome *text*.\n")
        py = os.path.join(root, "x.py")
        with open(py, "w") as fh:
            fh.write("def f():\n    return 1\n")
        q = QuickLook(None, lambda n: None)
        q.show_path(md)
        self.assertTrue(wait(lambda: q.stack.currentWidget() is q.rich))
        self.assertIn("Title", q.rich.toPlainText())
        q.show_path(py)
        self.assertTrue(wait(lambda: q.stack.currentWidget() is q.text))
        self.assertIsNotNone(q._hl)
        # Space closes it whatever has focus inside (the text view would page down)
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        q.text.setFocus()
        QApplication.sendEvent(q.text.viewport(), QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
        self.assertFalse(q.isVisible())
        q.close()

    def test_space_toggles_from_the_window(self):
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        img = os.path.join(root, "pic.png")
        im = QImage(40, 30, QImage.Format_RGB32)
        im.fill(QColor("red"))
        im.save(img)
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(img).isValid()))
        w.select_paths([img])
        self.assertTrue(wait(lambda: w.selected_paths() == [img]))
        self.assertTrue(w.quick_look())
        self.assertTrue(w._quick.isVisible())
        self.assertTrue(w.quick_look())          # Space again, focus still in the window
        self.assertFalse(w._quick.isVisible())
        w.close()


class QuickLookMediaTest(unittest.TestCase):
    def _pics(self, n=3):
        root = tempfile.mkdtemp(dir=_TMP.name)
        paths = []
        for i in range(n):
            p = os.path.join(root, "p%d.png" % i)
            im = QImage(40, 20, QImage.Format_RGB32)
            im.fill(QColor("blue"))
            im.save(p)
            paths.append(p)
        return root, paths

    def test_fill_zoom_and_wrap(self):
        from caracal.explorer import quicklook
        from caracal.explorer.window import ExplorerWindow
        dings = []
        quicklook.ding, saved = (lambda v=1.0: dings.append(v)), quicklook.ding
        try:
            root, paths = self._pics()
            _fake_drive(root)
            w = ExplorerWindow(_Ctl(), root)
            w.show()
            self.assertTrue(wait(lambda: all(w.model.index_for_path(p).isValid() for p in paths)))
            w.select_paths([paths[-1]])
            self.assertTrue(wait(lambda: w.selected_paths() == [paths[-1]]))
            self.assertTrue(w.quick_look())
            q = w._quick
            self.assertTrue(wait(lambda: q.image.img is not None))
            # a small picture is blown up to the window's height
            r = q.image._rect()
            self.assertAlmostEqual(r.height(), q.image.height(), delta=1)
            # Ctrl+scroll zooms
            q.image.zoom_by(2.0)
            self.assertAlmostEqual(q.image._rect().height(), 2 * q.image.height(), delta=2)
            # Right at the last file goes round to the first, with a ding
            q.go(1)
            self.assertTrue(wait(lambda: q.path == paths[0]))
            self.assertEqual(len(dings), 1)
            self.assertEqual(q.image.zoom, 1.0)      # a new file starts unzoomed
            q.go(-1)
            self.assertTrue(wait(lambda: q.path == paths[-1]))
            self.assertEqual(len(dings), 2)
            q.close()
            w.close()
        finally:
            quicklook.ding = saved

    def test_arrows_skip_other_media(self):
        from caracal.explorer import quicklook
        files = ["a.jpg", "b.mp4", "c.mp3", "d.png", "e.mkv", "f.txt", "g.webm"]
        pos = {"i": 0}

        def step(n, wrap=False):
            if wrap:
                pos["i"] = 0 if n > 0 else len(files) - 1
                return files[pos["i"]]
            j = pos["i"] + n
            if not 0 <= j < len(files):
                return None
            pos["i"] = j
            return files[j]
        q = quicklook.QuickLook(None, step)
        q.show_path = lambda p: setattr(q, "path", p)
        saved = quicklook.ding
        quicklook.ding = lambda v=1.0: None
        s = quicklook._settings()                    # the settings quick look reads
        for k in ("wrap", "skip_from_picture", "skip_from_video"):
            s.remove("quicklook/" + k)
        try:
            q.path = "a.jpg"
            q.go(1)
            self.assertEqual(q.path, "d.png")           # past the video and the song
            q.go(1)
            self.assertEqual(q.path, "f.txt")           # other files are still shown
            q.path, pos["i"] = "b.mp4", 1
            q.go(1)
            self.assertEqual(q.path, "e.mkv")
            q.go(1)
            self.assertEqual(q.path, "f.txt")
            q.path, pos["i"] = "g.webm", 6
            q.go(1)                                      # round, past a.jpg
            self.assertEqual(q.path, "b.mp4")
            # only one of its kind and nothing else: stays put, selection back on it
            files[:] = ["x.jpg", "y.mp4"]
            q.path, pos["i"] = "x.jpg", 0
            q.go(1)
            self.assertEqual((q.path, pos["i"]), ("x.jpg", 0))
            s.setValue("quicklook/wrap", False)
            q.go(1)
            self.assertEqual((q.path, pos["i"]), ("x.jpg", 0))
            s.setValue("quicklook/skip_from_picture", False)
            q.go(1)
            self.assertEqual(q.path, "y.mp4")            # setting off: every file
        finally:
            quicklook.ding = saved
            s.remove("quicklook/wrap")
            s.remove("quicklook/skip_from_picture")
            q.close()

    def test_browsing_kind_survives_documents_and_folders(self):
        """Windows report: with "skip videos and music" on, the arrows still played a
        video after a document, and stopped on folders (just a folder icon)."""
        from caracal.explorer import quicklook
        files = ["a.jpg", "notes.pdf", "b.mp4", "Sub", "c.png", "d.mp4"]
        pos = {"i": 0}

        def step(n, wrap=False):
            j = pos["i"] + n
            if wrap or not 0 <= j < len(files):
                return None
            pos["i"] = j
            return files[j]
        q = quicklook.QuickLook(None, step)
        q.show_path = lambda p: setattr(q, "path", p)
        q.is_dir = lambda p: p == "Sub"
        s = quicklook._settings()
        for k in ("wrap", "skip_from_picture", "skip_from_video"):
            s.remove("quicklook/" + k)
        s.setValue("quicklook/wrap", False)
        try:
            q.path = "a.jpg"
            q.go(1)
            self.assertEqual(q.path, "notes.pdf")       # other files are still shown
            q.go(1)
            self.assertEqual(q.path, "c.png")           # past the video and the folder
            q.go(-1)
            self.assertEqual(q.path, "notes.pdf")
        finally:
            s.remove("quicklook/wrap")
            q.close()

    def test_picture_hover(self):
        from caracal.explorer.window import ExplorerWindow
        root, paths = self._pics(1)
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(paths[0]).isValid()))
        view = w.current_view()
        idx = w.model.index_for_path(paths[0])
        pos = view.visualRect(idx).center()
        hit = w._hover_hit(view, pos)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], paths[0])
        w.hover._pending = (view.viewport(), paths[0], hit[1], pos)
        view.viewport().underMouse = lambda: True
        w.hover._start()
        self.assertTrue(wait(lambda: w.hover._screen is not None and w.hover._screen.isVisible()))
        w.hover.stop()
        self.assertFalse(w.hover._screen.isVisible())
        w.close()


class RenameKeepsExtensionTest(unittest.TestCase):
    def test_f2_selects_the_name_only(self):
        from PySide6.QtWidgets import QLineEdit
        from caracal.explorer.ribbon import stem_length
        from caracal.explorer.window import ExplorerWindow
        self.assertEqual(stem_length("photo.v2.jpg"), len("photo.v2"))
        self.assertEqual(stem_length(".bashrc"), len(".bashrc"))
        self.assertEqual(stem_length("my.folder", is_dir=True), len("my.folder"))
        root = tempfile.mkdtemp(dir=_TMP.name)
        f = os.path.join(root, "holiday.jpg")
        open(f, "w").close()
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(f).isValid()))
        for view_name in ("details", "large"):
            w.set_view(view_name)
            w.select_paths([f])
            self.assertTrue(wait(lambda: w.selected_paths() == [f]))
            w.rename()
            spin(50)
            ed = w.current_view().findChild(QLineEdit)
            self.assertIsNotNone(ed)
            self.assertEqual(ed.text(), "holiday.jpg")
            self.assertEqual(ed.selectedText(), "holiday")
            w.current_view().closePersistentEditor(w.current_view().currentIndex())
            w.current_view().setFocus()
            spin(50)
        # changing the extension from the box works
        idx = w.model.index_for_path(f)
        w.model.hide_ext = True
        self.assertTrue(w.model.setData(idx, "holiday.png"))
        self.assertTrue(os.path.exists(os.path.join(root, "holiday.png")))
        w.close()


class NewToYouTest(unittest.TestCase):
    def test_buttons_menus_and_settings(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QMenu, QToolButton
        from caracal import features, seen
        from caracal.dialogs import PreferencesDialog
        seen.reload()
        seen.forget()
        self.assertEqual(seen.clean("Rename (F2)"), "rename")
        self.assertEqual(seen.clean("New\nfolder"), "new folder")
        self.assertEqual(seen.clean("About Caracal 6.3"), "about caracal")
        b = QToolButton()
        b.setText("Frobnicate")
        seen.track_button(b)
        b.show()
        self.assertTrue(b._new_dot.isVisibleTo(b))
        from PySide6.QtGui import QHelpEvent
        QApplication.sendEvent(b, QHelpEvent(QEvent.ToolTip, b.rect().center(),
                                             b.mapToGlobal(b.rect().center())))
        self.assertFalse(seen.is_new("commands", "Frobnicate"))
        self.assertFalse(b._new_dot.isVisibleTo(b))
        m = QMenu()
        a = m.addAction("Twiddle")
        seen.track_menu(m)
        self.assertTrue(a.font().bold())
        m.hovered.emit(a)
        self.assertFalse(seen.is_new("commands", "Twiddle"))
        # settings: highlighted, counted per page, and Mark all as seen clears them
        dlg = PreferencesDialog(features._store())
        from caracal.prefs_ui import SettingsPages
        pages = dlg.findChild(SettingsPages)
        self.assertTrue(any(pages._new.values()))
        self.assertIn("new", pages.side.item(0).text())
        pages.mark_all_seen()
        self.assertFalse(any(pages._new.values()))
        dlg2 = PreferencesDialog(features._store())
        pages2 = dlg2.findChild(type(pages))
        self.assertFalse(any(pages2._new.values()))
        dlg.close()
        dlg2.close()
        # off: nothing is new
        features.set_on("features/show_new", False)
        self.assertFalse(seen.is_new("commands", "Something else"))
        features.set_on("features/show_new", True)
        b.deleteLater()


class ScrollTopTest(unittest.TestCase):
    def test_bar_shows_when_scrolled_and_jumps_up(self):
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        for i in range(80):
            os.makedirs(os.path.join(root, "Folder %02d" % i))
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.resize(900, 500)
        w.show()
        self.assertTrue(wait(lambda: w.details.verticalScrollBar().maximum() > 0))
        top = w.details._scroll_top
        self.assertFalse(top.btn.isVisible())
        w.details.verticalScrollBar().setValue(10)
        self.assertTrue(top.btn.isVisible())
        self.assertGreater(top.btn.width(), 200)           # wide, across the list
        top.btn.click()
        self.assertEqual(w.details.verticalScrollBar().value(), 0)
        self.assertFalse(top.btn.isVisible())
        self.assertIsNotNone(w.nav._scroll_top)
        w.close()


class TaskStatusTest(unittest.TestCase):
    def test_status_bar_shows_job_and_window_hides_not_cancels(self):
        from caracal.explorer.window import ExplorerWindow
        from caracal.mainwindow import BackgroundProgress
        root = tempfile.mkdtemp(dir=_TMP.name)
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        cancelled = []
        prog = BackgroundProgress("Copying…", "Cancel", 0, 100, w)
        prog.canceled.connect(lambda: cancelled.append(1))
        prog.show()
        prog.close()                          # ✕ only hides it; the job goes on
        self.assertFalse(prog.isVisible())
        self.assertEqual(cancelled, [])
        from caracal import tasks
        from caracal.explorer.dialogs import TransferWindow
        from caracal.mainwindow import MainWindow

        class Main:
            tasks = {}
        MainWindow.set_task(Main, "merge", "⟳ Merging into Spazcat Drive · 1 GB of 9 GB (11%)",
                            "a/b.bin", prog)
        self.assertTrue(w.task_btn.isVisible())
        self.assertIn("Merging", w.task_btn.text())
        self.assertIn("11%", w.task_btn.text())
        w.task_btn.click()                    # the list of tasks; its Show brings the window back
        win = TransferWindow.get()
        self.assertTrue(win.isVisible())
        row, = win.task_rows.values()
        row.open_btn.click()
        self.assertTrue(prog.isVisible())
        MainWindow.set_task(Main, "merge", None)
        self.assertFalse(w.task_btn.isVisible())
        self.assertEqual((win.task_rows, tasks.hub().tasks), ({}, []))
        win.close()
        prog.finish()
        self.assertFalse(prog.isVisible())
        w.close()


class CommandSearchTest(unittest.TestCase):
    def test_palette(self):
        from caracal.explorer.palette import CommandPalette
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        os.mkdir(os.path.join(root, "sub"))
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        cmds = w.commands()
        titles = [c.title for c in cmds]
        self.assertIn("New folder", titles)
        self.assertIn("Space map…", titles)
        p = CommandPalette(cmds, w)
        p.show()
        p.edit.setText("nfol")
        self.assertEqual(p.list.item(0).data(Qt.UserRole).title, "New folder")
        p.edit.setText("hidden")
        self.assertIn("hidden", p.list.item(0).text())
        called = []
        from caracal.commands import Command
        p.cmds = [Command("Do thing", lambda: called.append(1))]
        p.edit.setText("do")
        QApplication.sendEvent(p.edit, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        self.assertEqual(called, [1])
        w.close()


class SplitViewTest(unittest.TestCase):
    def test_split_view(self):
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        a, b = os.path.join(root, "A"), os.path.join(root, "B")
        os.makedirs(a)
        os.makedirs(b)
        with open(os.path.join(a, "f.txt"), "w") as fh:
            fh.write("x")
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), a)
        w.resize(1400, 700)
        w.show()
        self.assertTrue(wait(lambda: w.model.index_for_path(os.path.join(a, "f.txt")).isValid()))
        w.set_split(True)
        o = w.other
        self.assertIsNotNone(o)
        self.assertFalse(o.nav.isVisible())
        self.assertFalse(o.ribbon.isVisible())
        o.go(b)
        i = w.model.index_for_path(os.path.join(a, "f.txt"))
        w.details.selectionModel().select(
            i, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        w.to_other_side("copy")
        self.assertTrue(wait(lambda: os.path.exists(os.path.join(b, "f.txt"))))
        o.details.setFocus()
        spin(50)
        w._nav_go(a)
        self.assertEqual(o.current_location(), a)       # the left pane follows the side in use
        # swap, then compare (f.txt is on both sides; g.txt only on the left)
        with open(os.path.join(a, "g.txt"), "w") as fh:
            fh.write("y")
        w.go(a)
        o.go(b)
        w.swap_sides()
        self.assertEqual((w.current_location(), o.current_location()), (b, a))
        w.swap_sides()
        from unittest import mock
        from PySide6.QtWidgets import QMessageBox
        with mock.patch.object(QMessageBox, "exec", lambda self_: 0):
            w.compare_sides()
            self.assertTrue(wait(lambda: w.model.marks.get("g.txt") == "only"))
        self.assertNotIn("f.txt", w.model.marks)
        w.set_split(False)
        self.assertIsNone(w.other)
        w.close()


class SavedSearchTest(unittest.TestCase):
    def test_filters_and_saved_search(self):
        from caracal.explorer import savedsearch
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        for n, size in (("a.pdf", 10), ("b.pdf", 5000), ("c.txt", 10)):
            with open(os.path.join(root, n), "wb") as fh:
                fh.write(b"x" * size)
        _fake_drive(root)
        ctl = _Ctl()
        ctl.index = None
        w = ExplorerWindow(ctl, root)
        w.show()
        w.settings.remove("explorer/saved_searches")
        item = savedsearch.add(w.settings, "Small PDFs", "kind:pdf size:<1KB", root)
        w._drives_changed()
        self.assertTrue(wait(lambda: _find(w.nav, "search:" + item["id"]) is not None))
        w.go("search:" + item["id"])
        self.assertTrue(wait(lambda: w.results_model.rowCount() == 1 and not w._walk_running))
        self.assertEqual(w.results_model.item(0, 0).text(), "a.pdf")
        self.assertTrue(w.save_search_act.isVisible())
        w.settings.remove("explorer/saved_searches")
        w.close()


class RecentPageTest(unittest.TestCase):
    def test_recent_page_and_nav_item(self):
        from caracal.explorer import recent
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        f = os.path.join(root, "notes.txt")
        open(f, "w").close()
        _fake_drive(root)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        recent.record(w.settings, f)
        self.assertIsNotNone(_find(w.nav, "caracal:recent"))
        shown = []
        orig = w.tiles.set_sections
        w.tiles.set_sections = lambda secs, **kw: (shown.extend(secs), orig(secs, **kw))
        w.go("caracal:recent")
        self.assertIs(w.content.currentWidget(), w.tiles)
        self.assertEqual(shown[0][0], "Recent files")
        self.assertIn(f, [t.key for t in shown[0][1]])
        recent.clear(w.settings)
        w.close()


class OfflineNavTest(unittest.TestCase):
    def test_section_page_and_move(self):
        from caracal import offline
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        remote = os.path.join(root, "share", "Projects")
        local = os.path.join(root, "copies", "Projects")
        os.makedirs(remote)
        os.makedirs(local)
        _fake_drive(root)
        ctl = _Ctl()
        ctl._offline_running = False
        w = ExplorerWindow(ctl, root)
        w.show()
        pair = offline.add(w.settings, remote, local=local)
        self.addCleanup(offline.remove, w.settings, pair["id"])
        w.refresh_offline_nav()
        self.assertIsNotNone(_find(w.nav, "caracal:offline"))
        self.assertIsNotNone(_find(w.nav, local))
        shown = []
        orig = w.tiles.set_sections
        w.tiles.set_sections = lambda secs, **kw: (shown.extend(secs), orig(secs, **kw))
        w.go("caracal:offline")
        self.assertEqual(shown[0][0], "Offline copies")
        self.assertEqual([t.key for t in shown[0][1]], [local])
        from PySide6.QtWidgets import QLabel
        self.assertTrue(any("Not synced yet" in lb.text()
                            for lb in shown[0][1][0].findChildren(QLabel)))
        dest_parent = os.path.join(root, "elsewhere")
        w._move_offline_to(pair, dest_parent)
        moved = os.path.join(dest_parent, "Projects")
        self.assertTrue(wait(lambda: offline.load(w.settings)[0]["local"] == moved))
        self.assertTrue(os.path.isdir(moved))
        self.assertTrue(wait(lambda: _find(w.nav, moved) is not None))
        w.close()


class RouteLabelTest(unittest.TestCase):
    def test_labels(self):
        dl = navpane.drive_label
        self.assertEqual(dl("UltraTemp", "10.8.0.5", "\\\\10.8.0.5"), "UltraTemp (\\\\10.8.0.5)")
        self.assertEqual(dl("UltraTemp", "10.8.0.5", "\\\\10.8.0.5", "VPN"),
                         "UltraTemp (\\\\10.8.0.5 · VPN)")
        self.assertEqual(dl("UltraTemp 10.8.0.5", "10.8.0.5", "10.8.0.5:", "LAN"),
                         "UltraTemp 10.8.0.5 (LAN)")
        self.assertEqual(dl("UltraTemp 10.8.0.5", "10.8.0.5", "10.8.0.5:"), "UltraTemp 10.8.0.5")


class SessionTest(unittest.TestCase):
    def test_save_and_restore_windows(self):
        from caracal.explorer.window import ExplorerWindow
        from caracal.mainwindow import MainWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        a, b = os.path.join(root, "A"), os.path.join(root, "B")
        os.makedirs(a)
        os.makedirs(b)
        _fake_drive(root)

        class Host(_Ctl):
            pass
        host = Host()
        host.explorers = []
        host._quitting = host._logging_out = False

        def open_explorer(path=None):
            w = ExplorerWindow(host, path)
            host.explorers.append(w)
            w.show()
            return w
        host.open_explorer = open_explorer
        for name in ("restore_mode", "saved_session", "save_session", "restore_session",
                     "explorer_closing", "open_explorer_or_restore"):
            setattr(host, name, getattr(MainWindow, name).__get__(host))
        host.settings.remove("explorer/session")
        w = host.open_explorer(a)
        w.new_tab(b)
        w.set_split(True, remember=False)
        w.other.go(a)
        w.close()                                # last window: it's what comes back
        host.explorers = []
        saved = host.saved_session()
        self.assertEqual(saved[0]["tabs"], [a, b])
        self.assertEqual(saved[0]["split"], a)
        x = host.open_explorer_or_restore()
        self.assertEqual([t["loc"] for t in x.tabs_state], [a, b])
        self.assertIsNotNone(x.other)
        self.assertEqual(x.other.current_location(), a)
        x.set_split(False, remember=False)
        host.settings.setValue("explorer/restore_windows", "off")
        host.explorers = []
        y = host.open_explorer_or_restore()
        self.assertEqual(len(y.tabs_state), 1)
        host.settings.remove("explorer/restore_windows")
        for win in (x, y):
            win.close()


class HistoryAndTabsTest(unittest.TestCase):
    def test_file_history_undo_from_list(self):
        from caracal.explorer import history
        from caracal.explorer.historyui import HistoryDialog
        from caracal.explorer.window import ExplorerWindow
        os.environ["XDG_STATE_HOME"] = os.path.join(_TMP.name, "state")
        self.addCleanup(os.environ.pop, "XDG_STATE_HOME", None)
        history.clear()
        root = tempfile.mkdtemp(dir=_TMP.name)
        _fake_drive(root)
        ctl = _Ctl()
        w = ExplorerWindow(ctl, root)
        ctl.explorers.append(w)
        w.show()
        a = os.path.join(root, "a")
        os.mkdir(a)
        w.undo_stack.append({"kind": "mkdir", "path": a})
        b = os.path.join(root, "b.txt")
        open(b, "w").close()
        w.undo_stack.append({"kind": "create", "path": b})
        entries = history.load()
        self.assertEqual([e["what"] for e in entries], ["New folder “a”", "New file “b.txt”"])
        d = HistoryDialog(w)
        self.assertEqual(d.tree.topLevelItemCount(), 2)
        d.tree.setCurrentItem(d.tree.topLevelItem(1))     # the older one: the folder
        d._undo()
        self.assertFalse(os.path.exists(a))
        self.assertTrue(os.path.exists(b))
        self.assertTrue(history.load()[0]["undone"])
        self.assertEqual(len(w.undo_stack), 1)            # gone from the window's Ctrl+Z too
        w.undo()                                          # Ctrl+Z still undoes the newer one
        self.assertFalse(os.path.exists(b))
        self.assertTrue(all(e["undone"] for e in history.load()))
        d.reject()
        w.close()

    def test_tab_moves_to_another_window(self):
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        sub = os.path.join(root, "sub")
        os.mkdir(sub)
        _fake_drive(root)
        ctl = _Ctl()
        w1, w2 = ExplorerWindow(ctl, root), ExplorerWindow(ctl, root)
        ctl.explorers += [w1, w2]
        w1.go(sub)
        w1.new_tab(root)
        self.assertEqual(w1.tabbar.count(), 2)
        state = dict(w1.tabs_state[0])
        w2.adopt_tab(state, 0)
        w1.close_tab(0)
        self.assertEqual(w1.tabbar.count(), 1)
        self.assertEqual(w2.tabbar.count(), 2)
        self.assertEqual(w2.current_location(), sub)
        w2.back()                                         # history came along
        self.assertEqual(w2.current_location(), root)
        w1.close()
        w2.close()



class WindowTitleIconTest(unittest.TestCase):
    """8.0: reopen the last folder (off by default), titles without " — Caracal", the open
    folder's own icon on the window and tab, and your own folder icons."""

    def setUp(self):
        QApplication.setApplicationDisplayName("Caracal")
        s = QSettings("caracal", "caracal")
        for k in ("explorer/reopen_last", "explorer/last_location", "explorer/title_app_name"):
            s.remove(k)

    def test_reopen_last_folder(self):
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        ctl = _Ctl()
        w = ExplorerWindow(ctl, None)
        w.go(root)
        self.assertEqual(ctl.settings.value("explorer/last_location"), root)
        w.close()
        w2 = ExplorerWindow(ctl, None)            # off by default: the usual start page
        self.assertEqual(w2.current_location(), "caracal:home")
        w2.close()
        self.assertEqual(ctl.settings.value("explorer/last_location"), "caracal:home")
        ctl.settings.setValue("explorer/reopen_last", True)
        w2 = ExplorerWindow(ctl, None)
        w2.go(root)
        w2.close()
        w3 = ExplorerWindow(ctl, None)
        self.assertEqual(w3.current_location(), root)
        w3.close()
        ctl.settings.setValue("explorer/last_location", os.path.join(root, "gone"))
        w4 = ExplorerWindow(ctl, None)            # not there any more: start page
        self.assertEqual(w4.current_location(), "caracal:home")
        w4.close()

    def test_title_is_just_the_folder(self):
        from caracal import icons
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        w = ExplorerWindow(_Ctl(), root)
        w.show()
        self.assertEqual(w.windowTitle(), os.path.basename(root))
        # the app's display name is only cleared while the title is handed over
        self.assertEqual(QApplication.applicationDisplayName(), "Caracal")
        seen = []
        orig = QApplication.setApplicationDisplayName
        try:
            QApplication.setApplicationDisplayName = staticmethod(
                lambda n: (seen.append(n), orig(n)))
            icons.set_plain_title(w, "Downloads", w.settings)
            self.assertEqual(seen, ["", "Caracal"])
            seen.clear()
            w.settings.setValue("explorer/title_app_name", True)
            icons.set_plain_title(w, "Music", w.settings)
            self.assertEqual(seen, [])           # the setting on: Qt adds " — Caracal"
        finally:
            QApplication.setApplicationDisplayName = orig
        self.assertEqual(w.windowTitle(), "Music")
        w.close()

    def test_folder_icons(self):
        from PySide6.QtGui import QIcon
        from caracal.explorer import theme
        from caracal.explorer.widgets import location_icon
        home = os.path.expanduser("~")
        dl = os.path.join(home, "Downloads")
        os.makedirs(os.path.join(dl, "sub"), exist_ok=True)
        places._user_dirs_cache = (0.0, None)     # Downloads was only just made
        t = theme.reload()
        self.assertEqual(location_icon(dl).cacheKey(), t.icon("downloads").cacheKey())
        self.assertEqual(location_icon(os.path.join(dl, "sub")).cacheKey(),
                         t.icon("folder").cacheKey())
        self.assertEqual(location_icon(home).cacheKey(), t.icon("home").cacheKey())
        self.assertEqual(location_icon("caracal:thispc").cacheKey(), t.icon("this-pc").cacheKey())
        if all(QIcon.fromTheme(n).isNull() for n in theme.ICON_SLOTS["music"][1]):
            # no Music icon in the icon theme: a folder, not a blank file
            self.assertEqual(t.icon("music").cacheKey(), t.icon("folder").cacheKey())
        img = QImage(16, 16, QImage.Format_ARGB32)
        img.fill(QColor("red"))
        png = os.path.join(_TMP.name, "mine.png")
        img.save(png)
        theme.set_custom_icon("downloads", png)
        try:
            self.assertTrue(theme.custom_icon_file("downloads").endswith("downloads.png"))
            t = theme.reload()
            px = location_icon(dl).pixmap(16, 16).toImage()
            self.assertEqual(px.pixelColor(8, 8).name(), "#ff0000")
            with open(os.path.join(_TMP.name, "bad.png"), "w") as fh:
                fh.write("not a picture")
            with self.assertRaises(ValueError):
                theme.set_custom_icon("music", os.path.join(_TMP.name, "bad.png"))
        finally:
            theme.clear_custom_icon("downloads")
        self.assertIsNone(theme.custom_icon_file("downloads"))
        theme.reload()

    def test_folder_icons_dialog(self):
        from caracal.explorer.dialogs import FolderIconsDialog
        d = FolderIconsDialog()
        self.assertIn("downloads", d.rows)
        self.assertEqual(d.rows["downloads"][1].text(), "System")
        d.close()



class BigIconNamesTest(unittest.TestCase):
    """8.2: big icons are labelled by Caracal's own painting (Windows 11's style left the
    names out)."""

    def test_two_lines(self):
        from PySide6.QtGui import QFontMetrics
        from caracal.explorer.ribbon import two_lines
        fm = QFontMetrics(QApplication.font())
        self.assertEqual(two_lines(fm, "Audio", 200), ["Audio"])
        w = fm.horizontalAdvance("Some long folder")
        lines = two_lines(fm, "Some long folder name here and then a lot more words", w + 2)
        self.assertEqual(lines[0], "Some long folder")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].endswith("…"))
        self.assertLessEqual(fm.horizontalAdvance(lines[1]), w + 2)
        one = two_lines(fm, "x" * 200, 60)          # no spaces: cut anywhere
        self.assertEqual(len(one), 2)

    def test_names_painted_in_icon_mode(self):
        from PySide6.QtCore import QRect
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        os.makedirs(os.path.join(root, "Audio"))
        fixed = QSettings("caracal", "caracal")      # fixed sizes, not scaled to whole rows
        fixed.setValue("explorer/icon_fit_rows", 0)
        self.addCleanup(fixed.remove, "explorer/icon_fit_rows")
        w = ExplorerWindow(_Ctl(), root)
        w.resize(900, 500)
        w.show()
        w.set_view("xl")
        self.assertTrue(wait(lambda: w.model.index_for_path(os.path.join(root, "Audio")).isValid()))
        spin(100)
        drawn = []
        from caracal.explorer import ribbon
        orig = ribbon.two_lines
        ribbon.two_lines = lambda fm, t, wd: (drawn.append(t), orig(fm, t, wd))[1]
        try:
            w.icons.viewport().grab(QRect(0, 0, 400, 400))
        finally:
            ribbon.two_lines = orig
        self.assertIn("Audio", drawn)
        # the item gets the whole grid cell, so Extra large icons stay 256 px (8.3)
        from PySide6.QtWidgets import QStyleOptionViewItem
        idx = w.model.index_for_path(os.path.join(root, "Audio"))
        sz = w.icons.itemDelegate().sizeHint(QStyleOptionViewItem(), idx)
        fm = w.icons.fontMetrics()
        self.assertGreaterEqual(sz.height() - fm.height() * 2 - 12, 256)
        w.close()

    def test_wide_thumbnail_gets_the_full_tile(self):
        """Windows report: Extra large thumbnails too small. Qt's decorationSize shrinks
        to the icon's own picture (256×170 → a 170 px box); the tile must stay 256 px."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QIcon, QPixmap
        from caracal.explorer import ribbon, theme as xtheme
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        open(os.path.join(root, "wide.bin"), "w").close()
        pm = QPixmap(256, 170)
        pm.fill(QColor("#336699"))
        wide = QIcon(pm)
        fixed = QSettings("caracal", "caracal")      # fixed sizes, not scaled to whole rows
        fixed.setValue("explorer/icon_fit_rows", 0)
        self.addCleanup(fixed.remove, "explorer/icon_fit_rows")
        w = ExplorerWindow(_Ctl(), root)
        w.resize(900, 500)
        w.show()
        w.set_view("xl")
        self.assertTrue(wait(lambda: w.model.index_for_path(os.path.join(root, "wide.bin")).isValid()))
        rects = []
        orig = ribbon.paint_icon_filled
        with mock.patch.object(xtheme.Theme, "name_icon", lambda self, n, d: wide):
            ribbon.paint_icon_filled = lambda p, icon, rect, mode: (rects.append(rect),
                                                                     orig(p, icon, rect, mode))
            try:
                w.icons.viewport().grab(QRect(0, 0, 400, 400))
            finally:
                ribbon.paint_icon_filled = orig
        self.assertTrue(rects)
        self.assertEqual(rects[0].width(), 256)
        w.close()


if __name__ == "__main__":
    unittest.main()


class UsbDrivesTest(unittest.TestCase):
    """9.1: plugged-in drives that aren't mounted show greyed out with Open/Eject on
    right-click (or hidden), the pane refreshes when drives change, and a tab whose drive
    was pulled out moves to This PC."""

    def setUp(self):
        QSettings("caracal", "caracal").remove("explorer/show_unmounted")
        p = mock.patch.object(places, "mounted_volumes", lambda: [])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(places, "unmounted_devices", lambda: [])
        p.start()
        self.addCleanup(p.stop)

    def _vol(self):
        from caracal.explorer import places
        return places.Volume("STICK", "", "/dev/sdb1", "vfat", True, 8 * 10 ** 9, 0)

    def _nav_texts(self, w):
        out = []

        def walk(parent):
            for r in range(w.nav.model().rowCount(parent)):
                i = w.nav.model().index(r, 0, parent)
                out.append((i.data(), i.data(Qt.UserRole)))
                walk(i)
        walk(QModelIndex())
        return out

    def test_unmounted_drive_menu_hide_and_refresh(self):
        from caracal.explorer import places
        from caracal.explorer.window import ExplorerWindow
        from PySide6.QtWidgets import QMenu
        ctl = _Ctl()
        with mock.patch.object(places, "unmounted_devices", lambda: [self._vol()]):
            w = ExplorerWindow(ctl, None)
            w._rebuild_nav()
            locs = [l for _t, l in self._nav_texts(w)]
            self.assertIn("device:/dev/sdb1", locs)
            m = QMenu()
            w._device_menu(m, "device:/dev/sdb1")
            texts = [a.text() for a in m.actions() if a.text()]
            self.assertEqual(texts[:2], ["Open (mount)", "Eject (safely remove)"])
            m.actions()[-1].trigger()           # hide drives that aren't mounted
            locs = [l for _t, l in self._nav_texts(w)]
            self.assertNotIn("device:/dev/sdb1", locs)
        w.close()

    def test_tab_on_pulled_drive_moves_to_this_pc(self):
        from caracal.explorer import places
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        w = ExplorerWindow(_Ctl(), root)
        os.rmdir(root)
        w._devices_changed(force=True)
        self.assertEqual(w.current_location(), "caracal:thispc")
        sig = places.device_signature()
        w._dev_sig = sig
        with mock.patch.object(w, "_rebuild_nav") as rb:
            w._devices_changed()                # nothing changed: no rebuild
            rb.assert_not_called()
        w.close()

    def test_eject_moves_windows_off_the_drive_and_reports(self):
        from caracal.explorer import places
        from caracal.explorer.window import ExplorerWindow
        root = tempfile.mkdtemp(dir=_TMP.name)
        ctl = _Ctl()
        w = ExplorerWindow(ctl, root)
        ctl.explorers = [w]
        with mock.patch.object(places, "eject", side_effect=OSError(places.BUSY_HINT)), \
                mock.patch("caracal.explorer.window.QMessageBox.warning") as warn:
            w.eject(root)
            self.assertEqual(w.current_location(), "caracal:thispc")
            for _ in range(50):
                QApplication.processEvents()
                if warn.called:
                    break
                time.sleep(0.02)
            self.assertTrue(warn.called)
            self.assertIn("still open", warn.call_args[0][2])
        w.close()


class QuickLookSeekTest(unittest.TestCase):
    """Double tap of ← / → skips in a video; one tap changes file; the seek bar jumps to
    the click."""

    def _ql(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        moves, seeks = [], []
        q.go = lambda n, limit=20000: moves.append(n)

        class P:
            pos = 60000

            def position(self):
                return self.pos

            def duration(self):
                return 300000

            def setPosition(self, v):
                seeks.append(v)
                self.pos = v
        q._player = P()
        return q, moves, seeks

    def _key(self, q, k):
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))

    def test_double_tap_skips_single_tap_moves(self):
        from caracal.explorer import quicklook
        quicklook._settings().remove("quicklook/skip_seconds")
        q, moves, seeks = self._ql()
        self._key(q, Qt.Key_Right)
        self._key(q, Qt.Key_Right)
        self.assertEqual(seeks, [70000])
        self._key(q, Qt.Key_Right)                 # keep tapping: again
        self.assertEqual(seeks, [70000, 80000])
        spin(q._tap_wait() + 150)
        self.assertEqual(moves, [])                # no file change after skipping
        self._key(q, Qt.Key_Left)
        spin(q._tap_wait() + 150)
        self.assertEqual(moves, [-1])              # one tap: previous file
        quicklook._settings().setValue("quicklook/skip_seconds", 0)
        try:
            self._key(q, Qt.Key_Right)
            self.assertEqual(moves, [-1, 1])       # off: straight away
        finally:
            quicklook._settings().remove("quicklook/skip_seconds")
            q._player = None
            q.close()

    def test_seek_bar_click_jumps(self):
        from caracal.explorer.quicklook import SeekBar
        from PySide6.QtGui import QMouseEvent
        got = []
        bar = SeekBar(got.append)
        bar.resize(400, 24)
        bar.setRange(0, 100000)
        bar.show()
        spin(50)
        p = QPointF(300, 12)
        bar.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, p, p, Qt.LeftButton,
                                        Qt.LeftButton, Qt.NoModifier))
        self.assertTrue(got)
        self.assertGreater(got[0], 60000)
        self.assertLess(got[0], 85000)
        bar.close()


class QuickLookWindowTest(unittest.TestCase):
    """The preview can be maximized and goes full screen with F11 / F / double-click."""

    def test_maximize_and_full_screen(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        self.assertTrue(q.windowFlags() & Qt.WindowMaximizeButtonHint)
        calls = []
        q.toggle_full_screen = lambda: calls.append(1)
        q.isFullScreen = lambda: bool(calls)
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_F11, Qt.NoModifier))
        self.assertEqual(calls, [1])
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        self.assertEqual(calls, [1, 1])            # Esc leaves full screen, doesn't close
        q.isFullScreen = lambda: False
        q.close()


class QuickLookHoldTest(unittest.TestCase):
    def test_holding_arrow_scrubs_then_seeks_on_release(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        moves, seeks = [], []
        q.go = lambda n, limit=20000: moves.append(n)

        class P:
            def position(self):
                return 60000

            def duration(self):
                return 600000

            def setPosition(self, v):
                seeks.append(v)
        q._player = P()
        q.seek.setRange(0, 600000)
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
        for _ in range(20):
            spin(30)
            q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier, "", True))
        self.assertGreater(q.seek.value(), 63000)      # the dot moved forward
        q.keyReleaseEvent(QKeyEvent(QEvent.KeyRelease, Qt.Key_Right, Qt.NoModifier))
        self.assertEqual(seeks[-1], q.seek.value())     # lands where the dot is
        spin(q._tap_wait() + 150)
        self.assertEqual(moves, [])                     # no file change
        q._player = None
        q.close()

    def test_dot_contrasts(self):
        from caracal.explorer.quicklook import SeekBar
        from PySide6.QtGui import QPalette
        b = SeekBar(lambda v: None)
        pal = QPalette()
        pal.setColor(QPalette.WindowText, QColor("#f0f0f0"))
        b.setPalette(pal)
        self.assertIn("#ffffff", b.styleSheet())
        pal.setColor(QPalette.WindowText, QColor("#101010"))
        b.setPalette(pal)
        self.assertIn("#1a1a1a", b.styleSheet())

    def test_holding_arrow_on_a_file_moves_once(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        moves = []
        q.go = lambda n, limit=20000: moves.append(n)
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
        for _ in range(10):
            q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier, "", True))
            q.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.NoModifier, "", True))
        self.assertEqual(moves, [1])
        q.close()


class QuickLookBoostTest(unittest.TestCase):
    def test_amplify_clips(self):
        from array import array
        from caracal.explorer.quicklook import Booster
        out = array("f", Booster.amplify(array("f", [0.25, -0.3, 0.8]).tobytes(), 2.0))
        self.assertEqual([round(v, 2) for v in out], [0.5, -0.6, 1.0])

    def test_wheel_goes_to_max(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        q._player = object()
        q._apply_volume = lambda: None
        q._volume = 90
        q._wheel(1)
        self.assertEqual(q._volume, 91)                 # 1 % a notch by default
        q._wheel(0.5)
        self.assertEqual(q._volume, 91)                 # half a notch (touchpad) adds up
        q._wheel(0.5)
        self.assertEqual(q._volume, 92)
        q._wheel(500)
        self.assertEqual(q._volume, quicklook.MAX_VOLUME)
        q._player = None
        q.close()


class QuickLookDeleteResumeTest(unittest.TestCase):
    def setUp(self):
        from caracal.explorer import quicklook
        for k in ("delete", "confirm_permanent"):
            quicklook._settings().remove("quicklook/" + k)

    def _ql(self, files):
        from caracal.explorer import quicklook
        pos = {"i": 0}

        def step(n, wrap=False):
            j = pos["i"] + n
            if not 0 <= j < len(files):
                return None
            pos["i"] = j
            return files[j]
        q = quicklook.QuickLook(None, step)
        q.show_path = lambda p: setattr(q, "path", p)
        q.path = files[0]
        gone = []
        q.on_delete = lambda p, perm: gone.append((p, perm))
        return q, gone

    def _key(self, q, k, mods=Qt.NoModifier):
        q.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))

    def test_delete_trashes_and_moves_on(self):
        q, gone = self._ql(["a.jpg", "b.jpg"])
        self._key(q, Qt.Key_Delete)
        self.assertEqual(gone, [("a.jpg", False)])
        self.assertEqual(q.path, "b.jpg")
        q.close()

    def test_shift_delete_asks_unless_turned_off(self):
        from caracal.explorer import quicklook
        from PySide6.QtWidgets import QMessageBox
        q, gone = self._ql(["a.jpg", "b.jpg"])
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask:
            self._key(q, Qt.Key_Delete, Qt.ShiftModifier)
            self.assertTrue(ask.called)
            self.assertEqual(gone, [])
            quicklook._settings().setValue("quicklook/confirm_permanent", False)
            ask.reset_mock()
            self._key(q, Qt.Key_Delete, Qt.ShiftModifier)
            self.assertFalse(ask.called)
        self.assertEqual(gone, [("a.jpg", True)])
        quicklook._settings().remove("quicklook/confirm_permanent")
        q.close()

    def test_delete_off(self):
        from caracal.explorer import quicklook
        quicklook._settings().setValue("quicklook/delete", "off")
        q, gone = self._ql(["a.jpg", "b.jpg"])
        self._key(q, Qt.Key_Delete)
        self.assertEqual(gone, [])
        quicklook._settings().remove("quicklook/delete")
        q.close()

    def test_resume_where_it_stopped(self):
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)

        class P:
            def position(self):
                return 95000

            def duration(self):
                return 300000

            def stop(self):
                pass

            def deleteLater(self):
                pass
        q._player, q._playing_path = P(), "v.mp4"
        q._stop_media()
        self.assertEqual(q._resume, ("v.mp4", 95000))
        q.start_at("w.mp4", 4000)                  # from a hover preview
        self.assertEqual(q._resume, ("w.mp4", 4000))
        q.close()

    def test_independent_window(self):
        from caracal.explorer import quicklook
        from PySide6.QtWidgets import QWidget
        owner = QWidget()
        q = quicklook.QuickLook(owner, lambda n, wrap=False: None, independent=True)
        self.assertIsNone(q.parent())
        self.assertIs(q.owner, owner)
        q.close()
        owner.close()


class QuickLookStartFullTest(unittest.TestCase):
    def test_open_mode_per_kind(self):
        from caracal.explorer import quicklook
        s = quicklook._settings()
        s.setValue("quicklook/open_picture", "max")
        s.setValue("quicklook/open_video", "full")
        s.setValue("quicklook/open_other", "last")
        s.setValue("quicklook/last_state", "max")
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        shown = []
        q.showMaximized = lambda: shown.append("max")
        q.showFullScreen = lambda: shown.append("full")
        q.showNormal = lambda: shown.append("window")
        q._loaded = lambda *a, **k: None
        try:
            q.show_path(os.path.join(_TMP.name, "photo.jpg"))
            self.assertEqual(shown, ["max"])
            self.assertEqual(quicklook.QuickLook.open_mode("clip.mp4"), "full")
            self.assertEqual(quicklook.QuickLook.open_mode("notes.txt"), "max")   # last
            s.setValue("quicklook/open_other", "window")
            self.assertEqual(quicklook.QuickLook.open_mode("notes.txt"), "window")
        finally:
            for k in ("open_picture", "open_video", "open_other", "last_state"):
                s.remove("quicklook/" + k)
            q.close()


class QuickLookMpvArrowsTest(unittest.TestCase):
    def test_mpv_mode(self):
        from caracal.explorer import quicklook
        s = quicklook._settings()
        s.setValue("quicklook/media_arrows", "mpv")
        q = quicklook.QuickLook(None, lambda n, wrap=False: None)
        moves, seeks = [], []
        q.go = lambda n, limit=20000: moves.append(n)

        class P:
            pos = 100000

            def position(self):
                return self.pos

            def duration(self):
                return 600000

            def setPosition(self, v):
                seeks.append(v)
                self.pos = v
        q._player = P()
        try:
            for k in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Up, Qt.Key_PageDown):
                q.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
            self.assertEqual(seeks, [110000, 100000, 160000])
            self.assertEqual(moves, [1])
        finally:
            s.remove("quicklook/media_arrows")
            q._player = None
            q.close()


class ThemeGlyphPathTest(unittest.TestCase):
    def test_qss_paths_use_forward_slashes(self):
        """Windows paths with backslashes broke url() in the stylesheet (no tree arrows)."""
        from caracal.explorer import theme
        def no_write(*a, **k):
            raise OSError
        with mock.patch.object(theme.os.path, "join", lambda *p: "\\".join(p)), \
                mock.patch.object(theme.os, "makedirs", lambda *a, **k: None), \
                mock.patch("builtins.open", no_write), \
                mock.patch.object(theme.os.path, "exists", lambda p: False):
            g = theme.get().glyphs()
        self.assertNotIn("\\", g["chev-right"])


class DuplicatesMenuTest(unittest.TestCase):
    def test_every_folder_menu_offers_it(self):
        from types import SimpleNamespace
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QMenu
        from caracal import fsinfo
        from caracal.explorer import window
        root = os.path.realpath(tempfile.mkdtemp(dir=_TMP.name))
        a, b, f = (os.path.join(root, n) for n in ("a", "b", "f.txt"))
        os.mkdir(a)
        os.mkdir(b)
        open(f, "w").close()
        _fake_drive(root)
        ctl = _Ctl()
        ctl.drives = [SimpleNamespace(id="m", name="Media", state="connected", kind="smb",
                                      mount_point=root, spec={})]
        w = window.ExplorerWindow(ctl, root)
        self.addCleanup(w.close)
        for _ in range(100):
            spin(20)
            if len(w.model.entries) == 3:
                break
        asked, shown = [], []
        w.find_duplicates = lambda p=None: asked.append([p] if isinstance(p, str) else p)

        def press(menu, *_a):
            shown.append([x.text() for x in menu.actions()])
            for x in menu.actions():
                if x.text() == "Find duplicate files…":
                    x.trigger()

        def item(paths):
            m = QMenu()
            w._item_menu(m, paths)
            press(m)
        pos = QPoint(0, 0)

        class Menu(QMenu):                    # a real one would wait for a click
            exec = press
        with mock.patch.object(window, "QMenu", Menu), \
                mock.patch.object(fsinfo, "is_mounted", return_value=True):
            for call, want in ((lambda: item([a]), [a]), (lambda: item([a, b]), [a, b]),
                               (lambda: w._tile_menu(root, pos), [root]),
                               (lambda: w._tile_menu("net:sys:m", pos), [root]),
                               (lambda: w._nav_menu(root, pos), [root]),
                               (lambda: w._nav_menu("net:sys:m", pos), [root])):
                asked.clear()
                call()
                self.assertEqual(asked, [want], shown[-1])
            # a share too busy to answer in time: the listing knows it's a folder
            asked.clear()
            with mock.patch.object(fsinfo, "isdir", return_value=False):
                item([a])
            self.assertEqual(asked, [[a]])
            asked.clear()
            item([f])
            item([a, f])
            self.assertEqual(asked, [])


class JobBarTest(unittest.TestCase):
    def test_progress_and_cancel(self):
        from caracal import tasks
        from caracal.explorer.jobbar import JobBar
        b = JobBar()
        b.start("Turning clip.avi")
        self.assertTrue(b.active)
        b.report(0.42)
        spin(20)
        self.assertEqual(b.task.line(), "⟳ Turning clip.avi · 42%")
        b.task.cancel()
        self.assertTrue(b.cancelled)
        b.finish()
        self.assertFalse(b.active)
        self.assertEqual(tasks.hub().tasks, [])


class AddressEditTest(unittest.TestCase):
    def test_suggestion_popup_doesnt_end_editing(self):
        """Windows report: Backspace or / in the address field closed it (the folder
        suggestions popup took focus)."""
        from PySide6.QtGui import QFocusEvent
        from caracal.explorer.widgets import AddressBar
        bar = AddressBar()
        bar.set_location("caracal:thispc")
        bar.show()
        bar.start_edit()
        self.assertEqual(bar.stack.currentIndex(), 1)
        bar.eventFilter(bar.edit, QFocusEvent(QEvent.FocusOut, Qt.PopupFocusReason))
        self.assertEqual(bar.stack.currentIndex(), 1)           # still typing
        bar.eventFilter(bar.edit, QFocusEvent(QEvent.FocusOut, Qt.MouseFocusReason))
        self.assertEqual(bar.stack.currentIndex(), 0)           # clicked elsewhere: done
        bar.close()


class NavDropOnDriveTest(unittest.TestCase):
    def test_connected_network_drive_takes_drops(self):
        """Dropping files on a mapped share in the left bar (e.g. ultratemp) was ignored:
        the row's location is "net:sys:<id>", not a path."""
        from PySide6.QtGui import QStandardItem, QStandardItemModel
        from caracal.explorer.navpane import LAZY, LOC, NavPane
        m = QStandardItemModel()
        up, down = QStandardItem("ultratemp"), QStandardItem("offline")
        up.setData("net:sys:abc", LOC)
        up.setData(os.path.abspath(os.sep + "mnt"), LAZY)
        down.setData("net:sys:def", LOC)
        m.appendRow(up)
        m.appendRow(down)
        self.assertEqual(NavPane._drop_loc(m.index(0, 0)), os.path.abspath(os.sep + "mnt"))
        self.assertEqual(NavPane._drop_loc(m.index(1, 0)), "net:sys:def")    # not connected
