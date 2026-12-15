# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The main window must start with drives and locations present (3.8 crashed here)."""
import importlib.util
import os
import tempfile
import unittest
import unittest.mock

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


class StartTest(unittest.TestCase):
    def test_starts_with_drives(self):
        from caracal import mainwindow
        from caracal.model import Drive
        from caracal.user_mounts import Location
        tmp = tempfile.mkdtemp()
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(tmp, "cfg"))
        drive = Drive({"id": "d1", "name": "Share", "kind": "smb", "server": "nas",
                       "share": "s", "mount_point": os.path.join(tmp, "share")},
                      "mnt-share.mount", state="connected")
        loc = Location({"id": "l1", "name": "SpazcatDrive", "kind": "cloud",
                        "mount_point": os.path.join(tmp, "SpazcatDrive2")}, state="connected")
        env = {"HOME": tmp, "XDG_DATA_HOME": os.path.join(tmp, "data"),
               "XDG_CONFIG_HOME": os.path.join(tmp, "cfg"), "XDG_CACHE_HOME": os.path.join(tmp, "c")}
        with unittest.mock.patch.dict(os.environ, env), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_gather_state",
                                           staticmethod(lambda: ([drive], [], [loc]))), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_check_deps", lambda self: None):
            w = mainwindow.MainWindow(start_in_tray=True)
            self.assertEqual([d.id for d in w.drives], ["d1"])
            self.assertEqual(w._health_last.get("d1"), "connected")
            w.refresh()
            for t in (w.timer, w.update_timer, w.mount_timer, w._health_timer, w._offline_timer):
                t.stop()
            w._quitting = True
            w.index.stop()
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
