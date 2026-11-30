# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""File chooser backend for xdg-desktop-portal: `caracal --portal`.

xdg-desktop-portal starts this on demand (D-Bus activation of
org.freedesktop.impl.portal.desktop.caracal) when portals.conf routes
org.freedesktop.impl.portal.FileChooser to "caracal" (see portal_setup.py). Each OpenFile /
SaveFile / SaveFiles call shows a FileChooserDialog and answers when it closes; the
frontend can cancel a call through the org.freedesktop.impl.portal.Request object at the
call's handle. The process stays up while it's used and exits after a quiet spell.

Runs separately from the tray app (its own small process), so a dialog never waits on
Explorer windows or the index, and the tray app's single-instance logic isn't involved.
"""

import os
import signal
import sys

BUS_NAME = "org.freedesktop.impl.portal.desktop.caracal"
OBJECT_PATH = "/org/freedesktop/portal/desktop"
IDLE_EXIT_MS = 10 * 60 * 1000

_ARGS = """
      <arg type="o" name="handle" direction="in"/>
      <arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/>
      <arg type="a{sv}" name="results" direction="out"/>"""

XML = """
<node>
  <interface name="org.freedesktop.impl.portal.FileChooser">
    <method name="OpenFile">%s</method>
    <method name="SaveFile">%s</method>
    <method name="SaveFiles">%s</method>
  </interface>
</node>
""" % (_ARGS, _ARGS, _ARGS)

REQUEST_XML = """
<node>
  <interface name="org.freedesktop.impl.portal.Request">
    <method name="Close"/>
  </interface>
</node>
"""

SUCCESS, CANCELLED, OTHER = 0, 1, 2
METHOD_MODES = {"OpenFile": "open", "SaveFile": "save", "SaveFiles": "save_files"}
RESULT_TYPES = {"uris": "as", "choices": "a(ss)", "current_filter": "(sa(us))",
                "writable": "b"}


def encode_results(results):
    """Plain results dict -> {key: GLib.Variant} for the a{sv} reply."""
    from gi.repository import GLib
    out = {}
    for key, value in results.items():
        sig = RESULT_TYPES.get(key)
        if sig is None:
            continue
        if key == "current_filter":
            value = (value[0], [(int(k), p) for k, p in value[1]])
        out[key] = GLib.Variant(sig, value)
    return out


def _clean_env():
    """Never use the portal for our own dialogs (we ARE the portal), and keep our usual look
    if the 'other apps' switch set QT_QPA_PLATFORMTHEME for the session."""
    os.environ.pop("PLASMA_INTEGRATION_USE_PORTAL", None)
    if os.environ.get("QT_QPA_PLATFORMTHEME") == "xdgdesktopportal":
        os.environ.pop("QT_QPA_PLATFORMTHEME")
    os.environ.pop("GTK_USE_PORTAL", None)


def _set_parent(dlg, parent_window):
    """Keep the dialog on top of the app that asked (X11 only: Qt has no public way to use a
    Wayland xdg-foreign handle)."""
    from PySide6.QtGui import QGuiApplication, QWindow
    if not parent_window.startswith("x11:") or QGuiApplication.platformName() != "xcb":
        return
    try:
        xid = int(parent_window[4:], 16)
    except ValueError:
        return
    foreign = QWindow.fromWinId(xid)
    if foreign is None:
        return
    dlg.winId()                      # create the native window
    handle = dlg.windowHandle()
    if handle is not None:
        handle.setTransientParent(foreign)
        dlg._foreign_parent = foreign


class Backend:
    def __init__(self, app):
        from PySide6.QtCore import QTimer
        self.app = app
        self.active = {}             # handle -> (dialog, invocation, Request)
        self.quitting = False
        self.idle = QTimer()
        self.idle.setSingleShot(True)
        self.idle.setInterval(IDLE_EXIT_MS)
        self.idle.timeout.connect(self._idle_quit)
        self.idle.start()
        self.conn = None
        self.owner = 0

    # -- D-Bus ---------------------------------------------------------------------------

    def own(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        self.Gio = Gio
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.req_node = Gio.DBusNodeInfo.new_for_xml(REQUEST_XML)
        self.owner = Gio.bus_own_name(Gio.BusType.SESSION, BUS_NAME,
                                      Gio.BusNameOwnerFlags.NONE,
                                      self._on_bus, None, self._on_lost)

    def _on_bus(self, conn, _name):
        self.conn = conn
        conn.register_object(OBJECT_PATH, self.node.interfaces[0], self._call, None, None)

    def _on_lost(self, _conn, _name):
        # another copy owns the name (or the bus went away): nothing for us to do
        if not self.active:
            self.app.quit()

    def _call(self, conn, sender, path, iface, method, params, invocation):
        from PySide6.QtCore import QTimer
        mode = METHOD_MODES.get(method)
        if mode is None:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
            return
        handle, app_id, parent_window, title, options = params.unpack()
        # Leave the GLib callback before building widgets.
        QTimer.singleShot(0, lambda: self._start(mode, handle, app_id, parent_window, title,
                                                 options, invocation))

    def _start(self, mode, handle, app_id, parent_window, title, options, invocation):
        from gi.repository import GLib
        self.idle.stop()
        try:
            from caracal.filechooser import FileChooserDialog, Request
            req = Request(mode, title, options, app_id, parent_window)
            dlg = FileChooserDialog(req)
        except Exception as exc:     # answer the app rather than leaving it hanging
            sys.stderr.write("caracal portal: %s\n" % exc)
            invocation.return_value(GLib.Variant("(ua{sv})", (OTHER, {})))
            self._maybe_idle()
            return
        reg_id = 0
        try:
            reg_id = self.conn.register_object(handle, self.req_node.interfaces[0],
                                               self._request_call, None, None)
        except Exception:
            reg_id = 0               # the handle is optional for us; Close just won't work
        self.active[handle] = (dlg, invocation, req, reg_id)
        dlg.finished.connect(lambda code, h=handle: self._finish(h, code))
        _set_parent(dlg, parent_window)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _request_call(self, conn, sender, path, iface, method, params, invocation):
        invocation.return_value(None)
        from PySide6.QtCore import QTimer
        if method == "Close" and path in self.active:
            dlg = self.active[path][0]
            QTimer.singleShot(0, dlg.reject)

    def _finish(self, handle, code):
        from gi.repository import GLib
        entry = self.active.pop(handle, None)
        if entry is None:
            return
        dlg, invocation, req, reg_id = entry
        if reg_id:
            try:
                self.conn.unregister_object(reg_id)
            except Exception:
                pass
        if code and req.paths:
            reply = (SUCCESS, encode_results(req.result()))
        else:
            reply = (CANCELLED, {})
        invocation.return_value(GLib.Variant("(ua{sv})", reply))
        dlg.deleteLater()
        self._maybe_idle()

    # -- lifetime ------------------------------------------------------------------------

    def _maybe_idle(self):
        if self.active:
            return
        if self.quitting:
            self.app.quit()
        else:
            self.idle.start()

    def _idle_quit(self):
        if not self.active:
            self.app.quit()

    def request_quit(self):
        """After an upgrade: exit now if idle, else once the open dialogs close. The next
        request starts the new version through D-Bus activation."""
        self.quitting = True
        self._maybe_idle()


def _pump_glib_if_needed(app):
    """Gio delivers calls on the GLib main context. Qt normally runs on it (glib event
    dispatcher); if this Qt build doesn't, iterate it from a timer."""
    from PySide6.QtCore import QAbstractEventDispatcher, QTimer
    disp = QAbstractEventDispatcher.instance()
    name = disp.metaObject().className() if disp is not None else ""
    if "Glib" in name:
        return None
    from gi.repository import GLib
    ctx = GLib.MainContext.default()
    t = QTimer()
    t.timeout.connect(lambda: [ctx.iteration(False) for _ in range(20) if ctx.pending()])
    t.start(15)
    return t


def main(argv):
    _clean_env()
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio  # noqa: F401
    except (ImportError, ValueError):
        sys.stderr.write("caracal --portal needs PyGObject (python3-gobject / python3-gi).\n")
        return 1
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from caracal import APP_ID, APP_NAME, __version__
    QApplication.setApplicationName("caracal")
    QApplication.setApplicationDisplayName(APP_NAME)
    QApplication.setApplicationVersion(__version__)
    QApplication.setDesktopFileName(APP_ID)
    app = QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    from caracal.icons import app_icon
    app.setWindowIcon(app_icon())
    pump = _pump_glib_if_needed(app)  # noqa: F841  (kept alive)
    backend = Backend(app)
    backend.own()

    # The package's install scripts send SIGUSR1 after an upgrade (see the RPM spec).
    flag = []
    signal.signal(signal.SIGUSR1, lambda *_a: flag.append(True))
    signal.signal(signal.SIGTERM, lambda *_a: app.quit())
    tick = QTimer()
    tick.timeout.connect(lambda: flag and (flag.clear(), backend.request_quit()))
    tick.start(1000)
    return app.exec()
