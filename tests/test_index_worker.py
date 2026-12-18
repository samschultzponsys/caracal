# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The index's own process and its parallel folder reading."""
import os
import tempfile
import threading
import time
import unittest

from caracal import crawler, index_worker, indexdb


def _tree(root, dirs=40, files=5, depth=3):
    n = 0
    for i in range(dirs):
        d = os.path.join(root, *("d%d_%d" % (i, k) for k in range(1 + i % depth)))
        os.makedirs(d, exist_ok=True)
        for j in range(files):
            with open(os.path.join(d, "f%d.txt" % j), "w") as fh:
                fh.write("x" * j)
            n += 1
    return n


def _names(db, drive):
    conn = indexdb.connect(db)
    try:
        return sorted(conn.execute(
            "SELECT d.path, f.name, f.is_dir, f.size FROM files f JOIN dirs d ON d.id=f.dir "
            "WHERE f.drive=?", (drive,)).fetchall())
    finally:
        conn.close()


class ParallelReadTest(unittest.TestCase):
    def test_same_index_with_many_readers(self):
        root = tempfile.mkdtemp()
        _tree(root)
        tmp = tempfile.mkdtemp()
        out = {}
        for workers in (1, 8):
            db = os.path.join(tmp, "w%d.sqlite" % workers)
            c = crawler.Crawler(db, "d", "D", root, workers=workers)
            c.scan(full=True)
            out[workers] = _names(db, "d")
        self.assertEqual(out[1], out[8])
        self.assertGreater(len(out[8]), 200)
        # incremental with readers: a new folder and a removed file are picked up
        os.makedirs(os.path.join(root, "d0_0", "new"))
        os.remove(os.path.join(root, "d1_0", "d1_1", "f0.txt"))
        os.utime(os.path.join(root, "d0_0"), None)
        os.utime(os.path.join(root, "d1_0", "d1_1"), (time.time() + 5, time.time() + 5))
        db = os.path.join(tmp, "w8.sqlite")
        crawler.Crawler(db, "d", "D", root, workers=8).scan()
        names = _names(db, "d")
        self.assertIn(("d0_0", "new", 1, 0), names)
        self.assertNotIn(("d1_0/d1_1", "f0.txt", 0, 0), names)


class WorkerProcessTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.count = _tree(self.root)
        self.db = os.path.join(tempfile.mkdtemp(), "i.sqlite")
        self.proc = index_worker.WorkerProcess()

    def tearDown(self):
        self.proc.close()

    def job(self, **kw):
        j = {"db": self.db, "drive": "d", "name": "D", "mount": self.root, "kind": "full",
             "workers": 4, "content_max": None}
        j.update(kw)
        return j

    def test_scan_in_its_own_process(self):
        seen = []
        changes = self.proc.run(self.job(), lambda: False, lambda **i: seen.append(i))
        self.assertGreater(changes, self.count)
        self.assertNotEqual(self.proc.proc.pid, os.getpid())
        self.assertTrue(seen and seen[-1]["phase"] == "names")
        files = [r for r in _names(self.db, "d") if not r[2]]
        self.assertEqual(len(files), self.count)
        # the same process takes the next job; a missing drive is an OSError
        pid = self.proc.proc.pid
        self.proc.run(self.job(kind="scan"), lambda: False, lambda **i: None)
        self.assertEqual(self.proc.proc.pid, pid)
        with self.assertRaises(OSError):
            self.proc.run(self.job(mount=self.root + "-gone"), lambda: False, lambda **i: None)

    def test_stop_and_restart_after_a_crash(self):
        self.proc.start()
        self.proc.busy(10)              # the worker waits before reading: it can't finish first
        with self.assertRaises(crawler.Stopped):
            self.proc.run(self.job(), lambda: True, lambda **i: None)
        old = self.proc.proc.pid
        self.proc.proc.kill()
        self.proc.proc.wait()
        # a dead worker is replaced by a new one on the next job
        self.assertGreater(self.proc.run(self.job(), lambda: False, lambda **i: None), 0)
        self.assertNotEqual(self.proc.proc.pid, old)
        # killed in the middle of a job: reported as a lost worker
        p = self.proc.proc

        def kill_soon(**_i):
            if p.poll() is None:
                p.kill()
        with self.assertRaises(OSError) as cm:
            self.proc.run(self.job(rels=None), lambda: False, kill_soon)
        self.assertIn("worker", str(cm.exception))

    def test_busy_reaches_the_worker(self):
        self.proc.start()
        self.proc.busy(0.6)
        t = time.monotonic()
        self.proc.run(self.job(), lambda: False, lambda **i: None)
        self.assertGreaterEqual(time.monotonic() - t, 0.4)   # waited before reading


try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class ManagerUsesWorkerTest(unittest.TestCase):
    def test_manager_runs_jobs_in_the_worker(self):
        from caracal import index_manager

        class S(dict):
            def value(self, k, d=None):
                return self.get(k, d)
        m = index_manager.IndexManager.__new__(index_manager.IndexManager)
        m.settings = S()
        root = tempfile.mkdtemp()
        _tree(root, dirs=5)
        db = os.path.join(tempfile.mkdtemp(), "i.sqlite")
        job = {"db": db, "drive": "d", "name": "D", "mount": root, "kind": "full",
               "workers": 2, "content_max": None}
        try:
            m._run_crawl(job, lambda: False, lambda **i: None)
            self.assertIsNotNone(m._proc.proc)
        finally:
            m._proc.close()
        # worker can't start: done in this process instead
        m._proc = index_worker.WorkerProcess(start_timeout=1)
        orig = index_worker.command
        index_worker.command = lambda a: ["false"]
        try:
            m._run_crawl(dict(job, kind="scan"), lambda: False, lambda **i: None)
            self.assertIn("worker", m.worker_error)
        finally:
            index_worker.command = orig
            m._proc.close()
        self.assertTrue(threading.active_count() >= 1)


if __name__ == "__main__":
    unittest.main()
