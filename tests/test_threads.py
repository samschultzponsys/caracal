# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""caracal.threads: ordered results, errors in order, no concurrent.futures."""
import threading
import time
import unittest

from caracal import threads


class ThreadsTest(unittest.TestCase):
    def test_order_and_parallel(self):
        names = set()

        def fn(n):
            names.add(threading.current_thread().name)
            time.sleep(0.01 * (5 - n % 5))
            return n * n
        self.assertEqual(threads.map_threads(fn, range(20), 4), [n * n for n in range(20)])
        self.assertGreater(len(names), 1)
        self.assertEqual(threads.map_threads(fn, []), [])

    def test_error_raised_at_its_place(self):
        def fn(n):
            if n == 3:
                raise OSError("boom")
            return n
        with threads.Lister(fn, list(range(6)), 3) as lister:
            self.assertEqual([lister.result(i) for i in range(3)], [0, 1, 2])
            with self.assertRaises(OSError):
                lister.result(3)
            self.assertEqual(lister.result(4), 4)

    def test_worker_started_from_a_thread(self):
        out = []
        t = threading.Thread(target=lambda: out.append(threads.map_threads(abs, [-1, -2])))
        t.start()
        t.join()
        self.assertEqual(out, [[1, 2]])


class GiveWayTest(unittest.TestCase):
    def setUp(self):
        threads._busy_until = 0.0         # a GUI test may have just opened a folder

    def tearDown(self):
        threads._busy_until = 0.0
        threads.yield_to_user = True

    def test_background_waits_while_a_folder_opens(self):
        self.assertLess(threads.wait_while_busy(), 0.05)          # nothing opening
        threads.user_busy(0.3)
        self.assertGreaterEqual(threads.wait_while_busy(), 0.25)
        threads.user_busy(5)
        self.assertLess(threads.wait_while_busy(limit=0.2), 0.5)   # never stuck for long
        threads.yield_to_user = False                              # setting off
        self.assertLess(threads.wait_while_busy(), 0.05)

    def test_stop_while_waiting(self):
        threads.user_busy(5)

        def check():
            raise InterruptedError
        with self.assertRaises(InterruptedError):
            threads.wait_while_busy(check)

    def test_crawler_gives_way(self):
        import os
        import tempfile
        from caracal import crawler, indexdb
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "a"))
        db = os.path.join(tempfile.mkdtemp(), "i.sqlite")
        c = crawler.Crawler(db, "d1", "D", root)
        c.conn = indexdb.connect(db)
        threads.user_busy(0.3)
        t = time.monotonic()
        c.sync_dir("", True)
        self.assertGreaterEqual(time.monotonic() - t, 0.25)


if __name__ == "__main__":
    unittest.main()
