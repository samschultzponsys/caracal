# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
import unittest.mock
import zipfile

from caracal import desktop_look as dl

KDEGLOBALS = """[General]
ColorScheme=SpazDark
AccentColor=61,174,233
font=Segoe UI,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
fixed=Cascadia Code,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1

[Icons]
Theme=Win11

[KDE]
LookAndFeelPackage=org.kde.breezedark.desktop
SingleClick=false
widgetStyle=Breeze
"""

KWINRC = """[Windows]
FocusPolicy=ClickToFocus
TitlebarDoubleClickCommand=Maximize

[org.kde.kdecoration2]
ButtonsOnLeft=
ButtonsOnRight=IAX
library=org.kde.kwin.aurorae
theme=__aurorae__svg__Win11
BorderSize=None
BorderSizeAuto=false
"""

APPLETSRC = """[Containments][1]
formfactor=0
plugin=org.kde.plasma.folder
wallpaperplugin=org.kde.image

[Containments][1][Wallpaper][org.kde.image][General]
Image=file://{home}/Pictures/bliss.jpg

[Containments][2]
formfactor=2
plugin=org.kde.panel

[Containments][2][Applets][3]
plugin=org.kde.plasma.kickoff

[Containments][2][Applets][3][Configuration][General]
icon={home}/Pictures/start.svg
menuLabel=Start
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, args, input=None, timeout=20):
        self.calls.append(list(args))
        return 0, ""


class KConfigTest(unittest.TestCase):
    def test_read_write_keeps_other_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rc")
            write(p, "# hi\n[A]\nx=1\nImage[$e]=old\n\n[A][B]\ny=2\n")
            self.assertEqual(dl.kread(p)[("A",)], {"x": "1", "Image": "old"})
            dl.kwrite(p, {("A",): {"x": "9", "Image": "new", "z": "3"}, ("C",): {"k": "v"},
                          ("A", "B"): {"y": None}})
            with open(p) as fh:
                text = fh.read()
            self.assertIn("# hi", text)
            self.assertIn("Image[$e]=new", text)
            cfg = dl.kread(p)
            self.assertEqual(cfg[("A",)], {"x": "9", "Image": "new", "z": "3"})
            self.assertEqual(cfg[("C",)], {"k": "v"})
            self.assertEqual(cfg[("A", "B")], {})


class LookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.a = os.path.join(self.tmp.name, "a")    # the good laptop
        self.b = os.path.join(self.tmp.name, "b")    # the other one
        for h in (self.a, self.b):
            os.makedirs(h)
        c = os.path.join(self.a, ".config")
        write(os.path.join(c, "kdeglobals"), KDEGLOBALS)
        write(os.path.join(c, "kwinrc"), KWINRC)
        write(os.path.join(c, dl.APPLETSRC), APPLETSRC.format(home=self.a))
        write(os.path.join(c, "plasmashellrc"), "[PlasmaViews][Panel 2]\nfloating=1\n")
        write(os.path.join(c, "kcminputrc"), "[Mouse]\ncursorTheme=Win11-cursors\ncursorSize=32\n")
        write(os.path.join(self.a, "Pictures/bliss.jpg"), "JPEG")
        write(os.path.join(self.a, "Pictures/start.svg"), "<svg/>")
        icons = os.path.join(self.a, ".local/share/icons/Win11")
        write(os.path.join(icons, "index.theme"), "[Icon Theme]\nName=Win11\n")
        write(os.path.join(icons, "scalable/apps/a.svg"), "<svg/>")
        os.symlink("a.svg", os.path.join(icons, "scalable/apps/b.svg"))
        os.symlink("/etc/passwd", os.path.join(icons, "scalable/apps/evil.svg"))
        write(os.path.join(self.a, ".local/share/color-schemes/SpazDark.colors"), "[General]\n")
        write(os.path.join(self.a, ".local/share/aurorae/themes/Win11/metadata.desktop"), "x")
        self.env_a = {"XDG_CURRENT_DESKTOP": "KDE", "KDE_SESSION_VERSION": "6"}
        self.env_b = dict(self.env_a)
        self.fake = FakeRun()
        for name, val in (("run", self.fake), ("which", lambda n: None)):
            p = unittest.mock.patch.object(dl, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_capture(self):
        prof = dl.capture(self.a, self.env_a)
        it = prof["items"]
        self.assertEqual(prof["desktop"], "kde")
        self.assertEqual(it["kde.colors"]["assets"], [{"kind": "colorscheme", "name": "SpazDark",
                                                      "scope": "user"}])
        self.assertEqual(it["kde.deco"]["assets"][0]["name"], "Win11")
        self.assertEqual(it["kde.deco"]["summary"], "Win11 (Aurorae)")
        self.assertEqual(it["kde.buttons"]["summary"], "Left: none · Right: Minimize, Maximize, Close")
        self.assertEqual(it["kde.border"]["summary"], "No borders")
        self.assertEqual(it["kde.starticon"]["value"], "{HOME}/Pictures/start.svg")
        self.assertEqual(it["kde.starticon"]["refs"], ["{HOME}/Pictures/start.svg"])
        self.assertEqual(it["kde.startlabel"]["value"], "Start")
        self.assertEqual(it["kde.wallpaper"]["value"], "file://{HOME}/Pictures/bliss.jpg")
        self.assertTrue(it["kde.fonts"]["summary"].startswith("Segoe UI 10"))
        self.assertEqual(it["kde.cursor"]["summary"], "Win11-cursors, size 32")
        self.assertIn(["kwinrc", ["Windows"], "FocusPolicy", "ClickToFocus"], it["kde.windows"]["values"])
        self.assertNotIn("kde.plasmastyle", it)

    def test_save_load_compare_apply(self):
        prof = dl.capture(self.a, self.env_a)
        path = os.path.join(self.tmp.name, "look.zip")
        dl.save(prof, path, bundle=True)
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            self.assertIn("LOOK.md", names)
            self.assertIn("assets/icons/Win11/index.theme", names)
            self.assertIn("assets/colorscheme/SpazDark.colors", names)
            md = z.read("LOOK.md").decode()
            self.assertIn("Title bar buttons:** Left: none", md)
            self.assertNotIn(self.a, z.read(dl.os.path.join("files", "kde.panels", dl.APPLETSRC)).decode())

        # computer B: Breeze defaults, nothing installed
        write(os.path.join(self.b, ".config/kdeglobals"), "[General]\nColorScheme=BreezeLight\n")
        saved, zf = dl.load(path)
        here = dl.capture(self.b, self.env_b)
        rows = {r["id"]: r for r in dl.compare(saved, here, self.b, zf)}
        self.assertEqual(rows["kde.colors"]["status"], dl.DIFFERENT)
        self.assertEqual(rows["kde.buttons"]["status"], dl.ONLY_THERE)
        self.assertTrue(rows["kde.buttons"]["default"])
        self.assertFalse(rows["kde.panels"]["default"])
        self.assertEqual(rows["kde.colors"]["needs"], [])      # bundled

        ids = [r for r in rows if rows[r]["default"]]
        done, msgs = dl.apply(saved, zf, ids, self.b, self.env_b, backup=True)
        self.assertIn("kde.buttons", done)
        cfg = dl.kread(os.path.join(self.b, ".config/kwinrc"))
        self.assertEqual(cfg[("org.kde.kdecoration2",)]["ButtonsOnRight"], "IAX")
        self.assertEqual(cfg[("org.kde.kdecoration2",)]["theme"], "__aurorae__svg__Win11")
        # themes and pictures arrived, symlinks kept but nothing outside the theme
        icons = os.path.join(self.b, ".local/share/icons/Win11/scalable/apps")
        self.assertTrue(os.path.isfile(os.path.join(icons, "a.svg")))
        self.assertEqual(os.readlink(os.path.join(icons, "b.svg")), "a.svg")
        self.assertFalse(os.path.lexists(os.path.join(icons, "evil.svg")))
        self.assertTrue(os.path.isfile(os.path.join(self.b, ".local/share/color-schemes/SpazDark.colors")))
        self.assertTrue(os.path.isfile(os.path.join(self.b, "Pictures/start.svg")))
        # the start button is set through Plasma with B's own home folder
        js = [c for c in self.fake.calls if "org.kde.PlasmaShell.evaluateScript" in c]
        self.assertTrue(any(self.b + "/Pictures/start.svg" in c[-1] for c in js))
        # a backup of B was taken first
        self.assertEqual(len(dl.backups(self.b)), 1)
        zf.close()

    def test_other_desktop_is_reference_only(self):
        prof = dl.capture(self.a, self.env_a)
        rows = dl.compare(prof, {"desktop": "gnome", "items": {}}, self.b)
        self.assertTrue(rows)
        self.assertTrue(all(r["status"] == dl.OTHER_DESKTOP and not r["applicable"] for r in rows))

    def test_rejects_other_files(self):
        p = os.path.join(self.tmp.name, "x.json")
        write(p, '{"format": "caracal-settings", "settings": {}}')
        with self.assertRaises(ValueError):
            dl.load(p)

    def test_install_asset_rejects_bad_names(self):
        self.assertIsNone(dl.install_asset(None, {"kind": "icons", "name": "../x", "bundled": "a"}, self.b))
        self.assertIsNone(dl.install_asset(None, {"kind": "bin", "name": "x", "bundled": "a"}, self.b))


class GnomeTest(unittest.TestCase):
    def test_capture_and_apply(self):
        values = {("org.gnome.desktop.interface", "icon-theme"): "'Papirus'",
                  ("org.gnome.desktop.wm.preferences", "button-layout"): "'appmenu:minimize,maximize,close'",
                  ("org.gnome.shell", "enabled-extensions"): "['arcmenu@arcmenu.com']"}
        calls = []

        def fake(args, input=None, timeout=20):
            calls.append((list(args), input))
            if args[:2] == ["gsettings", "get"]:
                v = values.get((args[2], args[3]))
                return (0, v + "\n") if v else (1, "")
            if args[:2] == ["dconf", "dump"]:
                return 0, "[arcmenu]\nmenu-button-icon='Custom_Icon'\n"
            return 0, ""
        with tempfile.TemporaryDirectory() as home, \
                unittest.mock.patch.object(dl, "run", fake), \
                unittest.mock.patch.object(dl, "which", lambda n: None):
            prof = dl.capture(home, {"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"})
            it = prof["items"]
            self.assertEqual(it["gnome.buttons"]["summary"], "Left: appmenu · Right: minimize, maximize, close")
            self.assertEqual(it["gnome.extensions"]["assets"][0]["name"], "arcmenu@arcmenu.com")
            self.assertEqual(it["gnome.extsettings"]["summary"], "1 extension(s) configured")
            done, _m = dl.apply(prof, None, ["gnome.buttons", "gnome.extsettings"], home,
                                {"XDG_CURRENT_DESKTOP": "GNOME"}, backup=False)
            self.assertEqual(sorted(done), ["gnome.buttons", "gnome.extsettings"])
            self.assertIn((["gsettings", "set", "org.gnome.desktop.wm.preferences", "button-layout",
                            "'appmenu:minimize,maximize,close'"], None), calls)
            self.assertTrue(any(c[0][:2] == ["dconf", "load"] and "arcmenu" in c[1] for c in calls))


if __name__ == "__main__":
    unittest.main()


class LookDialogTest(unittest.TestCase):
    """The compare window fills, ticks what differs and applies through desktop_look."""

    def test_dialog(self):
        import importlib.util
        if importlib.util.find_spec("PySide6") is None:
            self.skipTest("PySide6 not installed")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from caracal import look_ui
        saved = {"format": dl.FORMAT, "desktop": "kde", "computer": "laptop", "items": {
            "kde.buttons": {"values": [["kwinrc", ["org.kde.kdecoration2"], "ButtonsOnRight", "IAX"]]},
            "kde.colors": {"values": [["kdeglobals", ["General"], "ColorScheme", "Nope"]],
                           "assets": [{"kind": "colorscheme", "name": "Nope", "scope": "system",
                                       "package": "nope-theme"}]}}}
        here = {"desktop": "kde", "items": {}}
        with unittest.mock.patch.object(dl, "capture", lambda *a, **k: here), \
                unittest.mock.patch.object(dl, "which", lambda n: "/usr/bin/dnf" if n == "dnf" else None):
            d = look_ui.LookDialog(saved, None, "/tmp/look.zip")
            self.assertEqual(sorted(d.ticked()), ["kde.buttons", "kde.colors"])
            self.assertIn("sudo dnf install nope-theme", d.needs.text())
            d.close()
