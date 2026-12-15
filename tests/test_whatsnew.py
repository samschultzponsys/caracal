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
        on = page.split("<h3>On now</h3>")[1].split("<h3>")[0]
        off = page.split("<h3>Off")[1].split("<h3>")[0]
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
