# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Main window: list of managed drives plus a read-only fstab view."""

import json
import os
import time
import subprocess
import sys

import shiboken6

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QIcon, QKeySequence,
                           QTextCursor)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QProgressDialog, QPushButton, QStackedWidget, QStyle, QSystemTrayIcon, QTabWidget, QToolBar,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from caracal import APP_NAME, __version__
from caracal import bookmarks, deps
from caracal.dialogs import ChangelogDialog, DriveDialog, PreferencesDialog, setting
from caracal.helper_client import HelperClient
from caracal.index_manager import IndexManager
from caracal.icons import tray_icon
from caracal import updater
from caracal.update_client import UpdateClient
from caracal.background import run_async
from caracal.widgets import add_reveal_action
from caracal.model import (STATE_LABELS, disk_usage, format_usage, fstab_to_template,
                             load_drives, load_fstab, refresh_states)
from caracal.theme import apply_theme


def is_auth_error(text):
    t = text.lower()
    return any(k in t for k in ("error(13)", "permission denied", "logon_failure",
                                "status_logon_failure", "error(126)"))



SWITCH_LABELS = {"nfs": "Switch to NFS (faster)…",
                 "smb": "Switch to SMB (user name and password)…"}

class LogDialog(QDialog):
    def __init__(self, parent, drive, text, hint):
        super().__init__(parent)
        self.parent_window = parent
        self.drive = drive
        self.setWindowTitle("Log — %s" % drive.name)
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        f = self.view.font()
        f.setFamily("monospace")
        self.view.setFont(f)
        lay.addWidget(self.view)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.admin = bb.addButton("Show full log (admin)", QDialogButtonBox.ActionRole)
        self.admin.clicked.connect(self._admin)
        copy = bb.addButton("Copy", QDialogButtonBox.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.view.toPlainText()))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._set(text, hint)

    def _set(self, text, hint=""):
        if not text or text.startswith("-- No entries --"):
            text = "No log entries for this drive yet."
            if hint and ("permission" in hint.lower() or "not seeing" in hint.lower()):
                text += ("\n\nYour account can't read the system log. Use “Show full log "
                         "(admin)”, or add yourself to the systemd-journal group.")
        self.view.setPlainText(text)
        self.view.moveCursor(QTextCursor.End)
        self.view.horizontalScrollBar().setValue(0)

    def _admin(self):
        helper = self.parent_window.helper
        if helper.busy:
            return
        self.admin.setEnabled(False)

        def done(ok, error, reply):
            helper.finished.disconnect(done)
            helper.finished.connect(self.parent_window._helper_done)
            self.admin.setEnabled(True)
            self._set(reply.get("log", "") if ok else error)

        helper.finished.disconnect(self.parent_window._helper_done)
        helper.finished.connect(done)
        helper.run("log", {"id": self.drive.id})


def _icon(widget, theme_name, fallback):
    return QIcon.fromTheme(theme_name, widget.style().standardIcon(fallback))


MERGE_MARGIN = 2 * 1024 ** 3     # left free on this computer while a merge fills an upload cache


HIDE_NOTE = ("\n\nYou can close this window: it keeps going, and Explorer's status bar "
             "shows how far it is.")


def parent_visible(w):
    try:
        return w is not None and w.isVisible() and w.isActiveWindow()
    except RuntimeError:
        return False


class BackgroundProgress(QProgressDialog):
    """A progress window that closing (✕ or Esc) only hides: the job goes on and is shown in
    Explorer's status bar. Cancel still stops it."""

    def closeEvent(self, e):
        if getattr(self, "_finished", False):
            super().closeEvent(e)
            return
        e.ignore()
        self.hide()

    def reject(self):
        if getattr(self, "_finished", False):
            super().reject()
        else:
            self.hide()

    def finish(self):
        """The job is over: go away without a close event, because QProgressDialog's
        closeEvent emits canceled(), and the compare's result was thrown away as
        "cancelled" (Tidy up → Merge flashed "Comparing" and then did nothing)."""
        self._finished = True
        self.blockSignals(True)
        self.hide()
        from caracal.background import dispose_later
        dispose_later(self)


class MainWindow(QMainWindow):
    def __init__(self, start_in_tray=False, search=None):
        super().__init__()
        self.settings = QSettings("caracal", "caracal")
        self.drives = []
        self.helper = HelperClient(self)
        self.helper.finished.connect(self._helper_done)
        self._pending = ""
        self._prev_states = None
        self._quitting = False
        self._after_helper = None
        self._import_queue = []
        self._pending_drive = None
        self._usage = {}          # drive id -> (used, total)
        self._usage_inflight = set()
        self.drive_listeners = []   # Explorer windows refresh their network items
        self.explorers = []
        self._updating = False         # the helper is installing an update right now
        self._restart_pending = False
        self.tray = None
        from caracal.notices_ui import NoticeHub
        self.notice_hub = NoticeHub(self, self.settings, lambda: self.tray, APP_NAME)
        self.notices = self.notice_hub.center
        # state the first refresh() and the timers use: set before anything can call them
        self.stuck_mounts = []
        self._stuck_notified = set()
        self._dup_notified = set()
        self.duplicates = []
        self.tidy_items = []
        self.tasks = {}          # key -> tasks.Task, see set_task
        self._health_last = {}
        self._offline_running = False
        self._offline_last = 0.0
        self._offline_up = {}          # offline copy id → was its drive mounted last check
        self._offline_due = set()      # copies whose drive just connected, waiting to sync
        self.index = IndexManager(self.settings, self)
        self.search_window = None
        self.updates = UpdateClient(self)
        self.updates.checked.connect(self._update_checked)
        self.updates.downloaded.connect(self._update_downloaded)

        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(480)
        self.resize(820, 480)

        self._build_actions()
        self._build_ui()
        self._restore_window_state()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_in_background)
        self._refresh_inflight = False
        self._apply_settings()
        self.refresh()
        self._check_deps()
        self._refresh_version_label()
        # Update check: shortly after start, then hourly (it only hits the network once a day).
        # updates: look every 10 min whether a check is due (Preferences: every N hours), and
        # also right after waking from sleep and when the user comes back to Caracal
        self._update_tick_wall = time.time()
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self._update_tick)
        self.update_timer.start(10 * 60 * 1000)
        QTimer.singleShot(8000, self._auto_check)
        QApplication.instance().applicationStateChanged.connect(self._app_state_changed)
        # the version number's red dot flashes while an update is waiting
        self._dot_on = True
        self.dot_timer = QTimer(self)
        self.dot_timer.timeout.connect(self._flash_dot)
        self._refresh_version_label()

        # Stuck network mounts (any, not only ours) stop Flatpak apps from opening: look for
        # them now and then, warn in Explorer, and offer "Check network mounts".
        self.mount_timer = QTimer(self)
        self.mount_timer.timeout.connect(self._check_mounts)
        self.mount_timer.start(120 * 1000)
        QTimer.singleShot(15000, self._check_mounts)
        # Older SFTP/FTP/WebDAV units didn't clean up dead FUSE mounts: rewrite them.
        from caracal import user_mounts as _um
        run_async(self, lambda: (_um.upgrade_units(), _um.migrate_filerun_mode()),
                  lambda *_a: None, busy=False)
        QTimer.singleShot(20000, self._look_for_rclone_mounts)
        QTimer.singleShot(25000, self.check_duplicates)
        QTimer.singleShot(40000, self._cleanup_archive_views)
        self.uploads_paused = False
        self._metered_ok = False         # the user chose "Resume anyway" on this connection
        self._metered_timer = QTimer(self)
        self._metered_timer.timeout.connect(self._check_metered)
        self._metered_timer.start(60000)
        QTimer.singleShot(8000, self, self._check_metered)
        QTimer.singleShot(2500, self, self.show_whats_new)
        self._away = set()              # locations disconnected because we left their network
        self._net_timer = QTimer(self)
        self._net_timer.timeout.connect(self._check_networks)
        self._net_timer.start(30000)
        QTimer.singleShot(5000, self, self._check_networks)
        self._lowspace_told = {}
        self._lowspace_timer = QTimer(self)
        self._lowspace_timer.timeout.connect(self._check_low_space)
        self._lowspace_timer.start(30 * 60000)
        QTimer.singleShot(120000, self, self._check_low_space)
        self.backups_running = set()
        self._backup_timer = QTimer(self)
        self._backup_timer.timeout.connect(self._check_backups)
        self._backup_timer.start(5 * 60000)
        QTimer.singleShot(90000, self, self._check_backups)
        # uploads that keep failing (and servers that can't give checksums: FileRun 501)
        self._upload_warned = set()
        self._uploads_busy = False
        self._upload_timer = QTimer(self)
        self._upload_timer.timeout.connect(self._check_upload_problems)
        self._upload_timer.start(3 * 60000)
        QTimer.singleShot(60000, self, self._check_upload_problems)
        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._probe_health)
        self._health_timer.start(60000)
        self._offline_timer = QTimer(self)
        self._offline_timer.timeout.connect(lambda: self.sync_offline())
        self._offline_timer.start(60000)          # checks each pair's interval itself
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.timeout.connect(self._offline_reconnect)
        self._reconnect_timer.start(15000)

        if start_in_tray or search is not None:
            self._wait_for_tray(tries=15 if search is None else 1)
        else:
            self.show()
            self._update_tray()
        if search is not None:
            QTimer.singleShot(0, lambda: self.open_search(*search))

    # -- tray -------------------------------------------------------------

    def _wait_for_tray(self, tries):
        """At login the tray host may appear after us; wait for it, then fall back."""
        if self.tray is not None:
            return
        if tries <= 0:
            if (self.search_window is None or not self.search_window.isVisible()) \
                    and not self.explorers:
                self.showMinimized()
            return
        if self.tray_wanted() and QSystemTrayIcon.isSystemTrayAvailable():
            self._update_tray()
            return
        if not self.tray_wanted():
            if self.explorers or setting(self.settings, "explorer_mode"):
                return   # explorer mode: stay in the background without a window

            self.showMinimized()
            return
        QTimer.singleShot(1000, lambda: self._wait_for_tray(tries - 1))

    def tray_wanted(self):
        """Tray icon: on unless turned off, and off in explorer mode unless kept."""
        if not setting(self.settings, "tray_enabled"):
            return False
        if setting(self.settings, "explorer_mode") and \
                not setting(self.settings, "tray_in_explorer_mode"):
            return False
        return True

    def _update_tray(self):
        want = self.tray_wanted() and QSystemTrayIcon.isSystemTrayAvailable()
        if want and self.tray is None:
            self.tray = QSystemTrayIcon(tray_icon(setting(self.settings, "tray_icon_style")), self)
            self.tray_menu = QMenu(self)
            self.tray_menu.aboutToShow.connect(self._build_tray_menu)
            self._build_tray_menu()
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self._tray_activated)
            self.tray.messageClicked.connect(self.notice_hub.tray_message_clicked)
            self.tray.show()
            self._update_tray_status()
        elif not want and self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            if not self.isVisible():
                self.show_window()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if setting(self.settings, "explorer_mode"):
                if self.explorers:
                    self.open_explorer()
                else:
                    self.open_explorer_or_restore()
            elif self.isVisible() and not self.isMinimized() and self.isActiveWindow():
                self.hide()
            else:
                self.show_window()

    def _build_tray_menu(self):
        m = self.tray_menu
        m.clear()
        unread = len(self.notices.unread())
        m.addAction("Notifications (%d new)…" % unread if unread else "Notifications…",
                    self.show_notices)
        shown = self.isVisible() and not self.isMinimized()
        m.addAction("Hide %s" % APP_NAME if shown else "Show %s" % APP_NAME,
                    self.hide if shown else self.show_window)
        m.addAction(QIcon.fromTheme("system-file-manager", QIcon.fromTheme("folder")),
                    "File Explorer", lambda: self.open_explorer())
        m.addAction(QIcon.fromTheme("system-search"), "Search network drives…",
                    lambda: self.open_search())
        m.addSeparator()
        from caracal import user_mounts as _um
        locs = list(getattr(self, "locations", []))   # states from the last refresh
        if not self.drives and not locs:
            a = m.addAction("No network drives")
            a.setEnabled(False)
        for loc in locs:
            sub = m.addMenu("%s — %s" % (loc.name, STATE_LABELS.get(loc.state, loc.state)))
            a = sub.addAction("Open folder", lambda l=loc: self.open_explorer(l.mount_point))
            a.setEnabled(loc.state == "connected")
            a = sub.addAction("Connect", lambda l=loc: run_async(self, lambda: _um.connect(l),
                                                                 lambda *_a: None))
            a.setEnabled(loc.state != "connected")
            a = sub.addAction("Disconnect", lambda l=loc: run_async(
                self, lambda: _um.disconnect(l), lambda *_a: None))
            a.setEnabled(loc.state == "connected")
        for d in self.drives:
            sub = m.addMenu("%s — %s" % (d.name, STATE_LABELS.get(d.state, d.state)))
            a = sub.addAction("Open folder", lambda d=d: self._open(d))
            a.setEnabled(d.state in ("connected", "ready"))
            a = sub.addAction("Connect", lambda d=d: self._run_on(d, "connect"))
            a.setEnabled(d.state != "connected" and not self.helper.busy)
            a = sub.addAction("Disconnect", lambda d=d: self._run_on(d, "disconnect"))
            a.setEnabled(d.state != "disconnected" and not self.helper.busy)
        if len(self.drives) > 1:
            m.addSeparator()
            a = m.addAction("Connect all", lambda: self.run_all("connect"))
            a.setEnabled(not self.helper.busy)
            a = m.addAction("Disconnect all", lambda: self.run_all("disconnect"))
            a.setEnabled(not self.helper.busy)
        m.addSeparator()
        if self.updates.update:
            m.addAction("Update to %s available…" % self.updates.update["version"],
                        self.show_changelog)
        m.addAction("Check for updates…", self.check_updates)
        a = m.addAction("Map network drive…", lambda: (self.show_window(), self.add_drive()))
        a.setEnabled(not self.helper.busy)
        m.addSeparator()
        m.addAction("Quit", self.quit)

    def _update_tray_status(self):
        if self.tray is None:
            return
        connected = sum(1 for d in self.drives if d.state == "connected")
        failed = [d for d in self.drives if d.state == "failed"]
        tip = "%s — %d of %d drives connected" % (APP_NAME, connected, len(self.drives))
        if failed:
            tip += "\nFailed: " + ", ".join(d.name for d in failed)
        self.tray.setToolTip(tip)
        # "ready" (connects on first access) counts: the drive is there to use.
        usable = sum(1 for d in self.drives if d.state in ("connected", "ready"))
        lit = usable > 0 or not setting(self.settings, "tray_show_status")
        self.tray.setIcon(tray_icon(setting(self.settings, "tray_icon_style"),
                                    "failed" if failed else None, lit))

    def request_exit(self):
        """File → Exit: mention uploads still in flight (they continue without Caracal)."""
        from caracal import user_mounts as _um
        pending = 0
        for loc in _um.load_locations():
            if loc.kind in _um.RCLONE_KINDS and loc.spec.get("vfs_full", True):
                pending += _um.pending_uploads(loc.id)
        if pending and QMessageBox.question(
                self.dialog_parent(), APP_NAME,
                "%d file%s still uploading to your cloud drives. They keep uploading in the "
                "background after Caracal exits (and before shutdown, for up to 2 minutes).\n\n"
                "Exit Caracal?" % (pending, "" if pending == 1 else "s")) \
                != QMessageBox.Yes:
            return
        self.quit()

    # -- the same drive mounted twice --------------------------------------------------------

    # -- metered connections: hold back cloud uploads ------------------------------------

    def _rclone_locations(self):
        from caracal import user_mounts
        return [l for l in self.locations if l.kind in user_mounts.RCLONE_KINDS
                and l.state == "connected"]

    def _check_metered(self):
        from caracal import cloudfiles, features
        if not features.on("features/metered_pause"):
            if self.uploads_paused:
                self._set_uploads_paused(False)
            return
        if not self._rclone_locations() and not self.uploads_paused:
            return

        def done(metered, _err):
            if not metered:
                self._metered_ok = False
                if self.uploads_paused:
                    self._set_uploads_paused(False)
                    self.notify("Cloud uploads resumed: this connection isn't metered.")
            elif not self._metered_ok:
                first = not self.uploads_paused
                self._set_uploads_paused(True)       # again each minute: reconnects reset it
                if first:
                    self.notify("This connection is metered, so cloud uploads are paused "
                                "until you're on another connection.", timeout=12000,
                                action=("Resume uploads now", self.resume_uploads))
        run_async(self, cloudfiles.metered, done, busy=False)

    def _set_uploads_paused(self, paused):
        from caracal import cloudfiles
        self.uploads_paused = paused
        ids = [l.id for l in self._rclone_locations()]
        run_async(self, lambda: [cloudfiles.set_uploads_paused(i, paused) for i in ids],
                  lambda *_a: None, busy=False)

    def resume_uploads(self):
        self._metered_ok = True
        self._set_uploads_paused(False)

    # -- uploads that keep failing ---------------------------------------------------------

    def _check_upload_problems(self):
        """Look in each cloud drive's log for uploads rclone keeps retrying. When the server
        rejects rclone's Nextcloud-only checksum request after each upload (FileRun: 501;
        the file did arrive, and is re-sent every 5 minutes), switch the drive to rclone's
        ownCloud mode and reconnect it. Other failures: warn once per file."""
        import time as _t
        from caracal import features, user_mounts as _um
        if not features.on("features/upload_problems", self.settings) or self._uploads_busy:
            return
        locs = self._rclone_locations()
        if not locs:
            return
        restarted = {}
        for l_ in locs:
            try:
                restarted[l_.id] = float(self.settings.value("uploads/fix_restart/" + l_.id, 0)
                                         or 0)
            except (TypeError, ValueError):
                restarted[l_.id] = 0.0
        self._uploads_busy = True

        def work():
            out = []
            now = _t.time()
            for l_ in locs:
                # only what happened since the last fix took effect (a restart takes ~2.5 min)
                since = max(restarted.get(l_.id, 0) + 180, now - 720)
                fails = _um.upload_failures(l_, since="@%d" % since)
                if not fails:
                    continue
                action = None
                if any(_um.checksum_unsupported(v["why"]) for v in fails.values()):
                    try:
                        changed = _um.leave_nextcloud_mode(l_)
                    except (OSError, _um.LocationError):
                        changed = False
                    # the running rclone still has the old mode: reconnect (not more than
                    # every 6 hours, so a different cause can't make it loop)
                    if changed or now - restarted.get(l_.id, 0) > 6 * 3600:
                        _um.systemctl("restart", "--no-block", l_.unit, check=False)
                        action = "reconnected"
                out.append((l_, fails, action))
            return out

        def done(results, _err):
            self._uploads_busy = False
            for l_, fails, action in results or []:
                n = len(fails)
                files = "%d file%s" % (n, "" if n == 1 else "s")
                if action == "reconnected":
                    self.settings.setValue("uploads/fix_restart/" + l_.id, _t.time())
                    self.notify(
                        "%s: the server turned down a checksum request after each upload, so "
                        "%s kept being sent again every 5 minutes (each one did reach the "
                        "server). Caracal switched the drive to a mode that doesn't ask and is "
                        "reconnecting it; the waiting files upload once more and then stop."
                        % (l_.name, files), warning=True, timeout=15000,
                        action=("Show uploads", self.in_explorer(
                            lambda w, l_=l_: w.show_uploads([l_]))))
                    continue
                stuck = {p: v for p, v in fails.items() if v["tries"] >= 3 and
                         (l_.id, p, v["why"]) not in self._upload_warned}
                if not stuck:
                    continue
                self._upload_warned |= {(l_.id, p, v["why"]) for p, v in stuck.items()}
                path, info = sorted(stuck.items())[0]
                more = len(stuck) - 1
                self.notify("%s: %s keeps failing to upload (try #%d: %s)%s." % (
                                l_.name, os.path.basename(path), info["tries"], info["why"],
                                (" and %d more" % more) if more else ""),
                            warning=True, timeout=15000,
                            action=("Show uploads", self.in_explorer(
                                lambda w, l_=l_: w.show_uploads([l_]))))
        run_async(self, work, done, busy=False)

    # -- network-aware locations ---------------------------------------------------------

    def _check_networks(self):
        from caracal import features, netaware, user_mounts
        locs = [l for l in self.locations if l.spec.get("networks")]
        if not locs or not features.on("features/network_aware") or \
                getattr(self, "_net_busy", False):
            return
        self._net_busy = True
        away = set(self._away)

        def work():
            active = netaware.active_networks()
            changes = []
            for l_ in locs:
                ok = netaware.allowed(l_.spec, active)
                if ok and l_.id in away and l_.state != "connected":
                    user_mounts.connect(l_)
                    changes.append((l_, "back"))
                elif not ok and l_.state in ("connected", "connecting"):
                    user_mounts.disconnect(l_)
                    changes.append((l_, "away"))
            return changes

        def done(changes, err):
            self._net_busy = False
            for l_, what in changes or []:
                if what == "away":
                    self._away.add(l_.id)
                    self.notify("Disconnected %s: this isn't one of its networks." % l_.name)
                else:
                    self._away.discard(l_.id)
                    self.notify("Reconnected %s." % l_.name)
            if changes:
                self.refresh()
        run_async(self, work, done, busy=False)

    # -- low space -----------------------------------------------------------------------

    def _check_low_space(self):
        from caracal import features, lowspace, user_mounts
        if not features.on("features/low_space"):
            return
        try:
            percent = float(self.settings.value("lowspace/percent", 10) or 10)
        except (TypeError, ValueError):
            percent = 10
        drives, locs = list(self.drives), list(self.locations)

        def quota(loc):
            return user_mounts.quota(loc) if loc.kind in user_mounts.RCLONE_KINDS else None

        def done(low, _err):
            from caracal.model import format_size
            today = time.strftime("%Y-%m-%d")
            for key, label, free, total in low or []:
                if self._lowspace_told.get(key) == today:
                    continue
                self._lowspace_told[key] = today
                self.notify("%s is almost full: %s free of %s." % (
                    label, format_size(free), format_size(total)), warning=True, timeout=10000)
        run_async(self, lambda: lowspace.check(drives, locs, percent, quota), done, busy=False)

    # -- what's new ----------------------------------------------------------------------

    def version_clicked(self):
        """The version number in a status bar: What's new, with a fresh update check whose
        result shows at the top of that window (Update now when there is one)."""
        self.show_whats_new(force=True)
        dlg = getattr(self, "_whats_new", None)
        if dlg is None:
            return
        if self.updates.update:
            dlg.set_update_state("available")
        elif self.updates.busy:
            if getattr(self.updates, "_checking", False):     # an automatic check: use it
                dlg.set_update_state("checking")
                self._check_for_whats_new = True
        else:
            dlg.set_update_state("checking")
            self._check_for_whats_new = True
            self.updates.check(manual=True)

    def can_install_update(self):
        upd = self.updates.update
        return bool(upd and self.updates.kind and updater.pick_assets(upd, self.updates.kind))

    def show_whats_new(self, force=False):
        from caracal import crashlog, whatsnew
        from caracal.whatsnew_ui import WhatsNewDialog
        show, seen = whatsnew.should_show(self.settings)
        if not force and (not show or crashlog.SAFE):
            return
        whatsnew.mark_seen(self.settings)
        if force and (not seen or whatsnew._vt(seen) >= whatsnew._vt(__version__)):
            seen = whatsnew.previous()
        old = getattr(self, "_whats_new", None)
        if old is not None and shiboken6.isValid(old):
            old.close()
        dlg = WhatsNewDialog(self, seen, self.dialog_parent())
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._whats_new = dlg
        dlg.show()
        dlg.raise_()

    # -- scheduled backups -------------------------------------------------------------

    def show_backups(self, parent=None, source=None):
        from caracal.backup_ui import BackupsDialog
        BackupsDialog(self, parent or self.dialog_parent(), source).exec()

    def _check_backups(self):
        from caracal import backup, features
        if not features.on("features/backups"):
            return
        for job in backup.load(self.settings):
            if job["id"] not in self.backups_running and backup.due(job):
                self.run_backup(job["id"], scheduled=True)

    def run_backup(self, job_id, scheduled=False, done_cb=None):
        from caracal import backup
        job = next((j for j in backup.load(self.settings) if j["id"] == job_id), None)
        if job is None or job_id in self.backups_running:
            return
        if scheduled and not (self._path_ready(job["source"]) and os.path.isdir(job["source"])
                              and self._path_ready(job["dest"])):
            # a drive isn't connected: try again at the next check, say so once a day
            today = time.strftime("%Y-%m-%d")
            if job.get("warned") != today:
                self._update_job(job_id, warned=today,
                                 last_result="Waiting: %s isn't available" % (
                                     job["source"] if not os.path.isdir(job["source"]) else job["dest"]))
                self.notify("Backup “%s” is waiting for its drive to be connected." % job["name"],
                            warning=True)
            return
        self.backups_running.add(job_id)
        self.set_task("backup-" + job_id, "Backing up “%s”" % job["name"])

        def done(stats, err):
            self.backups_running.discard(job_id)
            self.set_task("backup-" + job_id, None)
            if err:
                self._update_job(job_id, last_result="Failed: %s" % err,
                                 **({"last_run": time.time()} if not scheduled else {}))
                self.notify("Backup “%s” failed: %s" % (job["name"], err), warning=True,
                            action=("Open backups", lambda: self.show_backups()))
            else:
                self._update_job(job_id, last_run=time.time(), last_result=backup.summary(stats))
                if not scheduled or stats["errors"]:
                    self.notify("Backup “%s” done: %s." % (job["name"], backup.summary(stats)),
                                warning=bool(stats["errors"]))
            if done_cb:
                done_cb(stats, err)
        run_async(self, lambda: backup.run(job), done, busy=False)

    def _path_ready(self, path):
        """False when path is on a network drive that isn't connected right now (its empty
        mount folder would otherwise look like a real, empty folder)."""
        from caracal import fsinfo
        for d in list(self.drives) + list(self.locations):
            mp = (d.mount_point or "").rstrip("/")
            if mp and (path == mp or path.startswith(mp + "/")):
                return fsinfo.is_mounted(mp)
        return os.path.isdir(path) or os.path.isdir(os.path.dirname(path.rstrip("/")) or "/")

    def _update_job(self, job_id, **changes):
        from caracal import backup
        jobs = backup.load(self.settings)
        for j in jobs:
            if j["id"] == job_id:
                j.update(changes)
        backup.save(self.settings, jobs)

    def _cleanup_archive_views(self):
        """Remove read-only archive views (Open as folder) nobody has opened for a week."""
        from caracal.explorer import archview
        keep = [w.current_location() for w in self.explorers if hasattr(w, "current_location")]
        run_async(self, lambda: archview.cleanup(keep=keep), lambda *_: None, busy=False)

    def check_duplicates(self, notify=True):
        """Look for a server that's mounted twice (an old rclone service, a second location…)
        and show ⧉ in Explorer's status bar; notify once per folder."""
        from caracal import duplicates, features
        if not features.on("features/duplicate_check"):
            self.duplicates = []
            for w in list(self.explorers):
                w.set_duplicate_warning([])
            return
        locs = list(self.locations)

        def done(found, _err):
            try:
                dismissed = set(json.loads(self.settings.value("dup_dismissed", "[]") or "[]"))
            except ValueError:
                dismissed = set()
            self.duplicates = [d for d in found or [] if d["mount_point"] not in dismissed]
            for w in list(self.explorers):
                w.set_duplicate_warning(self.duplicates)
            new = {d["mount_point"] for d in self.duplicates} - self._dup_notified
            if new and notify:
                d = next(x for x in self.duplicates if x["mount_point"] in new)
                self.notify("%s is mounted twice (%s and %s)." % (
                    d["loc"].name, d["loc"].mount_point, d["mount_point"]), timeout=12000,
                    action=("Keep just one…", self.in_explorer(
                        lambda w, d=d: self.merge_duplicate(d, w))))
            self._dup_notified |= new
            self.check_tidy(notify)
        run_async(self, lambda: duplicates.find(locs), done, busy=False)

    # -- tidy up: a drive in a stray folder (~/SpazcatDrive2), old mount folders left behind --

    def _json_list(self, key):
        try:
            v = json.loads(self.settings.value(key, "[]") or "[]")
        except (TypeError, ValueError):
            v = []
        return [p for p in v if isinstance(p, str)] if isinstance(v, list) else []

    def check_tidy(self, notify=True):
        """Look for a drive left in a numbered or out-of-place folder and for leftover
        mount folders; show ⚑ in Explorer's status bar and notify once per folder."""
        from caracal import duplicates, features
        if not features.on("features/tidy_check"):
            self._set_tidy([])
            return
        locs = list(self.locations)
        prefer = str(self.settings.value("locations/root", "mnt") or "mnt")
        kept = self._json_list("tidy/kept")
        olds = self._json_list("tidy/old_mounts")
        skip = [d["mount_point"] for d in self.duplicates] + [d.mount_point for d in self.drives]
        try:
            from caracal import offline
            skip += [i.get("local", "") for i in offline.load(self.settings) if i.get("local")]
        except Exception:
            pass

        def work():
            return duplicates.tidy(locs, prefer, kept, olds, skip)

        def done(items, _err):
            self._set_tidy(items or [])
            told = set(self._json_list("tidy/notified"))
            new = [i for i in self.tidy_items if i["path"] not in told]
            if new and notify:
                self.notify(self._tidy_text(new[0]), timeout=12000,
                            action=("Tidy up…", self.in_explorer(
                                lambda w, it=new[0]: self.tidy_up(it, w))))
                self.settings.setValue("tidy/notified", json.dumps(
                    sorted(told | {i["path"] for i in new})))
        run_async(self, work, done, busy=False)

    def _set_tidy(self, items):
        self.tidy_items = list(items)
        for w in list(self.explorers):
            if hasattr(w, "set_tidy_items"):
                w.set_tidy_items(self.tidy_items)

    @staticmethod
    def _tidy_text(item):
        home = os.path.expanduser("~")
        short = lambda p: "~" + p[len(home):] if p.startswith(home + "/") else p  # noqa: E731
        loc = item.get("loc")
        if item["kind"] == "move":
            if os.path.dirname(item["target"]) == os.path.dirname(item["path"]):
                return "%s is mounted at %s; it could be renamed %s." % (
                    loc.name, short(item["path"]), os.path.basename(item["target"]))
            return "%s is mounted at %s; it could go in %s." % (loc.name, short(item["path"]),
                                                                short(item["target"]))
        if item.get("empty"):
            return "%s is an empty folder left over from %s." % (
                short(item["path"]), loc.name if loc else "an old drive")
        return "%s looks like an old copy of %s and still has files in it." % (
            short(item["path"]), loc.name if loc else "a drive")

    def _tidy_keep(self, path):
        kept = set(self._json_list("tidy/kept")) | {path}
        self.settings.setValue("tidy/kept", json.dumps(sorted(kept)))
        self.check_tidy(notify=False)

    def tidy_up(self, item, parent=None):
        """Explorer's ⚑ button: deal with one tidy-up item."""
        from caracal import duplicates
        parent = parent or self
        home = os.path.expanduser("~")
        short = lambda p: "~" + p[len(home):] if p.startswith(home + "/") else p  # noqa: E731
        loc = item.get("loc")
        box = QMessageBox(parent)
        box.setWindowTitle("Tidy up")
        box.setIcon(QMessageBox.Question)
        if item["kind"] == "move":
            same_dir = os.path.dirname(item["target"]) == os.path.dirname(item["path"])
            if same_dir:
                box.setText("<b>%s</b> is mounted at <b>%s</b>. Rename the folder to <b>%s</b>?"
                            % (loc.name, short(item["path"]), os.path.basename(item["target"])))
            else:
                box.setText("<b>%s</b> is mounted at <b>%s</b>. Move it to <b>%s</b>?"
                            % (loc.name, short(item["path"]), short(item["target"])))
            box.setInformativeText("The drive is disconnected for a moment and reconnected "
                                   "there. Your pins, indexed folders and saved searches "
                                   "follow it. Nothing on the drive changes.")
            move = box.addButton("Rename" if same_dir else "Move", QMessageBox.AcceptRole)
            also = None
            if item.get("also"):
                also = box.addButton("Move to %s" % short(item["also"]), QMessageBox.ActionRole)
            other = box.addButton("Choose another folder…", QMessageBox.ActionRole)
            keep = box.addButton("Keep it here", QMessageBox.RejectRole)
            box.addButton(QMessageBox.Cancel)
            move.setToolTip("Disconnect %s, reconnect it at %s, and update pins, indexed "
                            "folders and saved searches. Files on the drive don't change."
                            % (loc.name, short(item["target"])))
            if also is not None:
                also.setToolTip("Same, but put the drive at %s instead." % short(item["also"]))
            other.setToolTip("Pick any empty or new folder for %s." % loc.name)
            keep.setToolTip("Leave the drive where it is and stop suggesting this.")
            box.exec()
            if box.clickedButton() is move:
                self._move_location_to(loc, item["target"], parent)
            elif also is not None and box.clickedButton() is also:
                self._move_location_to(loc, item["also"], parent)
            elif box.clickedButton() is other:
                self.move_location(loc, parent)
            elif box.clickedButton() is keep:
                self._tidy_keep(item["path"])
            return
        where = (" (%s is at %s now)" % (loc.name, short(loc.mount_point))) if loc else ""
        if item.get("empty"):
            box.setText("<b>%s</b> is an empty folder left over from an old mount%s. "
                        "Remove it?" % (short(item["path"]), where))
            remove = box.addButton("Remove folder", QMessageBox.AcceptRole)
            keep = box.addButton("Keep it", QMessageBox.RejectRole)
            box.addButton(QMessageBox.Cancel)
            remove.setToolTip("Delete the empty folder. Only works while it's still empty.")
            keep.setToolTip("Leave the folder and stop mentioning it.")
            box.exec()
            if box.clickedButton() is remove:
                if not duplicates.remove_leftover(item["path"]):
                    QMessageBox.warning(parent, "Tidy up", "Couldn't remove %s. It may no "
                                        "longer be empty, or need admin rights (folders in "
                                        "/mnt)." % item["path"])
                self.check_tidy(notify=False)
            elif box.clickedButton() is keep:
                self._tidy_keep(item["path"])
            return
        from caracal import fsinfo
        box.setIcon(QMessageBox.Information)
        box.setText("<b>%s</b> isn't a drive%s, but it's named like one and has files in it."
                    % (short(item["path"]), where))
        connected = bool(loc and fsinfo.is_mounted(loc.mount_point))
        if connected:
            box.setInformativeText(
                "It may hold files saved while the drive wasn't connected, or be an old sync "
                "folder. <b>Merge into %s</b> compares it with the drive, copies over only "
                "what's missing or different (the drive's own files are never changed), then "
                "moves this folder to the Trash." % loc.name)
        else:
            box.setInformativeText(
                "It may hold files saved while the drive wasn't connected, or be an old sync "
                "folder. Connect %s to merge it in, or open it and move what you need."
                % (loc.name if loc else "the drive"))
        merge_b = box.addButton("Merge into %s…" % loc.name, QMessageBox.AcceptRole) \
            if connected else None
        open_b = box.addButton("Open folder", QMessageBox.ActionRole)
        keep = box.addButton("Stop showing this", QMessageBox.RejectRole)
        box.addButton(QMessageBox.Close)
        if merge_b is not None:
            merge_b.setToolTip("Compare this folder with %s (reads file details only, downloads "
                               "nothing), then show what would be copied before anything "
                               "changes." % loc.name)
        open_b.setToolTip("Open %s in a new tab to look through it yourself." % short(item["path"]))
        keep.setToolTip("Leave the folder alone and don't flag it in the status bar again.")
        if merge_b is not None:
            box.setDefaultButton(merge_b)
        box.exec()
        if merge_b is not None and box.clickedButton() is merge_b:
            self._merge_leftover(item, parent)
        elif box.clickedButton() is open_b:
            if self.explorers:
                self.explorers[-1].new_tab(item["path"])
            else:
                self.open_explorer(item["path"])
        elif box.clickedButton() is keep:
            self._tidy_keep(item["path"])

    def _merge_leftover(self, item, parent):
        """Tidy up → Merge: compare the leftover folder with its drive, copy what's missing or
        different, then (unless asked not to) move the folder to the Trash."""
        from caracal import duplicates
        src, loc = item["path"], item["loc"]
        dst = loc.mount_point
        home = os.path.expanduser("~")
        label = "~" + src[len(home):] if src.startswith(home + "/") else src
        state = {"stop": False, "done": 0, "total": 0}
        text = "Comparing %s with %s…" % (label, loc.name)
        wait = BackgroundProgress(text, "Cancel", 0, 0, parent)
        wait.setWindowTitle("Tidy up")
        wait.setMinimumDuration(300)
        wait.canceled.connect(lambda: state.update(stop=True))

        def tick():
            if state["total"]:
                wait.setMaximum(state["total"])
                wait.setValue(min(state["done"], state["total"]))
                wait.setLabelText("%s\n%s of %s files compared. Nothing is changed until you "
                                  "confirm.%s" % (text, format(state["done"], ","),
                                                  format(state["total"], ","), HIDE_NOTE))
                self.set_task("merge", "⟳ Comparing with %s · %d%%" % (
                    loc.name, 100 * state["done"] // max(1, state["total"])),
                    "%s of %s files compared." % (format(state["done"], ","),
                                                  format(state["total"], ",")), wait)
            else:
                wait.setLabelText("%s\nCounting files…%s" % (text, HIDE_NOTE))
                self.set_task("merge", "⟳ Comparing with %s · counting files" % loc.name,
                              text, wait)
        timer = QTimer(wait)
        timer.timeout.connect(tick)
        timer.start(250)
        tick()

        def planned(plan, err):
            stopped = state["stop"]                 # before the window goes away
            timer.stop()
            wait.finish()
            self.set_task("merge", None)
            if not stopped and not err and not parent_visible(parent):
                self.notify("Finished comparing %s with %s. Have a look at what would be "
                            "copied." % (label, loc.name))
            if stopped or isinstance(err, InterruptedError):
                return
            if err:
                QMessageBox.warning(parent, "Tidy up", "Couldn't compare the folders: %s" % err)
                return
            self._confirm_merge(item, plan, label, parent)
        run_async(self, lambda: duplicates.plan_merge(
            src, dst, should_stop=lambda: state["stop"],
            progress=lambda d, t: state.update(done=d, total=t)), planned)

    def _confirm_merge(self, item, plan, label, parent):
        from caracal.model import format_size
        src, loc = item["path"], item["loc"]
        n_copy, n_diff, n_same = len(plan["copy"]), len(plan["differ"]), len(plan["same"])
        files = lambda n: "%d file%s" % (n, "" if n == 1 else "s")  # noqa: E731
        lines = []
        if n_same:
            lines.append("%s already on %s (same size and date): nothing to do."
                         % (files(n_same), loc.name))
        if n_copy:
            lines.append("<b>%s %s on the drive</b>: copied to the same place."
                         % (files(n_copy), "isn't" if n_copy == 1 else "aren't"))
        if n_diff:
            lines.append("<b>%s differ%s</b> from the drive's copy: both are kept. This folder's "
                         "version is saved next to the drive's as “name (from old %s folder, date)”."
                         % (files(n_diff), "s" if n_diff == 1 else "", os.path.basename(src)))
        if plan.get("unread"):
            lines.append("%s in drive folders that couldn't be read right now: left in the "
                         "folder (run Merge again later for them)." % files(len(plan["unread"])))
        if plan["skipped"]:
            lines.append("%d link%s or special file%s left alone." % (
                len(plan["skipped"]), "" if len(plan["skipped"]) == 1 else "s",
                "" if len(plan["skipped"]) == 1 else "s"))
        box = QMessageBox(parent)
        box.setWindowTitle("Merge into %s" % loc.name)
        box.setIcon(QMessageBox.Question)
        todo = n_copy + n_diff
        box.setText("<b>%s</b> compared with <b>%s</b>" % (label, loc.name))
        box.setInformativeText("<br>".join("• " + l for l in lines) + "<br><br>" + (
            "%s to copy (%s). Afterwards the folder goes to the Trash, so it can be "
            "restored." % (files(todo), format_size(plan["bytes"])) if todo else
            "Everything in it is already on the drive. Move the folder to the Trash?"))
        room_note, no_room = self._merge_room(loc, plan["bytes"]) if todo else ("", False)
        if room_note:
            box.setInformativeText(box.informativeText() + "<br><br>" + room_note)
        detail = (["Copied (not on the drive):"] + ["  " + r for r in plan["copy"]] +
                  ["", "Kept as a second copy (differs):"] + ["  " + r for r in plan["differ"]] +
                  ["", "Couldn't be compared (left in the folder):"] +
                  ["  " + r for r in plan.get("unread", [])] +
                  ["", "Already on the drive:"] + ["  " + r for r in plan["same"]])
        box.setDetailedText("\n".join(detail))
        go = box.addButton("Copy and move folder to Trash" if todo else "Move folder to Trash",
                           QMessageBox.AcceptRole)
        only = box.addButton("Copy only", QMessageBox.ActionRole) if todo else None
        box.addButton(QMessageBox.Cancel)
        go.setToolTip("Copy the files listed under Show Details, check each copy's size, then "
                      "move %s to the Trash (you can restore it from there). If any copy "
                      "fails, the folder stays where it is." % label if todo else
                      "Move %s to the Trash. You can restore it from there." % label)
        if only is not None:
            only.setToolTip("Copy the same files but keep %s where it is." % label)
        if no_room:
            go.setEnabled(False)
            if only is not None:
                only.setEnabled(False)
        box.setDefaultButton(go)
        box.exec()
        clicked = box.clickedButton()
        if clicked is go:
            self._run_merge(item, plan, label, parent, trash_after=True)
        elif only is not None and clicked is only:
            self._run_merge(item, plan, label, parent, trash_after=False)

    @staticmethod
    def _merge_room(loc, need):
        """(note, blocked): files copied onto a files-on-demand drive wait in its local upload
        cache, so a big merge is paced: copying pauses while this computer is low on space
        and goes on as uploads finish. Never blocked up front (a 150 GB merge works with a
        few GB free; only one file at a time has to fit)."""
        import shutil as _sh
        from caracal import user_mounts as _um
        from caracal.model import format_size
        if loc.kind not in _um.RCLONE_KINDS or not loc.spec.get("vfs_full", True):
            return "", False
        d = _um.cache_dir(loc.id)
        while d and not os.path.isdir(d):
            d = os.path.dirname(d)
        try:
            free = _sh.disk_usage(d or "/").free
        except OSError:
            return "", False
        if need + MERGE_MARGIN > free:
            return ("This is more than the %s free on this computer. Files copied to %s wait "
                    "in its upload cache until they're uploaded, so the copy goes at the "
                    "speed of the upload: it pauses while space is short and carries on as "
                    "files reach %s. You can keep working; leave Caracal running until it "
                    "finishes." % (format_size(free), loc.name, loc.name)), False
        if need > 1024 ** 3:
            return ("%s of the free space on this computer is used by the upload cache until "
                    "the files reach %s; it's freed as they upload." % (format_size(need),
                                                                       loc.name)), False
        return "", False

    def _cache_room(self, loc, state):
        """room(size) for merge_into: wait until this computer has room for the next file in
        the drive's upload cache (uploads finishing free it). If nothing is uploading and it
        still doesn't fit, the drive's already-uploaded local copies are dropped once (as
        Free up space does); a file that still can't fit is skipped with an error."""
        import shutil as _sh
        from caracal import fsinfo as _fs, user_mounts as _um
        from caracal.model import format_size

        def where():
            d = _um.cache_dir(loc.id)
            while d and not os.path.isdir(d):
                d = os.path.dirname(d)
            return d or "/"

        def room(size):
            waited, freed = 0, False
            while True:
                try:
                    free = _sh.disk_usage(where()).free
                except OSError:
                    return
                if free >= size + MERGE_MARGIN:
                    state["note"] = ""
                    return
                if state["stop"]:
                    raise InterruptedError
                pending = _um.pending_uploads(loc.id)
                state["note"] = ("Waiting for uploads to %s to make room on this computer "
                                 "(%s free, %d file%s uploading)…" % (
                                     loc.name, format_size(free), pending,
                                     "" if pending == 1 else "s"))
                if not pending and waited >= 30:
                    if freed:
                        state["note"] = ""
                        raise OSError(28, "needs %s free on this computer, there's %s"
                                      % (format_size(size + MERGE_MARGIN), format_size(free)))
                    freed = True
                    try:
                        _um.free_up_space(loc)          # drop copies already uploaded
                    except Exception:  # noqa: BLE001 - then the file is skipped below
                        pass
                    for _i in range(60):
                        if _fs.is_mounted(loc.mount_point):
                            break
                        time.sleep(1)
                time.sleep(5)
                waited += 5
        return room

    def _run_merge(self, item, plan, label, parent, trash_after):
        from caracal import duplicates
        from caracal.explorer import fileops
        from caracal import user_mounts as _um
        from caracal.model import format_size
        src, loc = item["path"], item["loc"]
        state = {"stop": False, "done": 0, "total": max(1, plan["bytes"]), "file": "", "note": ""}
        prog = BackgroundProgress("Copying to %s…" % loc.name, "Cancel", 0, 1000, parent)
        prog.setWindowTitle("Merge into %s" % loc.name)
        prog.setMinimumDuration(300)
        prog.setMinimumWidth(520)
        prog.canceled.connect(lambda: state.update(stop=True))
        timer = QTimer(prog)

        def tick():
            prog.setValue(int(1000 * state["done"] / state["total"]))
            prog.setLabelText("Copying to %s… %s of %s\n%s%s" % (
                loc.name, format_size(state["done"]), format_size(plan["bytes"]),
                state["note"] or state["file"], HIDE_NOTE))
            pct = 100 * state["done"] // state["total"]
            self.set_task("merge", "⟳ %s into %s · %s of %s (%d%%)" % (
                "Waiting for uploads, merging" if state["note"] else "Merging", loc.name,
                format_size(state["done"]), format_size(plan["bytes"]), pct),
                state["note"] or state["file"], prog)
        timer.timeout.connect(tick)
        timer.start(250)
        tick()
        self.notify("Merging %s into %s (%s). Progress is in Explorer's status bar; you'll get "
                    "a notification when it's done." % (label, loc.name, format_size(plan["bytes"])))
        cloud = loc.kind in _um.RCLONE_KINDS
        room = self._cache_room(loc, state) if cloud and loc.spec.get("vfs_full", True) else None

        def work():
            res = duplicates.merge_into(
                src, loc.mount_point, plan, "old %s folder" % os.path.basename(src),
                should_stop=lambda: state["stop"], progress=lambda d, _t: state.update(done=d),
                room=room, status=lambda t: state.update(file=t), direct=cloud)
            res["trashed"] = False
            if trash_after and not res["errors"] and not plan.get("unread"):
                fileops.trash_item(src)
                res["trashed"] = True
            return res

        def done(res, err):
            timer.stop()
            prog.finish()
            self.set_task("merge", None)
            self.check_tidy(notify=False)
            if isinstance(err, InterruptedError):
                QMessageBox.information(parent, "Merge into %s" % loc.name,
                                        "Stopped. Files copied so far stay on the drive; %s "
                                        "wasn't touched." % label)
                return
            if err:
                QMessageBox.warning(parent, "Merge into %s" % loc.name, "%s" % err)
                return
            msg = "Copied %d file%s to %s." % (res["copied"], "" if res["copied"] == 1 else "s",
                                               loc.name)
            if res["trashed"]:
                msg += " %s is in the Trash." % label
            left = len(res["errors"]) + len(plan.get("unread", []))
            if left and trash_after:
                # keep only what still needs attention, so the folder shrinks to the problems
                merged = res["done"] + plan["same"]
                box = QMessageBox(QMessageBox.Warning, "Merge into %s" % loc.name,
                                  msg + " %s couldn't be copied or compared, so %s wasn't moved "
                                  "to the Trash." % (
                                      "%d file%s" % (left, "" if left == 1 else "s"), label),
                                  QMessageBox.NoButton, parent)
                box.setInformativeText(
                    "Remove the %s files that are on %s now from %s, leaving only the ones "
                    "listed under Show Details? Then Merge again (or open the folder) for the "
                    "rest." % (format(len(merged), ","), loc.name, label))
                box.setDetailedText("\n".join(res["errors"] + [
                    "%s: couldn't read that folder on the drive" % r
                    for r in plan.get("unread", [])]))
                rm = box.addButton("Remove merged files", QMessageBox.AcceptRole)
                rm.setToolTip("Deletes from %s only files whose copy on %s was checked (same "
                              "size). Files that failed stay." % (label, loc.name))
                box.addButton("Keep the folder as it is", QMessageBox.RejectRole)
                box.exec()
                if box.clickedButton() is rm:
                    run_async(self, lambda: duplicates.remove_merged(src, merged),
                              lambda _n, _e: self.check_tidy(notify=False))
            elif res["errors"]:
                box = QMessageBox(QMessageBox.Warning, "Merge into %s" % loc.name,
                                  msg + " %d file%s couldn't be copied." % (
                                      len(res["errors"]), "" if len(res["errors"]) == 1
                                      else "s"), QMessageBox.Ok, parent)
                box.setDetailedText("\n".join(res["errors"]))
                box.exec()
            else:
                self.notify(msg)
        run_async(self, work, done)

    def merge_duplicate(self, dup, parent=None):
        from caracal import duplicates
        from caracal.explorer.dialogs import FolderChoiceDialog
        loc = dup["loc"]
        if dup["other_kind"] == "sync":
            self._explain_sync_folder(dup, parent)
            return
        free = (loc.mount_point, dup["mount_point"])
        choices = []
        mnt = duplicates.suggested_folder(loc, "mnt")
        if duplicates.folder_free(mnt, free):
            choices.append((mnt, "%s  (recommended: outside your home folder)" % mnt))
        choices.append((dup["mount_point"], "%s  (where %s was)" % (dup["mount_point"],
                                                                    dup["other_label"])))
        choices.append((loc.mount_point, "%s  (where Caracal has it now)" % loc.mount_point))
        text = ("<b>%s</b> is mounted twice: by Caracal at <b>%s</b>, and by %s at <b>%s</b>. "
                "Both show the same files.<br><br>Keep just Caracal's, in this folder:<br>"
                "<small>%s is stopped and turned off (not deleted; it can be turned back on), "
                "and the empty folder it leaves is removed. No files are deleted.</small>"
                % (loc.name, loc.mount_point, dup["other_label"], dup["mount_point"],
                   dup["other_label"][:1].upper() + dup["other_label"][1:]))
        dlg = FolderChoiceDialog("Mounted twice", text, choices, parent or self,
                                 extra_buttons=(("Leave both", "leave"),))
        dlg.ok_button.setText("Keep one")
        if not dlg.exec():
            return
        if dlg.result_kind == "leave":
            try:
                dismissed = set(json.loads(self.settings.value("dup_dismissed", "[]") or "[]"))
            except ValueError:
                dismissed = set()
            self.settings.setValue("dup_dismissed", json.dumps(sorted(dismissed | {dup["mount_point"]})))
            self.check_duplicates(notify=False)
            return
        target = dlg.path()

        def work():
            duplicates.stop_other(dup)
            if target != loc.mount_point:
                return duplicates.move(loc, target)
            return loc

        def done(_new, err):
            if err:
                QMessageBox.warning(parent or self, "Mounted twice", str(err))
            else:
                for old in (loc.mount_point, dup["mount_point"]):
                    duplicates.rewrite_paths(self.settings, old, target)
                self._after_location_moved(loc.mount_point, target)
            self.refresh_async() if hasattr(self, "refresh_async") else self.refresh()
            QTimer.singleShot(3000, lambda: self.check_duplicates(notify=False))
        self._with_folder(target, lambda: run_async(self, work, done), parent)

    def _explain_sync_folder(self, dup, parent=None):
        """A Nextcloud/ownCloud desktop sync folder holds real local copies: Caracal never
        deletes it. Explain how to stop it, then offer to move Caracal's drive into place."""
        app = dup.get("app", "Nextcloud")
        box = QMessageBox(parent or self)
        box.setWindowTitle("Synced twice")
        box.setIcon(QMessageBox.Information)
        box.setText("<b>%s</b> is also synced by the %s desktop app into <b>%s</b>. That folder "
                    "holds real copies of your files, so Caracal won't touch it."
                    % (dup["loc"].name, app, dup["mount_point"]))
        box.setInformativeText(
            "To keep just Caracal's drive (files on demand, nothing stored twice):\n\n"
            "1. In the %s app: Settings → your account → the folder's ⋯ menu → Remove folder "
            "sync connection (or quit the app and remove it from Startup Applications).\n"
            "2. Make sure everything in %s has finished uploading, then delete that folder.\n"
            "3. Right-click %s in Explorer → Move to another folder…, if you want it there."
            % (app, dup["mount_point"], dup["loc"].name))
        hide = box.addButton("Stop showing this", QMessageBox.ResetRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is hide:
            try:
                dismissed = set(json.loads(self.settings.value("dup_dismissed", "[]") or "[]"))
            except ValueError:
                dismissed = set()
            self.settings.setValue("dup_dismissed", json.dumps(sorted(dismissed | {dup["mount_point"]})))
            self.check_duplicates(notify=False)

    def move_location(self, loc, parent=None):
        """Right-click a location → Move to another folder…"""
        from caracal import duplicates
        from caracal.explorer.dialogs import FolderChoiceDialog
        choices = []
        for where in ("mnt", "home"):
            p = duplicates.suggested_folder(loc, where)
            if p != loc.mount_point and duplicates.folder_free(p):
                choices.append((p, p + ("  (recommended)" if where == "mnt" else "")))
        dlg = FolderChoiceDialog("Move “%s”" % loc.name,
                                 "<b>%s</b> is mounted at <b>%s</b>. Mount it here instead:<br>"
                                 "<small>Your pins, indexed folders and saved searches follow "
                                 "it. Nothing on the drive changes.</small>"
                                 % (loc.name, loc.mount_point), choices, parent or self)
        dlg.ok_button.setText("Move")
        if not dlg.exec():
            return
        self._move_location_to(loc, dlg.path(), parent)

    def _move_location_to(self, loc, target, parent=None):
        from caracal import duplicates
        old = loc.mount_point

        def done(_new, err):
            if err:
                QMessageBox.warning(parent or self, "Move", str(err))
            else:
                duplicates.rewrite_paths(self.settings, old, target)
                self._after_location_moved(old, target)
            self.refresh()
            QTimer.singleShot(3000, lambda: self.check_tidy(notify=False))
        self._with_folder(target, lambda: run_async(self, lambda: duplicates.move(loc, target),
                                                    done), parent)

    def _with_folder(self, path, then, parent=None):
        """/mnt is root's: have the helper make the folder (one password prompt) first."""
        if path.startswith(("/mnt/", "/media/")) and not (os.path.isdir(path)
                                                          and os.access(path, os.W_OK)):
            if self.helper.busy:
                QMessageBox.information(parent or self, APP_NAME,
                                        "Caracal is busy; try again in a moment.")
                return
            self._after_helper = lambda _r: then()
            self._run("user-folder", {"path": path}, "Creating %s" % path)
        else:
            then()

    def _after_location_moved(self, old, new):
        olds = [p for p in self._json_list("tidy/old_mounts") if p != new]
        if old and old not in olds:
            self.settings.setValue("tidy/old_mounts", json.dumps((olds + [old])[-20:]))
        for w in list(self.explorers):
            w.location_moved(old, new)

    # -- drive health ---------------------------------------------------------------------

    def _record_health(self):
        """Note drops and reconnects for each drive (Drive health… shows them)."""
        from caracal import features, fsinfo, health
        if not features.on("features/drive_health", self.settings):
            return
        for d in list(self.drives) + list(self.locations):
            st = d.state
            if st in ("connected", "ready") and d.mount_point and \
                    fsinfo.is_unresponsive(d.mount_point):
                st = "not responding"
            if st not in ("connected", "disconnected", "failed", "not responding"):
                continue
            if self._health_last.get(d.id) != st:
                self._health_last[d.id] = st
                try:
                    health.record_state(d.id, st)
                except OSError:
                    pass

    def _probe_health(self):
        """Once a minute: how long each connected drive takes to answer."""
        from caracal import features, fsinfo, health
        if not features.on("features/drive_health", self.settings):
            return
        targets = [(d.id, d.mount_point) for d in list(self.drives) + list(self.locations)
                   if d.state == "connected" and d.mount_point
                   and not fsinfo.is_unresponsive(d.mount_point)]

        def work():
            for did, mp in targets:
                t = health.probe(mp)
                if t is not None:
                    health.record_latency(did, t)
        if targets:
            run_async(self, work, lambda *_a: None, busy=False)

    # -- offline copies ---------------------------------------------------------------------

    def sync_offline(self, only=None, force=False, done_cb=None):
        """Sync offline copies whose drive is reachable (every offline/interval minutes,
        or now for `only` / force)."""
        import time as _t
        from caracal import features, fsinfo, offline
        from caracal.explorer import fileops
        if not features.on("features/offline_copies", self.settings) or self._offline_running:
            return
        try:
            every = max(1, int(self.settings.value("offline/interval", 5))) * 60
        except (TypeError, ValueError):
            every = 300
        if not force and only is None and _t.monotonic() - self._offline_last < every:
            return
        items = [d for d in offline.load(self.settings) if only is None or d["id"] == only]
        if not items:
            return
        self._offline_running = True
        self.set_task("offline", "Syncing offline copies", delay_ms=2000)
        self._offline_last = _t.monotonic()

        def work():
            out = []
            for it in items:
                if not fsinfo.call(os.path.isdir, it["remote"], default=False, timeout=3.0):
                    out.append((it, None, "not reachable"))
                    continue
                try:
                    out.append((it, offline.sync(it, trash=fileops.trash_item), None))
                except offline.SyncError as exc:
                    out.append((it, None, str(exc)))
            return out

        def done(results, err):
            self._offline_running = False
            self.set_task("offline", None)
            msgs = []
            for it, res, why in results or []:
                name = os.path.basename(it["local"])
                if why and why != "not reachable" or (why and only is not None):
                    msgs.append("%s: %s" % (name, why))
                elif res and (res["conflicts"] or res["errors"]):
                    msgs.append("%s: %d conflict%s kept as copies%s" % (
                        name, res["conflicts"], "" if res["conflicts"] == 1 else "s",
                        ("; %d error(s)" % len(res["errors"])) if res["errors"] else ""))
            if msgs:
                self.notify("Offline copies — " + "; ".join(msgs), warning=True, timeout=10000)
            touched = [it["local"] for it, res, _why in results or [] if res]
            for w in list(self.explorers):
                if hasattr(w, "refresh_offline_nav"):
                    w.refresh_offline_nav()
                here = w.current_location()
                if any(here == p or here.startswith(p + "/") for p in touched):
                    w.refresh()
            if done_cb:
                done_cb(results, err)
            if self._offline_due:                  # a drive connected while this ran
                QTimer.singleShot(0, self._offline_reconnect)
        run_async(self, work, done, busy=False)

    def _offline_reconnect(self):
        """Sync an offline copy as soon as its drive connects (reads the mount table only, so
        it never wakes an automount)."""
        from caracal import features, fsinfo, offline
        if not hasattr(self, "_offline_due"):       # refresh() during __init__
            return
        if not features.on("features/offline_copies", self.settings) or \
                not features.on("features/offline_sync_on_connect", self.settings):
            return
        items = offline.load(self.settings)
        if not items:
            return
        mps = [d.mount_point for d in self.drives] + \
            [l_.mount_point for l_ in getattr(self, "locations", [])]
        for it in offline.newly_reachable(items, mps, fsinfo.is_mounted, self._offline_up):
            self._offline_due.add(it["id"])
        if self._offline_due and not self._offline_running:
            self.sync_offline(only=self._offline_due.pop(), force=True)

    def show_health(self, drive, parent=None):
        from caracal.explorer.dialogs import HealthDialog
        HealthDialog(drive, parent or self).exec()

    def _look_for_rclone_mounts(self):
        """Mention (once per mount) rclone mounts set up outside Caracal that it can take over."""
        from caracal import user_mounts as _um

        def done(found, _err):
            import json as _json
            try:
                seen = set(_json.loads(self.settings.value("rclone_seen", "[]") or "[]"))
            except ValueError:
                seen = set()
            new = [m for m in found or [] if m["unit"] not in seen]
            if new:
                self.notify("Found an rclone mount Caracal can manage (%s). Import it to add "
                            "files on demand, status and upload tracking."
                            % ", ".join(m["mount_point"] for m in new), timeout=12000,
                            action=("Import rclone mounts…", self.in_explorer(
                                lambda w: w.import_rclone_mounts())))
                self.settings.setValue("rclone_seen", _json.dumps(sorted(seen | {m["unit"] for m in new})))
        run_async(self, _um.find_rclone_mounts, done, busy=False)

    def _check_mounts(self):
        from caracal import mountcheck
        if getattr(self, "_mount_check_running", False):
            return
        self._mount_check_running = True

        def done(results, _err):
            self._mount_check_running = False
            self.set_stuck_mounts(mountcheck.stuck(results or []))
        run_async(self, mountcheck.check, done, busy=False)

    def set_stuck_mounts(self, stuck):
        self.stuck_mounts = list(stuck)
        new = {m["path"] for m in stuck} - self._stuck_notified
        from caracal import features
        if new and features.on("features/mount_warnings"):
            self.notify("A network mount stopped answering (%s). It can stop apps — including "
                        "Flatpak apps — from opening." % ", ".join(sorted(new)), warning=True,
                        timeout=12000, action=("Check network mounts…", self.show_mount_check))
        self._stuck_notified = {m["path"] for m in stuck}
        for w in list(self.explorers):
            w.set_stuck_warning(self.stuck_mounts)

    def show_index_status(self):
        """Fast search index status (every indexed drive/folder: state, counts, updated)."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout
        from caracal.index_page import IndexPage
        dlg = QDialog(self.dialog_parent())
        dlg.setWindowTitle("Fast search index")
        lay = QVBoxLayout(dlg)
        lay.addWidget(IndexPage(self.index, lambda: self.open_search(), dlg))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(760, 460)
        dlg.exec()

    def show_mount_check(self):
        from caracal.mountcheck_dialog import MountCheckDialog
        MountCheckDialog(self, self.dialog_parent()).exec()

    def set_task(self, key, text=None, tip="", dialog=None, delay_ms=0):
        """A long job in the list of background tasks (None: it's over). text may end in
        "(42%)" or "· 42%"."""
        import re
        from caracal import tasks
        t = self.tasks.get(key)
        if text is None:
            if t is not None:
                tasks.hub().remove(self.tasks.pop(key))
            return
        if t is None:
            t = self.tasks[key] = tasks.hub().add(tasks.Task(text), delay_ms)
        pct = re.search(r"\s*(?:\((\d+)%\)|· (\d+)%)$", text)
        t.open = (lambda: (dialog.show(), dialog.raise_(), dialog.activateWindow())) \
            if dialog is not None else None
        tasks.hub().update(t, title=(text[:pct.start()] if pct else text).lstrip("⟳ "), detail=tip,
                           fraction=int(pct.group(1) or pct.group(2)) / 100 if pct else -1.0)

    def notify(self, message, warning=False, timeout=6000, action=None):
        """Desktop notification (with a button for `action`, a (label, callable) pair),
        also kept in the notification center (🔔) so it can be read and acted on later."""
        return self.notice_hub.post(message, warning, timeout, action)

    def show_notices(self, parent=None):
        return self.notice_hub.show(parent)

    def in_explorer(self, fn):
        """A notification's step that happens in Explorer: an open window (or a new one)."""
        def run():
            w = self.explorers[-1] if self.explorers else self.open_explorer()
            w.raise_()
            w.activateWindow()
            fn(w)
        return run

    def _notify_changes(self):
        states = {d.id: (d.name, d.state) for d in self.drives}
        prev, self._prev_states = self._prev_states, states
        if prev is None or not setting(self.settings, "notify_failures"):
            return
        for drive_id, (name, state) in states.items():
            old = prev.get(drive_id, (name, None))[1]
            if state == "failed" and old not in (None, "failed"):
                self.notify("%s failed to connect." % name, warning=True, timeout=8000,
                            action=("Show drives", self.show_window))
            elif old == "connected" and state == "disconnected" and not self._pending:
                self.notify("%s was disconnected." % name)
            elif old == "failed" and state == "connected" and not self._pending:
                self.notify("%s is connected again." % name)

    def show_window(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if not self._quitting and setting(self.settings, "explorer_mode"):
            # Explorer mode: this is just the drive manager; Caracal keeps running.
            event.ignore()
            self.hide()
            return
        if (not self._quitting and self.tray is not None
                and setting(self.settings, "close_to_tray")):
            event.ignore()
            self.hide()
            if not setting(self.settings, "tray_hint_shown"):
                self.tray.showMessage(APP_NAME, "Caracal is still running in the system tray. "
                                      "Use Quit in the tray menu to exit.",
                                      QSystemTrayIcon.Information, 6000)
                self.settings.setValue("tray_hint_shown", True)
            return
        event.accept()
        self.quit()

    def _restore_window_state(self):
        geo = self.settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        hdr = self.settings.value("window/columns")
        if hdr is not None:
            self.tree.header().restoreState(hdr)

    def _save_window_state(self):
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/columns", self.tree.header().saveState())

    def hideEvent(self, event):
        self._save_window_state()
        super().hideEvent(event)

    def open_search(self, query="", folder=""):
        if self.search_window is None:
            from caracal.search_window import SearchWindow
            self.search_window = SearchWindow(lambda: self.drives)
        self.search_window.open_search(query, folder)

    def quit(self):
        from caracal.editor import window as notepad
        if not notepad.close_all():       # unsaved Notepad changes: the user cancelled
            return
        self.save_session()
        from caracal import settings_io
        settings_io.bounded(settings_io.sync_out, self.settings)
        self.index.stop()
        if self.search_window is not None:
            self.search_window.close()
        self._save_window_state()
        self.notice_hub.stop()
        self._quitting = True
        if self.tray is not None:
            self.tray.hide()
        QApplication.instance().quit()

    def _check_deps(self):
        missing = deps.missing()
        if not missing:
            return
        lines = "\n".join("• %s — needed for %s" % (t, p) for t, p, _f, _d in missing)
        box = QMessageBox(QMessageBox.Warning, APP_NAME,
                          "Some system tools Caracal needs are missing.", parent=self)
        box.setInformativeText(lines + "\n\nInstall them with:\n" + deps.install_hint(missing))
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        QTimer.singleShot(0, box.exec)

    # -- construction -----------------------------------------------------

    def _build_actions(self):
        st = QStyle.StandardPixmap
        self.act_add = QAction(_icon(self, "list-add", st.SP_FileDialogNewFolder),
                               "&Map network drive…", self)
        self.act_add.setShortcut(QKeySequence.New)
        self.act_add.triggered.connect(self.add_drive)
        self.act_connect = QAction(_icon(self, "network-connect", st.SP_DialogApplyButton),
                                   "&Connect", self)
        self.act_connect.triggered.connect(lambda: self._run_on_selected("connect"))
        self.act_disconnect = QAction(_icon(self, "network-disconnect", st.SP_DialogCancelButton),
                                      "&Disconnect", self)
        self.act_disconnect.triggered.connect(lambda: self._run_on_selected("disconnect"))
        self.act_edit = QAction(_icon(self, "document-properties", st.SP_FileDialogDetailedView),
                                "&Edit…", self)
        self.act_edit.triggered.connect(self.edit_drive)
        self.act_remove = QAction(_icon(self, "list-remove", st.SP_TrashIcon), "&Remove…", self)
        self.act_remove.setShortcut(QKeySequence.Delete)
        self.act_remove.triggered.connect(self.remove_drive)
        self.act_open = QAction(_icon(self, "folder-open", st.SP_DirOpenIcon), "&Open folder", self)
        self.act_open.triggered.connect(self.open_folder)
        self.act_refresh = QAction(_icon(self, "view-refresh", st.SP_BrowserReload), "Re&fresh", self)
        self.act_refresh.setShortcut(QKeySequence.Refresh)
        self.act_refresh.triggered.connect(self.refresh)
        self.act_prefs = QAction(_icon(self, "preferences-system", st.SP_FileDialogContentsView),
                                 "&Preferences…", self)
        self.act_prefs.setShortcut(QKeySequence.Preferences)
        self.act_prefs.triggered.connect(self.preferences)
        self.act_search = QAction(_icon(self, "system-search", st.SP_FileDialogContentsView),
                                  "&Search…", self)
        self.act_search.setShortcut(QKeySequence.Find)
        self.act_search.setToolTip("Search files on indexed network drives")
        self.act_search.triggered.connect(lambda: self.open_search())
        self.act_duplicate = QAction(_icon(self, "edit-copy", st.SP_FileIcon), "D&uplicate…", self)
        self.act_duplicate.triggered.connect(self.duplicate_drive)
        self.act_password = QAction(_icon(self, "dialog-password", st.SP_DialogYesButton),
                                    "Change &password…", self)
        self.act_password.triggered.connect(lambda: self.change_password())
        self.act_log = QAction(_icon(self, "text-x-generic", st.SP_FileDialogInfoView),
                               "Show &log", self)
        self.act_log.triggered.connect(self.show_log)
        self.act_connect_all = QAction("Connect &all", self)
        self.act_connect_all.triggered.connect(lambda: self.run_all("connect"))
        self.act_disconnect_all = QAction("Disconnect a&ll", self)
        self.act_disconnect_all.triggered.connect(lambda: self.run_all("disconnect"))
        self.act_fstab_copy = QAction("Copy as Caracal drive…", self)
        self.act_fstab_copy.triggered.connect(self.copy_fstab_entry)
        self.act_export = QAction("&Export drives…", self)
        self.act_export.triggered.connect(self.export_drives)
        self.act_import = QAction("&Import drives…", self)
        self.act_import.triggered.connect(self.import_drives)
        self.act_quit = QAction("&Quit", self)
        self.act_quit.setShortcut(QKeySequence.Quit)
        self.act_quit.triggered.connect(self.quit)
        self.act_changelog = QAction("&Changelog", self)
        self.act_changelog.triggered.connect(self.show_changelog)
        self.act_check_updates = QAction("Check for &updates…", self)
        self.act_check_updates.triggered.connect(lambda: self.updates.check(manual=True))
        self.act_about = QAction("&About %s" % APP_NAME, self)
        self.act_about.triggered.connect(self.about)
        self.drive_actions = (self.act_connect, self.act_disconnect, self.act_edit,
                              self.act_remove, self.act_open)

    def _build_ui(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(self.act_add)
        m.addAction(self.act_search)
        m.addSeparator()
        m.addAction(self.act_import)
        m.addAction(self.act_export)
        m.addSeparator()
        self.act_backups = m.addAction("&Backups…", lambda: self.show_backups())
        m.addAction(self.act_prefs)
        m.addSeparator()
        m.addAction(self.act_quit)
        m = mb.addMenu("&Drive")
        for a in self.drive_actions:
            m.addAction(a)
        m.addAction(self.act_duplicate)
        m.addAction(self.act_password)
        m.addAction(self.act_log)
        m.addSeparator()
        m.addAction(self.act_connect_all)
        m.addAction(self.act_disconnect_all)
        m.addSeparator()
        m.addAction(self.act_refresh)
        m = mb.addMenu("&Help")
        self.act_whats_new = m.addAction("What's new in Caracal %s" % __version__,
                                         lambda: self.show_whats_new(force=True))
        m.addAction(self.act_changelog)
        self.act_support = m.addAction("Copy support info", self.copy_support_info)
        m.addAction(self.act_check_updates)
        self.act_go_back = m.addAction("Go back to the previous version…", self.go_back)
        self.act_restart_normal = m.addAction("Restart normally (leave safe mode)", self.restart)
        self.act_restart_normal.setVisible(False)
        m.aboutToShow.connect(self._help_menu_shown)
        m.addSeparator()
        m.addAction(self.act_about)

        tb = QToolBar("Main")
        tb.setObjectName("main-toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.addAction(self.act_add)
        tb.addAction(self.act_search)
        tb.addSeparator()
        tb.addAction(self.act_connect)
        tb.addAction(self.act_disconnect)
        tb.addAction(self.act_open)
        tb.addAction(self.act_edit)
        tb.addAction(self.act_remove)
        self.addToolBar(tb)

        # Managed drives
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Remote", "Local folder", "Status", "Space"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemSelectionChanged.connect(self._update_actions)
        self.tree.itemDoubleClicked.connect(lambda *_: self._double_click())
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hdr.resizeSection(0, 180)
        hdr.resizeSection(2, 160)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch(1)
        msg = QLabel("No network drives yet.\nMap an SMB or NFS share to see it here.")
        msg.setAlignment(Qt.AlignCenter)
        el.addWidget(msg)
        btn = QPushButton(self.act_add.icon(), "Map network drive…")
        btn.clicked.connect(self.add_drive)
        el.addWidget(btn, 0, Qt.AlignCenter)
        el.addStretch(2)

        self.stack = QStackedWidget()
        self.stack.addWidget(empty)
        self.stack.addWidget(self.tree)

        # fstab (read-only)
        fstab_page = QWidget()
        fl = QVBoxLayout(fstab_page)
        note = QLabel("Network mounts defined in /etc/fstab. Shown read-only — "
                      "Caracal never edits /etc/fstab.")
        note.setWordWrap(True)
        fl.addWidget(note)
        self.fstab_tree = QTreeWidget()
        self.fstab_tree.setHeaderLabels(["Remote", "Local folder", "Type", "Mounted", "Options"])
        self.fstab_tree.setRootIsDecorated(False)
        self.fstab_tree.setAlternatingRowColors(True)
        self.fstab_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.fstab_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.fstab_tree.customContextMenuRequested.connect(self._fstab_menu)
        self.fstab_tree.itemSelectionChanged.connect(
            lambda: self.fstab_copy_btn.setEnabled(bool(self.fstab_tree.selectedItems())))
        fl.addWidget(self.fstab_tree)
        row = QHBoxLayout()
        row.addStretch(1)
        self.fstab_copy_btn = QPushButton("Copy as Caracal drive…")
        self.fstab_copy_btn.setToolTip("Create a Caracal drive with the same settings. "
                                       "The fstab entry itself is left alone.")
        self.fstab_copy_btn.setEnabled(False)
        self.fstab_copy_btn.clicked.connect(self.copy_fstab_entry)
        row.addWidget(self.fstab_copy_btn)
        fl.addLayout(row)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.stack, "Network drives")
        from caracal.index_page import IndexPage
        self.index_page = IndexPage(self.index, lambda: self.open_search())
        self.tabs.addTab(self.index_page, "Search index")
        self.tabs.addTab(fstab_page, "System mounts (fstab)")
        self.setCentralWidget(self.tabs)

        self.summary_label = QLabel()
        self.statusBar().addWidget(self.summary_label)
        self.version_label = QLabel()
        self.version_label.setTextFormat(Qt.RichText)
        self.version_label.linkActivated.connect(lambda _l: self.version_clicked())
        from caracal.notices_ui import BellButton
        self.bell = BellButton(self.notices, lambda _b: self.show_notices(), self)
        self.statusBar().addPermanentWidget(self.bell)
        self.statusBar().addPermanentWidget(self.version_label)

    def _apply_settings(self):
        apply_theme(setting(self.settings, "theme"))
        if hasattr(self, "dot_timer"):
            self._refresh_version_label()                  # flash on/off may have changed
        self.timer.start(setting(self.settings, "refresh_seconds") * 1000)
        if self.tray is not None or self.isVisible():
            self._update_tray()
        self._update_tray_status()

    # -- data -------------------------------------------------------------

    def selected(self):
        items = self.tree.selectedItems()
        if not items:
            return None
        drive_id = items[0].data(0, Qt.UserRole)
        return next((d for d in self.drives if d.id == drive_id), None)

    @staticmethod
    def _gather_state():
        """Everything refresh() reads from the system (unit files, systemctl, fstab, the
        user's locations). Safe to run in a worker thread."""
        from caracal import user_mounts as _um
        drives = load_drives()
        refresh_states(drives)
        locations = _um.load_locations()
        _um.refresh_states(locations)
        return drives, load_fstab(), locations

    def _refresh_in_background(self):
        """The periodic refresh: systemctl runs in a worker so a busy system (e.g. while
        the network changes) can't stall the windows."""
        if self._refresh_inflight:
            return
        self._refresh_inflight = True

        def done(state, _err):
            self._refresh_inflight = False
            if state is not None:
                self.refresh(state)
        run_async(self, self._gather_state, done, busy=False)

    def refresh(self, state=None):
        current = self.selected()
        current_id = current.id if current else None
        drives, fstab, locations = state if isinstance(state, tuple) else self._gather_state()
        self.drives = drives
        self.locations = locations
        try:
            self._record_health()
        except Exception:         # the health history must never stop Caracal from working
            pass
        self.index.update_drives(self.drives)
        err = bookmarks.sync(self.drives + locations, self.settings)
        if err:
            self.statusBar().showMessage(err, 8000)

        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        failed = QBrush(QColor(200, 40, 40))
        for d in self.drives:
            usage = self._usage.get(d.id) if d.state == "connected" else None
            item = QTreeWidgetItem([d.name, d.remote, d.mount_point,
                                    STATE_LABELS.get(d.state, d.state),
                                    format_usage(*usage) if usage else ""])
            item.setData(0, Qt.UserRole, d.id)
            item.setToolTip(1, d.remote)
            item.setToolTip(3, "Reconnects at startup" if d.enabled
                            else "Does not reconnect at startup")
            if d.state == "failed":
                item.setForeground(3, failed)
            self.tree.addTopLevelItem(item)
            if d.id == current_id:
                item.setSelected(True)
        self.tree.setUpdatesEnabled(True)
        self.stack.setCurrentIndex(1 if self.drives else 0)

        sel = self.fstab_tree.selectedItems()
        sel_target = sel[0].text(1) if sel else None
        self.fstab_tree.clear()
        self.fstab_entries = fstab
        for i, e in enumerate(self.fstab_entries):
            item = QTreeWidgetItem([e.source, e.target, e.kind, "Yes" if e.mounted else "No",
                                    e.options])
            item.setData(0, Qt.UserRole, i)
            self.fstab_tree.addTopLevelItem(item)
            if e.target == sel_target:
                item.setSelected(True)
        connected = sum(1 for d in self.drives if d.state == "connected")
        failed = sum(1 for d in self.drives if d.state == "failed")
        summary = "%d of %d connected" % (connected, len(self.drives)) if self.drives else ""
        if failed:
            summary += " · %d failed" % failed
        self.summary_label.setText(summary)
        self._refresh_usage()
        self._update_actions()
        self._notify_changes()
        self._offline_reconnect()
        if self.tray is None and self.isVisible() and self.tray_wanted():
            self._update_tray()  # e.g. the tray host appeared after we started
        self._update_tray_status()
        self._notify_drive_listeners()
        self._probe_faster()

    def _notify_drive_listeners(self):
        for fn in list(self.drive_listeners):
            try:
                fn()
            except RuntimeError:          # window already deleted
                self.drive_listeners.remove(fn)

    def _probe_faster(self):
        """In the background, look for SMB drives whose server also exports the folder over
        NFS (usually faster from Linux). Results show in Explorer's navigation pane."""
        from caracal import fastpath
        if not hasattr(self, "faster"):
            self.faster = {}            # drive id -> "server:/export"
            self._probing = set()
        for d in self.drives:
            server = d.spec.get("server", "")
            if d.kind != "smb" or not server or d.id in self._probing:
                continue
            self._probing.add(d.id)

            def done(res, _err, d=d, server=server):
                # only where the server lets this computer in (else the tip leads nowhere)
                if res and res.get("export") and res.get("allowed") is not False:
                    self.faster[d.id] = "%s:%s" % (server, res["export"])
                    self._notify_drive_listeners()
            run_async(self, lambda s=server, sh=d.spec.get("share", ""):
                      fastpath.nfs_alternative(s, sh), done, busy=False)

    def _update_actions(self):
        d = self.selected()
        busy = self.helper.busy
        self.act_add.setEnabled(not busy)
        self.act_edit.setEnabled(bool(d) and not busy)
        self.act_remove.setEnabled(bool(d) and not busy)
        self.act_connect.setEnabled(bool(d) and not busy and d.state != "connected")
        self.act_disconnect.setEnabled(bool(d) and not busy
                                       and d.state in ("connected", "ready", "connecting", "failed"))
        self.act_open.setEnabled(bool(d) and d.state in ("connected", "ready"))
        self.act_duplicate.setEnabled(bool(d) and not busy)
        self.act_password.setEnabled(bool(d) and not busy and d.kind == "smb"
                                     and not d.spec.get("smb", {}).get("guest")
                                     and not d.spec.get("smb", {}).get("kerberos"))
        self.act_log.setEnabled(bool(d))
        self.act_connect_all.setEnabled(bool(self.drives) and not busy)
        self.act_disconnect_all.setEnabled(bool(self.drives) and not busy)

    # -- actions ----------------------------------------------------------

    def _run(self, command, payload, label, drive_id=None):
        self._pending = label
        self._pending_drive = drive_id
        self.statusBar().showMessage(label + "…")
        self.helper.run(command, payload)
        self._update_actions()

    def _helper_done(self, ok, error, reply):
        if self._updating:
            self._updating = False
            if self._restart_pending:          # the package told us to restart meanwhile
                self.restart()
                return
        label, self._pending = self._pending, ""
        drive_id, self._pending_drive = self._pending_drive, None
        after, self._after_helper = self._after_helper, None
        if ok and after:
            self.statusBar().showMessage(label + " — done.", 5000)
            after(reply)
            self.refresh()
            if self._import_queue:
                QTimer.singleShot(0, self._next_import)
            return
        if ok and reply.get("failed"):
            names = {d.id: d.name for d in self.drives}
            lines = ["%s: %s" % (names.get(i, i), msg.partition("\n\n")[0])
                     for i, msg in reply["failed"].items()]
            QMessageBox.warning(self, APP_NAME, "%s — some drives failed:\n\n%s"
                                % (label, "\n".join(lines)))
        elif ok:
            self.statusBar().showMessage(label + " — done.", 5000)
        else:
            self.statusBar().showMessage(label + " — failed.", 5000)
            if not self.isVisible():
                self.show_window()
            box = QMessageBox(QMessageBox.Warning, APP_NAME, label + " failed.", parent=self)
            first, _, rest = error.partition("\n\n")
            old = getattr(self, "_switch_fallback", None)
            if old:
                self._switch_fallback = None
                from caracal.model import format_remote
                k = old.get("type", "smb")
                other = "SMB" if k == "nfs" else "NFS"
                was = format_remote(k, old.get("server", ""), old.get("share", ""))
                first += ("\n\nThe %s version (%s) was already removed. Edit the %s drive to "
                          "fix it, or switch it back (right-click → Switch to %s)."
                          % (k.upper(), was, other, k.upper()))
            box.setInformativeText(first)
            if rest:
                box.setDetailedText(rest)
            drive = next((d for d in self.drives if d.id == drive_id), None)
            fix = None
            if drive is not None and drive.kind == "smb" and is_auth_error(error) \
                    and not drive.spec.get("smb", {}).get("guest"):
                fix = box.addButton("Update password…", QMessageBox.ActionRole)
                box.addButton(QMessageBox.Close)
            box.exec()
            if fix is not None and box.clickedButton() is fix:
                QTimer.singleShot(0, lambda: self.change_password(drive))
        self.refresh()
        if self._import_queue:
            QTimer.singleShot(0, self._next_import)

    def _taken(self):
        return [d.mount_point for d in self.drives]

    # -- Explorer integration -----------------------------------------------

    def open_explorer(self, path=None):
        from caracal.explorer.window import ExplorerWindow
        win = ExplorerWindow(self, path)
        self.explorers.append(win)
        win.destroyed.connect(lambda *_: self.explorers.remove(win) if win in self.explorers else None)
        win.show()
        win.raise_()
        win.activateWindow()
        return win

    def show_default(self):
        """What a plain launch does: Explorer in explorer mode, else the drives window."""
        if setting(self.settings, "explorer_mode"):
            self.open_explorer_or_restore()
        else:
            self.show_window()

    # -- reopening Explorer windows where you left off ----------------------------------

    def restore_mode(self):
        """explorer/restore_windows: "open" (default: when Caracal is opened and no Explorer
        window is open), "login" (also right after login) or "off"."""
        from caracal import features
        if not features.on("features/session_restore", self.settings):
            return "off"
        v = str(self.settings.value("explorer/restore_windows", "open") or "open")
        return v if v in ("open", "login", "off") else "open"

    def saved_session(self):
        import json
        try:
            data = json.loads(self.settings.value("explorer/session", "") or "[]")
        except ValueError:
            return []
        return [w for w in data if isinstance(w, dict) and w.get("tabs")] if isinstance(data, list) else []

    def save_session(self, windows=None):
        """Remember the open Explorer windows (tabs, split view, size). Called on quit and
        when the last window closes; nothing open means the last saved set stays."""
        import json
        if windows is None:
            windows = [w.restore_state() for w in self.explorers
                       if w.isVisible() and not getattr(w, "embedded", False)]
        if windows:
            self.settings.setValue("explorer/session", json.dumps(windows))

    def explorer_closing(self, win):
        """An Explorer window is closing: if it's the last one, it's what reopens next time."""
        if not any(w is not win and w.isVisible() for w in self.explorers):
            try:
                self.save_session([win.restore_state()])
            except Exception:
                pass

    def open_explorer_or_restore(self):
        if not self.explorers and self.restore_mode() != "off":
            windows = self.saved_session()
            if windows and self.restore_session(windows):
                return self.explorers[-1]
        return self.open_explorer()

    def restore_session(self, windows):
        """Open Explorer windows as saved (tabs, current tab, split view, size). True if any
        window came back."""
        from PySide6.QtCore import QByteArray
        opened = False
        for w in windows:
            # a tab on a USB drive that's been unplugged (or a deleted folder) is
            # dropped instead of greeting you with "Can't find …"
            from caracal.explorer.places import gone
            tabs = [t for t in w.get("tabs") or [] if t and not gone(t)]
            if not tabs and w.get("tabs"):
                tabs = ["caracal:thispc"]
            try:
                x = self.open_explorer(tabs[0] if tabs else None)
                for loc in tabs[1:]:
                    x.new_tab(loc)
                if w.get("current") in tabs:
                    x.tabbar.setCurrentIndex(tabs.index(w["current"]))
                if w.get("geometry"):
                    x.restoreGeometry(QByteArray.fromBase64(w["geometry"].encode()))
                if w.get("split") and not gone(w["split"]):
                    x.set_split(True, remember=False)
                    if x.other is not None:
                        x.other.go(w["split"])
                elif x.other is not None:
                    x.set_split(False, remember=False)
                opened = True
            except Exception:      # a window that can't come back shouldn't stop the rest
                continue
        return opened

    def refresh_soon(self):
        QTimer.singleShot(600, self.refresh)

    def apply_explorer_settings(self):
        from caracal.explorer import theme as xtheme
        xtheme.reload()
        try:
            from caracal.icons import apply_app_icon
            apply_app_icon(self.settings)
        except Exception:
            pass
        for w in list(self.explorers):
            w.update_window_icon()
            w.set_title(w.windowTitle())     # "Add “Caracal” to window titles" may have changed
            w.apply_appearance()
            w.apply_layout()
            w._apply_hidden()
            for side in (w, getattr(w, "other", None)):
                if side is not None and hasattr(side, "_shortcuts"):
                    side._shortcuts()

    def browse_and_add(self):
        from caracal.browse import BrowseDialog
        from caracal.model import format_remote
        dlg = BrowseDialog(parent=self.explorers[-1] if self.explorers else self)
        if dlg.exec() and dlg.result_share():
            kind, server, share = dlg.result_share()
            self.add_drive(format_remote(kind, server, share), kind)

    def edit_drive_obj(self, d):
        self._select_drive(d)
        self.edit_drive()

    def remove_drive_obj(self, d):
        self._select_drive(d)
        self.remove_drive()

    def _select_drive(self, d):
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setSelected(item.data(0, Qt.UserRole) == d.id)

    def add_drive(self, address="", kind=None):
        template = None
        if address or kind:
            from caracal.model import parse_address
            addr = parse_address(address, kind or "smb") if address else None
            template = {"type": (addr.kind if addr and addr.kind else kind) or "smb"}
            if addr and addr.valid:
                template.update(server=addr.server, share=addr.share, name="%s on %s" % (
                    ([p for p in addr.share.split("/") if p] or [addr.share])[-1], addr.server))
                if addr.kind == "smb":
                    template["smb"] = {"username": addr.username, "domain": addr.domain}
        parent = self.explorers[-1] if self.explorers and not self.isVisible() else self
        dlg = DriveDialog(self.settings, taken=self._taken(), parent=parent, template=template)
        if dlg.exec():
            spec, password = dlg.request()
            self._run("apply", {"spec": spec, "password": password, "connect": True},
                      "Connecting %s" % spec["name"], spec["id"])

    def switch_to_faster(self, d, target):
        """Replace SMB drive `d` with the same folder over NFS (`target` = "server:/export")."""
        self.switch_protocol(d, "nfs", target)

    def other_address(self, d, kind):
        """(server, share or export, user name) to offer when switching `d` to `kind`: what
        it used last time it was that kind (remembered per local folder), else a guess from
        its current address (Unraid-style: SMB "ultratemp" <-> NFS "/mnt/user/ultratemp")."""
        import json
        from caracal import fastpath
        server = d.spec.get("server", "")
        try:
            mem = json.loads(self.settings.value("drive_switch/" + d.mount_point, "{}") or "{}")
        except (TypeError, ValueError):
            mem = {}
        share = d.spec.get("share", "")
        if kind == "nfs":
            export = mem.get("nfs_export") if mem.get("server") == server else None
            if not export:
                exports = fastpath.cached(server) or []
                export = (getattr(self, "faster", {}).get(d.id, "").partition(":")[2]
                          or fastpath.match_export(share, exports) or "")
            return server, export, ""
        smb_share = mem.get("smb_share") if mem.get("server") == server else None
        leaf = [p for p in share.split("/") if p]
        return server, smb_share or (leaf[-1] if leaf else ""), mem.get("smb_username", "")

    def _remember_address(self, d):
        """Before switching: keep this drive's current address for switching back."""
        import json
        key = "drive_switch/" + d.mount_point
        try:
            mem = json.loads(self.settings.value(key, "{}") or "{}")
        except (TypeError, ValueError):
            mem = {}
        mem["server"] = d.spec.get("server", "")
        if d.kind == "smb":
            mem["smb_share"] = d.spec.get("share", "")
            mem["smb_username"] = (d.spec.get("smb") or {}).get("username", "")
            mem["smb_domain"] = (d.spec.get("smb") or {}).get("domain", "")
        else:
            mem["nfs_export"] = d.spec.get("share", "")
        self.settings.setValue(key, json.dumps(mem))

    def nfs_rule(self, d=None, parent=None):
        """The NFS access rule generator, filled in from an NFS drive when given."""
        from caracal.nfsrule_dialog import NfsRuleDialog
        server = export = ""
        if d is not None and getattr(d, "kind", "") == "nfs":
            server, export = d.spec.get("server", ""), d.spec.get("share", "")
        NfsRuleDialog(parent or self, server, export).exec()

    def switch_protocol(self, d, kind, target=None):
        """Replace network drive `d` with the same folder over the other protocol: NFS
        (faster from Linux; the server allows this computer by its address) or SMB (user
        name and password). Same name, local folder and options; the old drive is removed
        once the new one is confirmed. `target` = "server:/export" for NFS, if known."""
        import json
        from caracal.model import parse_address
        if self.helper.busy or kind == d.kind or kind not in ("smb", "nfs"):
            return
        server, share, user = self.other_address(d, kind)
        if kind == "nfs" and target:
            addr = parse_address(target, "nfs")
            if addr.valid:
                server, share = addr.server, addr.share
        template = {"type": kind, "server": server, "share": share,
                    "name": d.name, "mount_point": d.mount_point}
        if kind == "smb":
            try:
                mem = json.loads(self.settings.value("drive_switch/" + d.mount_point, "{}")
                                 or "{}")
            except (TypeError, ValueError):
                mem = {}
            template["smb"] = {"username": user, "domain": mem.get("smb_domain", "")}
        for k in ("automount", "idle_timeout", "start_at_boot", "read_only", "bookmark"):
            if k in d.spec:
                template[k] = d.spec[k]
        parent = self.dialog_parent()
        title = ("Switch “%s” to NFS (faster)" % d.name if kind == "nfs"
                 else "Switch “%s” to SMB (user name and password)" % d.name)
        dlg = DriveDialog(self.settings, taken=[p for p in self._taken() if p != d.mount_point],
                          parent=parent, template=template, title=title)
        if not dlg.exec():
            return
        spec, password = dlg.request()
        old_spec = dict(d.spec)
        self._remember_address(d)
        label = "NFS" if kind == "nfs" else "SMB"

        def apply_new(_reply):
            self._after_helper = lambda _r: self._switched(d.name, None, label)
            self._switch_fallback = old_spec
            QTimer.singleShot(0, lambda: self._run(
                "apply", {"spec": spec, "password": password, "connect": True},
                "Connecting %s over %s" % (spec["name"], label), spec["id"]))
        self._after_helper = apply_new
        self._run("remove", {"id": d.id, "remove_folder": False},
                  "Replacing %s (%s) with %s" % (d.name, d.kind.upper(), label))

    def _switched(self, name, _err, label="NFS"):
        self._switch_fallback = None
        self.faster = {k: v for k, v in getattr(self, "faster", {}).items()
                       if any(x.id == k for x in self.drives)}
        for w in list(self.explorers):
            w.status.setText("%s now connects over %s." % (name, label))

    def edit_drive(self):
        d = self.selected()
        if not d:
            return
        dlg = DriveDialog(self.settings, drive=d, taken=self._taken(), parent=self)
        if dlg.exec():
            spec, password = dlg.request()
            self._run("apply", {"spec": spec, "password": password,
                                "old_mount_point": d.mount_point,
                                "connect": d.state in ("connected", "ready", "connecting")},
                      "Saving %s" % spec["name"], spec["id"])

    # -- export / import ----------------------------------------------------

    EXPORT_FORMAT = "caracal-drives"

    def export_drives(self):
        if not self.drives:
            QMessageBox.information(self, APP_NAME, "There are no drives to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export drives",
                                              os.path.expanduser("~/caracal-drives.json"),
                                              "Caracal drives (*.json)")
        if not path:
            return
        drives = []
        for d in self.drives:
            spec = {k: v for k, v in d.spec.items() if k not in ("id", "spec_version")}
            if isinstance(spec.get("smb"), dict):
                spec["smb"] = {k: v for k, v in spec["smb"].items() if k not in ("uid", "gid")}
            drives.append(spec)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"format": self.EXPORT_FORMAT, "version": 1, "drives": drives},
                          fh, indent=2)
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, "Could not save: %s" % exc)
            return
        self.statusBar().showMessage("Exported %d drives (passwords are never exported)."
                                     % len(drives), 6000)

    def import_drives(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Import drives", os.path.expanduser("~"),
                                                  "Caracal drives (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("format") != self.EXPORT_FORMAT or not isinstance(data.get("drives"), list):
                raise ValueError("not a Caracal export")
        except (OSError, ValueError, AttributeError) as exc:
            QMessageBox.warning(self, APP_NAME, "Could not read %s: %s" % (path, exc))
            return
        existing = {(d.spec.get("server"), d.spec.get("share")) for d in self.drives}
        queue = [s for s in data["drives"] if isinstance(s, dict)
                 and (s.get("server"), s.get("share")) not in existing]
        skipped = len(data["drives"]) - len(queue)
        if not queue:
            QMessageBox.information(self, APP_NAME, "All drives in that file already exist here.")
            return
        if skipped:
            self.statusBar().showMessage("Skipping %d drive(s) that already exist." % skipped, 6000)
        self._import_total = len(queue)
        self._import_queue = queue
        self._next_import()

    def _next_import(self):
        if not self._import_queue or self.helper.busy:
            return
        spec = self._import_queue.pop(0)
        n = self._import_total - len(self._import_queue)
        dlg = DriveDialog(self.settings, taken=self._taken(), parent=self, template=spec,
                          title="Import drive %d of %d" % (n, self._import_total))
        if dlg.exec():
            new_spec, password = dlg.request()
            self._run("apply", {"spec": new_spec, "password": password, "connect": True},
                      "Connecting %s" % new_spec["name"])
        elif self._import_queue:
            QTimer.singleShot(0, self._next_import)

    def remove_drive(self):
        d = self.selected()
        if not d:
            return
        if setting(self.settings, "confirm_remove"):
            answer = QMessageBox.question(
                self, APP_NAME,
                "Disconnect and remove “%s”?\n\nThe share itself is not touched; only this "
                "computer's connection and saved password are removed." % d.name)
            if answer != QMessageBox.Yes:
                return
        self._run("remove", {"id": d.id}, "Removing %s" % d.name)

    def _run_on_selected(self, command):
        d = self.selected()
        if d:
            self._run_on(d, command)

    def _run_on(self, d, command, woken=False):
        if self.helper.busy:
            return
        from caracal import features, netaware
        if command == "connect" and not woken:
            nets = d.spec.get("networks") or []
            if nets and features.on("features/network_aware"):
                active = netaware.active_networks()
                if not netaware.allowed(d.spec, active) and QMessageBox.question(
                        self.dialog_parent(), APP_NAME,
                        "%s is set to connect only on %s. Connect anyway?"
                        % (d.name, ", ".join(nets))) != QMessageBox.Yes:
                    return
            if d.spec.get("wol_mac") and features.on("features/wake_on_lan"):
                self.wake_server(d, then=lambda: self._run_on(d, command, woken=True))
                return
        verb = "Connecting" if command == "connect" else "Disconnecting"
        self._run(command, {"id": d.id}, "%s %s" % (verb, d.name), d.id)

    def wake_server(self, d, then=None):
        """Wake a drive's server (Wake-on-LAN) and wait for it, then call then()."""
        from caracal import netaware
        host, port = netaware.server_of(d.spec)
        mac = d.spec.get("wol_mac")
        if not mac or not host:
            return then() if then else None
        self.statusBar().showMessage("Waking %s…" % d.name)
        for w in list(self.explorers):
            w.status.setText("Waking %s's server…" % d.name)

        def done(up, _err):
            self.statusBar().showMessage("%s is awake." % d.name if up else
                                         "%s didn't wake up." % d.name, 5000)
            if not up:
                self.notify("%s's server didn't answer after waking it. Check that "
                            "Wake-on-LAN is on in its settings." % d.name, warning=True)
            if then:
                then()
        run_async(self, lambda: netaware.wake_and_wait(mac, host, port), done)

    def open_folder(self):
        d = self.selected()
        if d:
            self._open(d)

    def _open(self, d):
        QDesktopServices.openUrl(QUrl.fromLocalFile(d.mount_point))

    def _double_click(self):
        d = self.selected()
        if d and d.state in ("connected", "ready"):
            self.open_folder()
        else:
            self.edit_drive()

    def _context_menu(self, pos):
        if not self.tree.itemAt(pos):
            return
        menu = QMenu(self)
        for a in (self.act_open, self.act_connect, self.act_disconnect):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(self.act_edit)
        menu.addAction(self.act_duplicate)
        d = self.selected()
        if d is not None and d.kind in ("smb", "nfs"):
            other = "nfs" if d.kind == "smb" else "smb"
            a = menu.addAction(SWITCH_LABELS[other],
                               lambda: self.switch_protocol(d, other))
            a.setEnabled(not self.helper.busy)
            if d.kind == "nfs":
                menu.addAction("NFS access rule (lock to my computers)…",
                               lambda: self.nfs_rule(d))
        menu.addAction(self.act_password)
        menu.addAction(self.act_log)
        menu.addSeparator()
        menu.addAction(self.act_remove)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _fstab_menu(self, pos):
        if self.fstab_tree.itemAt(pos):
            menu = QMenu(self)
            menu.addAction(self.act_fstab_copy)
            menu.exec(self.fstab_tree.viewport().mapToGlobal(pos))

    # -- more drive actions ------------------------------------------------

    def _refresh_usage(self):
        """Update free-space figures for connected drives in the background."""
        for d in self.drives:
            if d.state != "connected" or d.id in self._usage_inflight:
                continue
            self._usage_inflight.add(d.id)
            run_async(self, lambda p=d.mount_point: disk_usage(p),
                      lambda r, e, i=d.id: self._usage_done(i, r, e), busy=False)

    def _usage_done(self, drive_id, result, error):
        self._usage_inflight.discard(drive_id)
        if result and result != self._usage.get(drive_id):
            self._usage[drive_id] = result
            for i in range(self.tree.topLevelItemCount()):
                item = self.tree.topLevelItem(i)
                if item.data(0, Qt.UserRole) == drive_id:
                    item.setText(4, format_usage(*result))
                    used, total = result
                    item.setToolTip(4, "%.0f%% used" % (100.0 * used / total) if total else "")

    def run_all(self, command):
        if self.helper.busy or not self.drives:
            return
        verb = "Connecting" if command == "connect" else "Disconnecting"
        self._run(command, {"ids": [d.id for d in self.drives]}, "%s all drives" % verb)

    def duplicate_drive(self):
        d = self.selected()
        if not d:
            return
        template = {k: v for k, v in d.spec.items() if k != "id"}
        template["name"] = d.name + " (copy)"
        taken = set(self._taken())
        mp, n = d.mount_point + "-2", 2
        while mp in taken:
            n += 1
            mp = "%s-%d" % (d.mount_point, n)
        template["mount_point"] = mp
        dlg = DriveDialog(self.settings, taken=taken, parent=self, template=template,
                          title="Duplicate network drive")
        if dlg.exec():
            spec, password = dlg.request()
            self._run("apply", {"spec": spec, "password": password, "connect": True},
                      "Connecting %s" % spec["name"], spec["id"])

    def change_password(self, drive=None):
        d = drive or self.selected()
        if not d or self.helper.busy:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Change password")
        lay = QVBoxLayout(dlg)
        user = d.spec.get("smb", {}).get("username", "")
        lab = QLabel("New password for %s on %s:" % (user or "this share", d.remote))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        pw = QLineEdit()
        pw.setEchoMode(QLineEdit.Password)
        add_reveal_action(pw)
        lay.addWidget(pw)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if not dlg.exec() or not pw.text():
            return
        if "\n" in pw.text():
            QMessageBox.warning(self, APP_NAME, "The password cannot contain line breaks.")
            return
        self._run("apply", {"spec": dict(d.spec), "password": pw.text(),
                            "connect": d.state != "disconnected"},
                  "Updating password for %s" % d.name, d.id)

    def show_log(self):
        d = self.selected()
        if not d:
            return
        args = ["journalctl", "--no-pager", "-o", "short-iso", "-n", "200"]
        for u in d.units:
            args += ["-u", u]
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=15)
            text = proc.stdout.strip()
            hint = proc.stderr.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            text, hint = "", str(exc)
        LogDialog(self, d, text, hint).exec()

    def copy_fstab_entry(self):
        sel = self.fstab_tree.selectedItems()
        if not sel:
            return
        entry = self.fstab_entries[sel[0].data(0, Qt.UserRole)]
        template = fstab_to_template(entry, setting(self.settings, "mount_root"), self._taken())
        QMessageBox.information(
            self, APP_NAME,
            "This creates a Caracal drive with the same share and options, in a new local "
            "folder (%s).\n\nCaracal never edits /etc/fstab. When you're happy with the new "
            "drive, remove or comment out the old line in /etc/fstab yourself; you can then "
            "edit the drive to use %s." % (template["mount_point"], entry.target))
        dlg = DriveDialog(self.settings, taken=self._taken(), parent=self, template=template,
                          title="Copy fstab entry")
        if dlg.exec():
            spec, password = dlg.request()
            self._run("apply", {"spec": spec, "password": password, "connect": True},
                      "Connecting %s" % spec["name"], spec["id"])

    def _watch_conf(self):
        return {"retry_minutes": int(setting(self.settings, "watch_retry_minutes")),
                "on_fail": str(setting(self.settings, "watch_on_fail")),
                "recover_dead": bool(setting(self.settings, "watch_recover_dead")),
                "sweep_all": bool(setting(self.settings, "watch_sweep_all"))}

    def preferences(self, page=None, search=""):
        parent = self.explorers[-1] if self.explorers and not self.isVisible() else self
        before = self._watch_conf()
        from caracal import indexstore
        storage_before = indexstore.chosen_mode()
        dlg = PreferencesDialog(self.settings, parent)
        if page:
            dlg.pages.show_page(page)
        if search:
            dlg.pages.search.setText(search)
        if dlg.exec() or getattr(dlg, "imported", False):
            choice = getattr(dlg, "storage_choice", storage_before)
            if choice != storage_before:
                self.index.set_storage(choice)
            self._apply_settings()
            self.apply_explorer_settings()
            after = self._watch_conf()
            if after != before and not self.helper.busy:
                self._run("set-watchdog", after, "Saving drive recovery settings")

    def show_about(self):
        QMessageBox.about(
            self.dialog_parent(), "About %s" % APP_NAME,
            "<b>%s %s</b><br>File explorer and network drive mapper."
            "<br><br>Copyright 2026 Spazcat Enterprises<br>Licensed under the Apache License 2.0"
            "<br><a href='https://github.com/samschultzponsys/caracal'>"
            "github.com/samschultzponsys/caracal</a>" % (APP_NAME, __version__))

    def show_changelog(self):
        upd = self.updates.update
        can_install = bool(upd and self.updates.kind
                           and updater.pick_assets(upd, self.updates.kind))
        dlg = ChangelogDialog(self.dialog_parent(), update=upd, can_install=can_install,
                              error=self.updates.last_error)
        result = dlg.exec()
        if result == ChangelogDialog.INSTALL:
            self.install_update()
        elif result == ChangelogDialog.DOWNLOAD_PAGE:
            QDesktopServices.openUrl(QUrl(upd.get("url") or updater.RELEASES_URL))

    # -- updates ----------------------------------------------------------

    def _auto_check(self, soon=False):
        """Check for an update if one is due. soon: after sleep or coming back to Caracal,
        a check older than 15 minutes counts as due."""
        if setting(self.settings, "auto_check_updates"):
            hours = max(1, setting(self.settings, "update_check_hours"))
            self.updates.check(interval=900 if soon else hours * 3600)

    def _update_tick(self):
        now = time.time()
        slept = now - self._update_tick_wall > 20 * 60      # the 10-min timer missed a beat
        self._update_tick_wall = now
        self._auto_check(soon=slept)

    def _app_state_changed(self, state):
        if state == Qt.ApplicationActive:
            self._auto_check(soon=True)

    def _flash_dot(self):
        self._dot_on = not self._dot_on
        self._refresh_version_label(flash_only=True)

    def version_html(self):
        """Version link (to the changelog) with a dot when an update is available."""
        upd = self.updates.update
        if upd:
            dot = "#DC2626" if getattr(self, "_dot_on", True) else "transparent"
            return ('<a href="changelog" style="text-decoration:none">v%s '
                    '<span style="color:%s">●</span> '
                    '<span style="color:#DC2626;font-weight:600">Update to %s</span></a>'
                    % (__version__, dot, upd["version"]),
                    "Caracal %s is available — click to see what's new and update"
                    % upd["version"])
        return '<a href="changelog">v%s</a>' % __version__, "What's new and check for updates"

    def dialog_parent(self):
        """Parent for dialogs: an Explorer window when the drives window is hidden."""
        if not self.isVisible() and self.explorers:
            return self.explorers[-1]
        return self

    def check_updates(self):
        self.updates.check(manual=True)

    def _refresh_version_label(self, flash_only=False):
        if not flash_only and hasattr(self, "dot_timer"):
            flash = bool(self.updates.update) and setting(self.settings, "update_dot_flash")
            if flash and not self.dot_timer.isActive():
                self.dot_timer.start(700)
            elif not flash:
                self.dot_timer.stop()
                self._dot_on = True
        html, tip = self.version_html()
        self.version_label.setText(html)
        self.version_label.setToolTip(tip)
        for w in list(self.explorers):
            try:
                w.refresh_version()
            except RuntimeError:
                pass
        try:
            from caracal.editor import window as _ed
            for n in _ed.windows():
                n.refresh_version()
        except (ImportError, RuntimeError, AttributeError):
            pass

    def _update_checked(self, manual):
        self._refresh_version_label()
        upd = self.updates.update
        if getattr(self, "_check_for_whats_new", False):
            # asked for by clicking the version: answer inside the What's new window
            self._check_for_whats_new = False
            dlg = getattr(self, "_whats_new", None)
            if dlg is not None and shiboken6.isValid(dlg):
                dlg.set_update_state("available" if upd else
                                     "error" if self.updates.last_error else "latest")
                return
            if manual and not upd:
                return
        if not manual:
            if upd and \
                    self.settings.value("notified_version", "") != upd["version"]:
                self.settings.setValue("notified_version", upd["version"])
                self.notify("Caracal %s is available." % upd["version"], timeout=8000,
                            action=("What's new / update", self.show_changelog))
            return
        parent = self.dialog_parent()
        if upd:
            self.show_changelog()
        elif self.updates.last_error:
            QMessageBox.warning(parent, APP_NAME, self.updates.last_error)
        else:
            QMessageBox.information(parent, APP_NAME, "Caracal %s is the latest version."
                                    % __version__)

    def install_update(self):
        if self.helper.busy or self.updates.busy:
            return
        self.statusBar().showMessage("Downloading update…")
        for w in list(self.explorers):
            w.status.setText("Downloading the update…")
        self.act_check_updates.setEnabled(False)
        self.updates.download()

    def _update_downloaded(self, ok, path_or_error, sha256):
        self.act_check_updates.setEnabled(True)
        if not ok:
            self.statusBar().showMessage("Update download failed.", 5000)
            QMessageBox.warning(self.dialog_parent(), APP_NAME, path_or_error)
            return
        version = self.updates.update["version"]
        for w in list(self.explorers):
            w.status.setText("Installing Caracal %s…" % version)
        self._after_helper = lambda _reply: self._update_installed(version)
        self._updating = True
        self._run("install-update", {"path": path_or_error, "sha256": sha256},
                  "Installing Caracal %s" % version)

    def _update_installed(self, version):
        for w in list(self.explorers):
            w.status.setText("Caracal %s is installed. Restarting…" % version)
        self.restart()

    def enter_safe_mode(self):
        """Started with --safe-mode: every optional feature is off for this run."""
        self.setWindowTitle("%s — safe mode" % self.windowTitle())
        self.act_restart_normal.setVisible(True)
        self.notify("Caracal started in safe mode: optional features are off for this run.",
                    warning=True, timeout=12000, action=("Restart normally", self.restart))

    def copy_support_info(self):
        from PySide6.QtGui import QGuiApplication
        from caracal import support
        text = support.collect(self.drives, self.locations, self.settings)
        QGuiApplication.clipboard().setText(text)
        self.notify("Support info copied. Paste it into your bug report; it has no passwords, "
                    "server names or addresses.")

    def _help_menu_shown(self):
        from caracal import features, rollback
        self.act_support.setVisible(features.on("features/support_info"))
        self.act_whats_new.setVisible(features.on("features/whats_new"))
        k = rollback.kept()
        self.act_go_back.setVisible(features.on("features/rollback"))
        self.act_go_back.setEnabled(bool(k) and k.get("version") != __version__)
        self.act_go_back.setText("Go back to Caracal %s…" % k["version"] if k
                                 else "Go back to the previous version…")

    def go_back(self):
        from caracal import crash_ui, rollback
        k = rollback.kept()
        if not k:
            return
        if QMessageBox.question(self.dialog_parent(), APP_NAME,
                                "Go back to Caracal %s? Caracal restarts afterwards; your "
                                "drives and settings stay as they are." % k["version"]) \
                != QMessageBox.Yes:
            return
        ok, msg = crash_ui.run_rollback(self, k["version"])
        if not ok:
            QMessageBox.warning(self.dialog_parent(), APP_NAME, msg)
            return
        self.restart()

    def busy_with_files(self):
        from caracal.editor import window as notepad
        from caracal.explorer import dupjobs
        return dupjobs.busy() or any(w.active_ops() for w in self.explorers) or notepad.unsaved()

    def restart_for_update(self, request=""):
        """The installed files changed (package upgrade, or a newer version was launched):
        restart into the new code, reopening the same Explorer windows. Waits for copies,
        moves and the update install itself to finish first."""
        if request:
            self._restart_request = request
        if self._restart_pending and not request:
            return
        self._restart_pending = True
        if self._updating:
            return                      # _helper_done restarts once dnf/apt is done
        if self.busy_with_files():
            for w in list(self.explorers):
                w.status.setText("Caracal was updated. It restarts when file operations finish.")
            from caracal.editor import window as notepad
            for w in notepad.windows():
                w.statusBar().showMessage("Caracal was updated. It restarts once your Notepad "
                                          "changes are saved or closed.", 2500)
            QTimer.singleShot(2000, self._retry_restart)
            return
        self.restart()

    def _retry_restart(self):
        self._restart_pending = False
        self.restart_for_update()

    def restart(self):
        if getattr(self, "_restarting", False):
            return
        self._restarting = True
        from PySide6.QtCore import QProcess
        from caracal.app import release_instance_lock, save_restore_state
        from caracal.editor import window as notepad
        request = getattr(self, "_restart_request", "")
        if not request and notepad.open_files():      # reopen Notepad's files too
            request = "\t".join(["edit"] + notepad.open_files())
        save_restore_state([w.restore_state() for w in self.explorers if w.isVisible()],
                           request)
        release_instance_lock()
        launcher = "/usr/bin/caracal"
        args = ["--restore"]
        if os.path.exists(launcher):
            QProcess.startDetached(launcher, args)
        else:
            QProcess.startDetached(sys.executable, ["-m", "caracal"] + args)
        self.quit()

    def about(self):
        QMessageBox.about(
            self, "About %s" % APP_NAME,
            "<b>%s %s</b><br>Map SMB and NFS network drives as persistent systemd mounts."
            "<br><br>Copyright 2026 Spazcat Enterprises<br>Licensed under the Apache License 2.0"
            "<br><a href='https://github.com/samschultzponsys/caracal'>"
            "github.com/samschultzponsys/caracal</a>" % (APP_NAME, __version__))
