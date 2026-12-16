# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import os
import shutil
import struct
import subprocess
import tempfile
import time
import unittest

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import convert  # noqa: E402
from caracal.explorer import convertui  # noqa: E402

HAVE_FF = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
T = convert.TARGETS


def orient_jpeg(path, orientation=6):
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8) + struct.pack(">H", 1)
    tiff += struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
    body = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    data = open(path, "rb").read()
    with open(path, "wb") as fh:
        fh.write(data[:2] + app1 + data[2:])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.job = convert.Job()

    def picture(self, name="photo.jpg", w=60, h=30):
        img = QImage(w, h, QImage.Format_RGB32)
        img.fill(QColor("orange"))
        p = os.path.join(self.tmp, name)
        self.assertTrue(img.save(p))
        return p

    def media(self, name, args):
        p = os.path.join(self.tmp, name)
        subprocess.run(["ffmpeg", "-v", "error", "-y"] + args + [p], check=True)
        return p


class PlanTests(Base):
    def test_kinds(self):
        self.assertEqual(convert.kind_of("/a/IMG_1.HEIC"), "image")
        self.assertEqual(convert.kind_of("/a/b.flac"), "audio")
        self.assertEqual(convert.kind_of("/a/b.MOV"), "video")
        self.assertIsNone(convert.kind_of("/a/b.txt"))
        self.assertIsNone(convert.kind_of("/a/.hidden"))

    def test_same_format(self):
        self.assertTrue(convert.same_format("a.jpeg", T[("image", "jpg")]))
        self.assertTrue(convert.same_format("a.TIF", T[("image", "tiff")]))
        self.assertTrue(convert.same_format("a.heif", T[("image", "heic")]))
        self.assertFalse(convert.same_format("a.mp4", T[("video", "mp4-hevc")]))
        self.assertTrue(convert.same_format("a.mp4", T[("video", "mp4")]))

    def test_plan_videos_can_become_audio(self):
        todo, skip = convert.plan(["/x/a.mp4", "/x/b.jpg", "/x/c.mp3"], T[("audio", "mp3")])
        self.assertEqual(todo, ["/x/a.mp4"])
        self.assertEqual(len(skip), 2)

    def test_names(self):
        src = self.picture("cat.png")
        self.assertEqual(convert.dest_for(src, T[("image", "jxl")]), os.path.join(self.tmp, "cat.jxl"))
        self.assertEqual(convert.unique(src), os.path.join(self.tmp, "cat (2).png"))
        part = os.path.basename(convert.part_for("/d/cat.jxl"))
        self.assertRegex(part, r"^\.cat\.caracal-part-[0-9a-f]{6}\.jxl$")
        self.assertNotEqual(part, os.path.basename(convert.part_for("/d/cat.jxl")))

    def test_orientation(self):
        p = self.picture()
        self.assertEqual(convert.jpeg_orientation(p), 1)
        orient_jpeg(p, 6)
        self.assertEqual(convert.jpeg_orientation(p), 6)

    def test_tail_check(self):
        p = self.picture()
        self.assertTrue(convert._tail_ok(p, "jpg"))
        data = open(p, "rb").read()
        with open(p, "wb") as fh:
            fh.write(data[:len(data) // 2])
        self.assertFalse(convert._tail_ok(p, "jpg"))
        with self.assertRaises(convert.ConvertError):
            convert.check_image(p, self.job)


class PictureTests(Base):
    def test_jpeg_to_png_keeps_turn_and_dates(self):
        src = self.picture(w=80, h=40)
        orient_jpeg(src, 6)
        os.utime(src, (1_600_000_000, 1_600_000_000))
        res = convert.convert_one(src, T[("image", "png")], convert.Options(), self.job)
        self.assertEqual(res.error, "")
        self.assertTrue(res.verified)
        img = QImage(res.output)
        self.assertEqual((img.width(), img.height()), (40, 80))   # turned upright
        self.assertEqual(int(os.path.getmtime(res.output)), 1_600_000_000)
        self.assertTrue(os.path.exists(src))
        self.assertFalse([n for n in os.listdir(self.tmp) if "caracal-part" in n])

    def test_already_that_format_is_skipped(self):
        src = self.picture()
        res = convert.convert_one(src, T[("image", "jpg")], convert.Options(), self.job)
        self.assertTrue(res.skipped)

    def test_remove_original_after_check(self):
        src = self.picture("pic.png")
        trashed = []
        res = convert.convert_one(src, T[("image", "jpg")], convert.Options(remove_original=True),
                                  self.job, trash=lambda p: (trashed.append(p), os.unlink(p)))
        self.assertEqual(res.error, "")
        self.assertTrue(res.removed)
        self.assertEqual(trashed, [src])
        self.assertEqual(res.output, os.path.join(self.tmp, "pic.jpg"))

    def test_failed_check_keeps_original(self):
        src = self.picture("pic.png", 50, 50)
        real = convert.verify

        def bad(*a, **k):
            raise convert.ConvertError("The new picture is 1×1 but the original is 50×50.")
        convert.verify = bad
        try:
            res = convert.convert_one(src, T[("image", "jpg")],
                                      convert.Options(remove_original=True), self.job,
                                      trash=lambda p: os.unlink(p))
        finally:
            convert.verify = real
        self.assertIn("1×1", res.error)
        self.assertFalse(res.removed)
        self.assertTrue(os.path.exists(src))
        self.assertEqual(os.listdir(self.tmp), ["pic.png"])     # the bad copy is gone

    def test_trash_failure_keeps_original(self):
        src = self.picture("pic.png")

        def no_trash(p):
            raise PermissionError(13, "Permission denied")
        res = convert.convert_one(src, T[("image", "jpg")], convert.Options(remove_original=True),
                                  self.job, trash=no_trash)
        self.assertTrue(res.output)
        self.assertFalse(res.removed)
        self.assertIn("Permission denied", res.kept_reason)
        self.assertTrue(os.path.exists(src))


@unittest.skipUnless(HAVE_FF, "ffmpeg not installed")
class MediaTests(Base):
    def test_audio_and_remove(self):
        src = self.media("tone.wav", ["-f", "lavfi", "-i", "sine=frequency=440:duration=3"])
        target = T[("audio", "flac")]
        res = convert.convert_one(src, target, convert.Options(remove_original=True), self.job,
                                  trash=lambda p: os.unlink(p))
        self.assertEqual(res.error, "")
        self.assertTrue(res.removed)
        self.assertAlmostEqual(convert.media_info(res.output)["duration"], 3.0, delta=0.2)

    def test_video_to_audio_only(self):
        src = self.media("clip.mkv", ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
                                      "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
                                      "-c:v", "ffv1", "-c:a", "flac"])
        res = convert.convert_one(src, T[("audio", "wav")], convert.Options(), self.job)
        self.assertEqual(res.error, "")
        info = convert.media_info(res.output)
        self.assertTrue(info["audio"])
        self.assertFalse(info["video"])

    def test_odd_sized_video_with_cover(self):
        src = self.media("odd.mkv", ["-f", "lavfi", "-i", "testsrc=size=161x121:rate=10:duration=2",
                                     "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
                                     "-c:v", "ffv1", "-c:a", "flac"])
        for key in ("mp4", "webm"):
            if not convert.availability(T[("video", key)])[0]:
                continue
            res = convert.convert_one(src, T[("video", key)], convert.Options(remove_original=False),
                                      self.job)
            self.assertEqual(res.error, "", key)
            info = convert.media_info(res.output)
            self.assertEqual((info["width"], info["height"]), (160, 120))
            self.assertTrue(info["audio"])

    def test_parallel_same_name(self):
        a = self.media("song.wav", ["-f", "lavfi", "-i", "sine=duration=1"])
        b = self.media("song.flac", ["-f", "lavfi", "-i", "sine=duration=1"])
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            outs = list(pool.map(lambda p: convert.convert_one(p, T[("audio", "mp3")],
                                                               convert.Options(), self.job).output,
                                 [a, b]))
        self.assertEqual(len(set(outs)), 2)
        self.assertTrue(all(os.path.exists(o) for o in outs))

    def test_cut_short_video_fails_check(self):
        src = self.media("clip.mkv", ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=4",
                                      "-c:v", "ffv1"])
        out = self.media("short.mkv", ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
                                       "-c:v", "ffv1"])
        with self.assertRaises(convert.ConvertError) as cm:
            convert.verify(src, out, T[("video", "mkv")], self.job)
        self.assertIn("long", str(cm.exception))

    def test_cancel(self):
        self.job.cancel()
        src = self.media("tone.wav", ["-f", "lavfi", "-i", "sine=duration=1"])
        res = convert.convert_one(src, T[("audio", "mp3")], convert.Options(), self.job)
        self.assertEqual(res.error, "Cancelled.")


class Win(QWidget):
    def __init__(self):
        super().__init__()
        self.undo_stack = []
        self.selected = None

    def refresh(self):
        pass

    def select_paths(self, paths):
        self.selected = paths


class UiTests(Base):
    def setUp(self):
        super().setUp()
        QCoreApplication.setOrganizationName("caracal-test-%d" % os.getpid())
        QSettings().clear()

    def test_menu(self):
        paths = [self.picture("a.png"), os.path.join(self.tmp, "notes.txt")]
        m = QMenu()
        convertui.fill(Win(), m, paths)
        sub = m.actions()[0].menu()
        self.assertEqual(m.actions()[0].text(), "Convert to")
        texts = [a.text() for a in sub.actions()]
        self.assertTrue(any(t.startswith("JPEG") for t in texts))
        png = [a for a in sub.actions() if a.text().startswith("PNG")][0]
        self.assertFalse(png.isEnabled())          # it's already a PNG
        self.assertTrue(any(t.startswith("Convert and remove original") for t in texts))
        empty = QMenu()
        convertui.fill(Win(), empty, [os.path.join(self.tmp, "notes.txt")])
        self.assertEqual(empty.actions(), [])

    def test_progress_window(self):
        paths = [self.picture("a%d.png" % i) for i in range(3)]
        win = Win()
        dlg = convertui.ProgressWindow(win, paths, T[("image", "jpg")], convert.Options())
        dlg.begin()
        deadline = time.time() + 30
        while dlg.running and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        self.assertFalse(dlg.running)
        self.assertEqual(len([r for r in dlg.results if r and r.output]), 3)
        self.assertEqual(len(win.undo_stack), 3)
        self.assertIn("Converted 3 of 3", dlg.head.text())
        dlg.close()

    def test_options_dialog(self):
        dlg = convertui.OptionsDialog(None, [self.picture("x.png")])
        self.assertEqual(dlg.target().kind, "image")
        dlg.trash.setChecked(True)
        o = dlg.options()
        self.assertTrue(o.remove_original and o.remove_to_trash)
        dlg.save()
        self.assertEqual(QSettings().value("convert/after"), "trash")


if __name__ == "__main__":
    unittest.main()
