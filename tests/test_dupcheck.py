# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import errno
import importlib.util
import os
import random
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from caracal import dupcheck as dc
from caracal import indexdb, mediaprint

QT = importlib.util.find_spec("PySide6") is not None
FF = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)

    def p(self, *a):
        return os.path.join(self.d, *a)

    def put(self, name, data, mtime=None):
        p = self.p(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        if mtime:
            os.utime(p, (mtime, mtime))
        return p

    def run_check(self, journal=None, index=(), **kw):
        kw.setdefault("roots", [self.d])
        self.c = dc.Check(dc.Options(**kw), index, journal)
        return self.c.run()

    @staticmethod
    def names(groups):
        return sorted(sorted(os.path.basename(f.path) for f in g.files) for g in groups)


class ContentTest(Base):
    def test_levels(self):
        big = os.urandom(600 * 1024)
        self.put("a/x.bin", big)
        self.put("b/renamed.bin", big)
        near = bytearray(big)
        near[100 * 1024] ^= 1                 # between the places "quick" looks at
        self.put("b/near.bin", bytes(near))
        far = bytearray(big)
        far[300 * 1024 + 5] ^= 1              # in the middle sample
        self.put("b/far.bin", bytes(far))
        self.put("s1", b"hello")
        self.put("s2", b"hello")
        self.put(".hidden", b"hello")
        self.put("$RECYCLE.BIN/s3", b"hello")
        q = self.run_check(exact="quick")
        self.assertEqual(self.names(q), [["near.bin", "renamed.bin", "x.bin"], ["s1", "s2"]])
        self.assertEqual([g.kind for g in q], ["quick", "identical"])
        f = self.run_check(exact="full")
        self.assertEqual(self.names(f), [["renamed.bin", "x.bin"], ["s1", "s2"]])
        self.assertEqual({g.kind for g in f}, {"identical"})
        self.assertEqual(f[0].wasted, len(big))
        self.assertEqual(self.names(self.run_check(exact="full", hidden=True, max_size=100)),
                         [[".hidden", "s1", "s2"]])

    def test_long_files_by_segments(self):
        with mock.patch.object(dc, "SEGMENT", 300 * 1024):
            one = os.urandom(2_500_000)
            self.put("1", one)
            self.put("2", one)
            for i, at in enumerate((70_000, 1_000_000, 2_400_000)):
                d = bytearray(one)
                d[at] ^= 1
                self.put("x%d" % i, bytes(d))
                self.put("y%d" % i, bytes(d))
            g = self.run_check(exact="full")
        self.assertEqual(self.names(g), [["1", "2"], ["x0", "y0"], ["x1", "y1"], ["x2", "y2"]])

    def test_names(self):
        for n in ("IMG_1.jpg", "IMG_1 (1).JPEG", "sub/IMG_1 - Copy.jpg", "sub/Copy of IMG_1.jpg",
                  "other.jpg"):
            self.put(n, os.urandom(10))
        self.put("sub/IMG_1 - Copy (2).jpg", b"longer than ten bytes")
        self.assertEqual([len(g.files) for g in self.run_check(exact="name")], [5])
        g = self.run_check(exact="namesize")
        self.assertEqual(max(len(x.files) for x in g), 4)
        for a, b in (("copy.txt", "copy.txt"), ("My copy.txt", "my.txt"), ("(1).txt", "(1).txt"),
                     ("photocopy.txt", "photocopy.txt")):
            self.assertEqual(dc.plain_name(a), b)

    def test_filters(self):
        self.put("a.jpg", b"same", 1000)
        self.put("b.jpg", b"same", 2000)
        self.put("c.jpg", b"same", 3000)
        self.put("d.txt", b"same", 3000)
        self.put("skipme/e.jpg", b"same", 3000)
        g = self.run_check(kinds=["pictures"], skip=[self.p("skipme")])
        self.assertEqual(self.names(g), [["a.jpg", "b.jpg", "c.jpg"]])
        self.assertEqual(self.names(self.run_check(after=1500, subfolders=False)),
                         [["b.jpg", "c.jpg", "d.txt"]])

    def test_hard_links_and_overlap(self):
        a = self.put("a", b"x" * 1000)
        os.link(a, self.p("b"))
        self.assertEqual(self.run_check(), [])
        self.assertEqual(self.c.linked, 1)
        self.put("sub/c", b"x" * 1000)
        g = self.run_check(roots=[self.p("sub"), self.d, self.d + "/"])
        self.assertEqual([len(x.files) for x in g], [2])

    def test_same_share_twice(self):
        self.put("one/f", b"data")
        self.put("two/f", b"data")
        src = {self.p("one"): "//nas/media", self.p("two"): "//nas/media"}
        mounts = [(self.p("one"), "cifs"), (self.p("two"), "cifs"), ("/", "ext4")]
        with mock.patch.object(dc, "mount_sources", lambda: src), \
                mock.patch.object(dc.fsinfo, "mounts", lambda max_age=0: mounts):
            self.assertEqual(self.run_check(roots=[self.p("one"), self.p("two")]), [])
            self.assertEqual(len(self.c.same_share), 1)
            self.assertEqual(self.run_check(), [])      # found inside one folder too

    def test_index_listing_with_stale_rows(self):
        db = self.p("idx.sqlite")
        conn = indexdb.connect(db)
        root = self.p("share")
        indexdb.upsert_drive(conn, "d1", "Share", root)
        did = indexdb.add_dir(conn, "d1", "sub", 0)
        for n, real in (("one", b"same"), ("two", b"same"), ("grown", b"longer"), ("gone", None)):
            if real:
                self.put("share/sub/" + n, real)
            indexdb.add_file(conn, "d1", did, n, False, 4, 0)
        conn.commit()
        conn.close()
        g = self.run_check(roots=[root], index=[(root, db, "d1", root)])
        self.assertEqual(self.names(g), [["one", "two"]])
        self.assertEqual(self.c.error_count, 2)


class ResumeTest(Base):
    def test_journal_resumes_and_disappears(self):
        folder = self.p("journal")
        for i in range(20):
            self.put("data/%d" % i, os.urandom(1) * (400 * 1024))
            shutil.copy(self.p("data/%d" % i), self.p("data/%d copy" % i))
        o = dc.Options(roots=[self.p("data")], exact="full", speed="gentle")
        j = dc.Journal.create(o, folder)
        self.assertEqual(os.stat(j.path).st_mode & 0o777, 0o600)
        c = dc.Check(o, journal=j)
        looks = []
        real = c._look_now

        def look(f, stage):
            looks.append(1)
            if len(looks) == 50:
                c.stop()
            return real(f, stage)
        c._look_now = look
        with self.assertRaises(dc.Stopped):
            c.run()
        j.close(delete=False)
        with open(j.path, "a") as fh:
            fh.write('["head","/cut of')                # a crash in the middle of a line
        (path, opts, started), = dc.leftovers(folder)
        self.assertEqual(opts, o)
        self.assertGreater(started, 0)
        j2, opts, _ = dc.Journal.load(path)
        again = dc.Check(opts, journal=j2)
        n, real2 = [], again._look_now
        again._look_now = lambda f, s: (n.append(1), real2(f, s))[1]
        groups = again.run()
        self.assertEqual(len(groups), len(self.names(groups)))
        self.assertEqual(sum(len(g.files) for g in groups), 40)
        self.assertLess(len(n), 120 - 40)                # 3 looks × 40 files, minus what was done
        j2.close(delete=True)
        self.assertEqual(os.listdir(folder), [])

    def test_waits_for_a_dropped_share(self):
        self.put("a", b"x" * 500_000)
        self.put("b", b"x" * 500_000)
        c = dc.Check(dc.Options(roots=[self.d]))
        real, fails, states = c._look_now, [3], []

        def look(f, stage):
            if fails[0] > 0:
                fails[0] -= 1
                raise OSError(errno.EHOSTDOWN, "Host is down")
            return real(f, stage)
        c._look_now = look
        c._report_fn = lambda d: states.append(d["state"])
        with mock.patch.object(dc.fsinfo, "is_remote", lambda p: True), \
                mock.patch.object(dc, "RETRY_EVERY", 0.01):
            g = c.run()
        self.assertEqual(len(g), 1)
        self.assertIn("waiting", states)
        self.assertEqual(c.error_count, 0)

    def test_pause_and_stop(self):
        for i in range(50):
            self.put(str(i), b"same")
        c = dc.Check(dc.Options(roots=[self.d]))
        c.pause()
        out = []

        def go():
            try:
                c.run()
            except dc.Stopped:
                out.append("stopped")
        t = threading.Thread(target=go)
        t.start()
        t.join(0.3)
        self.assertTrue(t.is_alive())
        c.stop()
        t.join(5)
        self.assertEqual(out, ["stopped"])


class RemoveTest(Base):
    def rm(self, a, b, permanent=True, exact=True, compare=True):
        def f(p):
            st = os.stat(p)
            return dc.File(p, st.st_size, st.st_mtime)
        return dc.remove(f(a), f(b), permanent, exact, compare, lambda p: os.unlink(p), os.unlink)

    def test_removes_only_real_copies(self):
        a, b = self.put("a", b"1" * 9), self.put("b", b"1" * 9)
        c = self.put("c", b"1" * 8 + b"2")
        self.assertIn("different", self.rm(c, a)[1])
        self.assertTrue(os.path.exists(c))
        self.assertEqual(self.rm(b, a), (None, ""))
        self.assertFalse(os.path.exists(b))
        self.assertEqual(self.rm(a, a), (None, dc.SAME))
        os.link(a, b)                                       # a second name: the other one stays
        self.assertEqual(self.rm(b, a), (None, ""))
        self.assertTrue(os.path.exists(a))

    def test_changed_since(self):
        a, b = self.put("a", b"1"), self.put("b", b"1")
        old = dc.File(b, 1, 5)
        keep = dc.File(a, 1, os.stat(a).st_mtime)
        r = dc.remove(old, keep, True, True, False, None, os.unlink)
        self.assertIn("changed", r[1])

    def test_one_file_through_two_mounts(self):
        """Different device numbers, same file: the date test and the rename test both catch it."""
        a = self.put("m1/f", b"data")
        os.symlink(self.p("m1"), self.p("m2"))
        b = self.p("m2/f")
        real = os.stat

        def fake(p, **kw):
            st = real(p, **kw)
            if str(p).startswith(self.p("m2")):
                v = list(st)
                v[1], v[2] = st.st_ino + 1, st.st_dev + 1
                return os.stat_result(v, {"st_atime_ns": st.st_atime_ns, "st_mtime_ns": st.st_mtime_ns})
            return st
        before = real(a).st_mtime_ns
        with mock.patch.object(dc.os, "stat", fake):
            self.assertEqual(self.rm(a, b)[1], dc.SAME)
            self.assertEqual(real(a).st_mtime_ns, before)
            with mock.patch.object(dc.os, "utime", side_effect=OSError):
                self.assertEqual(self.rm(a, b)[1], dc.SAME)
        self.assertEqual(os.listdir(self.p("m1")), ["f"])


@unittest.skipUnless(QT, "PySide6 not installed")
class PictureTest(Base):
    def draw(self, seed, w=1600, h=1000):
        from PySide6.QtGui import QColor, QImage, QPainter
        rnd = random.Random(seed)
        im = QImage(w, h, QImage.Format_RGB32)
        im.fill(QColor(*[rnd.randrange(256) for _ in range(3)]))
        p = QPainter(im)
        for _ in range(25):
            p.setBrush(QColor(*[rnd.randrange(256) for _ in range(3)]))
            p.drawEllipse(rnd.randrange(w), rnd.randrange(h), rnd.randrange(w // 2), rnd.randrange(h // 2))
        p.end()
        return im

    def test_resized_and_recompressed(self):
        from PySide6.QtCore import Qt
        for s in range(12):
            self.draw(s).save(self.p("p%02d.png" % s))
        im = self.draw(3)
        im.scaledToWidth(500, Qt.SmoothTransformation).save(self.p("small3.jpg"), quality=60)
        im.save(self.p("q3.jpg"), quality=40)
        shutil.copy(self.p("p03.png"), self.p("same3.png"))
        from PySide6.QtGui import QImage
        for n in ("black1.png", "black2.png"):        # flat pictures aren't "alike"
            b = QImage(300 + len(n), 300, QImage.Format_RGB32)
            b.fill(0)
            b.setPixel(1, 1, 0xff0000ff if "1" in n else 0xff00ff00)
            b.save(self.p(n))
        for previews in (True, False):
            g = self.run_check(exact="full", similar_pictures=True, previews=previews)
            self.assertEqual(self.names(g), [["p03.png", "q3.jpg", "same3.png", "small3.jpg"]])
            self.assertEqual(g[0].kind, "picture")
            self.assertEqual(g[0].best().info["width"], 1600)
            self.assertIn("Identical to", " ".join(g[0].notes.values()))

    def test_many_pictures_find_the_same_pairs(self):
        rnd = random.Random(1)
        files, prints = [], {}
        for i in range(3600):
            f = dc.File("/%d" % i, 1, 1)
            files.append(f)
            h = rnd.getrandbits(128)
            if i % 9 == 1:
                h = prints["/%d" % (i - 1)][0]
                for _ in range(i // 9 % 22):
                    h ^= 1 << rnd.randrange(128)
            prints[f.path] = (h, bytes(48))
        c = dc.Check(dc.Options())
        for limit in (5, 10, 20):
            got = {tuple(sorted((a.path, b.path))) for a, b in c._near(files, prints, limit)}
            want = {tuple(sorted(("/%d" % (i - 1), "/%d" % i))) for i in range(1, 3600, 9)
                    if (prints["/%d" % i][0] ^ prints["/%d" % (i - 1)][0]).bit_count() <= limit}
            self.assertEqual(got, want)

    def test_exif_preview(self):
        """A photo's own preview (with black bars, and turned by its EXIF flag) gives about the
        same fingerprint as the photo."""
        import struct
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage, QPainter

        def jpg(im):
            ba = QByteArray()
            b = QBuffer(ba)
            b.open(QIODevice.WriteOnly)
            im.save(b, "JPG", 90)
            return bytes(ba)
        im = self.draw(5, 1500, 1000)
        small = im.scaled(160, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        thumb = QImage(160, 120, QImage.Format_RGB32)
        thumb.fill(0)
        p = QPainter(thumb)
        p.drawImage(0, (120 - small.height()) // 2, small)
        p.end()
        t = jpg(thumb)
        tiff = b"II*\0" + struct.pack("<I", 8)
        tiff += struct.pack("<H", 1) + struct.pack("<HHIHH", 0x0112, 3, 1, 6, 0) + struct.pack("<I", 26)
        tiff += struct.pack("<H", 2) + struct.pack("<HHII", 0x0201, 4, 1, 56) + \
            struct.pack("<HHII", 0x0202, 4, 1, len(t)) + struct.pack("<I", 0)
        tiff += t
        app1 = b"Exif\0\0" + tiff
        body = jpg(im)
        data = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + body[2:]
        pre = mediaprint.picture_preview(data[:dc.PREVIEW])
        self.assertIsNotNone(pre)
        full = mediaprint.decode("x.jpg", data)
        self.assertEqual(pre[2:], (1000, 1500))
        self.assertEqual(full[1:], (1000, 1500))
        bits, _cols = mediaprint.bits_of(full[0])
        self.assertLess((bits ^ pre[0]).bit_count(), 14)


@unittest.skipUnless(QT and FF, "needs ffmpeg")
class MediaTest(Base):
    def ff(self, *args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], check=True)

    def test_videos_and_songs(self):
        src = "testsrc2=size=640x360:rate=12:duration=8"
        self.ff("-f", "lavfi", "-i", src, self.p("a.mp4"))
        self.ff("-f", "lavfi", "-i", src, "-vf", "scale=320:180", "-b:v", "150k", self.p("b.mkv"))
        self.ff("-f", "lavfi", "-i", "mandelbrot=size=320x180:rate=12", "-t", "8", self.p("c.mp4"))
        for name, seed in (("t1", 1), ("t2", 2)):
            # a made-up tune: each half second another chord
            rnd = random.Random(seed)
            notes = [rnd.choice((220, 262, 294, 330, 392, 440, 523, 587)) for _ in range(60)]
            expr = "+".join("between(t,%g,%g)*sin(2*PI*%d*t)*0.5" % (i / 2, i / 2 + .5, n)
                            for i, n in enumerate(notes))
            self.ff("-f", "lavfi", "-i", "aevalsrc='%s':d=30:s=22050" % expr,
                    "-metadata", "title=Song %s (feat. X)" % "AB"[seed - 1],
                    "-metadata", "artist=The Band", self.p(name + ".flac"))
        self.ff("-i", self.p("t1.flac"), "-metadata", "title=song a", "-b:a", "96k", self.p("t1.mp3"))
        self.ff("-i", self.p("t1.flac"), "-map_metadata", "-1", "-b:a", "64k", self.p("untagged.ogg"))
        g = self.run_check(exact="", similar_videos=True, same_song=True)
        self.assertEqual(self.names(g), [["a.mp4", "b.mkv"], ["t1.flac", "t1.mp3"]])
        by = {x.kind: x for x in g}
        self.assertTrue(by["video"].best().path.endswith("a.mp4"))
        self.assertTrue(by["song"].best().path.endswith(".flac"))
        if mediaprint.sound_tool():
            g = self.run_check(exact="", same_song=True, same_sound=True)
            self.assertEqual(self.names(g), [["t1.flac", "t1.mp3", "untagged.ogg"]])

    def test_song_key(self):
        k = mediaprint.song_key
        self.assertEqual(k({"artist": "Beyoncé", "title": "Halo (feat. X)"}),
                         k({"artist": "beyonce", "title": "HALO"}))
        self.assertNotEqual(k({"artist": "a", "title": "x (live)"}), k({"artist": "a", "title": "x"}))
        self.assertIsNone(k({"artist": "a", "title": "Track 01"}))


if __name__ == "__main__":
    unittest.main()
