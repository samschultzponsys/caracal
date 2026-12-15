# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest

from caracal.explorer import compare


class CompareTest(unittest.TestCase):
    def test_compare(self):
        with tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as right:
            def put(folder, name, data, mtime):
                p = os.path.join(folder, name)
                with open(p, "w") as fh:
                    fh.write(data)
                os.utime(p, (mtime, mtime))
            put(left, "only.txt", "a", 1000)
            put(right, "theirs.txt", "a", 1000)
            put(left, "new.txt", "a", 5000)
            put(right, "new.txt", "a", 1000)
            put(left, "size.txt", "aa", 1000)
            put(right, "size.txt", "a", 1000)
            put(left, "same.txt", "a", 1000)
            put(right, "same.txt", "a", 1001)
            res = compare.compare(left, right)
            self.assertEqual(res["only_left"], ["only.txt"])
            self.assertEqual(res["only_right"], ["theirs.txt"])
            self.assertEqual(res["newer_left"], ["new.txt"])
            self.assertEqual(res["differ"], ["size.txt"])
            self.assertEqual(res["same"], ["same.txt"])
            self.assertEqual(compare.marks(res, "right")["new.txt"], "older")


if __name__ == "__main__":
    unittest.main()
