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
from unittest import mock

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
        self.assertTrue(any(t.startswith("Convert and keep original") for t in texts))
        self.assertIn("Originals go to the Trash", texts)     # removing is the default
        QSettings().setValue("convert/default_after", "keep")
        m2 = QMenu()
        convertui.fill(Win(), m2, paths)
        texts2 = [a.text() for a in m2.actions()[0].menu().actions()]
        self.assertTrue(any(t.startswith("Convert and remove original") for t in texts2))
        self.assertNotIn("Originals go to the Trash", texts2)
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
        # it deletes itself on close: let that happen now, while its parent is alive.
        # Leaving the delete queued while `win` was garbage-collected crashed a later
        # test (Qt freed the dialog twice) — the "flaky" segfault in test_explorer_model.
        dlg.close()
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_default_removes_to_trash_without_asking(self):
        from unittest import mock
        self.assertEqual(convertui.default_after(), "trash")
        o = convertui.load_options(True)
        self.assertTrue(o.remove_original and o.remove_to_trash)
        with mock.patch.object(convertui, "_confirm_remove") as ask, \
                mock.patch.object(convertui, "ProgressWindow") as pw:
            convertui.start(Win(), [self.picture("y.png")], T[("image", "jpg")], True)
            ask.assert_not_called()                  # Trash can be undone
            self.assertTrue(pw.call_args[0][3].remove_original)
            QSettings().setValue("convert/default_after", "delete")
            ask.return_value = False
            convertui.start(Win(), [self.picture("z.png")], T[("image", "jpg")], True)
            ask.assert_called_once()                 # deleting for good still asks

    def test_options_dialog(self):
        dlg = convertui.OptionsDialog(None, [self.picture("x.png")])
        self.assertTrue(dlg.trash.isChecked())       # Preferences' default
        self.assertEqual(dlg.target().kind, "image")
        dlg.trash.setChecked(True)
        o = dlg.options()
        self.assertTrue(o.remove_original and o.remove_to_trash)
        dlg.save()
        self.assertEqual(QSettings().value("convert/after"), "trash")


if __name__ == "__main__":
    unittest.main()


HAVE_POPPLER = bool(shutil.which("pdftoppm") and shutil.which("pdfinfo") and shutil.which("pdfunite"))
HAVE_LO = bool(convert.which("soffice"))


class MoreTests(Base):
    def test_resize_and_strip(self):
        src = self.picture("big.jpg", 400, 200)
        res = convert.convert_one(src, T[("image", "png")],
                                  convert.Options(max_edge=100, strip=True), self.job)
        self.assertEqual(res.error, "")
        self.assertTrue(res.verified)
        self.assertEqual(convert.image_size(res.output, self.job), (100, 50))

    def test_share_copy_never_removes(self):
        src = self.picture("big.jpg", 3000, 1000)
        res = convert.convert_one(src, T[("image", "jpg-share")],
                                  convert.Options(remove_original=True), self.job,
                                  trash=lambda p: os.unlink(p))
        self.assertEqual(res.error, "")
        self.assertFalse(res.removed)
        self.assertTrue(os.path.exists(src))
        self.assertEqual(os.path.basename(res.output), "big (small).jpg")
        self.assertEqual(convert.image_size(res.output, self.job), (1920, 640))

    def test_fitted(self):
        self.assertEqual(convert.fitted((4000, 3000), 1920), (1920, 1440))
        self.assertEqual(convert.fitted((800, 600), 1920), (800, 600))
        self.assertEqual(convert.fitted((800, 600), 0), (800, 600))

    def test_new_kinds(self):
        self.assertEqual(convert.kind_of("a.PDF"), "pdf")
        self.assertEqual(convert.kind_of("a.docx"), "document")
        self.assertEqual(convert.kind_of("a.xlsx"), "spreadsheet")
        self.assertEqual(convert.kind_of("a.pptx"), "presentation")
        self.assertTrue(convert.same_format("a.odt", T[("document", "odt")]))
        self.assertEqual(os.path.basename(convert.dest_for("/d/a.mov", T[("video", "nosound")])),
                         "a (no sound).mov")
        self.assertEqual(os.path.basename(convert.dest_for("/d/a.pdf", T[("pdf", "split")])),
                         "a (pages)")


@unittest.skipUnless(HAVE_FF, "ffmpeg not installed")
class MoreMediaTests(Base):
    def clip(self, size="320x240"):
        return self.media("clip.mkv", ["-f", "lavfi", "-i", "testsrc=size=%s:rate=10:duration=2" % size,
                                       "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
                                       "-c:v", "ffv1", "-c:a", "flac"])

    def test_no_sound(self):
        res = convert.convert_one(self.clip(), T[("video", "nosound")], convert.Options(), self.job)
        self.assertEqual(res.error, "")
        info = convert.media_info(res.output)
        self.assertTrue(info["video"])
        self.assertFalse(info["audio"])

    def test_frame(self):
        res = convert.convert_one(self.clip(), T[("video", "frame")], convert.Options(), self.job)
        self.assertEqual(res.error, "")
        self.assertEqual(convert.image_size(res.output, self.job), (320, 240))

    def test_smaller_video_and_even_volume(self):
        if not convert.availability(T[("video", "webm")])[0]:
            self.skipTest("no VP9")
        res = convert.convert_one(self.clip("640x480"), T[("video", "webm")],
                                  convert.Options(max_height=240, normalize=True), self.job)
        self.assertEqual(res.error, "")
        info = convert.media_info(res.output)
        self.assertEqual((info["width"], info["height"]), (320, 240))
        self.assertTrue(info["audio"])


@unittest.skipUnless(HAVE_POPPLER, "poppler-utils not installed")
class PdfTests(Base):
    def pdf(self, name="doc.pdf", pages=2):
        out = os.path.join(self.tmp, name)
        res = convert.combine_pdf([self.picture("p%d.png" % i, 50, 70) for i in range(pages)],
                                  out, self.job)
        self.assertEqual(res.error, "")
        return res.output

    def test_combine_counts_pages(self):
        a = self.pdf("a.pdf", 2)
        self.assertEqual(convert.pdf_pages(a), 2)
        res = convert.combine_pdf([a, self.picture("x.jpg"), a], os.path.join(self.tmp, "all.pdf"),
                                  self.job, page="a4")
        self.assertEqual(res.error, "")
        self.assertTrue(res.verified)
        self.assertEqual(convert.pdf_pages(res.output), 5)

    def test_pages_and_split(self):
        src = self.pdf(pages=3)
        for key, ext in (("pages-png", ".png"), ("split", ".pdf")):
            res = convert.convert_one(src, T[("pdf", key)], convert.Options(), self.job)
            self.assertEqual(res.error, "", key)
            files = sorted(os.listdir(res.output))
            self.assertEqual(len(files), 3)
            self.assertTrue(all(f.endswith(ext) for f in files))

    def test_cut_short_pdf(self):
        src = self.pdf()
        data = open(src, "rb").read()
        with open(src, "wb") as fh:
            fh.write(data[:len(data) // 2])
        with self.assertRaises(convert.ConvertError):
            convert.check_pdf(src)


@unittest.skipUnless(HAVE_LO, "LibreOffice not installed")
class OfficeTests(Base):
    def test_rtf_to_docx_and_pdf(self):
        src = os.path.join(self.tmp, "letter.rtf")
        with open(src, "w") as fh:
            fh.write(r"{\rtf1\ansi Hello from Caracal.\par}")
        for key in ("docx", "pdf"):
            res = convert.convert_one(src, T[("document", key)], convert.Options(), self.job)
            self.assertEqual(res.error, "", key)
            self.assertTrue(res.verified, key)
        self.job.close()


FAKE_WORDCRAFT = r'''#!/usr/bin/env python3
# A stand-in for wordcraft-cli: `convert IN OUT [--strict]` and `text IN`.
import os, sys, zipfile
drop = os.environ.get("FAKE_WC_DROP") == "1"
def words(path):
    if path.endswith(".docx"):
        with zipfile.ZipFile(path) as z:
            import re
            return " ".join(re.sub(r"<[^>]+>", " ", z.read("word/document.xml").decode()).split())
    return open(path, encoding="utf-8").read()
cmd = sys.argv[1]
if cmd == "text":
    print(words(sys.argv[2])); sys.exit(0)
if cmd == "convert":
    src, out = sys.argv[2], sys.argv[3]
    text = words(src)
    if drop:
        text = " ".join(text.split()[: len(text.split()) // 2])
    if out.endswith(".docx"):
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/document.xml", "<w:document><w:body><w:p><w:t>%s</w:t></w:p></w:body></w:document>" % text)
    else:
        open(out, "w", encoding="utf-8").write(text)
    sys.exit(0)
sys.exit(1)
'''


class CraftTests(Base):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        exe = os.path.join(self.bin, "wordcraft-cli")
        with open(exe, "w") as fh:
            fh.write(FAKE_WORDCRAFT)
        os.chmod(exe, 0o755)
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = self.bin + os.pathsep + self.old_path
        convert.craft.cache_clear()
        self.addCleanup(self._restore)

    def _restore(self):
        os.environ["PATH"] = self.old_path
        os.environ.pop("FAKE_WC_DROP", None)
        convert.craft.cache_clear()

    def note(self):
        p = os.path.join(self.tmp, "notes.md")
        with open(p, "w") as fh:
            fh.write("# Shopping\n\nApples pears and seven loaves of bread for the picnic on Sunday\n")
        return p

    def test_found_and_used_first(self):
        self.assertEqual(convert.craft("wordcraft")[0], os.path.join(self.bin, "wordcraft-cli"))
        self.assertEqual(convert.engines_for("md", T[("document", "docx")])[0], "craft")
        self.assertTrue(convert.availability(T[("document", "md")])[0])
        res = convert.convert_one(self.note(), T[("document", "docx")],
                                  convert.Options(remove_original=True), self.job,
                                  trash=lambda p: os.unlink(p))
        self.assertEqual(res.error, "")
        self.assertIn("made with WordCraft", res.notes)
        self.assertTrue(res.removed)

    def test_lost_words_keep_the_original(self):
        os.environ["FAKE_WC_DROP"] = "1"
        src = self.note()
        res = convert.convert_one(src, T[("document", "docx")],
                                  convert.Options(remove_original=True), self.job,
                                  trash=lambda p: os.unlink(p))
        self.assertIn("missing", res.error)
        self.assertFalse(res.removed)
        self.assertTrue(os.path.exists(src))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["bin", "notes.md"])

    def test_compare_text(self):
        self.assertEqual(convert.compare_text("a b c", "c b a x")[0], 0.0)
        self.assertAlmostEqual(convert.compare_text("a b c d", "a b")[0], 0.5)
        self.assertEqual(convert.compare_text("total 12 34", "total", numbers=False)[0], 0.0)


@unittest.skipUnless(shutil.which("pandoc"), "pandoc not installed")
class PandocTests(Base):
    def test_markdown_to_docx_with_word_check(self):
        src = os.path.join(self.tmp, "trip.md")
        with open(src, "w") as fh:
            fh.write("# Trip\n\nWe drove to **Lake Tahoe** on Friday and swam twice.\n")
        self.assertIn("pandoc", convert.engines_for("md", T[("document", "docx")]))
        res = convert.convert_one(src, T[("document", "docx")],
                                  convert.Options(remove_original=True, office_tool="pandoc"),
                                  self.job, trash=lambda p: os.unlink(p))
        self.assertEqual(res.error, "")
        self.assertIn("made with Pandoc", res.notes)
        self.assertTrue(res.removed)
        self.assertIn("Tahoe", convert.document_text(res.output))


class EngineOrderTests(unittest.TestCase):
    def test_order(self):
        real = convert._engine_ok
        convert._engine_ok = lambda e, s, o, k: True
        try:
            self.assertEqual(convert.engines_for("epub", T[("ebook", "azw3")])[:2], ["craft", "calibre"])
            self.assertEqual(convert.engines_for("md", T[("document", "docx")])[:2], ["craft", "pandoc"])
            self.assertEqual(convert.engines_for("doc", T[("document", "docx")])[:2],
                             ["craft", "libreoffice"])
            self.assertEqual(convert.engines_for("doc", T[("document", "docx")], "pandoc")[0], "pandoc")
        finally:
            convert._engine_ok = real

    def test_zip_text_skips_settings(self):
        import zipfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        p = os.path.join(tmp, "a.xlsx")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("xl/sharedStrings.xml", "<sst><si><t>Apples</t></si></sst>")
            z.writestr("xl/worksheets/sheet1.xml", '<ws><c><v>0</v></c><headerFooter>'
                       '<oddHeader>&amp;C&amp;"Times New Roman,Regular"</oddHeader></headerFooter></ws>')
        self.assertEqual(convert.document_text(p).split(), ["Apples"])


class NeedsTests(unittest.TestCase):
    """What Caracal offers to install when a conversion can't run."""

    def setUp(self):
        convert.forget_tools()
        self.addCleanup(convert.forget_tools)

    def nothing(self, fedora=True):
        return [mock.patch.object(convert, "which", lambda t: None),
                mock.patch.object(convert, "craft", lambda n: None),
                mock.patch.object(convert, "_fedora", lambda: fedora),
                mock.patch("caracal.deps.is_fedora_like", lambda: fedora)]

    def needs(self, kind, key, srcs, fedora=True):
        t = next(t for t in convert.ALL_TARGETS if t.kind == kind and t.key == key)
        ps = self.nothing(fedora)
        for p in ps:
            p.start()
        try:
            return convert.needs(t, srcs)
        finally:
            for p in ps:
                p.stop()

    def test_media(self):
        self.assertEqual(self.needs("video", "mp4", ["/x/a.mov"]), ["ffmpeg"])
        self.assertEqual(self.needs("audio", "mp3", ["/x/a.flac"]), ["ffmpeg"])

    def test_documents_take_the_smallest_tool(self):
        self.assertEqual(self.needs("document", "docx", ["/x/a.md"]), ["pandoc"])
        self.assertEqual(self.needs("ebook", "azw3", ["/x/a.epub"]), ["calibre"])
        self.assertEqual(self.needs("spreadsheet", "xlsx", ["/x/a.ods"]), ["libreoffice-calc"])

    def test_heic_on_fedora_needs_rpm_fusion(self):
        self.assertEqual(self.needs("image", "heic", ["/x/a.png"], fedora=True), [])
        self.assertEqual(self.needs("image", "heic", ["/x/a.png"], fedora=False), ["heif"])
