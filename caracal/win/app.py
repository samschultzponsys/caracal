# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal for Windows: entry point (Caracal.exe).

    Caracal.exe                      Explorer (or the windows you had open)
    Caracal.exe "C:\\Some\\Folder"    Explorer at that folder (what double-clicking a folder
                                     runs once "Open folders in Caracal" is on)
    Caracal.exe --tray               start in the tray (start at login)
    Caracal.exe --edit [files…]      Caracal Notepad
    Caracal.exe --search-window [q]  instant search
    Caracal.exe --version
    Caracal.exe --smoke-test         open every window offscreen and exit (used by CI)

Like on Linux it's a single instance: a second launch hands its request to the running one."""

import getpass
import os
import sys

from caracal import APP_NAME, __version__

_server = None


def server_name():
    user = "".join(c for c in (getpass.getuser() or "user") if c.isalnum())
    return "caracal-win-%s" % user


def parse(argv):
    """The request a launch makes: "show", "tray", "explore\t<path>", "edit\t<paths…>" or
    "search\t<folder>\t<query>"."""
    from caracal import cli
    from caracal import paths as pth
    args = argv[1:]
    edit = cli.edit_args(argv)
    if edit is not None:
        return "\t".join(["edit"] + edit)
    search = cli.search_window_args(argv)
    if search is not None:
        return "search\t%s\t%s" % (search[1], search[0])
    explore = cli.explorer_args(argv)
    if explore is not None:
        return "explore\t%s" % pth.native(explore)
    plain = [a for a in args if not a.startswith("--")]
    if plain:                                # Explorer's "%V": a folder or drive
        target = plain[0].strip('"')
        if target.lower().startswith("file:"):
            from PySide6.QtCore import QUrl
            target = QUrl(target).toLocalFile() or target
        if len(target) == 2 and target[1] == ":":
            target += "\\"
        if target.startswith("::{"):          # a shell folder (This PC, Network, …)
            return "show"
        return "explore\t%s" % pth.native(os.path.abspath(target))
    return "tray" if "--tray" in args else "show"


def switches(argv):
    """--autostart on|off, --open-folders on|off and --file-types on|off (no window)."""
    from caracal.win import shell

    def value(flag):
        i = argv.index(flag)
        return i + 1 < len(argv) and argv[i + 1].lower() in ("on", "1", "true", "yes")
    try:
        if "--autostart" in argv:
            shell.set_autostart(value("--autostart"))
        if "--open-folders" in argv:
            shell.set_folders(value("--open-folders"))
        if "--file-types" in argv:           # Caracal Notepad in Open with / Default apps
            from caracal.win import assoc
            assoc.register_notepad() if value("--file-types") else assoc.unregister_notepad()
    except OSError:
        return 1
    return 0


def _forward(message):
    from PySide6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(("%s\n%s" % (__version__, message)).encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print("%s for Windows %s" % (APP_NAME, __version__))
        return 0
    if "--autostart" in argv or "--open-folders" in argv or "--file-types" in argv:
        return switches(argv)        # the installer and uninstaller set these
    if "--smoke-test" in argv:
        from caracal.win import smoke
        return smoke.run()
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    message = parse(argv)
    QApplication.setApplicationName("caracal")
    QApplication.setApplicationDisplayName(APP_NAME)
    QApplication.setApplicationVersion(__version__)
    app = QApplication(argv)
    from caracal import tooltips
    tooltips.install(app)
    app.setQuitOnLastWindowClosed(False)
    if _forward(message):
        return 0
    global _server
    QLocalServer.removeServer(server_name())
    server = _server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(server_name())

    from caracal import crash_ui, crashlog
    crashlog.enable_faulthandler()
    crash_ui.install_excepthook()
    from caracal import hangwatch
    hangwatch.start()          # a freeze leaves a report of where it was stuck
    from caracal.icons import apply_app_icon
    apply_app_icon()        # window icon; after an update also the shortcuts' icon again
    from caracal.win import shell
    try:
        shell.refresh_registrations()       # after an update: point the switches at us
    except OSError:
        pass
    from caracal.win.controller import WinController
    ctl = WinController(start_in_tray=message == "tray")
    from caracal.editor import window as notepad
    notepad.controller = ctl

    def handle(msg):
        if msg == "edit" or msg.startswith("edit\t"):
            notepad.open_paths(msg.split("\t")[1:])
        elif msg.startswith("explore\t"):
            path = msg.split("\t", 1)[1]
            ctl.open_explorer(path) if path else ctl.open_explorer_or_restore()
        elif msg.startswith("search\t"):
            _, folder, query = (msg.split("\t", 2) + ["", ""])[:3]
            ctl.open_search(query, folder)
        elif msg.strip() == "tray":
            if ctl.tray is None:
                ctl.show_default()
        else:
            ctl.show_default()

    def on_connection():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.waitForReadyRead(500)
            raw = bytes(conn.readAll()).decode("utf-8", "replace")
            conn.disconnectFromServer()
            conn.deleteLater()
            _version, _, msg = raw.partition("\n") if "\n" in raw else ("", "", raw)
            handle(msg)

    server.newConnection.connect(on_connection)
    app.aboutToQuit.connect(ctl.save_session)
    app.aboutToQuit.connect(lambda: None if ctl._quitting else ctl.index.stop())
    app.commitDataRequest.connect(lambda *_a: ctl.save_session())
    QTimer.singleShot(0, lambda: handle(message))
    return app.exec()
