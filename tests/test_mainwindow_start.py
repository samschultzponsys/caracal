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
            # a backup runs from the main window and records its result
            from caracal import backup
            src = os.path.join(tmp, "Docs")
            os.makedirs(src)
            open(os.path.join(src, "a.txt"), "w").close()
            job = backup.new_job(src, os.path.join(tmp, "Backups"))
            backup.save(w.settings, [job])
            got = []
            w.run_backup(job["id"], done_cb=lambda st, err: got.append((st, err)))
            for _ in range(200):
                app.processEvents()
                if got:
                    break
                import time
                time.sleep(0.02)
            self.assertIsNone(got[0][1])
            saved = backup.load(w.settings)[0]
            self.assertTrue(saved["last_run"])
            self.assertIn("1 file", saved["last_result"])
            from caracal.backup_ui import BackupsDialog
            d = BackupsDialog(w)
            self.assertEqual(d.tree.topLevelItemCount(), 1)
            d.reject()
            for t in (w._metered_timer, w._backup_timer):
                t.stop()
            for t in (w.timer, w.update_timer, w.mount_timer, w._health_timer, w._offline_timer):
                t.stop()
            w._quitting = True
            w.index.stop()
            w.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()


class TidyTest(unittest.TestCase):
    def test_numbered_drive_folder_offered_rename(self):
        """Sam's ~/SpazcatDrive2: Explorer shows ⚑ and offers renaming it SpazcatDrive."""
        from caracal import duplicates, mainwindow
        from caracal.user_mounts import Location
        from PySide6.QtWidgets import QMessageBox
        tmp = tempfile.mkdtemp()
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(tmp, "cfg"))
        mp = os.path.join(tmp, "SpazcatDrive2")
        os.makedirs(mp)
        loc = Location({"id": "l1", "name": "Spazcat Drive", "kind": "cloud",
                        "mount_point": mp}, state="connected")
        env = {"HOME": tmp, "XDG_DATA_HOME": os.path.join(tmp, "data"),
               "XDG_CONFIG_HOME": os.path.join(tmp, "cfg"), "XDG_CACHE_HOME": os.path.join(tmp, "c")}
        moved = []
        shown = []

        def fake_exec(box):
            shown.append(box.text())
            box._clicked = box.buttons()[0]       # "Rename"
            return 0
        with unittest.mock.patch.dict(os.environ, env), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_gather_state",
                                           staticmethod(lambda: ([], [], [loc]))), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_check_deps", lambda self: None), \
                unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", lambda p: False), \
                unittest.mock.patch.object(QMessageBox, "exec", fake_exec), \
                unittest.mock.patch.object(QMessageBox, "clickedButton",
                                           lambda box: getattr(box, "_clicked", None)), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_move_location_to",
                                           lambda self, l, t, p=None: moved.append(t)):
            w = mainwindow.MainWindow(start_in_tray=True)
            w.settings.setValue("locations/root", "home")
            w.check_tidy(notify=False)
            for _ in range(200):
                app.processEvents()
                if w.tidy_items:
                    break
                import time
                time.sleep(0.02)
            self.assertEqual([i["kind"] for i in w.tidy_items], ["move"])
            x = w.open_explorer(tmp)
            self.assertFalse(x.tidy_btn.isHidden())
            self.assertIn("SpazcatDrive2", x.tidy_btn.text())
            x._tidy_clicked()
            self.assertEqual(moved, [os.path.join(tmp, "SpazcatDrive")])
            self.assertIn("Rename the folder", shown[0])
            x.close()


class TidyMergeFlowTest(unittest.TestCase):
    def test_compare_then_confirm_then_merge(self):
        """6.8 and before: closing the compare's progress window emitted canceled(), so the
        result was dropped as "cancelled" and the confirm box never appeared."""
        import time
        from caracal import mainwindow
        from caracal.user_mounts import Location
        from PySide6.QtWidgets import QMessageBox
        tmp = tempfile.mkdtemp()
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(tmp, "cfg"))
        src, dst = os.path.join(tmp, "Spazcat Drive"), os.path.join(tmp, "mnt")
        for p in (src, dst):
            os.makedirs(os.path.join(p, "a"))
        for i in range(30):
            with open(os.path.join(src, "a", "f%d.txt" % i), "w") as fh:
                fh.write("x" * (i + 1))
        loc = Location({"id": "l1", "name": "Spazcat Drive", "type": "cloud",
                        "mount_point": dst}, state="connected")
        env = {"HOME": tmp, "XDG_DATA_HOME": os.path.join(tmp, "data"),
               "XDG_CONFIG_HOME": os.path.join(tmp, "cfg"), "XDG_CACHE_HOME": os.path.join(tmp, "c")}
        shown = []

        def fake_exec(box):
            shown.append(box.text())
            if "compared with" in box.text():
                box._clicked = box.buttons()[0]   # "Copy and move folder to Trash"
            return 0

        def spin(cond):
            for _ in range(300):
                app.processEvents()
                if cond():
                    return True
                time.sleep(0.02)
            return cond()
        with unittest.mock.patch.dict(os.environ, env), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_gather_state",
                                           staticmethod(lambda: ([], [], [loc]))), \
                unittest.mock.patch.object(mainwindow.MainWindow, "_check_deps", lambda self: None), \
                unittest.mock.patch.object(QMessageBox, "exec", fake_exec), \
                unittest.mock.patch.object(QMessageBox, "clickedButton",
                                           lambda box: getattr(box, "_clicked", None)):
            w = mainwindow.MainWindow(start_in_tray=True)
            w._merge_leftover({"kind": "leftover", "path": src, "loc": loc, "empty": False}, w)
            self.assertTrue(spin(lambda: shown), "the confirm box never appeared")
            self.assertIn("compared with", shown[0])
            self.assertTrue(spin(lambda: not os.path.exists(src)), "the folder wasn't merged")
            self.assertEqual(len(os.listdir(os.path.join(dst, "a"))), 30)
            self.assertEqual(w.tasks, {})                  # status bar line cleared
            for t in (w._metered_timer, w._backup_timer, w.timer, w.update_timer,
                      w.mount_timer, w._health_timer, w._offline_timer):
                t.stop()
            w._quitting = True
            w.index.stop()
            w.deleteLater()
            app.processEvents()
