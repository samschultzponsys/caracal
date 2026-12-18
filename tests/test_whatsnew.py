# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest import mock

from caracal import features, support, whatsnew


class FakeSettings(dict):
    def value(self, k, d=None):
        return self.get(k, d)

    def setValue(self, k, v):
        self[k] = v

    def allKeys(self):
        return list(self)


class WhatsNewTests(unittest.TestCase):
    def test_page_lists_on_off_and_setup(self):
        s = FakeSettings({"features/backups": False})
        page = whatsnew.page_html("3.9", s, current="4.0")
        on = page.split("<h4>On now</h4>")[1].split("<h4>")[0]
        off = page.split("<h4>Off")[1].split("<h4>")[0]
        self.assertIn("Sync status on files", on)
        self.assertNotIn("Duplicate", page)                 # 3.8: already had it
        self.assertIn("Scheduled backups", off)             # switched off -> in the Off list
        self.assertIn("feature:features/backups", off)
        self.assertIn("Needs setting up", page)
        self.assertIn("action:backups", page)
        page38 = whatsnew.page_html("3.7", s, current="4.0")
        self.assertIn("Find duplicate files", page38)       # from 3.7: 3.8 items too
        # every SINCE key that exists is a real feature; every 4.0 switch is listed
        listed = {f.key for f in whatsnew.new_since("3.9", "4.0")}
        self.assertTrue(listed)
        self.assertTrue(listed <= set(features.BY_KEY))

    def test_changelog_notes_since_seen(self):
        text = ("# Changelog\n\n## [7.0] - 2026-12-18\n\n### Added\n- **Notepad** button.\n"
                "  Pin it.\n\n### Fixed\n- A `bug` & more.\n\n## [6.9] - 2026-12-17\n\n"
                "Plain text.\n\n## [6.8] - 2026-12-16\n\n- old\n")
        notes = whatsnew.notes_since("6.8", "7.0", text)
        self.assertEqual([v for v, _d, _m in notes], ["7.0", "6.9"])
        html = whatsnew.md_html(notes[0][2])
        self.assertEqual(html, "<h4>Added</h4><ul><li><b>Notepad</b> button. Pin it.</li></ul>"
                               "<h4>Fixed</h4><ul><li>A <code>bug</code> &amp; more.</li></ul>")
        self.assertEqual(whatsnew.md_html(notes[1][2]), "<p>Plain text.</p>")
        with mock.patch.object(whatsnew, "changelog_text", return_value=text):
            page = whatsnew.page_html("6.8", FakeSettings(), current="7.0")
        self.assertIn("<h3>Version 7.0 <small>(2026-12-18)</small></h3>", page)
        self.assertIn("<p>Plain text.</p>", page)
        self.assertNotIn("old", page.split("Switches")[0])
        self.assertIn("Notepad gets its own taskbar button", page)     # 7.0 switch

    def test_real_changelog_has_this_version(self):
        from caracal import __version__
        notes = whatsnew.notes_since(whatsnew.previous(), __version__)
        self.assertEqual(notes[0][0], __version__)
        self.assertIn("<li>", whatsnew.md_html(notes[0][2]))

    def test_should_show(self):
        fresh = FakeSettings()
        self.assertEqual(whatsnew.should_show(fresh, "4.0"), (False, ""))
        self.assertEqual(fresh["whatsnew/seen"], "4.0")
        old = FakeSettings({"explorer/start": "home"})
        self.assertEqual(whatsnew.should_show(old, "4.0"), (True, "3.9"))
        whatsnew.mark_seen(old, "4.0")
        self.assertEqual(whatsnew.should_show(old, "4.0"), (False, "4.0"))
        self.assertEqual(whatsnew.previous("4.0"), "3.9")
        self.assertEqual(whatsnew.previous("4.3"), "4.2")


class SupportTests(unittest.TestCase):
    def test_collect_has_no_secrets(self):
        d = mock.Mock(kind="smb", state="connected", server="nas.secret.lan")
        loc = mock.Mock(kind="cloud", state="connected")
        loc.spec = {"product": "nextcloud", "url": "https://secret.example", "vfs_full": True}
        with mock.patch.dict("os.environ", {"USER": "samuser", "HOME": "/home/samuser"}):
            text = support.collect([d], [loc], FakeSettings())
            self.assertIn("smb, connected", text)
            self.assertIn("cloud (nextcloud), connected, files on demand", text)
            self.assertNotIn("secret", text)
            self.assertEqual(support.redact("/home/samuser/x samuser"), "~/x <user>")


if __name__ == "__main__":
    unittest.main()
