# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import json
import os
import tempfile
import unittest
import zipfile

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

from PySide6.QtCore import QSettings  # noqa: E402

from caracal import backup_bundle, settings_io  # noqa: E402


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp.name, "data")

    def tearDown(self):
        if self.old is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = self.old
        self.tmp.cleanup()

    def _settings(self, name):
        return QSettings(os.path.join(self.tmp.name, name + ".ini"), QSettings.IniFormat)

    def test_groups(self):
        self.assertEqual(settings_io.group_of("theme"), "appearance")
        self.assertEqual(settings_io.group_of("features/show_new"), "features")
        self.assertEqual(settings_io.group_of("shortcuts/rename"), "shortcuts")
        self.assertEqual(settings_io.group_of("backup/jobs"), "backups")
        self.assertIsNone(settings_io.group_of("seen/settings"))
        self.assertEqual(settings_io.group_of("explorer/show_ext"), "prefs")

    def test_round_trip_and_name(self):
        self.assertTrue(backup_bundle.default_name().startswith("caracal-" + backup_bundle.host()))
        src = self._settings("src")
        src.setValue("theme", "dark")
        src.setValue("explorer/show_ext", False)
        src.setValue("shortcuts/rename", "F2")
        td = os.path.join(os.environ["XDG_DATA_HOME"], "caracal", "explorer-theme")
        os.makedirs(os.path.join(td, "icons"))
        with open(os.path.join(td, "theme.json"), "w") as fh:
            json.dump({"icon_theme": "MyIcons", "accent": "#ff0000"}, fh)
        with open(os.path.join(td, "icons", "home.svg"), "w") as fh:
            fh.write("<svg/>")
        icons = os.path.join(os.environ["XDG_DATA_HOME"], "icons", "MyIcons")
        os.makedirs(icons)
        with open(os.path.join(icons, "index.theme"), "w") as fh:
            fh.write("[Icon Theme]\nName=MyIcons\n")
        out = os.path.join(self.tmp.name, "b.zip")
        summary = backup_bundle.export(src, out, ["prefs", "appearance", "drives"],
                                       drives=[{"name": "NAS", "server": "nas", "share": "x"}],
                                       locations=[{"name": "S", "type": "sftp", "host": "h"}])
        self.assertEqual(summary["drives"], 1)
        self.assertEqual(summary["icon_theme"], "MyIcons")
        names = zipfile.ZipFile(out).namelist()
        self.assertIn("theme/icons/home.svg", names)
        self.assertIn("icon-theme/MyIcons/index.theme", names)
        self.assertEqual(backup_bundle.read_manifest(out)["host"], backup_bundle.host())
        self.assertEqual(backup_bundle.contents(out), {"prefs", "appearance", "drives"})
        # restore somewhere fresh: the theme folder and icon pack come back
        import shutil
        shutil.rmtree(os.path.join(os.environ["XDG_DATA_HOME"]))
        dst = self._settings("dst")
        res = backup_bundle.restore(dst, out, ["prefs", "appearance", "drives"])
        self.assertEqual(dst.value("theme"), "dark")
        self.assertIn(str(dst.value("explorer/show_ext")).lower(), ("false", "0"))
        self.assertIsNone(dst.value("shortcuts/rename"))       # not ticked when saved
        self.assertTrue(os.path.exists(os.path.join(td, "icons", "home.svg")))
        self.assertTrue(os.path.exists(os.path.join(icons, "index.theme")))
        self.assertTrue(os.path.exists(res["drives_file"]))
        self.assertTrue(os.path.exists(res["locations_file"]))
        self.assertIsNone(res["look_file"])

    def test_old_settings_file_prefs_include_split_groups(self):
        data = {"format": settings_io.FORMAT, "version": 1, "groups": ["prefs"],
                "settings": {"theme": "dark", "shortcuts/rename": "F2"}}
        dst = self._settings("old")
        self.assertEqual(settings_io.apply(dst, data, ["prefs"]), 2)

    def test_zip_paths_cannot_escape(self):
        out = os.path.join(self.tmp.name, "evil.zip")
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", json.dumps({"format": backup_bundle.FORMAT}))
            z.writestr("theme/../../escaped.txt", "x")
        backup_bundle.restore(self._settings("e"), out, ["appearance"])
        self.assertFalse(os.path.exists(os.path.join(os.environ["XDG_DATA_HOME"], "escaped.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "escaped.txt")))


if __name__ == "__main__":
    unittest.main()
