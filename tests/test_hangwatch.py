# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""8.1: a freeze of the window's thread leaves a report of where it was stuck."""

import os
import tempfile
import time
import unittest
from unittest import mock

try:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def stuck_somewhere():
    time.sleep(3.2)


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class HangWatchTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self):
        from caracal import hangwatch
        hangwatch.stop()
        self.env.stop()
        self.tmp.cleanup()

    def spin(self, ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def test_freeze_is_reported_with_its_stack(self):
        from caracal import crashlog, hangwatch
        shown = []
        with mock.patch.object(hangwatch, "report",
                               side_effect=lambda d, g: shown.append((d, g))):
            hangwatch.start(limit=2)
            self.spin(2500)                       # idle: nothing written
            self.assertEqual(shown, [])
            QTimer.singleShot(0, stuck_somewhere)
            self.spin(1600)
        self.assertEqual(len(shown), 1)
        dump, gap = shown[0]
        self.assertIn("stuck_somewhere", dump)
        self.assertGreater(gap, 2.5)
        self.assertFalse(hangwatch.main_thread_idle(dump))
        self.assertTrue(os.path.isdir(crashlog.crash_dir()))

    def test_idle_event_loop_is_not_a_freeze(self):
        import threading
        from caracal import hangwatch
        ident = "0x%016x" % threading.main_thread().ident
        idle = ("Thread %s (most recent call first):\n"
                '  File "C:\\\\Caracal\\\\_internal\\\\caracal\\\\win\\\\app.py", line 167 in main\n'
                '  File "launch.py", line 9 in <module>\n' % ident)
        self.assertTrue(hangwatch.main_thread_idle(idle))
        busy = idle.replace("(most recent call first):\n",
                            "(most recent call first):\n  File \"x/model.py\", line 3 in data\n")
        self.assertFalse(hangwatch.main_thread_idle(busy))


if __name__ == "__main__":
    unittest.main()
