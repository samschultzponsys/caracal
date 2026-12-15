# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
import unittest.mock

from caracal import health


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)

    def test_events_and_drops(self):
        now = 1_000_000.0
        self.assertTrue(health.record_state("d1", "connected", now - 100000))
        self.assertFalse(health.record_state("d1", "connected", now - 99000))   # repeat
        health.record_state("d1", "not responding", now - 90000)               # >24h ago
        health.record_state("d1", "connected", now - 80000)
        health.record_state("d1", "disconnected", now - 600)
        health.record_state("d1", "connected", now - 500)
        s = health.summary("d1", now)
        self.assertEqual(s["drops_24h"], 1)
        self.assertEqual(s["drops_7d"], 2)
        self.assertEqual(s["events"][0][1], "not responding")    # first "connected" not listed
        self.assertEqual(oct(os.stat(health.path()).st_mode & 0o777), "0o600")

    def test_latency(self):
        for t in (0.01, 0.03):
            health.record_latency("d2", t)
        s = health.summary("d2")
        self.assertEqual((s["avg_ms"], s["max_ms"], s["samples"]), (20.0, 30.0, 2))
        self.assertIsNotNone(health.probe(self.tmp.name))
        self.assertIsNone(health.probe(os.path.join(self.tmp.name, "missing")))

    def test_speed_test_cleans_up(self):
        folder = os.path.join(self.tmp.name, "drive")
        os.makedirs(folder)
        r = health.speed_test(folder, size=2 * 1024 * 1024, drive_id="d3")
        self.assertGreater(r["write_mbs"], 0)
        self.assertGreater(r["read_mbs"], 0)
        self.assertEqual(os.listdir(folder), [])
        self.assertEqual(health.summary("d3")["speed"]["write_mbs"], r["write_mbs"])
        with self.assertRaises(InterruptedError):
            health.speed_test(folder, size=4 * 1024 * 1024, should_stop=lambda: True)
        self.assertEqual(os.listdir(folder), [])


if __name__ == "__main__":
    unittest.main()
