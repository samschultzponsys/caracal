# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Preferences: searchable pages, the Features switches, Backup and sync."""
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

app = QApplication.instance() or QApplication([])
_TMP = tempfile.TemporaryDirectory()


class PrefsTest(unittest.TestCase):
    def setUp(self):
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                          tempfile.mkdtemp(dir=_TMP.name))
        self.s = QSettings("caracal", "caracal")
        from caracal import features
        features.use(self.s)
        self.addCleanup(features.use, None)

    def _dialog(self):
        from caracal.dialogs import PreferencesDialog
        d = PreferencesDialog(self.s)
        d.show()
        app.processEvents()
        return d

    def test_desktop_page_saves_only_when_touched(self):
        from unittest import mock
        from caracal import launchers as shortcuts
        with mock.patch.object(shortcuts, "apply", return_value=(False, [])) as ap:
            d = self._dialog()
            self.assertIn("Desktop & Start menu", [t for t, _i, _r in d.pages.pages])
            page = d.shortcuts_page
            if page.boxes is None:          # Windows: buttons to Windows' own settings
                return
            page.save()
            ap.assert_not_called()          # nothing ticked differently: nothing written
            page.boxes["documents"][0].setChecked(True)
            page.save()
            ap.assert_called_once()
            self.assertTrue(shortcuts.wanted(self.s)["desktop"]["documents"])
            self.assertTrue(shortcuts.configured(self.s))
            d.close()

    def test_search_shows_whole_sharing_groups(self):
        d = self._dialog()
        d.pages.show_page("Sharing")
        d.pages.search.setText("share")
        self.assertTrue(d.sharing.buttons["connect"].isVisible())
        self.assertTrue(d.sharing.status.isVisible())
        notes = [w for p in d.sharing.parts for w in p.findChildren(QLabel)
                 if w.property("subtle")]
        self.assertTrue(notes)
        self.assertFalse(any(n.font().bold() for n in notes))

    def test_allow_another_computer(self):
        import time
        from caracal import shareserver
        from caracal.prefs_ui import AllowDialog
        w = {"number": "4821", "name": "WIN-PC"}
        said = []

        def until(fn):
            end = time.time() + 5
            while not fn() and time.time() < end:
                app.processEvents()
                time.sleep(0.01)
            self.assertTrue(fn())
        with mock.patch.object(shareserver, "allow", side_effect=lambda on=True: said.append(on)), \
                mock.patch.object(shareserver, "asked",
                                  return_value={"open": True, "waiting": [w]}), \
                mock.patch.object(shareserver, "answer", side_effect=lambda n, ok: said.append(
                    (n, ok)) or {"open": True, "waiting": []}):
            parent = self._dialog()
            d = AllowDialog(parent)
            d.show()
            self.assertTrue(d.yes.isHidden())
            until(lambda: not d.busy)
            d._look()
            until(lambda: not d.yes.isHidden())
            self.assertIn("WIN-PC", d.text.text())
            self.assertIn("4821", d.text.text())
            d.yes.click()
            until(lambda: "Allowed" in d.note.text())
            d.close()
            until(lambda: len(said) == 3)
        self.assertEqual(said, [True, ("4821", True), False])

    def test_signed_in_cloud_drive_needs_nothing(self):
        from caracal import user_mounts
        drive = user_mounts.Location({"id": "1", "name": "SpazcatDrive", "type": "cloud",
                                      "product": "filerun", "url": "https://d.example/"})
        with mock.patch.object(user_mounts, "load_locations", return_value=[drive]):
            d = self._dialog()
            s = d.sharing
            self.assertIn("SpazcatDrive: you're signed in", s.cloud_status.text())
            self.assertTrue(s.cloud_form.isHidden())
            s.cloud_more.click()
            self.assertFalse(s.cloud_form.isHidden())

    def test_search_filters_pages(self):
        d = self._dialog()
        pages = d.pages
        pages.search.setText("thumbnail")
        hits = {t: it.isHidden() for t, it, _r in pages.pages}
        self.assertFalse(hits["Features"])
        self.assertFalse(hits["Views and previews"])
        self.assertTrue(hits["Network drives"])
        cur = pages.pages[pages.side.currentRow()][0]
        self.assertFalse(dict((t, it) for t, it, _r in pages.pages)[cur].isHidden())
        pages.search.setText("no such setting anywhere")
        self.assertTrue(pages.none_label.isVisible())
        pages.search.setText("tray")
        hits = {t: it.isHidden() for t, it, _r in pages.pages}
        self.assertFalse(hits["System tray"])
        pages.search.setText("")
        self.assertTrue(all(not it.isHidden() for _t, it, _r in pages.pages))
        d.reject()

    def test_search_highlight_and_reset_page(self):
        d = self._dialog()
        d.pages.search.setText("limit copies")
        self.assertTrue(d.pages._marked)
        marked = list(d.pages._marked)
        self.assertTrue(all(w.font().bold() for w in marked))
        d.pages.search.setText("")
        self.assertFalse(d.pages._marked)
        self.assertFalse(any(w.font().bold() for w in marked))
        d.pages.show_page("Copying")
        d.x_speed.setValue(40)
        d.pages.show_page("Features")
        d.feature_boxes["features/quick_look"].setChecked(False)
        d.feature_boxes["features/verify_copies"].setChecked(True)
        self.assertEqual(d.reset_page(), 2)                 # only the Features page
        self.assertTrue(d.feature_boxes["features/quick_look"].isChecked())
        self.assertFalse(d.feature_boxes["features/verify_copies"].isChecked())
        self.assertEqual(d.x_speed.value(), 40)
        d.pages.show_page("Copying")
        self.assertGreaterEqual(d.reset_page(), 1)
        self.assertEqual(d.x_speed.value(), 0)
        d.reject()

    def test_shortcut_editor(self):
        from caracal import shortcuts
        d = self._dialog()
        ed = d.keys_editor
        row = [c[0] for c in shortcuts.CATALOG].index("refresh")
        ed.table.item(row, 1).setText("F9; Ctrl+R")
        self.assertEqual(ed.mapping()["refresh"], ("F9", "Ctrl+R"))
        self.assertEqual(ed.clash.text(), "")
        ed.table.item(row, 1).setText("F2")                 # Rename's key
        self.assertIn("f2", ed.clash.text())
        ed.table.item(row, 1).setText("F9")
        d._save()
        self.assertEqual(shortcuts.keys(self.s, "refresh"), ("F9",))
        d2 = self._dialog()
        d2.pages.show_page("Keyboard shortcuts")
        self.assertEqual(d2.reset_page(), 1)
        self.assertEqual(d2.keys_editor.mapping()["refresh"], ("F5", "Ctrl+R"))
        d2.reject()

    def test_features_switch_and_save(self):
        from caracal import features
        d = self._dialog()
        self.assertEqual(set(d.feature_boxes), {f.key for f in features.FEATURES})
        d.feature_boxes["features/quick_look"].setChecked(False)
        d.feature_boxes["explorer/pdf_thumbs"].setChecked(False)
        with unittest.mock.patch("caracal.autostart.set_enabled"), \
                unittest.mock.patch.object(d, "_save_dialogs"):
            d._save()
        self.assertFalse(features.on("features/quick_look"))
        self.assertFalse(features.on("explorer/pdf_thumbs"))
        self.assertTrue(features.on("features/tags" if "features/tags" in features.BY_KEY
                                    else "explorer/tags"))

    def test_sync_file_saved(self):
        d = self._dialog()
        path = os.path.join(_TMP.name, "sync.json")
        d.backup.sync.setText(path)
        with unittest.mock.patch("caracal.autostart.set_enabled"), \
                unittest.mock.patch.object(d, "_save_dialogs"):
            d._save()
        self.assertEqual(self.s.value("settings/sync_file"), path)
        self.assertTrue(os.path.exists(path))

    def test_windows_ok_saves(self):
        """5.7 on Windows: pages Windows doesn't show were deleted by Qt and OK failed."""
        import gc
        with unittest.mock.patch("caracal.compat.WINDOWS", True), \
                unittest.mock.patch("caracal.paths.WINDOWS", True), \
                unittest.mock.patch("caracal.autostart.set_enabled"), \
                unittest.mock.patch("caracal.win.shell.set_autostart", create=True), \
                unittest.mock.patch("caracal.win.shell.set_folders", create=True):
            d = self._dialog()
            gc.collect()
            app.processEvents()
            d.x_row.setValue(d.x_row.value() + 1)
            self.assertIsNot(d._save(), False)
        self.assertIsNotNone(self.s.value("theme"))


if __name__ == "__main__":
    unittest.main()
