# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest

from caracal import indexdb


class SearchFilterTest(unittest.TestCase):
    def test_parse(self):
        q = indexdb.parse_query("report kind:pdf size:>1MB modified:lastweek tag:red")
        self.assertEqual(q.words, ["report"])
        self.assertEqual(q.exts, ["pdf"])
        self.assertEqual(q.size_min, indexdb._size("1MB"))
        self.assertIsNotNone(q.mtime_min)
        self.assertIsNotNone(q.mtime_max)
        self.assertEqual(q.tags, ["red"])
        self.assertIn("jpg", indexdb.parse_query("kind:pictures").exts)
        self.assertEqual(indexdb.parse_query("kind:folder").kind, "folder")
        now = time.time()
        lo, hi = indexdb._time_range("30d", now)
        self.assertAlmostEqual(lo, now - 30 * 86400)
        self.assertIsNone(hi)
        q = indexdb.parse_query('modified:"this month"')
        self.assertIsNotNone(q.mtime_min)

    def test_matches(self):
        now = time.time()
        q = indexdb.parse_query("rep ext:pdf size:<10KB modified:7d")
        self.assertTrue(indexdb.matches(q, "/x/Report.pdf", False, 500, now - 3600))
        self.assertFalse(indexdb.matches(q, "/x/Report.pdf", False, 50000, now))
        self.assertFalse(indexdb.matches(q, "/x/Report.pdf", False, 500, now - 30 * 86400))
        self.assertFalse(indexdb.matches(q, "/x/Report.txt", False, 500, now))
        self.assertFalse(indexdb.matches(indexdb.parse_query("kind:folder"), "/x/a", False))
        self.assertTrue(indexdb.matches(indexdb.parse_query("*.log"), "/x/app.log", False))

    def test_dialog_walk_uses_filters(self):
        try:
            from caracal.filechooser import _search_walk
        except ImportError:
            self.skipTest("PySide6 not installed")
        with tempfile.TemporaryDirectory() as d:
            for n, size in (("a.pdf", 10), ("b.pdf", 5000), ("c.txt", 10)):
                with open(os.path.join(d, n), "wb") as fh:
                    fh.write(b"x" * size)
            hits = _search_walk("kind:pdf size:<1KB", d, lambda: False)
            self.assertEqual([os.path.basename(p) for p, _d in hits], ["a.pdf"])


if __name__ == "__main__":
    unittest.main()
