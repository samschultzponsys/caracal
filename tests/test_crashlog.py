# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import shutil
import tempfile
import unittest
from unittest import mock

from caracal import crashlog, features


class StartTrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        p = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp})
        p.start()
        self.addCleanup(p.stop)

    def test_unfinished_start_counts_as_failed(self):
        crashlog.begin_start("4.0")
        crashlog.start_ok("4.0")
        self.assertEqual(crashlog.last_good(), "4.0")
        with mock.patch.object(crashlog, "_alive", return_value=False):
            crashlog.begin_start("4.1")          # never finished
            d = crashlog.begin_start("4.1")
            self.assertEqual(d["failed"], 1)
            d = crashlog.begin_start("4.1")
            self.assertEqual(d["failed"], 2)
        self.assertEqual(crashlog.rollback_target(d, "4.1"), "4.0")
        crashlog.start_ok("4.1")
        self.assertEqual(crashlog.load_starts()["failed"], 0)

    def test_quitting_early_is_not_a_failure(self):
        crashlog.begin_start("4.0")
        crashlog.clear_pending()
        with mock.patch.object(crashlog, "_alive", return_value=False):
            self.assertEqual(crashlog.begin_start("4.0")["failed"], 0)

    def test_crash_logs_are_kept_and_pruned(self):
        for i in range(crashlog.KEEP + 3):
            with mock.patch("time.strftime", return_value="2026%04d" % i):
                self.assertTrue(crashlog.write("boom %d" % i))
        self.assertEqual(len(os.listdir(crashlog.crash_dir())), crashlog.KEEP)
        self.assertIn("Caracal", open(crashlog.recent(1)[0][0]).read())
        self.assertIn("issues/new", crashlog.issue_url("trace"))

    def test_safe_mode_turns_features_off_except_safety(self):
        crashlog.set_safe(True)
        self.addCleanup(crashlog.set_safe, False)
        store = mock.Mock()
        store.value.side_effect = lambda k, d: d
        self.assertFalse(features.on("features/quick_look", store))
        self.assertTrue(features.on("features/rollback", store))


if __name__ == "__main__":
    unittest.main()
