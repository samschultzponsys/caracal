# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import json
import os
import signal
import sys
import time

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from caracal import APP_ID, APP_NAME, __version__

_server = None


def release_instance_lock():
    """Stop answering as the running instance (used right before a restart)."""
    if _server is not None:
        _server.close()


def _restore_path():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "caracal", "restart.json")


def save_restore_state(windows, request=""):
    """Written right before a restart so the new process reopens the same windows."""
    path = _restore_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"time": time.time(), "windows": windows, "request": request}, fh)
    except OSError:
        pass


def take_restore_state():
    """The saved state if it's fresh (from a restart a moment ago), deleting it."""
    path = _restore_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        os.remove(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or time.time() - float(data.get("time", 0)) > 120:
        return None
    return data


def split_message(raw):
    """Messages from a second launch are "<version>\n<request>" (1.3+) or just the request."""
    if "\n" in raw:
        version, _, msg = raw.partition("\n")
        return version.strip(), msg
    return "", raw


def _server_name():
    return "caracal-%d" % os.getuid()


def _forward_to_running(message):
    """If Caracal is already running, ask it to show itself and return True."""
    sock = QLocalSocket()
    sock.connectToServer(_server_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(("%s\n%s" % (__version__, message)).encode())
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    try:
        from caracal import migrate
        migrate.run()          # CataMount -> Caracal, once
    except Exception:          # never block startup on migration
        pass
    if "--wait-uploads" in argv:
        # ExecStop of a files-on-demand location: let background uploads finish first
        from caracal import user_mounts
        i = argv.index("--wait-uploads")
        loc_id = argv[i + 1] if i + 1 < len(argv) else ""
        if not user_mounts.ID_RE.match(loc_id):
            return 2
        return 0 if user_mounts.wait_for_uploads(loc_id, timeout=120) else 1
    if "--portal" in argv:
        # Open/Save dialogs for other apps (xdg-desktop-portal backend, D-Bus activated)
        from caracal import portal
        return portal.main(argv)
    if "--version" in argv:
        print("%s %s" % (APP_NAME, __version__))
        return 0
    from caracal import cli
    if "--help" in argv or "-h" in argv:
        print(cli.USAGE)
        return 0
    if "--search-service" in argv:
        from caracal import search_service
        return search_service.main()
    if cli.wants_cli(argv):
        return cli.main(argv)
    search = cli.search_window_args(argv)   # (query, folder) or None
    explore = cli.explorer_args(argv)       # path ("" = default start) or None
    edit = cli.edit_args(argv)              # files for Notepad, or None
    start_in_tray = "--tray" in argv or "--explorer-service" in argv
    restore = take_restore_state() if "--restore" in argv else None

    QApplication.setApplicationName("caracal")
    QApplication.setApplicationDisplayName(APP_NAME)
    QApplication.setApplicationVersion(__version__)
    QApplication.setDesktopFileName(APP_ID)
    app = QApplication(argv)
    from caracal import tooltips
    tooltips.install(app)
    app.setQuitOnLastWindowClosed(False)  # the tray keeps us alive; MainWindow decides

    # Single instance: a second launch just brings the first window forward.
    if edit is not None:
        message = "\t".join(["edit"] + edit)
    elif explore is not None:
        message = "explore\t%s" % explore
    elif search is not None:
        message = "search\t%s\t%s" % (search[1], search[0])
    else:
        message = "tray" if start_in_tray else "show"
    if restore is None and _forward_to_running(message):
        return 0
    global _server
    QLocalServer.removeServer(_server_name())  # clear a stale socket after a crash
    server = _server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(_server_name())

    from caracal import crash_ui, crashlog, features
    crashlog.enable_faulthandler()
    safe = crashlog.wants_safe(argv)
    starts = crashlog.begin_start()
    if not safe and restore is None and int(starts.get("failed") or 0) >= 1 and \
            features.on("features/safe_start"):
        choice = crash_ui.offer_after_failed_start(starts)
        if choice not in ("normal", "safe"):
            crashlog.clear_pending()
            return 0
        safe = choice == "safe"
    crashlog.set_safe(safe)
    crash_ui.install_excepthook()
    from caracal import hangwatch
    hangwatch.start()          # a freeze leaves a report of where it was stuck

    from caracal.icons import app_icon
    from caracal.mainwindow import MainWindow
    app.setWindowIcon(app_icon())
    try:
        from caracal.icons import apply_app_icon
        apply_app_icon()          # chosen app icon + keep desktop-entry overrides current
    except Exception:             # an icon must never stop Caracal from starting
        pass
    from caracal.dialogs import setting
    from PySide6.QtCore import QSettings, QTimer
    from caracal import settings_io
    settings_io.bounded(settings_io.sync_in, QSettings("caracal", "caracal"))
    explorer_start = restore is None and edit is None and (explore is not None or (
        not start_in_tray and search is None and
        setting(QSettings("caracal", "caracal"), "explorer_mode")))
    try:
        win = MainWindow(start_in_tray=start_in_tray or explorer_start or restore is not None
                         or edit is not None,
                         search=search)
    except Exception:
        text = crashlog.format_exc(*sys.exc_info())
        sys.stderr.write(text)
        crashlog.write(text, "start")
        starts = crashlog.start_failed()
        choice = crash_ui.offer_after_failed_start(starts, text) if not safe else \
            _safe_mode_failed(crash_ui, starts, text)
        if choice == "safe":
            release_instance_lock()
            crash_ui.relaunch("--safe-mode")
        return 1
    if safe:
        win.enter_safe_mode()
    QTimer.singleShot(20000, lambda: crashlog.clear_pending() if safe else crashlog.start_ok())
    app.aboutToQuit.connect(crashlog.clear_pending)
    from caracal.editor import window as notepad
    notepad.controller = win
    if edit is not None and restore is None:
        QTimer.singleShot(0, lambda: notepad.open_paths(edit))
    if explorer_start:
        QTimer.singleShot(0, lambda: win.open_explorer(explore) if explore
                          else win.open_explorer_or_restore())
    elif start_in_tray and restore is None and search is None and \
            win.restore_mode() == "login" and setting(QSettings("caracal", "caracal"), "explorer_mode"):
        QTimer.singleShot(0, lambda: win.restore_session(win.saved_session()))
    app.aboutToQuit.connect(win.save_session)       # shutdown

    def _logout(*_a):
        # the session manager closes every window next: keep them all, not just the last
        win.save_session()
        win._logging_out = True
    app.commitDataRequest.connect(_logout)
    if restore is not None:
        QTimer.singleShot(0, lambda: _reopen(win, restore, handle))
    from caracal.explorer import fm1
    fm1.maybe_serve(win)
    _apply_defaults(win)
    _sync_shortcuts(win.settings)

    def handle(msg):
        if msg == "edit" or msg.startswith("edit\t"):
            notepad.open_paths(msg.split("\t")[1:])
        elif msg.startswith("explore\t"):
            path = msg.split("\t", 1)[1]
            win.open_explorer(path) if path else win.open_explorer_or_restore()
        elif msg.startswith("search\t"):
            _, folder, query = (msg.split("\t", 2) + ["", ""])[:3]
            win.open_search(query, folder)
        elif msg.strip() != "tray":
            win.show_default()

    def on_connection():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.waitForReadyRead(500)
            version, msg = split_message(bytes(conn.readAll()).decode(errors="replace"))
            conn.disconnectFromServer()
            conn.deleteLater()
            if version and version != __version__:
                # a different (newly installed) version was launched: hand over to it
                win.restart_for_update(msg or "show")
            else:
                handle(msg)

    server.newConnection.connect(on_connection)

    # The package's install scripts send SIGUSR1 after an upgrade: restart into the new
    # files. Python only runs signal handlers between bytecodes, so a timer keeps it ticking.
    upgraded = []
    signal.signal(signal.SIGUSR1, lambda *_a: upgraded.append(True))
    tick = QTimer()
    tick.timeout.connect(lambda: upgraded and (upgraded.clear(), win.restart_for_update()))
    tick.start(1000)
    return app.exec()


def _safe_mode_failed(crash_ui, starts, text):
    """Even safe mode couldn't start: offer going back a version, else just the report."""
    from caracal import crashlog, rollback
    target = crashlog.rollback_target(dict(starts, failed=max(2, starts.get("failed") or 0)))
    target = rollback.available(target) if target else (rollback.kept() or {}).get("version", "")
    dlg = crash_ui.CrashDialog(text, "Start problem", "Caracal couldn't start, even in safe mode."
                               + (" You can go back to %s." % target if target else ""),
                               rollback=target)
    dlg.exec()
    if dlg.choice == "rollback":
        ok, msg = crash_ui.run_rollback(None, target)
        if ok:
            release_instance_lock()
            crash_ui.relaunch()
    return ""


def _sync_shortcuts(settings):
    """Keep desktop / start-menu shortcuts current (icon theme changed, Caracal moved),
    a moment after start. Only once the user has saved Preferences → Desktop & Start menu."""
    from PySide6.QtCore import QTimer
    from caracal import launchers as shortcuts

    def run():
        try:
            if shortcuts.configured(settings):
                shortcuts.apply(settings)
        except Exception:
            pass
    QTimer.singleShot(8000, run)


def _apply_defaults(win):
    """Once per user, on first start: Caracal's Open/Save dialogs (2.9+, see portal_setup)
    and default file manager (3.0+, see fm1) are on. Turning them off later sticks."""
    from PySide6.QtCore import QSettings
    from caracal.background import run_async

    def work():
        s = QSettings("caracal", "caracal")
        changed = False
        try:
            from caracal import portal_setup
            portal_setup.apply_defaults(s)
        except Exception:     # never get in the way of starting up
            pass
        try:
            from caracal.explorer import fm1
            changed = fm1.apply_default(s)
        except Exception:
            pass
        return changed

    def done(fm_changed, _err):
        if fm_changed:        # answer "Show in folder" from now on, not just next start
            from caracal.explorer import fm1
            fm1.maybe_serve(win)
    run_async(win, work, done, busy=False)


def _reopen(win, state, handle):
    """After a restart: the same Explorer windows and tabs, then whatever was asked for."""
    win.restore_session(state.get("windows") or [])
    if state.get("request"):
        handle(state["request"])