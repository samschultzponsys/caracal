# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest

from caracal.explorer import batchrename as br

try:                                 # fileops needs Qt; CI runners may not have it
    from caracal.explorer import fileops
except ImportError:
    fileops = None


class BatchRenameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _files(self, *names):
        for n in names:
            open(os.path.join(self.d, n), "w").close()
        return [os.path.join(self.d, n) for n in names]

    def test_find_replace_keeps_extension(self):
        self.assertEqual(br.new_name("IMG_001.JPG", 0, {"mode": "find", "find": "img_",
                                                        "replace": "Beach "}), "Beach 001.JPG")
        self.assertEqual(br.new_name("a.txt.txt", 0, {"mode": "find", "find": "txt",
                                                      "replace": "md"}), "a.md.txt")
        self.assertEqual(br.new_name("a b", 0, {"mode": "find", "find": "(a) (b)", "regex": True,
                                                "replace": r"\2-\1"}), "b-a")
        # plain replace text is literal, backslashes included
        self.assertEqual(br.new_name("x", 0, {"mode": "find", "find": "x", "replace": r"\1"}), r"\1")

    def test_pattern_and_case(self):
        o = {"mode": "pattern", "pattern": "Trip ###", "start": 1, "step": 1}
        self.assertEqual([br.new_name("p.jpg", i, o) for i in range(2)], ["Trip 001.jpg", "Trip 002.jpg"])
        self.assertEqual(br.new_name("x.png", 0, {"mode": "pattern", "pattern": "{name}-#",
                                                  "start": 5}), "x-5.png")
        self.assertEqual(br.new_name("my FILE name.TXT", 0, {"mode": "case", "case": "title",
                                                             "case_ext": True}), "My File Name.txt")

    def test_clashes_flagged(self):
        paths = self._files("a.txt", "b.txt")
        self._files("keep.txt")
        rows = br.plan(paths, {"mode": "pattern", "pattern": "same"})
        self.assertTrue(rows[1][2])
        rows = br.plan(paths[:1], {"mode": "pattern", "pattern": "keep"})
        self.assertIn("already here", rows[0][2])
        rows = br.plan(paths[:1], {"mode": "find", "find": "a", "replace": "x/y"})
        self.assertTrue(rows[0][2])

    def test_shift_and_undo(self):
        paths = self._files("1.txt", "2.txt", "3.txt")
        rows = br.plan(paths, {"mode": "pattern", "pattern": "#", "start": 2})
        self.assertFalse(any(r[2] for r in rows))      # 1→2, 2→3 is fine: 2 and 3 move too
        done, errors = br.apply(rows)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(os.listdir(self.d)), ["2.txt", "3.txt", "4.txt"])
        if fileops is None:
            errors = br.apply([(new, os.path.basename(old), "") for old, new in done])[1]
        else:
            errors = fileops.undo({"kind": "rename_many", "pairs": done})
        self.assertEqual(errors, [])
        self.assertEqual(sorted(os.listdir(self.d)), ["1.txt", "2.txt", "3.txt"])

    def test_photo_date(self):
        import time as _t
        paths = self._files("a.jpg", "b.jpg", "c.jpg", "d.txt")
        when = _t.mktime((2024, 5, 31, 14, 22, 10, 0, 0, -1))
        taken = {paths[0]: when, paths[1]: when, paths[2]: when + 60}
        rows = br.plan(paths, {"mode": "photo", "photo_format": "%Y-%m-%d %H.%M.%S",
                               "fallback_mtime": False, "taken_of": taken.get})
        self.assertEqual([r[1] for r in rows[:3]], ["2024-05-31 14.22.10.jpg",
                                                     "2024-05-31 14.22.10 (2).jpg",
                                                     "2024-05-31 14.23.10.jpg"])
        self.assertTrue(rows[3][2])                      # no date: flagged, not renamed
        rows = br.plan(paths[:1], {"mode": "photo", "photo_format": "IMG_%Y%m%d_%H%M%S",
                                   "photo_keep_name": True, "taken_of": taken.get})
        self.assertEqual(rows[0][1], "IMG_20240531_142210 a.jpg")
        rows = br.plan(paths[:1], {"mode": "pattern", "pattern": "{taken} {time} #",
                                   "taken_of": taken.get})
        self.assertEqual(rows[0][1], "2024-05-31 142210 1.jpg")

    def test_exif_date_from_jpeg(self):
        import struct
        from caracal.explorer import metadata
        # minimal JPEG: SOI + APP1 Exif with IFD0 → ExifIFD → DateTimeOriginal
        date = b"2023:12:24 18:30:00\0"
        ifd0 = struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0)
        exif_ifd = struct.pack("<H", 1) + struct.pack("<HHII", 0x9003, 2, len(date), 44) + \
            struct.pack("<I", 0)
        tiff = b"II*\0" + struct.pack("<I", 8) + ifd0 + exif_ifd + date
        app1 = b"Exif\0\0" + tiff
        jpg = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xd9"
        p = os.path.join(self.d, "x.jpg")
        open(p, "wb").write(jpg)
        t = metadata.taken_time(p)
        self.assertIsNotNone(t)
        import time as _t
        self.assertEqual(_t.strftime("%Y-%m-%d %H:%M", _t.localtime(t)), "2023-12-24 18:30")


if __name__ == "__main__":
    unittest.main()
