# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
from unittest import mock

from caracal import portal_setup as ps

try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False

KDE_SYSTEM = "[preferred]\ndefault=kde\norg.freedesktop.impl.portal.Inhibit=none\n"


class PortalsConfTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "config")
        self.sysdir = os.path.join(self.tmp.name, "usr-share")
        os.makedirs(self.sysdir)
        patches = [mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.home,
                                               "XDG_CURRENT_DESKTOP": "KDE",
                                               "XDG_CONFIG_DIRS": os.path.join(self.tmp.name, "x")}),
                   mock.patch.object(ps, "SYSTEM_DIRS_FALLBACK", (self.sysdir,)),
                   mock.patch.object(ps, "system_dirs", lambda: [self.sysdir])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _sys(self, name, text):
        with open(os.path.join(self.sysdir, name), "w") as fh:
            fh.write(text)

    def _user(self, name):
        return os.path.join(self.home, "xdg-desktop-portal", name)

    def test_set_and_remove_value(self):
        t = ps.set_value("[preferred]\ndefault=gtk\n\n[other]\nx=1\n", "caracal")
        self.assertEqual(ps.get_value(t), "caracal")
        self.assertLess(t.index(ps.KEY), t.index("[other]"))
        t2 = ps.set_value(t, "kde")
        self.assertEqual(t2.count(ps.KEY), 1)
        self.assertEqual(ps.get_value(ps.remove_value(t2)), None)
        self.assertIn("[preferred]", ps.set_value("", "caracal"))

    def test_enable_seeds_from_system_and_disable_removes(self):
        self._sys("kde-portals.conf", KDE_SYSTEM)
        self.assertFalse(ps.is_enabled())
        path = ps.enable()
        self.assertEqual(path, self._user("kde-portals.conf"))
        text = ps._read(path)
        self.assertIn("org.freedesktop.impl.portal.Inhibit=none", text)
        self.assertEqual(ps.get_value(text), "caracal;kde")   # falls back to KDE's dialog
        self.assertTrue(ps.is_enabled())
        ps.disable()
        self.assertFalse(os.path.exists(path))
        self.assertFalse(ps.is_enabled())

    def test_existing_user_file_is_edited_and_restored(self):
        os.makedirs(os.path.dirname(self._user("portals.conf")))
        orig = "# mine\n[preferred]\ndefault=gtk\n%s=gtk\n" % ps.KEY
        with open(self._user("portals.conf"), "w") as fh:
            fh.write(orig)
        self._sys("kde-portals.conf", KDE_SYSTEM)     # system one must not shadow the user's
        path = ps.enable()
        self.assertEqual(path, self._user("portals.conf"))
        self.assertFalse(os.path.exists(self._user("kde-portals.conf")))
        self.assertTrue(ps.is_enabled())
        self.assertIn("# mine", ps._read(path))
        ps.disable()
        self.assertEqual(ps.get_value(ps._read(path)), "gtk")
        self.assertNotIn("caracal", ps._read(path))

    def test_desktop_file_preferred_over_portals_conf(self):
        self._sys("portals.conf", "[preferred]\ndefault=gtk\n")
        self._sys("kde-portals.conf", KDE_SYSTEM)
        self.assertTrue(ps.effective_config().endswith("kde-portals.conf"))

    def test_other_apps_env(self):
        self.assertIn("PLASMA_INTEGRATION_USE_PORTAL", ps.env_vars())
        ps.set_other_apps(True)
        self.assertTrue(ps.other_apps_enabled())
        conf = os.path.join(self.home, "environment.d", ps.ENV_NAME)
        self.assertIn("GTK_USE_PORTAL=1", ps._read(conf))
        ps.set_other_apps(False)
        self.assertFalse(ps.other_apps_enabled())
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME",
                                          "QT_QPA_PLATFORMTHEME": ""}):
            self.assertEqual(ps.env_vars().get("QT_QPA_PLATFORMTHEME"), "xdgdesktopportal")
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME",
                                          "QT_QPA_PLATFORMTHEME": "qt6ct"}):
            self.assertNotIn("QT_QPA_PLATFORMTHEME", ps.env_vars())

    def test_defaults_applied_once(self):
        self._sys("kde-portals.conf", KDE_SYSTEM)

        class Settings(dict):
            def value(self, k, d=None):
                return self.get(k, d)

            def setValue(self, k, v):
                self[k] = v
        st = Settings()
        with mock.patch.object(ps, "portal_installed", lambda: True), \
                mock.patch.object(ps, "xdp_available", lambda: True), \
                mock.patch.object(ps, "restart_portal", lambda: True):
            self.assertTrue(ps.apply_defaults(st))
            self.assertTrue(ps.is_enabled())
            self.assertTrue(ps.other_apps_enabled())
            ps.disable()                      # user turns it off: stays off
            ps.set_other_apps(False)
            self.assertFalse(ps.apply_defaults(st))
            self.assertFalse(ps.is_enabled())
        fresh = Settings()
        with mock.patch.object(ps, "portal_installed", lambda: False):
            self.assertFalse(ps.apply_defaults(fresh))
            self.assertNotIn(ps.DEFAULTS_KEY, fresh)   # retried once the portal is there


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class FileChooserDataTests(unittest.TestCase):
    def test_filters(self):
        from caracal import filechooser as fc
        self.assertIsNone(fc.filter_globs([(0, "*")]))
        globs = fc.filter_globs([(0, "*.png"), (1, "image/jpeg")],
                                globs_for_mime=lambda m: ["*.jpg", "*.jpeg"])
        self.assertEqual(globs, ["*.png", "*.jpg", "*.jpeg"])
        self.assertTrue(fc.name_matches("A.PNG", globs))
        self.assertFalse(fc.name_matches("a.txt", globs))
        self.assertEqual(fc.ensure_extension("pic", ["*.png"]), "pic.png")
        self.assertEqual(fc.ensure_extension("pic.jpg", ["*.png"]), "pic.jpg")
        self.assertEqual(fc.filter_label("Images", [(0, "*.png")]), "Images (*.png)")
        # Firefox: name "*.png", case-insensitive GTK glob
        ff = [(0, "*.[pP][nN][gG]")]
        self.assertEqual(fc.filter_label("*.png", ff), "*.png")
        self.assertEqual(fc.filter_label("PNG image", ff), "PNG image (*.png)")
        self.assertEqual(fc.filter_globs(ff), ["*.png"])
        self.assertEqual(fc.ensure_extension("photo", fc.filter_globs(ff)), "photo.png")
        self.assertTrue(fc.name_matches("X.PNG", fc.filter_globs(ff)))
        self.assertEqual(fc.simplify_glob("*.[ab]"), "*.[ab]")

    def test_request_and_result(self):
        from caracal import filechooser as fc
        opts = {"multiple": True, "accept_label": "_Pick",
                "filters": [("Text", [(0, "*.txt")]), ("All", [(0, "*")])],
                "current_filter": ("Text", [(0, "*.txt")]),
                "choices": [("enc", "Encoding", [("u8", "UTF-8"), ("l1", "Latin-1")], "u8"),
                            ("ro", "Read only", [], "false")],
                "current_folder": list(b"/tmp/x y\0")}
        r = fc.Request(fc.OPEN, "", opts, "org.app")
        self.assertEqual(r.accept_label, "Pick")
        self.assertTrue(r.multiple)
        self.assertEqual(r.current_folder, "/tmp/x y")
        self.assertEqual(len(r.filters), 2)
        r.paths = ["/tmp/x y/a.txt"]
        r.chosen = {"ro": "true"}
        r.chosen_filter = r.filters[0]
        res = r.result()
        self.assertEqual(res["uris"], ["file:///tmp/x%20y/a.txt"])
        self.assertEqual(res["choices"], [("enc", "u8"), ("ro", "true")])
        self.assertEqual(res["current_filter"], ("Text", [(0, "*.txt")]))
        s = fc.Request(fc.SAVE_FILES, "", {"files": [list(b"a.txt\0"), b"b.txt\0"]})
        self.assertEqual(s.files, ["a.txt", "b.txt"])
        self.assertFalse(s.multiple)


if __name__ == "__main__":
    unittest.main()


class DefaultFileManagerTests(unittest.TestCase):
    def test_applied_once(self):
        from caracal.explorer import fm1

        class Settings(dict):
            def value(self, k, d=None):
                return self.get(k, d)

            def setValue(self, k, v):
                self[k] = v
        st, calls = Settings(), []
        with mock.patch.object(fm1.shutil, "which", lambda _n: "/usr/bin/xdg-mime"), \
                mock.patch.object(fm1, "is_default", lambda: False), \
                mock.patch.object(fm1, "set_default", lambda s, on: calls.append(on) or ""):
            self.assertTrue(fm1.apply_default(st))
            self.assertFalse(fm1.apply_default(st))       # turned off later: stays off
        self.assertEqual(calls, [True])
        fresh = Settings()
        with mock.patch.object(fm1.shutil, "which", lambda _n: None):
            self.assertFalse(fm1.apply_default(fresh))
        self.assertNotIn(fm1.DEFAULTS_KEY, fresh)
