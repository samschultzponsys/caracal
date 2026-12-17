# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Every setting explains itself on hover: Features switches, Preferences, the drive and
location dialogs, backups and Convert to. A new control without a tooltip fails here: give
it setToolTip() where it's made, or an entry in caracal/tooltips.py TIPS."""
import importlib.util
import os
import tempfile
import unittest

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QFormLayout, QLabel, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import features, tooltips  # noqa: E402


class TooltipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                          os.path.join(cls.tmp, "cfg"))
        features._settings = None
        cls.settings = QSettings("caracal", "caracal")

    @classmethod
    def tearDownClass(cls):
        features._settings = None

    def assertExplained(self, dlg):
        self.assertEqual(tooltips.missing(dlg), [])

    def test_every_feature_has_help(self):
        self.assertEqual([f.key for f in features.FEATURES if not f.help], [])

    def test_preferences(self):
        from caracal.dialogs import PreferencesDialog
        self.assertExplained(PreferencesDialog(self.settings))

    def test_drive_dialog(self):
        from caracal.dialogs import DriveDialog
        self.assertExplained(DriveDialog(self.settings))

    def test_location_dialogs(self):
        from caracal.explorer.dialogs import LocationDialog
        for kind in ("cloud", "sftp", "ftp", "ftps", "webdav"):
            with self.subTest(kind=kind):
                self.assertExplained(LocationDialog(None, kind))

    def test_backup_job_and_convert(self):
        from caracal import backup, backup_ui
        from caracal.explorer import convertui
        src = os.path.join(self.tmp, "Docs")
        os.makedirs(src, exist_ok=True)
        pic = os.path.join(src, "a.jpg")
        open(pic, "wb").close()
        self.assertExplained(backup_ui.JobDialog(None, backup.new_job(src, self.tmp)))
        self.assertExplained(convertui.OptionsDialog(None, [pic]))

    def test_filter_fills_in_on_show_and_own_tooltip_wins(self):
        tooltips.install(app)
        w = QWidget()
        form = QFormLayout(w)
        a, b = QCheckBox("Read-only"), QCheckBox("Read-only")
        b.setToolTip("mine")
        form.addRow(a)
        form.addRow(b)
        lab = QLabel("Font size:")
        from PySide6.QtWidgets import QSpinBox
        spin = QSpinBox()
        form.addRow(lab, spin)
        w.show()
        app.processEvents()
        self.assertEqual(a.toolTip(), tooltips.TIPS["read-only"])
        self.assertEqual(b.toolTip(), "mine")
        self.assertEqual(spin.toolTip(), tooltips.TIPS["font size"])
        w.close()
