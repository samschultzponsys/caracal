"""Preferences → Desktop & Start menu: launchers on the desktop and in the start menu."""

import os
import stat
import tempfile
import unittest
from unittest import mock

from caracal import cli


class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


class XdgTargetTests(unittest.TestCase):
    def test_pseudo_locations_pass_through(self):
        self.assertEqual(cli.explorer_args(["caracal", "--explorer", "caracal:thispc"]),
                         "caracal:thispc")
        self.assertEqual(cli.explorer_args(["caracal", "--explorer", "trash:"]), "trash:")

    def test_xdg_folder_from_user_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "cfg"))
            with open(os.path.join(d, "cfg", "user-dirs.dirs"), "w") as fh:
                fh.write('XDG_DOWNLOAD_DIR="$HOME/Telechargements"\n')
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(d, "cfg"),
                                              "HOME": d}):
                self.assertEqual(cli.explorer_args(["caracal", "--explorer", "xdg:DOWNLOAD"]),
                                 os.path.join(d, "Telechargements"))
                self.assertEqual(cli.xdg_dir("DOCUMENTS"), os.path.join(d, "Documents"))


@unittest.skipIf(os.name == "nt", "Linux launchers")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        try:
            import PySide6  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("PySide6 not installed")
        from caracal import launchers as shortcuts
        self.sc = shortcuts
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.env = mock.patch.dict(os.environ, {
            "HOME": d, "XDG_CONFIG_HOME": os.path.join(d, ".config"),
            "XDG_DATA_HOME": os.path.join(d, ".local", "share")})
        self.env.start()
        os.makedirs(os.path.join(d, "Desktop"))
        p = mock.patch.object(shortcuts, "icon_for", lambda key, icons="": "folder")
        p.start()
        self.addCleanup(p.stop)
        r = mock.patch.object(shortcuts, "_refresh_menu", lambda: None)
        r.start()
        self.addCleanup(r.stop)
        t = mock.patch.object(shortcuts, "_trust", lambda path: None)
        t.start()
        self.addCleanup(t.stop)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_defaults_put_this_pc_and_trash_on_the_desktop(self):
        s = _Settings()
        changed, errors = self.sc.apply(s, refresh=False)
        self.assertTrue(changed)
        self.assertEqual(errors, [])
        p = self.sc.desktop_path("thispc")
        with open(p) as fh:
            text = fh.read()
        self.assertIn("--explorer caracal:thispc", text)
        self.assertIn("X-Caracal-Shortcut=thispc", text)
        self.assertTrue(os.stat(p).st_mode & stat.S_IXUSR)
        self.assertTrue(os.path.exists(self.sc.desktop_path("trash")))
        self.assertFalse(os.path.exists(self.sc.desktop_path("documents")))
        with open(self.sc.menu_path("documents")) as fh:
            self.assertIn("Categories=X-Caracal-Folders;\n", fh.read())
        with open(self.sc.menu_merge_file()) as fh:
            self.assertIn("<Category>X-Caracal-Folders</Category>", fh.read())

    def test_untick_removes_only_caracals_files(self):
        s = _Settings()
        self.sc.apply(s, refresh=False)
        mine = os.path.join(os.path.dirname(self.sc.desktop_path("home")), "caracal-home.desktop")
        s.setValue("shortcuts/desktop_thispc", False)
        s.setValue("shortcuts/desktop_home", False)
        with open(mine, "w") as fh:          # the user's own file with the same name
            fh.write("[Desktop Entry]\nName=Mine\n")
        self.sc.apply(s, refresh=False)
        self.assertFalse(os.path.exists(self.sc.desktop_path("thispc")))
        with open(mine) as fh:
            self.assertIn("Name=Mine", fh.read())

    def test_no_category_files_under_system_and_drops_the_menu(self):
        s = _Settings({"shortcuts/menu_category": False})
        self.sc.apply(s, refresh=False)
        with open(self.sc.menu_path("thispc")) as fh:
            self.assertIn("Categories=X-Caracal-Folders;System;", fh.read())
        self.assertFalse(os.path.exists(self.sc.menu_merge_file()))
        self.sc.remove_all()
        self.assertFalse(os.path.exists(self.sc.menu_path("thispc")))

    def test_theme_icon_lookup_prefers_svg(self):
        root = os.path.join(self.tmp.name, "icons", "Win11")
        for sub, name in (("48/places", "user-trash.png"), ("scalable/places", "user-trash.svg")):
            os.makedirs(os.path.join(root, sub), exist_ok=True)
            open(os.path.join(root, sub, name), "w").close()
        with mock.patch.object(self.sc, "_theme_dirs", lambda theme: [root]):
            self.assertTrue(self.sc.find_theme_icon("Win11", ["user-trash"]).endswith(".svg"))
            self.assertIsNone(self.sc.find_theme_icon("Win11", ["computer"]))


if __name__ == "__main__":
    unittest.main()
