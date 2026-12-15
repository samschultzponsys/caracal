# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Copies survive a dropped network connection, can be paused, and "replace if newer"."""
import builtins
import errno
import os
import tempfile
import time
import unittest
import unittest.mock

import importlib.util

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

from PySide6.QtCore import Qt

from caracal.explorer import fileops

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


class FlakyReader:
    """Wraps a file; read() raises a network error once, after `after` reads."""

    def __init__(self, fh, state):
        self.fh, self.state = fh, state

    def read(self, n=-1):
        self.state["reads"] += 1
        if self.state["reads"] == self.state["after"] and not self.state["failed"]:
            self.state["failed"] = True
            raise OSError(errno.EHOSTDOWN, "Host is down")
        return self.fh.read(n)

    def __getattr__(self, k):
        return getattr(self.fh, k)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fh.close()


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, "big.bin")
        self.data = os.urandom(5 * 1024 + 123)
        with open(self.src, "wb") as fh:
            fh.write(self.data)
        self.dest = os.path.join(self.tmp.name, "out")
        os.makedirs(self.dest)

    def _run(self, op, state=None):
        result, progress = {}, []
        op.done.connect(lambda r: result.update(r), Qt.DirectConnection)
        op.progress.connect(lambda p: progress.append(dict(p)), Qt.DirectConnection)
        real_open = builtins.open
        src = self.src

        def fake_open(path, mode="r", *a, **k):
            fh = real_open(path, mode, *a, **k)
            if state is not None and path == src and "r" in mode and "+" not in mode:
                return FlakyReader(fh, state)
            return fh

        with unittest.mock.patch.object(fileops, "CHUNK", 1024), \
                unittest.mock.patch.object(fileops, "RETRY_EVERY", 0.05), \
                unittest.mock.patch.object(fileops, "_reachable", lambda p: True), \
                unittest.mock.patch("builtins.open", fake_open):
            op.start()
            op.thread.join(10)
        return result, progress

    def test_resumes_after_network_error(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.resume = True
        state = {"reads": 0, "after": 3, "failed": False}
        r, progress = self._run(op, state)
        self.assertEqual(r["errors"], [])
        self.assertTrue(state["failed"])
        with open(os.path.join(self.dest, "big.bin"), "rb") as fh:
            self.assertEqual(fh.read(), self.data)
        self.assertIn("waiting", [p.get("state") for p in progress])
        self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin.caracal-part")))
        self.assertEqual(op.done_bytes, len(self.data))

    def test_resume_off_reports_error(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.resume = False
        r, _ = self._run(op, {"reads": 0, "after": 3, "failed": False})
        self.assertEqual(len(r["errors"]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin.caracal-part")))

    def test_pause_and_resume(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.pause(True)
        self.assertTrue(op.paused)
        with unittest.mock.patch.object(fileops, "CHUNK", 1024):
            op.start()
            time.sleep(0.4)
            self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin")))
            self.assertEqual(op.state, "paused")
            op.pause(False)
            op.thread.join(10)
        with open(os.path.join(self.dest, "big.bin"), "rb") as fh:
            self.assertEqual(fh.read(), self.data)

    def test_cancel_while_paused(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.pause(True)
        result = {}
        op.done.connect(lambda r: result.update(r), Qt.DirectConnection)
        op.start()
        time.sleep(0.2)
        op.cancel()
        op.thread.join(5)
        self.assertFalse(op.thread.is_alive())
        self.assertTrue(result.get("cancelled"))

    def test_replace_if_newer(self):
        old = os.path.join(self.dest, "big.bin")
        with open(old, "wb") as fh:
            fh.write(b"old")
        os.utime(old, (time.time() + 1000, time.time() + 1000))   # destination is newer
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.conflict.connect(lambda info: op.answer(fileops.NEWER, True), Qt.DirectConnection)
        self._run(op)
        self.assertEqual(open(old, "rb").read(), b"old")
        os.utime(old, (time.time() - 1000, time.time() - 1000))   # now it's older
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.conflict.connect(lambda info: op.answer(fileops.NEWER, True), Qt.DirectConnection)
        self._run(op)
        self.assertEqual(open(old, "rb").read(), self.data)


class VerifyTest(ResumeTest):
    def test_verified_copy(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.verify = True
        r, progress = self._run(op)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["verified"], 1)
        self.assertIn("verifying", [p.get("state") for p in progress])

    def test_mismatch_is_removed_and_reported(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.verify = True
        with unittest.mock.patch.object(fileops, "_file_digest", return_value=b"nope"):
            r, _ = self._run(op)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("didn't match", r["errors"][0])
        self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.dest, "big.bin.caracal-part")))

    def test_verify_after_resume(self):
        op = fileops.FileOperation("copy", [self.src], self.dest)
        op.verify = op.resume = True
        r, _ = self._run(op, {"reads": 0, "after": 3, "failed": False})
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["verified"], 1)


class ThrottleTest(unittest.TestCase):
    def test_rate_is_respected(self):
        t = fileops.Throttle()
        t.rate = 400_000                     # 400 kB/s
        start = time.monotonic()
        for _ in range(6):                   # 6 x 100 kB = 600 kB: one bucket + ~0.5 s
            t.take(100_000)
        took = time.monotonic() - start
        self.assertGreater(took, 0.4)
        self.assertLess(took, 2.0)
        t.rate = 0
        start = time.monotonic()
        t.take(10 ** 9)
        self.assertLess(time.monotonic() - start, 0.05)


class TransferWindowTest(unittest.TestCase):
    def test_queue_lists_and_drops_operations(self):
        from caracal.explorer.dialogs import ConflictDialog, TransferWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = os.path.join(tmp.name, "f.txt")
        open(src, "w").write("x")
        win = TransferWindow.get()
        self.assertIs(win, TransferWindow.get())
        op = fileops.FileOperation("copy", [src], tmp.name)
        panel = win.add(op, "here")
        self.assertIn(panel, win.panels)
        panel.toggle_pause()
        self.assertTrue(op.paused)
        panel.toggle_pause()
        with unittest.mock.patch("PySide6.QtWidgets.QInputDialog.getItem",
                                 return_value=("In 1 hour", True)):
            panel.schedule()
        self.assertTrue(op.paused)
        self.assertTrue(panel._resume_timer.isActive())
        self.assertGreater(panel._resume_timer.remainingTime(), 3_500_000)
        self.assertEqual(win.pause_all.text(), "Pause all")   # _update runs on demand
        win._update()
        self.assertEqual(win.pause_all.text(), "Resume all")
        win._pause_all()
        self.assertFalse(op.paused)
        op.done.emit({"errors": []})
        self.assertEqual(win.panels, [])
        # the rich conflict dialog builds with previews and offers "newer"
        dst = os.path.join(tmp.name, "g.txt")
        open(dst, "w").write("yy")
        st1, st2 = os.stat(src), os.stat(dst)
        info = {"name": "g.txt", "src": src, "dst": dst, "src_size": st1.st_size,
                "dst_size": st2.st_size, "src_mtime": st1.st_mtime, "dst_mtime": st2.st_mtime}
        dlg = ConflictDialog(info, rich=True)
        texts = [b.text() for b in dlg.findChildren(type(win.pause_all))]
        self.assertTrue(any("newer" in t for t in texts))
        self.assertIn("Skip all conflicts", texts)
        plain = ConflictDialog(info, rich=False)
        self.assertFalse(any("newer" in b.text() for b in plain.findChildren(type(win.pause_all))))


if __name__ == "__main__":
    unittest.main()
