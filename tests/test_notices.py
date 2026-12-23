# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""9.4: notification center (🔔), pop-ups with a button for the suggested step, warnings
that stay on screen, all without needing the tray icon."""

import importlib.util
import os
import time
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:
    raise unittest.SkipTest("PySide6 not installed")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import notices, notices_ui  # noqa: E402


class CenterTest(unittest.TestCase):
    def test_add_read_run_dismiss(self):
        c = notices.NoticeCenter()
        hits = []
        a = c.add("Drive failed", warning=True, action=("Show drives", lambda: hits.append(1)))
        b = c.add("Connected again")
        self.assertEqual([n.id for n in c.items], [b.id, a.id])      # newest first
        self.assertEqual(len(c.unread()), 2)
        self.assertEqual(len(c.unread_warnings()), 1)
        self.assertEqual(notices_ui.bell_text(c), notices_ui.BELL + " 2")
        self.assertTrue(c.run(a.id))
        self.assertEqual(hits, [1])
        self.assertTrue(a.read)
        self.assertFalse(c.run(b.id))              # no step to run
        c.mark_read()
        self.assertEqual(notices_ui.bell_text(c), notices_ui.BELL)
        c.dismiss(b.id)
        self.assertEqual([n.id for n in c.items], [a.id])
        for i in range(notices.KEEP + 5):
            c.add("n%d" % i)
        self.assertEqual(len(c.items), notices.KEEP)

    def test_popup_args(self):
        n = notices.Notice("x failed", warning=True, action_label="Show uploads")
        argv = notices.popup_args("Caracal", "com.spazcat.Caracal", n, True, 6000)
        self.assertIn("critical", argv)
        self.assertNotIn("-t", argv)                # stays until closed
        self.assertIn("act=Show uploads", argv)
        self.assertIn("-w", argv)
        self.assertEqual(argv[-1], "x failed")
        plain = notices.popup_args("Caracal", "i", notices.Notice("hi"), False, 5000, False)
        self.assertEqual(plain[plain.index("-t") + 1], "5000")
        self.assertNotIn("-w", plain)
        self.assertIn("normal", plain)


class HubTest(unittest.TestCase):
    def setUp(self):
        self.settings = QSettings("caracal", "caracal-test-notices")
        self.settings.clear()

    def test_post_uses_desktop_with_action_and_clicks_route(self):
        hub = notices_ui.NoticeHub(None, self.settings, lambda: None)
        shown = []
        hub.desktop = mock.Mock(ok=True)
        hub.desktop.show.side_effect = lambda n, t, p, fallback=None: shown.append((n, t, p))
        hits = []
        n = hub.post("Upload failed", True, 15000, ("Show uploads", lambda: hits.append(1)))
        self.assertTrue(shown[0][2])                        # warnings stay by default
        hub._action(n.id, "act")
        self.assertEqual(hits, [1])
        with mock.patch.object(hub, "show") as sh:
            hub._action(n.id, "default")
            sh.assert_called_once()
        self.settings.setValue("notify/keep_warnings", False)
        hub.post("again", True)
        self.assertFalse(shown[-1][2])

    def test_no_notification_service_falls_back_to_tray(self):
        tray = mock.Mock()
        hub = notices_ui.NoticeHub(None, self.settings, lambda: tray)
        hub.desktop = None
        n = hub.post("hello")
        tray.showMessage.assert_called_once()
        self.assertEqual(hub.last_tray_notice, n.id)
        hub = notices_ui.NoticeHub(None, self.settings, lambda: None)
        hub.desktop = None
        hub.post("no tray at all")                          # still kept for the bell
        self.assertEqual(len(hub.center.items), 1)

    def test_dialog_shows_rows_and_buttons(self):
        hub = notices_ui.NoticeHub(None, self.settings, lambda: None)
        hub.desktop = None
        hits = []
        hub.post("Backup failed: disk full", True, action=("Open backups", lambda: hits.append(1)))
        hub.post("Reconnected NAS.")
        d = hub.show()
        self.assertEqual(d.rows, 2)
        self.assertEqual(hub.center.unread(), [])           # opening marks them read
        btn = [b for b in d.findChildren(QPushButton) if b.objectName() == "NoticeAction"]
        self.assertEqual([b.text() for b in btn], ["Open backups"])
        btn[0].click()
        self.assertEqual(hits, [1])
        hub.center.clear()
        self.assertEqual(d.rows, 0)
        self.assertTrue(d.empty.isVisibleTo(d))
        d.close()

    def test_bell_button(self):
        c = notices.NoticeCenter()
        opened = []
        b = notices_ui.BellButton(c, lambda w: opened.append(w))
        c.add("careful", warning=True)
        self.assertIn("1", b.text())
        self.assertIn("#d93025", b.styleSheet())
        b.click()
        self.assertEqual(opened, [b])

    def test_when_text(self):
        now = time.mktime((2026, 12, 23, 15, 0, 0, 0, 0, -1))
        self.assertEqual(notices_ui.when_text(now - 3600, now), "14:00")
        self.assertTrue(notices_ui.when_text(now - 86400, now).startswith("Yesterday"))


class DesktopNotifierTest(unittest.TestCase):
    """With a stand-in notify-send on PATH (real QProcess)."""

    def _run(self, script, notice):
        import tempfile
        d = tempfile.mkdtemp()
        log = os.path.join(d, "calls")
        exe = os.path.join(d, "notify-send")
        with open(exe, "w") as fh:
            fh.write("#!/bin/sh\necho \"$*\" >> %s\n%s\n" % (log, script))
        os.chmod(exe, 0o755)
        got = []
        with mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ["PATH"]}):
            n = notices.DesktopNotifier("Caracal", "i", lambda nid, key: got.append((nid, key)))
            self.assertTrue(n.ok)
            n.show(notice)
            end = time.time() + 5
            while time.time() < end:
                app.processEvents()
                time.sleep(0.02)
                if os.path.exists(log) and not n.waiting:
                    with open(log) as fh:
                        lines = len(fh.read().splitlines())
                    if got or (not n.buttons and lines >= 2):
                        time.sleep(0.1)
                        app.processEvents()
                        break
            app.processEvents()
            n.stop()
            app.processEvents()
        with open(log) as fh:
            return n, got, fh.read().splitlines()

    def test_button_click_comes_back(self):
        notice = notices.Notice("upload failed", action_label="Show uploads")
        n, got, calls = self._run("echo act", notice)
        self.assertEqual(got, [(notice.id, "act")])
        self.assertIn("act=Show uploads", calls[0])

    def test_old_notify_send_without_buttons_retries_plain(self):
        script = ('case "$*" in *" -w "*) echo "Unknown option -A" >&2; exit 1;; esac')
        n, got, calls = self._run(script, notices.Notice("hello", action_label="Go"))
        self.assertFalse(n.buttons)
        self.assertEqual(len(calls), 2)
        self.assertNotIn(" -w ", calls[1])
        self.assertEqual(got, [])


class ExplorerBellTest(unittest.TestCase):
    def test_explorer_status_bar_has_bell(self):
        import tempfile
        from tests.test_gui_nav import _Ctl
        from caracal.explorer.window import ExplorerWindow
        ctl = _Ctl()
        ctl.notices = notices.NoticeCenter()
        opened = []
        ctl.show_notices = lambda parent=None: opened.append(parent)
        w = ExplorerWindow(ctl, tempfile.mkdtemp())
        self.assertIsNotNone(w.bell)
        ctl.notices.add("Upload failed", warning=True)
        self.assertIn("1", w.bell.text())
        w.bell.click()
        self.assertEqual(opened, [w])
        w.close()


if __name__ == "__main__":
    unittest.main()
