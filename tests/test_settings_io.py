# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest

from caracal import settings_io


class FakeSettings:
    def __init__(self, data=None):
        self.d = dict(data or {})

    def value(self, k, default=None):
        return self.d.get(k, default)

    def setValue(self, k, v):
        self.d[k] = v

    def allKeys(self):
        return list(self.d)

    def remove(self, k):
        self.d.pop(k, None)


class SettingsIOTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "s.json")

    def test_groups(self):
        g = settings_io.group_of
        self.assertEqual(g("explorer/pinned"), "pins")
        self.assertEqual(g("explorer/folder_prefs"), "views")
        self.assertEqual(g("explorer/saved_searches"), "searches")
        self.assertEqual(g("explorer/tag_colors"), "tags")
        self.assertEqual(g("explorer/show_hidden"), "prefs")
        self.assertEqual(g("explorer/view_per_folder"), "prefs")
        self.assertEqual(g("index/rescan_minutes"), "prefs")
        for local in ("explorer/session", "explorer/geometry", "explorer/recent_opened",
                      "index/drives", "settings/sync_mtime", "filechooser/last/_"):
            self.assertIsNone(g(local), local)

    def test_export_import_roundtrip(self):
        a = FakeSettings({"explorer/show_hidden": True, "explorer/pinned": "[\"/x\"]",
                          "explorer/session": "{}", "theme": "dark", "explorer/geometry": b"x"})
        n = settings_io.export(a, self.path, ["prefs", "pins", "appearance"])
        self.assertEqual(n, 3)
        b = FakeSettings({"explorer/pinned": "old", "explorer/saved_searches": "keep"})
        settings_io.apply(b, settings_io.read(self.path), ["pins"])
        self.assertEqual(b.d, {"explorer/pinned": "[\"/x\"]", "explorer/saved_searches": "keep"})
        c = FakeSettings({"explorer/single_click": True, "explorer/session": "mine"})
        settings_io.apply(c, settings_io.read(self.path), ["prefs", "appearance"], replace=True)
        self.assertNotIn("explorer/single_click", c.d)          # replaced by the file's prefs
        self.assertEqual(c.d["explorer/session"], "mine")        # machine state untouched
        self.assertEqual(c.d["theme"], "dark")

    def test_bad_file(self):
        with open(self.path, "w") as fh:
            fh.write("{\"x\": 1}")
        with self.assertRaises(ValueError):
            settings_io.read(self.path)

    def test_sync(self):
        a = FakeSettings({"settings/sync_file": self.path, "theme": "dark"})
        self.assertTrue(settings_io.sync_out(a))
        b = FakeSettings({"settings/sync_file": self.path, "theme": "light"})
        self.assertEqual(settings_io.sync_in(b), 1)
        self.assertEqual(b.d["theme"], "dark")
        self.assertEqual(settings_io.sync_in(b), 0)              # unchanged since
        a.setValue("theme", "system")
        time.sleep(0.01)
        settings_io.sync_out(a)
        os.utime(self.path, (time.time() + 5, time.time() + 5))
        self.assertEqual(settings_io.sync_in(b), 1)
        self.assertEqual(b.d["theme"], "system")
        self.assertEqual(settings_io.sync_in(FakeSettings()), 0)  # no sync file set


if __name__ == "__main__":
    unittest.main()
