# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import dupcheck, tasks, tooltips  # noqa: E402
from caracal.explorer import dupesui, dupjobs  # noqa: E402


def wait(cond, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class Ctl:
    index = None
    faster = {}
    drives = ()

    def open_explorer(self, _p=None):
        return None


class UiTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(self.d, "xdg")})
        env.start()
        self.addCleanup(env.stop)
        self.data = os.path.join(self.d, "Photos")
        os.makedirs(os.path.join(self.data, "sub"))
        for i in range(3):
            with open(os.path.join(self.data, "%d.bin" % i), "wb") as f:
                f.write(os.urandom(400_000))
            shutil.copy2(os.path.join(self.data, "%d.bin" % i), os.path.join(self.data, "sub", "c%d" % i))
        d = self.d

        class Win(QWidget):
            settings = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            ctl = Ctl()
            undo_stack = []

            def refresh(self):
                pass
        self.win = Win()
        self.win.status = QLabel()
        self.addCleanup(self.clean)
        self.journals = dupcheck.journal_dir()

    def clean(self):
        for j in list(dupjobs.JOBS):
            j.cancel()
        wait(lambda: not dupjobs.JOBS, 5)
        for j in list(dupjobs.JOBS):
            j.discard()
        self.win.deleteLater()
        app.processEvents()

    def check(self, **kw):
        kw.setdefault("roots", [self.data])
        job = dupjobs.start(self.win, dupcheck.Options(**kw))
        self.assertTrue(wait(lambda: job.groups is not None))
        return job

    def test_setup_remembers_choices_not_folders(self):
        s = dupesui.SetupDialog(self.win, [self.data])
        self.assertEqual(tooltips.missing(s), [])
        self.assertEqual(s.preset.currentText(), "Pictures and videos")
        s.preset.setCurrentIndex(3)
        s._use_preset(3)
        self.assertEqual(s.options().kinds, list(dupcheck.KINDS))
        s.min_kb.setValue(7)
        s.skip.addItem(os.path.join(self.data, "sub"))
        s.start()
        job = s.job
        self.assertTrue(wait(lambda: job.groups is not None))
        self.assertEqual(job.groups, [])
        self.assertNotIn("Photos", self.win.settings.value("dupes/options"))
        again = dupesui.SetupDialog(self.win, [self.d])
        self.assertEqual(again.min_kb.value(), 7)
        self.assertEqual(again.skip.count(), 0)
        for k in list(again.kinds.values()):
            k.setChecked(False)
        self.assertFalse(again.go.isEnabled())
        again.close()

    def test_two_at_once_results_and_no_records(self):
        a = dupjobs.start(self.win, dupcheck.Options(roots=[self.data]))
        b = dupjobs.start(self.win, dupcheck.Options(roots=[self.data], exact="full"))
        self.assertEqual(len(dupjobs.JOBS), 2)
        self.assertTrue(wait(lambda: a.groups is not None and b.groups is not None))
        self.assertEqual(os.listdir(self.journals), [])
        self.assertTrue(dupjobs.busy())
        self.assertEqual([t.state for t in tasks.hub().tasks], ["done", "done"])
        for j in (a, b):
            self.assertEqual(len(j.groups), 3)
            w = j.window
            w.close()                                   # ✕ keeps the result
            self.assertIn(j, dupjobs.JOBS)
            j.show()
            self.assertIs(j.window, w)
            w._done()
        self.assertEqual((dupjobs.JOBS, tasks.hub().tasks), ([], []))
        self.assertFalse(dupjobs.busy())

    def test_rules_and_removing(self):
        job = self.check()
        w = job.window
        self.assertEqual(tooltips.missing(w), [])
        w.tick("folder", os.path.join(self.data, "sub"))
        self.assertEqual(sorted(map(os.path.basename, w.ticked())), ["0.bin", "1.bin", "2.bin"])
        w.tick("shortest")
        self.assertEqual(len(w.ticked()), 3)
        self.assertTrue(all(os.sep + "sub" in p for p in w.ticked()))
        # every copy ticked: refused
        for p in list(w.items):
            w.set_ticked(p, True)
        with mock.patch.object(dupesui.QMessageBox, "warning") as warn:
            w.remove_ticked()
        self.assertTrue(warn.called)
        w.tick("shortest")
        # one copy changes in a place the quick check doesn't read: it must survive
        p = os.path.join(self.data, "sub", "c1")
        st = os.stat(p)
        with open(p, "r+b") as f:
            f.seek(80_000)
            f.write(b"different")
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        w.how.setCurrentIndex(1)
        self.assertTrue(w.verify.isChecked())
        with mock.patch.object(w, "_sure", return_value=True), \
                mock.patch.object(dupesui.QMessageBox, "exec", return_value=0) as box:
            w.remove_ticked()
            self.assertTrue(wait(lambda: w.removal is None))
        self.assertTrue(box.called)
        self.assertEqual(os.listdir(os.path.join(self.data, "sub")), ["c1"])
        self.assertEqual(sorted(x for x in os.listdir(self.data) if x != "sub"),
                         ["0.bin", "1.bin", "2.bin"])
        self.assertEqual(w.tree.topLevelItemCount(), 1)
        job.discard()

    def test_trash_undo_and_no_trash(self):
        from caracal.explorer import fileops
        job = self.check(exact="full")
        w = job.window
        w.tick("shortest")
        with mock.patch.object(w, "_sure", return_value=True):
            w.remove_ticked()
            self.assertTrue(wait(lambda: w.removal is None))
        self.assertEqual(os.listdir(os.path.join(self.data, "sub")), [])
        self.assertEqual(fileops.undo(self.win.undo_stack.pop()), [])
        self.assertEqual(len(os.listdir(os.path.join(self.data, "sub"))), 3)
        self.assertEqual(w.tree.topLevelItemCount(), 0)
        job.discard()
        # a share without a Trash: asks, then deletes
        job = self.check()
        w = job.window
        w.tick("shortest")
        with mock.patch.object(w, "_sure", return_value=True) as sure, \
                mock.patch.object(fileops, "trash_item", side_effect=OSError):
            w.remove_ticked()
            self.assertTrue(wait(lambda: w.removal is None and not os.listdir(
                os.path.join(self.data, "sub"))))
        self.assertEqual(sure.call_count, 2)
        job.discard()

    def test_lookalikes_arent_ticked_by_rules(self):
        job = self.check(exact="name", roots=[self.data])
        g = dupcheck.Group("picture", [dupcheck.File("/a", 9, 1), dupcheck.File("/b", 5, 2)])
        job.groups.append(g)
        w = dupesui.ResultsWindow(job)
        w.tick("newest")
        self.assertEqual(w.ticked(), [])
        w.also.setChecked(True)
        w.tick("quality")                 # sizes unknown: nobody knows which is better
        self.assertEqual(w.ticked(), [])
        w.tick("newest")
        self.assertEqual(w.ticked(), ["/a"])
        w.forget()
        job.discard()

    def test_interrupted_check_is_offered_again(self):
        gate = {"stop": True}
        real = dupcheck.Check._look_now

        def slow(c, f, stage):
            while gate["stop"] and stage == "spots":
                c.check()
                time.sleep(0.01)
            return real(c, f, stage)
        with mock.patch.object(dupcheck.Check, "_look_now", slow):
            job = dupjobs.start(self.win, dupcheck.Options(roots=[self.data]))
            self.assertTrue(wait(lambda: job.check and len(job.check.journal.facts) == 6))
            job.pause(True)
            self.assertTrue(wait(lambda: job.task.state == tasks.PAUSED))
            self.assertFalse(dupjobs.busy())
            dupjobs.suspend_all()                       # Caracal exits
            self.assertTrue(wait(lambda: not job.check.journal.facts))
        app.processEvents()
        dupjobs.JOBS.clear()
        tasks.hub().remove(job.task)
        self.assertEqual(len(os.listdir(self.journals)), 1)
        dupjobs._offered = False
        dupjobs.offer_leftovers(self.win)
        job, = dupjobs.JOBS
        self.assertEqual(job.task.state, tasks.STOPPED)
        looks = []
        with mock.patch.object(dupcheck.Check, "_look_now",
                               lambda c, f, s: (looks.append(s), real(c, f, s))[1]):
            job.task.resume()
            self.assertTrue(wait(lambda: job.groups is not None))
        self.assertEqual(set(looks), {"spots"})          # the first look wasn't repeated
        self.assertEqual(len(job.groups), 3)
        self.assertEqual(os.listdir(self.journals), [])
        job.discard()

    def test_cancel_leaves_nothing(self):
        job = dupjobs.start(self.win, dupcheck.Options(roots=[self.data], exact="full"))
        job.cancel()
        self.assertTrue(wait(lambda: not dupjobs.JOBS))
        self.assertEqual(os.listdir(self.journals), [])
        self.assertEqual(tasks.hub().tasks, [])


if __name__ == "__main__":
    unittest.main()
