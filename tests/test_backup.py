# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import shutil
import tempfile
import time
import unittest

from caracal import backup


def ts(text):
    return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M"))


class ScheduleTests(unittest.TestCase):
    def test_daily_weekly_hourly(self):
        j = {"schedule": "daily", "time": "12:00", "created": ts("2026-12-14 15:00")}
        self.assertEqual(backup.next_run(j), ts("2026-12-15 12:00"))
        j["last_run"] = ts("2026-12-15 12:01")
        self.assertEqual(backup.next_run(j), ts("2026-12-16 12:00"))
        j["last_run"] = ts("2026-12-15 23:30")
        self.assertEqual(backup.next_run(j), ts("2026-12-16 12:00"))
        self.assertTrue(backup.due(j, ts("2026-12-18 09:00")))    # missed while off: due now
        self.assertFalse(backup.due(j, ts("2026-12-16 11:59")))
        # 2026-12-14 is a Monday; weekday 4 = Friday
        w = {"schedule": "weekly", "time": "18:30", "weekday": 4, "created": ts("2026-12-14 10:00")}
        self.assertEqual(backup.next_run(w), ts("2026-12-18 18:30"))
        w["last_run"] = ts("2026-12-18 18:31")
        self.assertEqual(backup.next_run(w), ts("2026-12-25 18:30"))
        h = {"schedule": "hourly", "last_run": 1000.0}
        self.assertEqual(backup.next_run(h), 4600.0)
        self.assertFalse(backup.due(dict(h, enabled=False), 99999))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.src = os.path.join(self.tmp, "Docs")
        os.makedirs(os.path.join(self.src, "sub"))
        self.write("a.txt", "one")
        self.write("sub/b.txt", "two")
        self.dest = os.path.join(self.tmp, "Backup")

    def write(self, rel, text):
        with open(os.path.join(self.src, rel), "w") as fh:
            fh.write(text)

    def test_snapshots_link_unchanged_and_keep_n(self):
        job = backup.new_job(self.src, self.dest)
        job["keep"] = 2
        s1 = backup.run(job, now=ts("2026-12-15 12:00"))
        self.assertEqual((s1["files"], s1["copied"]), (2, 2))
        self.write("a.txt", "changed!")
        s2 = backup.run(job, now=ts("2026-12-16 12:00"))
        self.assertEqual((s2["copied"], s2["linked"]), (1, 1))
        snaps = backup.snapshots(self.dest)
        self.assertEqual(snaps, ["2026-12-15 12.00", "2026-12-16 12.00"])
        b1 = os.path.join(self.dest, snaps[0], "sub/b.txt")
        b2 = os.path.join(self.dest, snaps[1], "sub/b.txt")
        self.assertEqual(os.stat(b1).st_ino, os.stat(b2).st_ino)      # hard link, no extra space
        with open(os.path.join(self.dest, snaps[0], "a.txt")) as fh:
            self.assertEqual(fh.read(), "one")                          # old version kept
        backup.run(job, now=ts("2026-12-17 12:00"))
        self.assertEqual(backup.snapshots(self.dest), ["2026-12-16 12.00", "2026-12-17 12.00"])
        self.assertFalse([n for n in os.listdir(self.dest) if n.endswith(".caracal-part")])

    def test_mirror_removes_deleted(self):
        job = dict(backup.new_job(self.src, self.dest), mode="mirror")
        backup.run(job)
        os.unlink(os.path.join(self.src, "sub/b.txt"))
        st = backup.run(job)
        self.assertFalse(os.path.exists(os.path.join(self.dest, "sub/b.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.dest, "a.txt")))
        self.assertEqual(st["copied"], 0)

    def test_refuses_nested_and_missing(self):
        with self.assertRaises(backup.BackupError):
            backup.run(backup.new_job(self.src, os.path.join(self.src, "bk")))
        with self.assertRaises(backup.BackupError):
            backup.run(backup.new_job(os.path.join(self.tmp, "gone"), self.dest))


if __name__ == "__main__":
    unittest.main()
