# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Windows app's hub: what MainWindow is on Linux, minus the drive manager window.

Explorer, Notepad and the search window talk to "the controller" (ctl) for drives,
settings, the search index, updates and the tray. On Windows the drives are the mapped
network drives Windows keeps itself (see netdrives), so there is no privileged helper:
mapping and disconnecting run in a worker thread with the user's own rights. Features that
only exist on Linux (systemd mount units, offline copies over rclone, the mount watchdog,
backups through the helper) are hidden or explain that they're Linux-only."""

import os
import sys
import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from caracal import APP_NAME, __version__
from caracal.background import run_async
from caracal.dialogs import ChangelogDialog, PreferencesDialog, setting
from caracal.icons import tray_icon
from caracal.index_manager import IndexManager
from caracal.model import STATE_LABELS
from caracal.update_client import UpdateClient
from caracal import updater
from caracal.win import netdrives

LINUX_ONLY = ("This needs the Linux version of Caracal (it works through systemd and the "
              "Linux mount table). On Windows, mapped drives, Credential Manager and "
              "File History cover it.")


class _NoHelper:
    """Explorer checks ctl.helper.busy before drive actions; Windows needs no helper."""
    busy = False


class WinController(QObject):
    def __init__(self, start_in_tray=False):
        super().__init__()
        self.settings = QSettings("caracal", "caracal")
        self.drives = []
        self.locations = []
        self.helper = _NoHelper()
        self.drive_listeners = []
        self.explorers = []
        self.search_window = None
        self.tray = None
        from caracal.notices_ui import NoticeHub
        self.notice_hub = NoticeHub(self, self.settings, lambda: self.tray, APP_NAME)
        self.notices = self.notice_hub.center
        self._usage = {}
        self._quitting = False
        self._logging_out = False
        self._after_helper = None
        self._offline_running = False
        self._busy = set()               # drive letters with an action running
        self.stuck_mounts = []
        self.duplicates = []
        self.backups_running = set()
        self.uploads_paused = False
        self.faster = {}
        self.load_stats = {}
        self.index = IndexManager(self.settings, self)
        self.updates = UpdateClient(self)
        self.updates.checked.connect(self._update_checked)
        self.updates.downloaded.connect(self._update_downloaded)
        self._prev = None
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_in_background)
        self.timer.start(max(2, int(setting(self.settings, "refresh_seconds"))) * 1000)
        # Updates: like Linux, every few hours (Preferences), after the computer wakes up and
        # when you come back to Caracal (a check older than 15 minutes is then due)
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self._update_tick)
        self.update_timer.start(10 * 60 * 1000)
        self._update_tick_wall = time.time()
        QTimer.singleShot(8000, self._auto_check)
        QApplication.instance().applicationStateChanged.connect(
            lambda st: self._auto_check(soon=True) if st == Qt.ApplicationActive else None)
        self._update_tray()

    # -- drives -----------------------------------------------------------

    def _gather(self):
        drives = netdrives.load_drives()
        usage = {}
        import shutil
        for d in drives:
            if d.state == "connected":
                try:
                    total, used, _free = shutil.disk_usage(d.mount_point)
                    usage[d.id] = (used, total)
                except OSError:
                    pass
        return drives, usage

    def _refresh_in_background(self):
        if getattr(self, "_inflight", False):
            return
        self._inflight = True

        def done(res, _err):
            self._inflight = False
            if res is not None:
                self.refresh(res)
        run_async(self, self._gather, done, busy=False)

    def refresh(self, state=None):
        drives, usage = state if isinstance(state, tuple) else self._gather()
        for d in drives:
            if d.id in self._busy:
                d.state = "connecting"
        self.drives, self._usage = drives, usage
        self.index.update_drives(self.drives)
        self._notify_changes()
        self._update_tray_status()
        for fn in list(self.drive_listeners):
            try:
                fn()
            except RuntimeError:          # window already deleted
                self.drive_listeners.remove(fn)

    def refresh_soon(self):
        QTimer.singleShot(600, self.refresh)

    def _notify_changes(self):
        states = {d.id: (d.name, d.state) for d in self.drives}
        prev, self._prev = self._prev, states
        if prev is None or not setting(self.settings, "notify_failures"):
            return
        for k, (name, state) in states.items():
            old = prev.get(k, (name, None))[1]
            if old == "connected" and state == "disconnected" and k not in self._busy:
                self.notify("%s was disconnected." % name)

    def _drive_job(self, d, label, fn):
        letter = d.id
        self._busy.add(letter)
        self.refresh()

        def done(_r, err):
            self._busy.discard(letter)
            self.refresh()
            if err:
                QMessageBox.warning(self.dialog_parent(), APP_NAME,
                                    "%s: %s" % (label, getattr(err, "strerror", None) or err))
        run_async(self, fn, done, busy=False)

    def _run_on(self, d, command, woken=False):
        if command == "connect":
            def connect():
                try:
                    netdrives.reconnect(d)
                except OSError as exc:
                    if exc.errno in (86, 1326, 1244):     # needs a password
                        raise PermissionError(exc.errno, exc.strerror)
                    raise

            def done_auth(_r, err):
                self._busy.discard(d.id)
                if isinstance(err, PermissionError):
                    self.refresh()
                    self.edit_drive_obj(d)               # ask for the sign-in
                    return
                self.refresh()
                if err:
                    QMessageBox.warning(self.dialog_parent(), APP_NAME, "Couldn't connect %s: %s"
                                        % (d.name, getattr(err, "strerror", None) or err))
            self._busy.add(d.id)
            self.refresh()
            run_async(self, connect, done_auth, busy=False)
        elif command == "disconnect":
            self._drive_job(d, "Couldn't disconnect %s" % d.name,
                            lambda: netdrives.disconnect(d.id, forget=False))

    def run_all(self, command):
        for d in list(self.drives):
            if (command == "connect") != (d.state == "connected"):
                self._run_on(d, command)

    def add_drive(self, address="", kind=None):
        from caracal.win.mapdialog import MapDriveDialog
        dlg = MapDriveDialog(self.dialog_parent(), address, kind)
        if dlg.exec():
            self._map(dlg.request())

    def _map(self, req, replacing=None):
        letter, remote, user, password, persistent, remember, name = req

        def work():
            if replacing is not None:
                netdrives.disconnect(replacing.id, forget=True, force=False)
            netdrives.connect(letter, remote, user, password, persistent, remember)
            netdrives.set_name(letter, name)

        def done(_r, err):
            self._busy.discard(letter)
            self.refresh()
            if err:
                QMessageBox.warning(self.dialog_parent(), APP_NAME, "Couldn't map %s: to %s.\n\n%s"
                                    % (letter, remote, getattr(err, "strerror", None) or err))
            else:
                self.notify("%s: is connected." % letter)
        self._busy.add(letter)
        run_async(self, work, done, busy=False)

    def edit_drive_obj(self, d):
        from caracal.win.mapdialog import MapDriveDialog
        dlg = MapDriveDialog(self.dialog_parent(), drive=d)
        if dlg.exec():
            req = dlg.request()
            same = req[0] == d.id and req[1] == d.spec.get("remote")
            if same and not req[3]:              # only the name or reconnect changed
                netdrives.set_name(d.id, req[6])
                if req[4] != d.enabled:
                    self._map(req, replacing=d)
                else:
                    self.refresh()
                return
            self._map(req, replacing=d)

    def remove_drive_obj(self, d):
        if setting(self.settings, "confirm_remove") and QMessageBox.question(
                self.dialog_parent(), APP_NAME, "Disconnect %s and stop reconnecting it at "
                "sign-in? Files on the server aren't touched." % d.name) != QMessageBox.Yes:
            return

        def work():
            netdrives.disconnect(d.id, forget=True, force=True)
            netdrives.set_name(d.id, "")
        self._drive_job(d, "Couldn't remove %s" % d.name, work)

    def browse_and_add(self):
        from caracal.browse import BrowseDialog
        from caracal.model import format_remote
        dlg = BrowseDialog(parent=self.dialog_parent())
        if dlg.exec() and dlg.result_share():
            kind, server, share = dlg.result_share()
            self.add_drive(format_remote(kind, server, share), kind)

    def wake_server(self, d, then=None):
        from caracal import netaware
        mac = d.spec.get("wol_mac")
        if mac:
            run_async(self, lambda: netaware.wake(mac), lambda *_a: then and then(), busy=False)
        elif then:
            then()

    def show_window(self):
        """"Manage network drives": This PC → Network in an Explorer window."""
        w = self.explorers[-1] if self.explorers else self.open_explorer()
        w.go("caracal:network")
        w.raise_()
        w.activateWindow()

    # -- Linux-only features: explain instead -----------------------------------------

    def _linux_only(self, *_a, **_k):
        QMessageBox.information(self.dialog_parent(), APP_NAME, LINUX_ONLY)

    show_mount_check = _linux_only
    nfs_rule = _linux_only
    show_health = _linux_only
    show_backups = _linux_only
    merge_duplicate = _linux_only
    move_location = _linux_only
    switch_to_faster = _linux_only
    switch_protocol = _linux_only

    def sync_offline(self, only=None, force=False, done_cb=None):
        if force:
            self._linux_only()
        if done_cb:
            done_cb()

    def run_backup(self, job_id, scheduled=False, done_cb=None):
        if done_cb:
            done_cb()

    def set_stuck_mounts(self, stuck):
        self.stuck_mounts = list(stuck or [])

    def resume_uploads(self):
        pass

    def _run(self, command, payload, label, drive_id=None):
        self._linux_only()

    def _with_folder(self, path, then, parent=None):
        os.makedirs(path, exist_ok=True)
        then()

    def show_index_status(self):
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

    # -- windows ----------------------------------------------------------

    def dialog_parent(self):
        return self.explorers[-1] if self.explorers else None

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
        self.open_explorer_or_restore()

    def restore_mode(self):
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
        import json
        if windows is None:
            windows = [w.restore_state() for w in self.explorers
                       if w.isVisible() and not getattr(w, "embedded", False)]
        if windows:
            self.settings.setValue("explorer/session", json.dumps(windows))

    def explorer_closing(self, win):
        if not any(w is not win and w.isVisible() for w in self.explorers):
            try:
                self.save_session([win.restore_state()])
            except Exception:
                pass
            if self.tray is None and not self._quitting:
                QTimer.singleShot(0, self.quit)     # no tray: the last window ends Caracal

    def open_explorer_or_restore(self):
        if not self.explorers and self.restore_mode() != "off":
            windows = self.saved_session()
            if windows and self.restore_session(windows):
                return self.explorers[-1]
        return self.open_explorer()

    def restore_session(self, windows):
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
            except Exception:
                continue
        return opened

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
        self._update_tray()

    def open_search(self, query="", folder=""):
        if self.search_window is None:
            from caracal.search_window import SearchWindow
            self.search_window = SearchWindow(lambda: self.drives)
        self.search_window.open_search(query, folder)

    def preferences(self, page=None, search=""):
        from caracal import indexstore
        storage_before = indexstore.chosen_mode()
        dlg = PreferencesDialog(self.settings, self.dialog_parent())
        if page:
            dlg.pages.show_page(page)
        if search:
            dlg.pages.search.setText(search)
        if dlg.exec() or getattr(dlg, "imported", False):
            choice = getattr(dlg, "storage_choice", storage_before)
            if choice != storage_before:
                self.index.set_storage(choice)
            self.timer.start(max(2, int(setting(self.settings, "refresh_seconds"))) * 1000)
            self.apply_explorer_settings()

    def show_about(self):
        QMessageBox.about(
            self.dialog_parent(), "About %s" % APP_NAME,
            "<b>%s for Windows %s</b> (preview)<br>File explorer and network drive mapper."
            "<br><br>Copyright 2026 Spazcat Enterprises<br>Licensed under the Apache License 2.0"
            "<br><a href='https://github.com/samschultzponsys/caracal'>"
            "github.com/samschultzponsys/caracal</a>" % (APP_NAME, __version__))

    # -- tray -------------------------------------------------------------

    def tray_wanted(self):
        return bool(setting(self.settings, "tray_enabled")) and \
            QSystemTrayIcon.isSystemTrayAvailable()

    def _update_tray(self):
        want = self.tray_wanted()
        if want and self.tray is None:
            self.tray = QSystemTrayIcon(tray_icon(setting(self.settings, "tray_icon_style")), self)
            self.tray_menu = QMenu()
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

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.explorers:
                self.open_explorer()
            else:
                self.open_explorer_or_restore()

    def _build_tray_menu(self):
        m = self.tray_menu
        m.clear()
        unread = len(self.notices.unread())
        m.addAction("Notifications (%d new)…" % unread if unread else "Notifications…",
                    self.show_notices)
        m.addAction("File Explorer", lambda: self.open_explorer())
        m.addAction("Search…", lambda: self.open_search())
        m.addSeparator()
        if not self.drives:
            a = m.addAction("No network drives")
            a.setEnabled(False)
        for d in self.drives:
            sub = m.addMenu("%s — %s" % (d.name, STATE_LABELS.get(d.state, d.state)))
            a = sub.addAction("Open", lambda d=d: self.open_explorer(d.mount_point))
            a.setEnabled(d.state == "connected")
            a = sub.addAction("Connect", lambda d=d: self._run_on(d, "connect"))
            a.setEnabled(d.state != "connected")
            a = sub.addAction("Disconnect", lambda d=d: self._run_on(d, "disconnect"))
            a.setEnabled(d.state == "connected")
        if len(self.drives) > 1:
            m.addSeparator()
            m.addAction("Connect all", lambda: self.run_all("connect"))
            m.addAction("Disconnect all", lambda: self.run_all("disconnect"))
        m.addSeparator()
        m.addAction("Map network drive…", lambda: self.add_drive())
        if self.updates.update:
            m.addAction("Update to %s available…" % self.updates.update["version"],
                        self.show_changelog)
        m.addAction("Check for updates…", self.check_updates)
        m.addAction("Preferences…", lambda: self.preferences())
        m.addSeparator()
        m.addAction("Quit", self.quit)

    def _update_tray_status(self):
        if self.tray is None:
            return
        connected = sum(1 for d in self.drives if d.state == "connected")
        self.tray.setToolTip("%s — %d of %d drives connected" % (APP_NAME, connected,
                                                                 len(self.drives)))
        lit = connected > 0 or not setting(self.settings, "tray_show_status")
        self.tray.setIcon(tray_icon(setting(self.settings, "tray_icon_style"), None, lit))

    def notify(self, message, warning=False, timeout=6000, action=None):
        return self.notice_hub.post(message, warning, timeout, action)

    def show_notices(self, parent=None):
        return self.notice_hub.show(parent)

    def request_exit(self):
        self.quit()

    def quit(self):
        from caracal.editor import window as notepad
        if not notepad.close_all():
            return
        self.save_session()
        self.index.stop()
        if self.search_window is not None:
            self.search_window.close()
        self._quitting = True
        if self.tray is not None:
            self.tray.hide()
        QApplication.instance().quit()

    def busy_with_files(self):
        from caracal.editor import window as notepad
        from caracal.explorer import dupjobs
        return dupjobs.busy() or any(w.active_ops() for w in self.explorers) or bool(notepad.unsaved())

    # -- updates ----------------------------------------------------------

    def _auto_check(self, soon=False):
        if setting(self.settings, "auto_check_updates"):
            hours = max(1, setting(self.settings, "update_check_hours"))
            self.updates.check(interval=900 if soon else hours * 3600)

    def _update_tick(self):
        now = time.time()
        slept = now - self._update_tick_wall > 20 * 60      # the 10-min timer missed a beat
        self._update_tick_wall = now
        self._auto_check(soon=slept)

    def check_updates(self):
        self.updates.check(manual=True)

    def version_html(self):
        upd = self.updates.update
        if upd:
            return ('<a href="changelog" style="text-decoration:none">v%s '
                    '<span style="color:#DC2626">●</span> '
                    '<span style="color:#DC2626;font-weight:600">Update to %s</span></a>'
                    % (__version__, upd["version"]),
                    "Caracal %s is available — click to see what's new and update"
                    % upd["version"])
        return '<a href="changelog">v%s</a>' % __version__, "What's new (changelog)"

    def _refresh_version(self):
        for w in list(self.explorers):
            try:
                w.refresh_version()
            except RuntimeError:
                pass

    def _update_checked(self, manual):
        self._refresh_version()
        upd = self.updates.update
        if not manual:
            if upd and self.settings.value("notified_version", "") != upd["version"]:
                self.settings.setValue("notified_version", upd["version"])
                self.notify("Caracal %s is available." % upd["version"], timeout=8000,
                            action=("What's new / update", self.show_changelog))
            return
        if upd:
            self.show_changelog()
        elif self.updates.last_error:
            QMessageBox.warning(self.dialog_parent(), APP_NAME, self.updates.last_error)
        else:
            QMessageBox.information(self.dialog_parent(), APP_NAME,
                                    "Caracal %s is the latest version." % __version__)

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

    def install_update(self):
        if self.updates.busy:
            return
        self.notify("Downloading the update…")
        self.updates.download()

    def _update_downloaded(self, ok, path_or_error, _sha):
        if not ok:
            QMessageBox.warning(self.dialog_parent(), APP_NAME, path_or_error)
            return
        from caracal.win import update as winupdate
        if self.busy_with_files() and QMessageBox.question(
                self.dialog_parent(), APP_NAME, "Notepad has unsaved changes. Install the "
                "update anyway (you'll be asked to save first)?") != QMessageBox.Yes:
            return
        try:
            winupdate.run_installer(path_or_error)
        except OSError as exc:
            QMessageBox.warning(self.dialog_parent(), APP_NAME,
                                "Couldn't start the installer: %s" % exc)
            return
        self.quit()                 # the installer replaces the files, then starts Caracal

    # Linux's MainWindow restarts itself after a package upgrade; the Windows installer
    # restarts Caracal instead.
    def restart_for_update(self, request=""):
        pass

    def enter_safe_mode(self):
        pass


def frozen():
    return getattr(sys, "frozen", False)
