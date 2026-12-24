# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import shutil
import subprocess
import tempfile
import unittest

from caracal.explorer import videorotate


class CommandTest(unittest.TestCase):
    def test_normalize_and_command(self):
        self.assertEqual(videorotate.normalize(-90 - 90), 180)
        self.assertEqual(videorotate.normalize(270), -90)
        cmd = videorotate.command("ffmpeg", "a.mp4", "b.mp4", -90)
        self.assertIn("-display_rotation:v:0", cmd)
        self.assertIn("copy", cmd)                      # lossless: streams copied
        old = videorotate.command("ffmpeg", "a.mp4", "b.mp4", -90, display_rotation=False)
        self.assertIn("rotate=90", old)

    def test_only_videos(self):
        self.assertTrue(videorotate.is_rotatable("/x/clip.MP4"))
        self.assertFalse(videorotate.is_rotatable("/x/song.mp3"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class RealRotateTest(unittest.TestCase):
    def test_rotations_add_up_and_stay_lossless(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "clip.mp4")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=size=160x90:rate=5", "-t", "1", "-pix_fmt", "yuv420p", p],
                       check=True)
        size = os.path.getsize(p)
        videorotate.rotate(p, 90)
        self.assertEqual(videorotate.current_rotation(p), -90)
        videorotate.rotate(p, 90)
        self.assertEqual(abs(videorotate.current_rotation(p)), 180)
        videorotate.rotate(p, 180)
        self.assertEqual(videorotate.current_rotation(p), 0)
        self.assertLess(abs(os.path.getsize(p) - size), 2000)     # not re-encoded
        self.assertEqual(os.listdir(d), ["clip.mp4"])              # no temp file left


class ShortcutIconTest(unittest.TestCase):
    def test_script_and_sync(self):
        from caracal.win import shortcuts
        s = shortcuts.script(("C:\\Windows\\explorer.exe", 0), ["C:\\Users\\a b\\Desktop"])
        self.assertIn("'C:\\Windows\\explorer.exe,0'", s)
        self.assertIn("--edit", s)                      # Notepad's shortcut is left alone
        self.assertIn("'C:\\Users\\a b\\Desktop'", s)

        class S(dict):
            def value(self, k, d=None):
                return self.get(k, d)

            def setValue(self, k, v):
                self[k] = v
        st = S()
        started = []
        orig_os = shortcuts.os.name
        try:
            shortcuts.os.name = "nt"
            shortcuts.icon_location = lambda c, i=None: ("x", 0)
            import threading
            real = threading.Thread
            threading.Thread = lambda target, args, daemon: type(
                "T", (), {"start": lambda self: started.append(args)})()
            try:
                self.assertFalse(shortcuts.sync(st, "caracal"))     # never changed: nothing
                self.assertTrue(shortcuts.sync(st, "explorer"))
                self.assertFalse(shortcuts.sync(st, "explorer"))    # already done
                self.assertTrue(shortcuts.sync(st, "caracal"))      # back to Caracal's own
                self.assertEqual(st["win/shortcut_icon"], "")
            finally:
                threading.Thread = real
        finally:
            shortcuts.os.name = orig_os
            import importlib
            importlib.reload(shortcuts)
        self.assertEqual(len(started), 2)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class ReencodeTest(unittest.TestCase):
    def test_avi_gets_a_turned_mp4_copy(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "old.avi")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=size=160x90:rate=5", "-t", "1", "-c:v", "mpeg4", p], check=True)
        self.assertFalse(videorotate.lossless(p))
        done, errors, copies = videorotate.run_many([p], 90)
        self.assertEqual(errors, [])
        self.assertEqual(copies, [os.path.join(d, "old (turned).mp4")])
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=width,height", "-of", "csv=p=0",
                              copies[0]], capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, "90,160")                 # really turned
        self.assertTrue(os.path.exists(p))              # original kept
        self.assertEqual(videorotate.copy_path(p), os.path.join(d, "old (turned) 2.mp4"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class ProgressCancelTest(unittest.TestCase):
    def _avi(self, secs):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "long.avi")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=size=320x180:rate=25", "-t", str(secs), "-c:v", "mpeg4", p],
                       check=True)
        return d, p

    def test_progress_reported(self):
        d, p = self._avi(4)
        seen = []
        done, errors, copies = videorotate.run_many([p], 90, lambda f, t: seen.append((f, t)))
        self.assertEqual(errors, [])
        fracs = [f for f, _t in seen if f >= 0]
        self.assertTrue(fracs and max(fracs) > 0.5, seen)
        self.assertTrue(any("Turning long.avi" in t for _f, t in seen))

    def test_cancel_removes_half_made_copy(self):
        d, p = self._avi(20)
        calls = {"n": 0}

        def cancelled():
            calls["n"] += 1
            return calls["n"] > 3
        done, errors, copies = videorotate.run_many([p], 90, None, cancelled)
        self.assertEqual((done, copies), ([], []))
        self.assertEqual(sorted(os.listdir(d)), ["long.avi"])     # nothing left behind
