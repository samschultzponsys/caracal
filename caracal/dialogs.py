# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Map/edit drive dialog, preferences and changelog."""

import os
import sys

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget,
)

from caracal import APP_NAME, __version__
from caracal import autostart, compat, deps, discovery
from caracal.background import run_async
from caracal.widgets import add_reveal_action
from caracal.icons import TRAY_STYLES
from caracal.model import format_remote, new_drive_id, parse_address, suggest_mount_point
from caracal.theme import THEMES

SMB_VERSIONS = (("", "Automatic (recommended)"), ("3.1.1", "SMB 3.1.1"), ("3.02", "SMB 3.02"),
                ("3.0", "SMB 3.0"), ("2.1", "SMB 2.1"), ("2.0", "SMB 2.0"),
                ("1.0", "SMB 1.0 (insecure, legacy devices only)"))
NFS_VERSIONS = (("", "Automatic (recommended)"), ("4.2", "NFS 4.2"), ("4.1", "NFS 4.1"),
                ("4", "NFS 4.0"), ("3", "NFS 3"))

DEFAULTS = {
    "theme": "system",
    "mount_root": "/mnt",
    "refresh_seconds": 5,
    "default_automount": True,
    "default_idle_minutes": 0,
    "default_start_at_boot": True,
    "confirm_remove": True,
    "watch_retry_minutes": 5,
    "watch_on_fail": "lock",
    "watch_recover_dead": True,
    "watch_sweep_all": True,
    "tray_enabled": True,
    "close_to_tray": True,
    "notify_failures": True,
    "tray_hint_shown": False,
    "tray_icon_style": "color",
    "tray_show_status": True,
    "auto_check_updates": True,
    "update_check_hours": 1,
    "update_dot_flash": True,
    "default_bookmark": True,
    "explorer_mode": False,
    "tray_in_explorer_mode": False,
}
from caracal.index_manager import INDEX_DEFAULTS  # noqa: E402
DEFAULTS.update(INDEX_DEFAULTS)


def wide_clients(clients):
    """An export's client list (from showmount) lets in more than single addresses: "*",
    "(everyone)" or a whole network."""
    for c in (clients or "").replace(",", " ").split():
        c = c.split("(", 1)[0] if not c.startswith("(") else c
        if c in ("*", "(everyone)", "everyone") or "/" in c or "*" in c:
            return True
    return False


def setting(settings, key):
    default = DEFAULTS[key]
    value = settings.value(key, default)
    if isinstance(default, bool):
        return value if isinstance(value, bool) else str(value).lower() in ("true", "1")
    if isinstance(default, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    return str(value)


def _form():
    form = QFormLayout()
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return form


def _combo(items, current=""):
    box = QComboBox()
    for value, label in items:
        box.addItem(label, value)
    idx = box.findData(current)
    box.setCurrentIndex(max(idx, 0))
    return box


class DriveDialog(QDialog):
    """Create or edit a network drive."""

    def __init__(self, settings, drive=None, taken=(), parent=None, template=None, title=None):
        super().__init__(parent)
        self.settings = settings
        self.drive = drive
        self.taken = set(taken)
        self.editing = drive is not None
        spec = dict(drive.spec) if drive else dict(template or {})
        self.drive_id = (spec.get("id") if self.editing else None) or new_drive_id()
        prefilled = bool(spec.get("server"))
        smb0 = spec.get("smb", {})
        self._had_password = (self.editing and spec.get("type") == "smb"
                              and not smb0.get("guest") and not smb0.get("kerberos"))
        # Only a path/name that was actually given counts as chosen; otherwise keep
        # suggesting /mnt/<share> (opening from Browse or "faster connection" used to leave
        # the local folder empty, so it had to be typed every time).
        self._mp_touched = bool(spec.get("mount_point"))
        self._name_touched = bool(spec.get("name"))

        self.setWindowTitle(title or ("Edit network drive" if self.editing
                                      else "Map network drive"))
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)

        intro = QLabel("Specify the shared folder you want to connect to.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = _form()
        self.kind = _combo((("smb", "SMB / Windows share"), ("nfs", "NFS export")),
                           spec.get("type", "smb"))
        self.address = QLineEdit()
        self.address.setPlaceholderText(r"\\server\share   or   server:/export")
        self.address.setClearButtonEnabled(True)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.PlainText)
        # "this server also shares it over NFS" tip, checked in the background
        self.fast_hint = QLabel()
        self.fast_hint.setWordWrap(True)
        self.fast_hint.setTextFormat(Qt.RichText)
        self.fast_hint.hide()
        self.fast_hint.linkActivated.connect(self._use_nfs)
        self._fast_timer = QTimer(self)
        self._fast_timer.setSingleShot(True)
        self._fast_timer.setInterval(900)
        self._fast_timer.timeout.connect(self._probe_nfs)
        self.name = QLineEdit()
        self.mount_point = QLineEdit()
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._browse)
        net_browse = QPushButton("Browse…")
        net_browse.setToolTip("Find servers and shares on the network")
        net_browse.clicked.connect(self._browse_network)
        addr_row = QWidget()
        addr_layout = QHBoxLayout(addr_row)
        addr_layout.setContentsMargins(0, 0, 0, 0)
        addr_layout.addWidget(self.address, 1)
        addr_layout.addWidget(net_browse)
        mp_row = QWidget()
        mp_layout = QHBoxLayout(mp_row)
        mp_layout.setContentsMargins(0, 0, 0, 0)
        mp_layout.addWidget(self.mount_point, 1)
        mp_layout.addWidget(browse)

        form.addRow("Folder:", addr_row)
        form.addRow("", self.hint)
        form.addRow("", self.fast_hint)
        form.addRow("Protocol:", self.kind)
        form.addRow("Name:", self.name)
        form.addRow("Local folder:", mp_row)
        layout.addLayout(form)

        # SMB
        smb = spec.get("smb", {})
        self.smb_box = QGroupBox("Sign in")
        sform = _form()
        self.auth = _combo((("password", "User name and password"),
                            ("guest", "Guest (no password)"),
                            ("kerberos", "Kerberos ticket (domain sign-in)")),
                           "guest" if smb.get("guest") else
                           "kerberos" if smb.get("kerberos") else "password")
        self.username = QLineEdit(smb.get("username", ""))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        add_reveal_action(self.password)
        if self._had_password:
            self.password.setPlaceholderText("(unchanged)")
        self.domain = QLineEdit(smb.get("domain", ""))
        self.domain.setPlaceholderText("optional, e.g. WORKGROUP")
        self.smb_version = _combo(SMB_VERSIONS, smb.get("version", ""))
        self.seal = QCheckBox("Encrypt traffic (needs SMB 3)")
        self.seal.setChecked(bool(smb.get("seal")))
        self.all_users = QCheckBox("Every user on this computer can write to it")
        self.all_users.setToolTip("By default only you can write to the drive's files.")
        self.all_users.setChecked(bool(smb.get("all_users")))
        sform.addRow("Sign in with:", self.auth)
        sform.addRow("User name:", self.username)
        sform.addRow("Password:", self.password)
        sform.addRow("Domain:", self.domain)
        sform.addRow("SMB version:", self.smb_version)
        sform.addRow(self.seal)
        sform.addRow(self.all_users)
        self.smb_box.setLayout(sform)
        layout.addWidget(self.smb_box)

        # NFS
        self.nfs_box = QGroupBox("NFS")
        nform = _form()
        self.nfs_version = _combo(NFS_VERSIONS, spec.get("nfs", {}).get("version", ""))
        self.nfs_soft = QCheckBox("Don't freeze apps if the server goes away (soft mount)")
        self.nfs_soft.setToolTip("Apps get an error after about 45 seconds instead of waiting "
                                 "forever. Good for laptops; a write in progress can be lost.")
        self.nfs_soft.setChecked(bool(spec.get("nfs", {}).get("soft")))
        nform.addRow("NFS version:", self.nfs_version)
        nform.addRow(self.nfs_soft)
        self.nfs_box.setLayout(nform)
        layout.addWidget(self.nfs_box)

        # Options
        opt_box = QGroupBox("Options")
        oform = _form()
        self.start_at_boot = QCheckBox("Reconnect at startup")
        self.start_at_boot.setChecked(spec.get("start_at_boot",
                                               setting(settings, "default_start_at_boot")))
        self.automount = QCheckBox("Connect on first access (automount)")
        self.automount.setToolTip("The share is mounted when something opens the folder, so "
                                  "startup never waits for the network.")
        self.automount.setChecked(spec.get("automount", setting(settings, "default_automount")))
        self.idle = QSpinBox()
        self.idle.setRange(0, 10080)
        self.idle.setSuffix(" min")
        self.idle.setSpecialValueText("Never")
        idle_secs = spec.get("idle_timeout")
        self.idle.setValue(idle_secs // 60 if isinstance(idle_secs, int)
                           else setting(settings, "default_idle_minutes"))
        self.read_only = QCheckBox("Read-only")
        self.read_only.setChecked(bool(spec.get("read_only")))
        self.bookmark = QCheckBox("Show in the file manager sidebar")
        self.bookmark.setChecked(spec.get("bookmark", setting(settings, "default_bookmark")))
        self.extra = QLineEdit(spec.get("extra_options", ""))
        self.extra.setPlaceholderText("advanced, comma-separated mount options")
        oform.addRow(self.start_at_boot)
        oform.addRow(self.automount)
        oform.addRow("Disconnect when idle:", self.idle)
        oform.addRow(self.read_only)
        oform.addRow(self.bookmark)
        oform.addRow("Extra options:", self.extra)
        from caracal.netfields import network_fields
        self.wol, self.nets, nets_row = network_fields(self, spec)
        oform.addRow("Wake this server:", self.wol)
        oform.addRow("Connect only on:", nets_row)
        opt_box.setLayout(oform)
        layout.addWidget(opt_box)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Save" if self.editing else "Connect")
        self.test_btn = buttons.addButton("Test connection", QDialogButtonBox.ActionRole)
        self.test_btn.clicked.connect(self._test)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.tools = discovery.available()

        if prefilled:
            self.address.setText(format_remote(spec.get("type"), spec.get("server", ""),
                                               spec.get("share", "")))
            self.name.setText(spec.get("name", ""))
            self.mount_point.setText(spec.get("mount_point", ""))
            self.taken.discard(spec.get("mount_point", ""))

        self.address.textChanged.connect(self._address_changed)
        self.kind.currentIndexChanged.connect(self._address_changed)
        self.mount_point.textEdited.connect(lambda _t: setattr(self, "_mp_touched", True))
        self.name.textEdited.connect(lambda _t: setattr(self, "_name_touched", True))
        self.auth.currentIndexChanged.connect(self._update_visibility)
        self.automount.toggled.connect(self._update_visibility)
        self._address_changed()
        self._update_visibility()
        self.address.setFocus()

    # -- helpers ----------------------------------------------------------

    def _parsed(self):
        return parse_address(self.address.text(), self.kind.currentData())

    def _address_changed(self, *_):
        addr = self._parsed()
        if addr.kind and addr.kind != self.kind.currentData():
            self.kind.blockSignals(True)
            self.kind.setCurrentIndex(self.kind.findData(addr.kind))
            self.kind.blockSignals(False)
        if not self.address.text().strip():
            self.hint.setText("Examples: \\\\nas\\media   smb://nas/media   nas:/srv/export")
        elif addr.errors:
            self.hint.setText("⚠ " + " ".join(addr.errors))
        elif addr.kind == "smb":
            self.hint.setText("SMB share “%s” on %s" % (addr.share, addr.server))
        else:
            self.hint.setText("NFS export %s on %s" % (addr.share, addr.server))
        self.fast_hint.hide()
        if addr.valid and addr.kind == "smb":
            self._fast_timer.start()
        if addr.username and not self.username.text():
            self.username.setText(addr.username)
        if addr.domain and not self.domain.text():
            self.domain.setText(addr.domain)
        if addr.valid:
            if not self._name_touched:
                leaf = [p for p in addr.share.split("/") if p]
                self.name.setText("%s on %s" % (leaf[-1] if leaf else addr.share, addr.server))
            if not self._mp_touched:
                self.mount_point.setText(suggest_mount_point(
                    setting(self.settings, "mount_root"), addr, self.taken))
        self._update_visibility()

    def _probe_nfs(self):
        from caracal import fastpath
        from caracal.background import run_async
        addr = self._parsed()
        if not (addr.valid and addr.kind == "smb"):
            return
        key = (addr.server, addr.share)

        def done(res, _err):
            now = self._parsed()
            if (now.server, now.share) != key or now.kind != "smb" or not res:
                return
            if res.get("export") and res.get("allowed") is False:
                self._nfs_target = ""
                self.fast_hint.setText(
                    "⚡ %s also shares this folder over NFS (<b>%s</b>), which is much faster "
                    "on Linux, but only to %s, not to this computer (%s). Add %s to that "
                    "export's rule on the server (e.g. <code>%s(rw,sec=sys,insecure)</code>) "
                    "to use it. <a href='rule'><b>Make a rule for just your computers…</b></a>"
                    % (addr.server, res["export"], res.get("clients") or "others",
                       res.get("my_ip") or "?", res.get("my_ip") or "this computer",
                       res.get("my_ip") or "IP"))
            elif res.get("export"):
                self._nfs_target = "%s:%s" % (addr.server, res["export"])
                self.fast_hint.setText(
                    "⚡ %s also shares this folder over NFS (<b>%s</b>), which is usually much "
                    "faster on Linux. <a href='nfs'><b>Use NFS instead (recommended)</b></a>"
                    "<br>NFS has no sign-in: the server decides by this computer's address."
                    % (addr.server, res["export"])
                    + (("<br>It currently lets in <b>%s</b>, which is more than your own "
                        "computers. <a href='rule'>Lock it down…</a>" % res["clients"])
                       if wide_clients(res.get("clients", "")) else ""))
            else:
                self.fast_hint.setText("⚡ %s also offers NFS, which is usually faster on Linux, "
                                       "but no export matching “%s” was found."
                                       % (addr.server, addr.share))
            self._nfs_export = res.get("export") or ""
            self.fast_hint.show()
            self.adjustSize()
        run_async(self, lambda: fastpath.nfs_alternative(addr.server, addr.share), done)

    def _use_nfs(self, link):
        if link == "rule":
            from caracal.nfsrule_dialog import NfsRuleDialog
            NfsRuleDialog(self, self._parsed().server, getattr(self, "_nfs_export", "")).exec()
            return
        target = getattr(self, "_nfs_target", "")
        if target:
            self.kind.setCurrentIndex(self.kind.findData("nfs"))
            self.address.setText(target)

    def _update_visibility(self, *_):
        is_smb = self.kind.currentData() == "smb"
        self.smb_box.setVisible(is_smb)
        self.nfs_box.setVisible(not is_smb)
        mode = self.auth.currentData()
        self.username.setEnabled(mode != "guest")
        self.password.setEnabled(mode == "password")
        self.domain.setEnabled(mode == "password")
        tool = "smbclient" if is_smb else "showmount"
        self.test_btn.setEnabled(self.tools.get(tool, False))
        self.test_btn.setToolTip("" if self.tools.get(tool) else
                                 "Install %s to test connections."
                                 % ("samba-client / smbclient" if is_smb else "nfs-utils"))
        self.idle.setEnabled(self.automount.isChecked())
        self.adjustSize()

    def _browse(self):
        start = self.mount_point.text() or setting(self.settings, "mount_root")
        path = QFileDialog.getExistingDirectory(self, "Choose local folder",
                                                os.path.dirname(start.rstrip("/")) or "/")
        if path:
            self.mount_point.setText(path)
            self._mp_touched = True

    def _error(self, text, widget=None):
        QMessageBox.warning(self, self.windowTitle(), text)
        if widget is not None:
            widget.setFocus()

    def _accept(self):
        addr = self._parsed()
        if not addr.valid:
            self._error(" ".join(addr.errors) or "Enter the folder to connect to.", self.address)
            return
        if not self.name.text().strip():
            self._error("Enter a name for this drive.", self.name)
            return
        mp = self.mount_point.text().strip()
        if not mp.startswith("/"):
            self._error("The local folder must be an absolute path such as /mnt/share.",
                        self.mount_point)
            return
        if mp.rstrip("/") in self.taken:
            self._error("Another drive already uses %s." % mp, self.mount_point)
            return
        mode = self.auth.currentData()
        if addr.kind == "smb" and mode == "password":
            if not self.username.text().strip():
                self._error("Enter a user name, or choose guest access.", self.username)
                return
            if not self.password.text() and not self._had_password:
                self._error("Enter the password for this share.", self.password)
                return
            if "\n" in self.password.text():
                self._error("The password cannot contain line breaks.", self.password)
                return
        self.accept()

    def _browse_network(self):
        from caracal.browse import BrowseDialog
        dlg = BrowseDialog(self.username.text().strip(), self.password.text(),
                           self.domain.text().strip(), self)
        if not dlg.exec() or not dlg.result_share():
            return
        kind, server, share = dlg.result_share()
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.address.setText(format_remote(kind, server, share))
        user, pw, dom = dlg.credentials()
        if kind == "smb" and user and self.auth.currentData() == "password":
            self.username.setText(user)
            if pw:
                self.password.setText(pw)
            if dom:
                self.domain.setText(dom)

    def _test(self):
        addr = self._parsed()
        if not addr.valid:
            self._error(" ".join(addr.errors) or "Enter the folder to connect to.", self.address)
            return
        mode = self.auth.currentData()
        if addr.kind == "smb" and mode == "password" and not self.password.text():
            self._error("Enter the password to test the connection.", self.password)
            return
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Testing…")
        if addr.kind == "smb":
            user, pw, dom = self.username.text().strip(), self.password.text(), \
                self.domain.text().strip()
            fn = lambda: discovery.test_smb(addr.server, addr.share, user, pw, dom,  # noqa: E731
                                            kerberos=mode == "kerberos", guest=mode == "guest")
        else:
            fn = lambda: discovery.test_nfs(addr.server, addr.share)  # noqa: E731
        run_async(self, fn, self._tested)

    def _tested(self, result, exc):
        self.test_btn.setText("Test connection")
        self._update_visibility()
        ok, msg = result if result else (False, str(exc))
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Test connection", msg)

    def request(self):
        """Return (spec, password-or-None) for the helper's apply command."""
        addr = self._parsed()
        spec = {
            "id": self.drive_id,
            "name": self.name.text().strip(),
            "type": addr.kind,
            "server": addr.server,
            "share": addr.share,
            "mount_point": "/" + self.mount_point.text().strip().strip("/"),
            "automount": self.automount.isChecked(),
            "idle_timeout": self.idle.value() * 60 if self.automount.isChecked() else 0,
            "start_at_boot": self.start_at_boot.isChecked(),
            "read_only": self.read_only.isChecked(),
            "bookmark": self.bookmark.isChecked(),
            "extra_options": self.extra.text().strip(),
        }
        from caracal.netfields import network_values
        spec.update(network_values(self.wol, self.nets))
        password = None
        if addr.kind == "smb":
            mode = self.auth.currentData()
            spec["smb"] = {
                "guest": mode == "guest",
                "kerberos": mode == "kerberos",
                "seal": self.seal.isChecked(),
                "all_users": self.all_users.isChecked(),
                "username": self.username.text().strip(),
                "domain": self.domain.text().strip(),
                "version": self.smb_version.currentData(),
                "uid": os.getuid(),
                "gid": os.getgid(),
            }
            if mode == "password" and self.password.text():
                password = self.password.text()
        else:
            spec["nfs"] = {"version": self.nfs_version.currentData(),
                           "soft": self.nfs_soft.isChecked()}
        return spec, password


class PreferencesDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Preferences")
        self.setMinimumSize(560, 420)
        self.resize(900, 640)
        self.imported = False
        layout = QVBoxLayout(self)
        self.theme = _combo(THEMES, setting(settings, "theme"))
        self.mount_root = QLineEdit(setting(settings, "mount_root"))
        self.refresh = QSpinBox()
        self.refresh.setRange(2, 300)
        self.refresh.setSuffix(" s")
        self.refresh.setValue(setting(settings, "refresh_seconds"))
        self.automount = QCheckBox("New drives connect on first access")
        self.automount.setChecked(setting(settings, "default_automount"))
        self.start_at_boot = QCheckBox("New drives reconnect at startup")
        self.start_at_boot.setChecked(setting(settings, "default_start_at_boot"))
        self.idle = QSpinBox()
        self.idle.setRange(0, 10080)
        self.idle.setSuffix(" min")
        self.idle.setSpecialValueText("Never")
        self.idle.setValue(setting(settings, "default_idle_minutes"))
        self.confirm = QCheckBox("Ask before removing a drive")
        self.confirm.setChecked(setting(settings, "confirm_remove"))
        # When a drive can't connect (the root watchdog timer does the work)
        self.w_on_fail = _combo((("lock", "Lock the empty folder so nothing can write into it"),
                                 ("remove", "Remove the empty folder"),
                                 ("keep", "Leave the folder as it is")),
                                setting(settings, "watch_on_fail"))
        self.w_on_fail.setToolTip(
            "When a drive fails or is disconnected, its folder (e.g. /mnt/media) stays behind "
            "empty. Programs then see an empty share or write into it, filling your own disk. "
            "Locking it stops that; mounting still works normally.")
        self.w_retry = QSpinBox()
        self.w_retry.setRange(0, 1440)
        self.w_retry.setSuffix(" min")
        self.w_retry.setSpecialValueText("Never")
        self.w_retry.setValue(int(setting(settings, "watch_retry_minutes")))
        self.w_retry.setToolTip("Retry drives that should be connected but aren't, once the "
                                "server answers. Runs in the background even when Caracal "
                                "isn't open. Drives you disconnected stay disconnected.")
        self.w_dead = QCheckBox("Unmount shares that stop responding, then retry")
        self.w_dead.setChecked(bool(setting(settings, "watch_recover_dead")))
        self.w_dead.setToolTip("A share whose server went away can freeze every program that "
                               "touches it. Caracal checks connected shares every minute.")
        self.w_sweep = QCheckBox("Also other network mounts (not made by Caracal)")
        self.w_sweep.setChecked(bool(setting(settings, "watch_sweep_all")))
        self.w_sweep.setToolTip("Detach any SMB/NFS/SFTP/FTP/WebDAV mount that stopped "
                                "answering — one dead mount can stop every Flatpak app from "
                                "opening. Mounts that are only slow get a second chance first.")
        self.w_dead.toggled.connect(self.w_sweep.setEnabled)
        self.w_sweep.setEnabled(self.w_dead.isChecked())
        self.auto_updates = QCheckBox("Check for updates automatically")
        self.auto_updates.setChecked(setting(settings, "auto_check_updates"))
        self.update_hours = QSpinBox()
        self.update_hours.setRange(1, 24)
        self.update_hours.setSuffix(" h")
        self.update_hours.setValue(setting(settings, "update_check_hours"))
        self.update_hours.setToolTip("How often to ask GitHub for a new Caracal. Caracal also "
                                     "checks right after starting, after waking from sleep and "
                                     "when you come back to it after a while.")
        self.auto_updates.toggled.connect(self.update_hours.setEnabled)
        self.update_hours.setEnabled(self.auto_updates.isChecked())
        self.update_flash = QCheckBox("Flash the red dot on the version number when an update "
                                      "is ready")
        self.update_flash.setChecked(setting(settings, "update_dot_flash"))
        self.update_flash.setToolTip("Off: the dot stays red without flashing.")
        from caracal import prefs_ui
        self.pages = tabs = prefs_ui.SettingsPages()
        layout.addWidget(tabs, 1)

        tray_box = QWidget()
        tform = _form()
        self.tray_enabled = QCheckBox("Show Caracal in the system tray")
        self.tray_enabled.setChecked(setting(settings, "tray_enabled"))
        self.close_to_tray = QCheckBox("Closing the window keeps Caracal running in the tray")
        self.close_to_tray.setChecked(setting(settings, "close_to_tray"))
        self.notify = QCheckBox("Notify me when a drive fails or disconnects")
        self.notify.setChecked(setting(settings, "notify_failures"))
        self.keep_warnings = QCheckBox("Keep warning pop-ups on screen until I close them")
        kv = settings.value("notify/keep_warnings", True)
        self.keep_warnings.setChecked(kv if isinstance(kv, bool) else str(kv).lower() in ("true", "1"))
        self.keep_warnings.setToolTip("Warnings (failed uploads, drives that won't connect…) "
                                      "stay until you close them. Every notification is also "
                                      "kept under the 🔔 bell in Explorer's status bar, with a "
                                      "button for the suggested step.")
        self.login = QCheckBox("Start Caracal in the tray when I log in")
        self.login.setChecked(autostart.is_enabled())
        self.tray_style = _combo(TRAY_STYLES, setting(settings, "tray_icon_style"))
        self.tray_status = QCheckBox("Tray icon lights up when a drive is connected")
        self.tray_status.setChecked(setting(settings, "tray_show_status"))
        for w in (self.tray_enabled, self.close_to_tray, self.notify, self.keep_warnings,
                  self.login):
            tform.addRow(w)
        tform.addRow("Tray icon:", self.tray_style)
        tform.addRow(self.tray_status)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            status = deps.appindicator_status()
            text = "No system tray was found, so closing the window quits Caracal."
            if status == "missing":
                text += (" GNOME needs the AppIndicator extension for a tray. Install it with:\n"
                         + deps.appindicator_install_hint() + "\nthen log out and back in.")
            elif status == "disabled":
                text += " GNOME's AppIndicator extension is installed but turned off."
            note = QLabel(text)
            note.setWordWrap(True)
            note.setTextInteractionFlags(Qt.TextSelectableByMouse)
            tform.addRow(note)
            if status == "disabled":
                btn = QPushButton("Turn on the tray extension")
                btn.clicked.connect(lambda: self._enable_indicator(btn, note))
                tform.addRow(btn)
        self.tray_enabled.toggled.connect(self._tray_toggled)
        self._tray_toggled(self.tray_enabled.isChecked())
        tray_box.setLayout(tform)

        idx_box = QWidget()
        iform = _form()
        self.rescan = QSpinBox()
        self.rescan.setRange(1, 1440)
        self.rescan.setSuffix(" min")
        self.rescan.setValue(setting(settings, "index/rescan_minutes"))
        self.rescan.setToolTip("How often to check indexed drives for changes made by other "
                               "computers (only changed folders are re-read).")
        self.full = QSpinBox()
        self.full.setRange(1, 24 * 30)
        self.full.setSuffix(" h")
        self.full.setValue(setting(settings, "index/full_hours"))
        self.full.setToolTip("How often to re-read every folder, which also catches files "
                             "edited in place on other computers.")
        self.max_content = QSpinBox()
        self.max_content.setRange(1, 1024)
        self.max_content.setSuffix(" MB")
        self.max_content.setValue(setting(settings, "index/max_content_mb"))
        self.max_content.setToolTip("Larger files are indexed by name only.")
        self.watch_local = QCheckBox("Update right away when I change files from this computer")
        self.watch_local.setChecked(setting(settings, "index/watch_local"))
        self.pause_battery = QCheckBox("Pause indexing on battery power")
        self.pause_battery.setChecked(setting(settings, "index/pause_on_battery"))
        self.yield_browse = QCheckBox("Pause indexing while a folder opens")
        self.yield_browse.setChecked(setting(settings, "index/yield_browse"))
        self.yield_browse.setToolTip("Indexing stops for a moment each time you open a folder "
                                     "(until it has loaded), so a big index being built "
                                     "doesn't slow browsing down.")
        self.separate_proc = QCheckBox("Index in a separate process")
        self.separate_proc.setChecked(setting(settings, "index/separate_process"))
        self.separate_proc.setToolTip("Indexing runs as its own lower-priority process, so "
                                      "building a big index doesn't slow Caracal's windows "
                                      "down. Off: it runs inside Caracal (uses less memory).")
        self.read_workers = QSpinBox()
        self.read_workers.setRange(1, 64)
        self.read_workers.setValue(setting(settings, "index/read_workers"))
        self.read_workers.setToolTip("How many folders indexing reads at the same time. More "
                                     "is much faster on network and cloud drives (each folder "
                                     "waits on the server); a single hard disk can get slower "
                                     "above about 4.")
        self.mount_ready = QCheckBox("Connect on-access drives to index them")
        self.mount_ready.setToolTip("Drives that connect on first access are mounted when "
                                    "it's time to update their index.")
        self.mount_ready.setChecked(setting(settings, "index/mount_ready"))
        self.skip_system = QCheckBox("Skip recycle bins, snapshots and NAS system folders")
        self.skip_system.setChecked(setting(settings, "index/skip_system"))
        from caracal import indexstore
        self.storage = _combo((("encrypted", "Encrypted (key in my keyring)"),
                               ("memory", "In memory only (rebuilt after each login)"),
                               ("plain", "Not encrypted")), indexstore.chosen_mode())
        if compat.WINDOWS:
            self.storage.setItemText(0, "Encrypted (key protected by Windows)")
            self.storage.setItemText(1, "Don't keep it (wiped when Caracal closes)")
            self.storage.setToolTip(
                "The index holds the names (and, if enabled, the contents) of files on your "
                "indexed drives. Encrypted: on disk it's unreadable without a key that only "
                "your Windows account can unlock (DPAPI); while Caracal runs a working copy "
                "sits in your profile and is wiped when Caracal closes. Don't keep it: the "
                "index is rebuilt each time Caracal starts.")
        else:
            self.storage.setToolTip(
                "The index holds the names (and, if enabled, the contents) of files on your "
                "indexed drives. Encrypted: on disk it's unreadable without the key in your "
                "desktop keyring, and the working copy stays in memory. In memory only: "
                "nothing is written to disk at all.")
        storage_note = QLabel(indexstore.describe() + (("\n⚠ " + indexstore.note())
                                                       if indexstore.note() else ""))
        storage_note.setWordWrap(True)
        iform.addRow("Check for changes every:", self.rescan)
        iform.addRow("Full refresh every:", self.full)
        iform.addRow("Read contents of files up to:", self.max_content)
        iform.addRow("Folders read at once:", self.read_workers)
        iform.addRow("Index storage:", self.storage)
        iform.addRow("", storage_note)
        for w in (self.watch_local, self.pause_battery, self.yield_browse, self.separate_proc,
                  self.mount_ready, self.skip_system):
            iform.addRow(w)
        idx_box.setLayout(iform)
        self._tray_box, self._idx_box = tray_box, idx_box
        self._build_explorer_tabs(tabs)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.reset_btn = buttons.addButton("Reset this page", QDialogButtonBox.ResetRole)
        self.reset_btn.setToolTip("Put every setting on the page you're looking at back to how "
                                  "Caracal comes. Nothing is saved until you press OK.")
        self.reset_btn.clicked.connect(lambda: self.reset_page(ask=True))
        layout.addWidget(buttons)

    def reset_page(self, ask=False):
        """Set the inputs on the current page to their defaults (as a fresh install would
        show them). Saved only on OK."""
        import tempfile
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QAbstractButton, QAbstractSlider, QDoubleSpinBox
        i = self.pages.stack.currentIndex()
        title = self.pages.pages[i][0] if 0 <= i < len(self.pages.pages) else ""
        if ask and QMessageBox.question(
                self, "Reset this page", "Put the settings on “%s” back to their defaults?\n\n"
                "Nothing changes until you press OK." % title) != QMessageBox.Yes:
            return 0
        page = self.pages.stack.widget(i)
        with tempfile.TemporaryDirectory() as tmp:
            fresh = PreferencesDialog(QSettings(os.path.join(tmp, "defaults.ini"),
                                                QSettings.IniFormat))
        pairs = [(w, getattr(fresh, name, None)) for name, w in vars(self).items()
                 if isinstance(w, QWidget)]
        pairs += [(w, fresh.feature_boxes.get(k)) for k, w in self.feature_boxes.items()]
        n = 0
        for w, d in pairs:
            if d is None or type(d) is not type(w) or not page.isAncestorOf(w) or not w.isEnabled():
                continue        # (disabled = locked by an environment variable)
            if isinstance(w, QAbstractButton) and w.isCheckable():
                changed = w.isChecked() != d.isChecked()
                w.setChecked(d.isChecked())
            elif isinstance(w, QComboBox):
                changed = w.currentIndex() != d.currentIndex()
                j = w.findData(d.currentData()) if d.currentData() is not None else -1
                w.setCurrentIndex(j if j >= 0 else d.currentIndex())
            elif isinstance(w, (QSpinBox, QDoubleSpinBox, QAbstractSlider)):
                changed = w.value() != d.value()
                w.setValue(d.value())
            elif isinstance(w, QLineEdit) and not w.isReadOnly():
                changed = w.text() != d.text()
                w.setText(d.text())
            else:
                continue
            n += changed
        from caracal.background import dispose_later
        dispose_later(fresh)
        if page.isAncestorOf(self.keys_editor):
            before = self.keys_editor.mapping()
            self.keys_editor.reset_all()
            n += sum(1 for k, v in self.keys_editor.mapping().items() if before.get(k) != v)
        return n

    def _offline_root(self):
        from caracal import offline
        self.off_root = QLineEdit(str(self.settings.value("offline/root", "") or ""))
        self.off_root.setPlaceholderText(offline.default_root(
            str(self.settings.value("locations/root", "mnt") or "mnt")))
        self.off_root.setToolTip("Leave empty to keep offline copies next to your drives: "
                                 "/mnt/Offline, or ~/Offline when new drives go in your home "
                                 "folder (Network drives page).")
        self.loc_root.currentIndexChanged.connect(
            lambda _i: self.off_root.setPlaceholderText(
                offline.default_root(self.loc_root.currentData())))
        return self.off_root

    def _offline_extras(self):
        self.off_ask = QCheckBox("Ask where to put each offline copy")
        self.off_ask.setChecked(str(self.settings.value("offline/ask_where", "false")).lower()
                                in ("true", "1"))
        self.off_limit = QSpinBox()
        self.off_limit.setRange(0, 100000)
        self.off_limit.setSuffix(" GB")
        self.off_limit.setSpecialValueText("No limit")
        self.off_limit.setToolTip("Caracal asks before keeping a folder that would take offline "
                                  "copies past this.")
        try:
            self.off_limit.setValue(int(float(self.settings.value("offline/limit_gb", 0) or 0)))
        except (TypeError, ValueError):
            self.off_limit.setValue(0)

    def _offline_interval(self):
        self.off_every = QSpinBox()
        self.off_every.setRange(1, 24 * 60)
        self.off_every.setSuffix(" min")
        try:
            self.off_every.setValue(int(self.settings.value("offline/interval", 5)))
        except (TypeError, ValueError):
            self.off_every.setValue(5)
        return self.off_every

    def _enable_indicator(self, btn, note):
        if deps.enable_appindicator():
            btn.setEnabled(False)
            note.setText("Tray extension turned on. If the Caracal icon doesn't appear, "
                         "log out and back in.")
        else:
            QMessageBox.warning(self, "Preferences", "Could not turn on the extension. "
                                "Use the Extensions app instead.")

    # -- Explorer -----------------------------------------------------------

    def _build_explorer_tabs(self, tabs):
        from caracal.explorer import fm1
        from caracal.explorer import theme as xtheme
        from caracal.explorer.navpane import LABEL_DEFAULTS
        s = self.settings

        def sv(key, default):
            v = s.value("explorer/" + key, default)
            if isinstance(default, bool):
                return v if isinstance(v, bool) else str(v).lower() in ("true", "1")
            return v

        self.x_mode = QCheckBox("Use Caracal as my file explorer")
        self.x_mode.setToolTip("Opening Caracal (and clicking the tray icon) opens the "
                               "Explorer window. Network drive management stays in the tray menu "
                               "and in Explorer's Network section.")
        self.x_mode.setChecked(setting(s, "explorer_mode"))
        self.x_default = QCheckBox("Make it the default file manager (open folders and "
                                   "“Show in folder” with it)")
        self.x_tray = QCheckBox("Keep the tray icon in explorer mode")
        self.x_tray.setToolTip("Caracal keeps running in the background either way (indexing, "
                               "drive notifications); File → Exit Caracal stops it.")
        self.x_tray.setChecked(setting(s, "tray_in_explorer_mode"))
        self.x_default.setChecked(fm1.is_default())
        if compat.WINDOWS:
            self.x_default.setText("Open folders in Caracal instead of File Explorer "
                                   "(double-click, drives, Win+E)")
            self.x_default.setToolTip("Per user, no admin needed. Windows still uses File "
                                      "Explorer for Control Panel, the Recycle Bin and other "
                                      "apps' Open/Save dialogs. Turning it off puts back exactly "
                                      "what was there.")
        from caracal import portal_setup
        self.x_dialogs = QCheckBox("Use Caracal for Open/Save dialogs in other apps")
        self.x_dialogs.setToolTip(
            "Through the desktop's file chooser portal: Flatpak apps, Firefox, Chrome/Chromium "
            "and most Electron apps (VS Code, Discord…).")
        self.x_dialogs.setChecked(portal_setup.is_enabled())
        self.x_dialogs_all = QCheckBox("Also for apps that draw their own dialog "
                                       "(KDE/Qt and GTK 3 apps; after logging in again)")
        self.x_dialogs_all.setToolTip(
            "Sets %s for your session, so these apps ask the portal for their file dialogs. "
            "On KDE Plasma, KDE apps keep their look." % ", ".join(
                "%s=%s" % kv for kv in sorted(portal_setup.env_vars().items())))
        self.x_dialogs_all.setChecked(portal_setup.other_apps_enabled())
        self.x_dialogs_all.setEnabled(self.x_dialogs.isChecked())
        self.x_dialogs.toggled.connect(self.x_dialogs_all.setEnabled)
        if not portal_setup.portal_installed() or not portal_setup.xdp_available():
            self.x_dialogs.setEnabled(self.x_dialogs.isChecked())
            self.x_dialogs.setToolTip("Needs xdg-desktop-portal and Caracal's portal files "
                                      "(installed with the Caracal package).")
        self.x_layout = _combo((("win10", "Windows 10 (ribbon)"), ("win11", "Windows 11 (command bar)")),
                               sv("layout", "win10"))
        self.x_tabs = QCheckBox("Show tabs")
        self.x_tabs.setChecked(sv("tabs", sv("layout", "win10") != "win10"))
        self.x_start = _combo((("home", "Quick access / Home"), ("thispc", "This PC")),
                              sv("start", "home"))
        self.x_reopen = QCheckBox("Open to the last folder I had open")
        self.x_reopen.setChecked(sv("reopen_last", False))
        self.x_reopen.setToolTip("A new Explorer window opens where the last one was, instead "
                                 "of the page chosen above (if that folder is still there).")
        self.x_unmounted = QCheckBox("Show USB drives that aren't mounted")
        self.x_unmounted.setChecked(sv("show_unmounted", True))
        self.x_unmounted.setToolTip("Plugged-in drives that aren't mounted (e.g. unmounted from "
                                    "the desktop's tray) appear greyed out in This PC: click to "
                                    "open, right-click to eject. Not on Windows.")
        self.x_title_name = QCheckBox("Add “%s” to Explorer window titles" % APP_NAME)
        self.x_title_name.setChecked(sv("title_app_name", False))
        self.x_title_name.setToolTip("Off: the taskbar shows just the folder (“Downloads”), "
                                     "like File Explorer. On: “Downloads — %s”." % APP_NAME)
        self.x_folder_icons = QPushButton("Folder icons…")
        self.x_folder_icons.setToolTip("Choose your own pictures for Home, This PC, Downloads, "
                                       "Documents, Music, drives and other folders. Without "
                                       "one, the system's icon theme is used.")
        self.x_folder_icons.clicked.connect(self._folder_icons)
        self.x_click = _combo((("double", "Double-click to open an item"),
                               ("single", "Single-click to open an item")),
                              "single" if sv("single_click", False) else "double")
        self.x_ext = QCheckBox("Show file name extensions")
        self.x_ext.setChecked(sv("show_ext", True))
        self.x_hidden = QCheckBox("Show hidden files and folders")
        self.x_hidden.setChecked(sv("show_hidden", False))
        self.x_confirm = QCheckBox("Ask before moving items to the Trash")
        self.x_confirm.setChecked(sv("confirm_delete", False))
        self.x_live_search = QCheckBox("Search as I type (otherwise press Enter to search)")
        self.x_live_search.setChecked(sv("search_as_you_type", False))
        self.x_live_search.setToolTip("Off: typing in the search box does nothing until you press "
                                      "Enter, so slow network folders aren't searched for every "
                                      "letter. On: results update as you type.")
        from caracal.explorer import iconfit, resultview
        self.x_match_view = QCheckBox("Show search results in the same view as the folder")
        self.x_match_view.setChecked(resultview.match_view(s))
        self.x_match_view.setToolTip("On: searching in a folder shown as Large icons gives "
                                     "large icons with thumbnails, a List gives a list, and so "
                                     "on. Off: results are always a Details list.")
        self.x_fit_rows = _combo(((2, "At least 2 rows, scaled to fit"),
                                  (1, "At least 1 row, scaled to fit"),
                                  (3, "At least 3 rows, scaled to fit"),
                                  (4, "At least 4 rows, scaled to fit"),
                                  (0, "Fixed sizes (rows can be cut off)")), iconfit.min_rows(s))
        self.x_fit_rows.setToolTip("Medium, Large and Extra large icons grow or shrink a little "
                                   "so whole rows fill the window and no picture or name is cut "
                                   "in half; scrolling moves row by row. Ctrl+scroll shows more "
                                   "or fewer rows, down to this many (Features → Ctrl + mouse "
                                   "wheel changes the icon size).")
        self.x_times = QCheckBox("Show how long network folders take to open (index vs share)")
        self.x_times.setChecked(sv("show_load_times", True))
        self.x_view_folder = QCheckBox("Remember the view (icons, list, details) for each folder")
        self.x_view_folder.setChecked(sv("view_per_folder", True))
        self.x_view_folder.setToolTip("On: each folder opens in the view you last used there "
                                      "(View → Use this view for all folders resets them). "
                                      "Off: one view for every folder.")
        self.x_fit_name = QCheckBox("Widen the Name column to fill the window (Details view)")
        self.x_fit_name.setChecked(sv("fit_name", True))
        self.x_fit_name.setToolTip("On: no empty strip to the right of the columns; Name takes "
                                   "the space the other columns leave. Off: columns keep the "
                                   "widths you drag them to.")
        self.x_pdf = QCheckBox("Show the first page of PDFs as their thumbnail and preview")
        self.x_pdf.setChecked(sv("pdf_thumbs", True))
        self.x_pdf.setToolTip("Uses pdftoppm (poppler-utils). Pages are kept in the shared "
                              "thumbnail cache (~/.cache/thumbnails).")
        self.x_busy = QCheckBox("Show a busy cursor while something is loading")
        self.x_busy.setChecked(sv("busy_cursor", True))
        self.x_busy.setToolTip("The pointer gets a small spinner while a folder loads or "
                               "something you clicked works in the background. The window "
                               "stays usable.")
        from caracal.explorer import hoverplay, thumbs
        v_local, v_remote = thumbs.video_modes(s)
        video_items = (("thumb", "Thumbnail"),
                       ("play", "Thumbnail, and play when hovered"),
                       ("off", "No thumbnail (plain icon)"))
        self.x_video_local = _combo(video_items, v_local)
        self.x_video_remote = _combo(video_items, v_remote)
        self.x_pic_hover = _combo((("all", "Show larger when hovered"),
                                   ("local", "Show larger when hovered (this computer only)"),
                                   ("off", "Don't enlarge")),
                                  str(s.value("explorer/picture_hover", "all") or "all"))
        self.x_pic_hover.setToolTip("Rest the pointer on a picture for a moment and a larger "
                                    "copy pops up (next to the pointer in Details and List, "
                                    "over the thumbnail in the icon views).")
        from caracal.explorer import quicklook as _ql
        fit_items = (("height", "Fill the window's height"), ("fit", "Show the whole picture"),
                     ("width", "Fill the window's width"))
        self.x_ql_fit_pic = _combo(fit_items, _ql.fit_mode("picture", s))
        self.x_ql_fit_vid = _combo(fit_items, _ql.fit_mode("video", s))
        for w in (self.x_ql_fit_pic, self.x_ql_fit_vid):
            w.setToolTip("How quick look (Space) sizes it at first. Ctrl+scroll zooms in and "
                         "out, drag to move around, double-click or Ctrl+0 goes back.")
        self.x_ql_volume = QSpinBox()
        self.x_ql_volume.setRange(0, 100)
        self.x_ql_volume.setSuffix(" %")
        self.x_ql_volume.setValue(max(0, min(100, _ql.setting("volume", 100, s))))
        self.x_ql_volume.setToolTip("The volume videos and music start at in quick look. "
                                    "Scroll over the video to change it while it plays; "
                                    "+ and − change the speed (0.5× to 2×).")
        self.x_ql_vstep = QSpinBox()
        self.x_ql_vstep.setRange(1, 20)
        self.x_ql_vstep.setSuffix(" %")
        self.x_ql_vstep.setValue(max(1, min(20, _ql.setting("volume_step", 1, s))))
        self.x_ql_vstep.setToolTip("How much one notch of the mouse wheel changes the volume "
                                   "of a video or song in quick look.")
        self.x_ql_skip = QSpinBox()
        self.x_ql_skip.setRange(0, 600)
        self.x_ql_skip.setSuffix(" s")
        self.x_ql_skip.setSpecialValueText("Off")
        self.x_ql_skip.setValue(_ql.skip_seconds(s))
        self.x_ql_skip.setToolTip("How far ← / → skip in a video or song. One tap / double "
                                  "tap: tap ← or → twice quickly to jump back or "
                                  "forward this far in a video or song; keep tapping to jump "
                                  "again. One tap still goes to the previous or next file "
                                  "(a moment later); ↑ and ↓ always do so straight away. "
                                  "Off: the arrows only change files.")
        self.x_ql_arrows = QComboBox()
        self.x_ql_arrows.addItem("One tap: next file · double tap: skip", "tap")
        self.x_ql_arrows.addItem("Like mpv: skip · ↑ ↓ a minute · Page Up/Down: next file",
                                 "mpv")
        self.x_ql_arrows.setCurrentIndex(max(0, self.x_ql_arrows.findData(
            _ql.arrow_mode(s))))
        self.x_ql_arrows.setToolTip("The arrow keys while a video or song plays in quick look. "
                                    "Like mpv: ← / → skip straight away (by the time set "
                                    "below), ↑ / ↓ skip a minute, Page Up / Page Down go to "
                                    "the previous / next file. Holding ← / → scrubs either way.")
        self.x_ql_space = QComboBox()
        self.x_ql_space.addItem("Space closes", "close")
        self.x_ql_space.addItem("Space pauses · double Space closes", "pause")
        self.x_ql_space.addItem("Space closes · double Space pauses", "pause_double")
        self.x_ql_space.setCurrentIndex(max(0, self.x_ql_space.findData(_ql.space_mode(s))))
        self.x_ql_space.setToolTip("What Space does while a video or song plays in quick "
                                   "look. Closing remembers the spot: Space on the same file "
                                   "again carries on from there.")
        self.x_ql_delete = QComboBox()
        for label, key in (("Moves the file to the Trash" if sys.platform != "win32" else
                            "Moves the file to the Recycle Bin", "trash"),
                           ("Deletes it permanently", "delete"),
                           ("Does nothing", "off")):
            self.x_ql_delete.addItem(label, key)
        i = self.x_ql_delete.findData(_ql.setting("delete", "trash", s))
        self.x_ql_delete.setCurrentIndex(max(0, i))
        self.x_ql_delete.setToolTip("The Delete key in quick look. It then shows the next "
                                    "file. Shift+Delete always deletes permanently.")
        self.x_ql_confirm = QCheckBox("Ask before Shift+Delete deletes permanently")
        self.x_ql_confirm.setChecked(bool(_ql.setting("confirm_permanent", True, s)))
        self.x_ql_confirm.setToolTip("In quick look, Shift+Delete deletes the file for good "
                                     "(not to the Trash). On: it asks first.")
        open_items = (("A window", "window"), ("Maximized", "max"), ("Full screen", "full"),
                      ("As it was last closed", "last"))
        self.x_ql_open = {}
        for kind in ("picture", "video", "other"):
            cb = QComboBox()
            for label, key in open_items:
                cb.addItem(label, key)
            old = "full" if kind != "other" and (
                _ql.setting("start_full_" + kind, False, s) or
                _ql.setting("start_full", False, s)) else "window"
            cb.setCurrentIndex(max(0, cb.findData(_ql.setting("open_" + kind, old, s))))
            cb.setToolTip("How quick look opens for %s. Full screen: Esc, F11, F or a "
                          "double-click goes back to a window. As it was last closed: "
                          "maximized, full screen or a window, whichever it was."
                          % {"picture": "pictures", "video": "videos",
                             "other": "music, documents and other files"}[kind])
            self.x_ql_open[kind] = cb
        from caracal.explorer import videoframes
        self.x_video_hw = QCheckBox("Decode videos on the graphics card")
        self.x_video_hw.setChecked(videoframes.hw_decode(s))
        self.x_video_hw.setToolTip("For quick look and hover to play. Uses less processor on "
                                   "large videos, but some graphics drivers can't hand the "
                                   "picture back and videos stay blank. Off is the safe "
                                   "choice on Linux.\n\nTakes effect after restarting "
                                   "Caracal.")
        self.x_ql_wrap = QCheckBox("Arrow keys go round to the first file after the last")
        self.x_ql_wrap.setChecked(_ql.setting("wrap", True, s))
        self.x_ql_ding = QCheckBox("Play a ding when they go round")
        self.x_ql_ding.setChecked(_ql.setting("ding", True, s))
        self.x_ql_wrap.setToolTip("In quick look, → on the last file of the folder shows the "
                                  "first one again (and ← on the first shows the last). Off: "
                                  "the arrows stop at the ends.")
        self.x_ql_ding.setToolTip("A short chime when the arrow keys go round to the other end "
                                  "of the folder, so you know you've seen them all.")
        self.x_ql_skip_pic = QCheckBox("From a picture, the arrow keys skip videos and music")
        self.x_ql_skip_pic.setChecked(_ql.setting("skip_from_picture", True, s))
        self.x_ql_skip_pic.setToolTip("Browsing pictures in quick look with the arrow keys goes "
                                      "straight to the next picture (or other file) without "
                                      "playing the videos and music in between.")
        self.x_ql_skip_vid = QCheckBox("From a video, the arrow keys skip pictures and music")
        self.x_ql_skip_vid.setChecked(_ql.setting("skip_from_video", True, s))
        self.x_ql_skip_vid.setToolTip("Browsing videos in quick look with the arrow keys goes "
                                      "straight to the next video (or other file), past the "
                                      "pictures and music in between.")
        from caracal.explorer import foldersize
        self.x_folder_sizes = _combo(foldersize.MODES, foldersize.mode(s))
        rv = str(s.value("explorer/restore_windows", "open") or "open")
        self.x_restore = _combo((("open", "When I open Caracal"),
                                 ("login", "When I open Caracal and after login"),
                                 ("off", "Never (start fresh)")), rv)
        self.x_restore.setToolTip("Brings back the Explorer windows you had open last (tabs, "
                                  "split view and size) instead of one new window.")
        self.x_folder_sizes.setToolTip("Show each folder's total size in the Size column of "
                                       "Details view, worked out in the background. A folder "
                                       "too big to finish in a few seconds shows the size so far "
                                       "with a +.")
        tip = ("Thumbnail: a frame from the video in the icon views and the preview pane.\n"
               "Play when hovered: also plays the video, muted, when the pointer rests on it "
               "for a moment (in Details and List, in a small box next to the pointer).")
        if not hoverplay.AVAILABLE:
            tip += "\n\nPlaying needs Qt Multimedia (python3-pyside6 QtMultimedia), which isn't installed."
        self.x_video_local.setToolTip(tip)
        self.x_video_remote.setToolTip(tip + "\n\nOn a network drive this reads part of each "
                                       "video over the network.")
        self.x_counts = QCheckBox("Show item counts in group headers")
        self.x_counts.setChecked(sv("group_counts", False))
        self.x_date = QLineEdit(s.value("explorer/date_format", "M/d/yyyy h:mm AP") or "M/d/yyyy h:mm AP")
        self.x_date.setToolTip("Qt date format, e.g. M/d/yyyy h:mm AP (US), dd/MM/yyyy HH:mm, yyyy-MM-dd HH:mm")
        self.x_size = _combo((("windows", "Always KB, like Windows (1,234 KB)"),
                              ("auto", "Automatic (1.2 MB)")), s.value("explorer/size_style", "windows"))
        self.x_7zip = _combo((("submenu", "In a “7-Zip” submenu (like Windows)"),
                              ("flat", "Directly in the right-click menu"),
                              ("off", "Don't show")), s.value("explorer/sevenzip_menu", "submenu"))
        from caracal.explorer import convertui as _cv
        self.x_convert_after = _combo(_cv.AFTER_CHOICES, _cv.default_after(s))
        self.x_convert_after.setToolTip(
            "What right-click → Convert to ▸ does with the files you converted. Each new file "
            "is opened and checked against its original first; if anything doesn't match, the "
            "original is kept. The menu's submenu offers the other way.")
        self.x_terminal = QLineEdit(s.value("explorer/terminal", "") or "")
        self.x_terminal.setPlaceholderText("automatic (konsole, gnome-terminal, …)")
        self.x_resume_wait = QSpinBox()
        self.x_resume_wait.setRange(1, 24 * 60)
        self.x_resume_wait.setSuffix(" min")
        try:
            self.x_resume_wait.setValue(int(s.value("explorer/resume_wait", 10)))
        except (TypeError, ValueError):
            self.x_resume_wait.setValue(10)
        self.x_resume_wait.setToolTip("How long a copy waits for a network drive that dropped "
                                      "before it gives up on that file.")
        names = QGroupBox("Names in the navigation pane")
        nf = _form()
        self.x_labels = {}
        hints = {"quick": "Quick access", "home": "Home (Windows 11 layout)", "thispc": "This PC",
                 "network": "Network", "trash": "Trash (e.g. Recycle Bin)",
                 "homefolder": "Home folder"}
        for key, default in LABEL_DEFAULTS.items():
            e = QLineEdit(s.value("explorer/label_" + key, "") or "")
            e.setPlaceholderText(default)
            self.x_labels[key] = e
            nf.addRow(hints[key] + ":", e)
        names.setLayout(nf)
        self._names_box = names

        # Appearance
        t = xtheme.get()
        app = QWidget()
        af = _form()
        self.x_theme = _combo((("system", "Follow system"), ("light", "Light"), ("dark", "Dark")),
                              t.data.get("mode", "system"))
        self.x_icons = QComboBox()
        self._fill_icon_themes(t.data.get("icon_theme", ""))
        from PySide6.QtWidgets import QFontComboBox
        self.x_font = QFontComboBox()
        self.x_font_default = QCheckBox("Use the system font")
        self.x_font_default.setChecked(not t.data.get("font_family"))
        if t.data.get("font_family"):
            from PySide6.QtGui import QFont
            self.x_font.setCurrentFont(QFont(t.data["font_family"]))
        self.x_font_default.toggled.connect(lambda on: self.x_font.setEnabled(not on))
        self.x_font.setEnabled(not self.x_font_default.isChecked())
        self.x_font_size = QSpinBox()
        self.x_font_size.setRange(0, 24)
        self.x_font_size.setSpecialValueText("System size")
        self.x_font_size.setValue(int(t.data.get("font_size") or 0))
        self.x_row = QSpinBox()
        self.x_row.setRange(16, 48)
        self.x_row.setSuffix(" px")
        self.x_row.setValue(int(t.data.get("row_height", 24)))
        self.x_accent = QLineEdit(t.data.get("accent", "#0067C0"))
        pick = QPushButton("Choose…")
        pick.clicked.connect(self._pick_accent)
        acc_row = QWidget()
        al = QHBoxLayout(acc_row)
        al.setContentsMargins(0, 0, 0, 0)
        al.addWidget(self.x_accent, 1)
        al.addWidget(pick)
        from caracal import icons as app_icons
        self.x_app_icon = QComboBox()
        self.x_app_icon.setIconSize(QSize(24, 24))
        self._app_icon_file = str(self.settings.value("app_icon_file", "") or "")
        for key, label in app_icons.APP_ICON_CHOICES:
            icon = app_icons.default_app_icon() if key == "caracal" else \
                app_icons.icon_for_choice(key, self._app_icon_file)
            self.x_app_icon.addItem(icon or QIcon(), label, key)
        self.x_app_icon.setCurrentIndex(max(0, self.x_app_icon.findData(
            app_icons.app_icon_choice(self.settings))))
        self.x_app_icon.setToolTip("Caracal's icon in the taskbar, app menu and window titles. "
                                   "\"From my theme\" uses the File Explorer icon from a theme "
                                   "pack you imported (or your icon theme's file manager icon)."
                                   + (" On Windows it's also set on Caracal's Start menu, desktop "
                                      "and pinned taskbar shortcuts, so a pinned Caracal looks "
                                      "the same while it's closed (\"File Explorer's icon\" "
                                      "makes it look like File Explorer)."
                                      if os.name == "nt" else ""))
        self.x_app_icon.activated.connect(self._app_icon_picked)
        af.addRow("Theme:", self.x_theme)
        af.addRow("App icon:", self.x_app_icon)
        af.addRow("Icon theme:", self.x_icons)
        af.addRow(self.x_font_default)
        af.addRow("Font:", self.x_font)
        af.addRow("Font size:", self.x_font_size)
        af.addRow("Row height:", self.x_row)
        af.addRow("Accent color:", acc_row)
        info = QLabel("Custom icons, fonts and extra styling go in the theme folder: drop "
                      "files named after icon slots (this-pc.png, folder.ico, ext-pdf.svg, …) "
                      "into icons/, fonts into fonts/. README.txt there lists every slot.")
        info.setWordWrap(True)
        af.addRow(info)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        open_btn = QPushButton("Open theme folder")
        open_btn.clicked.connect(self._open_theme_folder)
        rl.addWidget(open_btn)
        import_btn = QPushButton("Import theme…")
        import_btn.setToolTip("Import a downloaded theme (.zip, .tar.gz, .tar.xz), a KDE color "
                              "scheme (.colors), or a folder: icon themes, color schemes, fonts "
                              "and icons are picked out of it")
        import_btn.clicked.connect(self._import_theme)
        rl.addWidget(import_btn)
        reload_btn = QPushButton("Reload theme")
        reload_btn.setToolTip("Pick up icons and fonts you just added to the theme folder")
        reload_btn.clicked.connect(self._reload_theme)
        rl.addWidget(reload_btn)
        rl.addStretch(1)
        af.addRow(row)
        app.setLayout(af)
        self._build_pages(tabs, app)

    def _build_pages(self, tabs, appearance):
        from caracal import prefs_ui
        g = prefs_ui.group
        self.low_space = QSpinBox()
        self.low_space.setRange(1, 50)
        self.low_space.setSuffix(" % free")
        try:
            self.low_space.setValue(int(float(self.settings.value("lowspace/percent", 10) or 10)))
        except (TypeError, ValueError):
            self.low_space.setValue(10)
        self.low_space.setToolTip("Warn when this computer, a network drive or a cloud drive's "
                                  "quota has less free space than this (switch: Features → "
                                  "Safety and updates → Low-space warnings).")
        general = [
            g("Caracal", [(None, self.x_mode), (None, self.x_default), (None, self.x_tray),
                          ("Reopen Explorer windows:", self.x_restore),
                          (None, self.auto_updates),
                          ("Check every:", self.update_hours),
                          (None, self.update_flash),
                          ("Warn about low space below:", self.low_space)]),
            g("Open/Save dialogs", [(None, self.x_dialogs), (None, self.x_dialogs_all)]),
            g("Drive manager window", [("Theme:", self.theme), ("Status refresh:", self.refresh),
                                       (None, self.confirm)]),
        ]
        if compat.WINDOWS:     # no portal and no separate drive manager window on Windows
            self._keep_hidden(general[1:])
            general = [general[0], g("Network drives", [(None, self.confirm)])]
        tabs.add_page("General", "preferences-system", general)
        self.x_arch_max = QSpinBox()
        self.x_arch_max.setRange(0, 1_000_000)
        self.x_arch_max.setSuffix(" MB")
        self.x_arch_max.setSpecialValueText("Never ask")
        try:
            self.x_arch_max.setValue(int(float(self.settings.value("explorer/archive_max_mb", 2048) or 0)))
        except (TypeError, ValueError):
            self.x_arch_max.setValue(2048)
        self.x_arch_max.setToolTip("Opening an archive like a folder unpacks a read-only copy into "
                                   "~/.cache/caracal/archives (removed after a week unused).")
        tabs.add_page("Explorer", "system-file-manager", [
            g("Layout", [("Layout:", self.x_layout), (None, self.x_tabs),
                         ("Open new windows to:", self.x_start), (None, self.x_reopen),
                         (None, self.x_title_name), ("Icons:", self.x_folder_icons),
                         ("Click items as follows:", self.x_click)]
              + ([] if compat.WINDOWS else [(None, self.x_unmounted)])),
            g("Files and folders", [(None, self.x_ext), (None, self.x_hidden),
                                    (None, self.x_confirm), (None, self.x_view_folder),
                                    (None, self.x_counts)]),
            g("Formats", [("Date format:", self.x_date), ("File sizes:", self.x_size)]),
            g("Right-click menu and tools", [("7-Zip commands:", self.x_7zip),
                                             ("After converting:", self.x_convert_after),
                                             ("Terminal app:", self.x_terminal),
                                             ("Ask before opening archives bigger than:",
                                              self.x_arch_max)]),
            self._names_box,
        ])
        tabs.add_page("Views and previews", "view-preview", [
            g("Thumbnails and previews", [("Videos on this computer:", self.x_video_local),
                                          ("Videos on network drives:", self.x_video_remote),
                                          ("Pictures:", self.x_pic_hover),
                                          (None, self.x_video_hw)],
              "Picture and PDF thumbnails, quick look and the column fill are switched on and "
              "off under Features."),
            g("Quick look (Space)", [("Pictures:", self.x_ql_fit_pic),
                                     ("Videos:", self.x_ql_fit_vid),
                                     ("Pictures open as:", self.x_ql_open["picture"]),
                                     ("Videos open as:", self.x_ql_open["video"]),
                                     ("Other files open as:", self.x_ql_open["other"]),
                                     ("Start volume:", self.x_ql_volume),
                                     ("Volume per wheel notch:", self.x_ql_vstep),
                                     ("Arrows in a video:", self.x_ql_arrows),
                                     ("Space in a video or song:", self.x_ql_space),
                                     ("← / → skip:", self.x_ql_skip),
                                     ("Delete key:", self.x_ql_delete),
                                     (None, self.x_ql_confirm),
                                     (None, self.x_ql_wrap), (None, self.x_ql_ding),
                                     (None, self.x_ql_skip_pic), (None, self.x_ql_skip_vid)],
              "Ctrl+scroll zooms, scroll changes the volume of videos and music, + and − "
              "change their speed."),
            g("Icon views", [("Rows of icons:", self.x_fit_rows)],
              "Ctrl+scroll makes the icons bigger or smaller."),
            g("Details view", [("Folder sizes in Details:", self.x_folder_sizes)]),
        ])
        self.x_speed = QSpinBox()
        self.x_speed.setRange(0, 10000)
        self.x_speed.setSuffix(" MB/s")
        self.x_speed.setSpecialValueText("No limit")
        try:
            self.x_speed.setValue(int(float(self.settings.value("explorer/speed_limit_mbs", 0) or 0)))
        except (TypeError, ValueError):
            pass
        self.x_speed.setToolTip("Shared by all running copies and moves between drives.")
        tabs.add_page("Copying", "edit-copy", [
            g("Speed", [("Limit copies to:", self.x_speed)]),
            g("Network drops", [("Wait for a dropped drive up to:", self.x_resume_wait)],
              "When a network drive drops in the middle of a copy, Caracal keeps what's copied "
              "and carries on once the drive answers again (Features → Copying and moving)."),
        ])
        tabs.add_page("Search", "edit-find", [
            g("Search box", [(None, self.x_live_search), (None, self.x_match_view)]),
            g("Search index", [(None, self._idx_box)]),
        ])
        self._offline_extras()
        self.loc_root = _combo((("mnt", "/mnt (e.g. /mnt/SpazcatDrive)"),
                                ("home", "My home folder (e.g. ~/SpazcatDrive)")),
                               str(self.settings.value("locations/root", "mnt") or "mnt"))
        self.loc_root.setToolTip("Where new SFTP, FTP, WebDAV and cloud drives are mounted. "
                                 "Existing ones: right-click → Move to another folder…")
        network = [
            g("New drives", [("Default folder for new drives:", self.mount_root),
                             ("Put new SFTP/FTP/WebDAV/cloud drives in:", self.loc_root),
                             (None, self.automount), (None, self.start_at_boot),
                             ("Default idle disconnect:", self.idle)]),
            g("Offline copies", [("Keep offline copies in:", self._offline_root()),
                                 (None, self.off_ask),
                                 ("Sync them every:", self._offline_interval()),
                                 ("Limit offline copies to:", self.off_limit)],
              "Right-click a folder on a network drive → Keep a copy on this computer."),
            g("When a drive fails", [("If a drive can't connect:", self.w_on_fail),
                                     ("Retry failed drives every:", self.w_retry),
                                     (None, self.w_dead), (None, self.w_sweep)]),
        ]
        if not compat.WINDOWS:     # Windows keeps mapped drives itself (no mount folders)
            tabs.add_page("Network drives", "network-server", network)
        else:
            self._keep_hidden(network)
        tabs.add_page("System tray", "preferences-desktop-notification", [
            g("Tray and notifications", [(None, self._tray_box)])])
        tabs.add_page("Appearance", "preferences-desktop-theme", [
            g("Explorer look", [(None, appearance)])])
        self.sharing = prefs_ui.SharingPage(self)
        tabs.add_page("Sharing", "emblem-shared", self.sharing.parts)
        f_parts, self.feature_boxes = prefs_ui.features_page(self.settings)
        tabs.add_page("Features", "preferences-other", f_parts,
                      "Switch any part of Caracal on or off. Nearly everything is on by "
                      "default; turning something off brings back the plain behaviour.")
        self.keys_editor = prefs_ui.ShortcutEditor(self.settings)
        tabs.add_page("Keyboard shortcuts", "preferences-desktop-keyboard-shortcuts", [
            prefs_ui.group("Explorer windows", [(None, self.keys_editor)],
                           "Double-click the Keys cell to type them, or pick a row and press "
                           "Record keys…. Separate several keys with “;”; leave it empty to turn "
                           "a command's keys off. Your changes apply while Features → Mouse and "
                           "keyboard → Use my keyboard shortcuts is on.")])
        self.shortcuts_page = prefs_ui.ShortcutsPage(self.settings, self)
        tabs.add_page("Desktop & Start menu", "user-desktop", self.shortcuts_page.parts)
        self.backup = prefs_ui.BackupPage(self.settings, self)
        tabs.add_page("Backup and sync", "document-save", self.backup.parts)

    def _keep_hidden(self, groups):
        """Settings a platform doesn't show still have to outlive the dialog's setup:
        a group box with no parent is deleted by Qt along with its fields, and saving then
        fails on the deleted widgets (OK did nothing on Windows in 5.7)."""
        if not hasattr(self, "_hidden_box"):
            self._hidden_box = QWidget(self)
            self._hidden_box.hide()
            QVBoxLayout(self._hidden_box)
        for grp in groups:
            self._hidden_box.layout().addWidget(grp)

    def _app_icon_picked(self, _i):
        if self.x_app_icon.currentData() != "custom":
            return
        p, _f = QFileDialog.getOpenFileName(
            self, "Choose an icon", os.path.dirname(self._app_icon_file) or os.path.expanduser("~"),
            "Images (*.svg *.png *.ico *.xpm *.jpg)")
        if p:
            from PySide6.QtGui import QIcon as _QIcon
            self._app_icon_file = p
            self.x_app_icon.setItemIcon(self.x_app_icon.currentIndex(), _QIcon(p))
        elif not self._app_icon_file:
            self.x_app_icon.setCurrentIndex(0)

    def _pick_accent(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.x_accent.text() or "#0067C0"), self, "Accent color")
        if c.isValid():
            self.x_accent.setText(c.name())

    def _fill_icon_themes(self, current):
        from caracal.explorer import theme as xtheme
        self.x_icons.clear()
        self.x_icons.addItem("Windows icons" if compat.WINDOWS else "Same as the desktop", "")
        for folder, name in xtheme.list_icon_themes():
            self.x_icons.addItem(name if name == folder else "%s (%s)" % (name, folder), folder)
        idx = self.x_icons.findData(current)
        self.x_icons.setCurrentIndex(max(0, idx))

    def _import_theme(self):
        from PySide6.QtWidgets import QFileDialog
        from caracal.explorer import theme as xtheme
        path, _ = QFileDialog.getOpenFileName(
            self, "Import theme", os.path.expanduser("~/Downloads"),
            "Themes (*.zip *.tar *.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.colors);;All files (*)")
        if not path:
            return
        try:
            summary = xtheme.import_theme(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import theme", "Couldn't import it: %s" % exc)
            return
        t = xtheme.reload()
        self._fill_icon_themes(t.data.get("icon_theme", ""))
        mode_idx = self.x_theme.findData(t.data.get("mode", "system"))
        self.x_theme.setCurrentIndex(max(0, mode_idx))
        self.x_accent.setText(t.data.get("accent", self.x_accent.text()))
        found = []
        if summary["icon_themes"]:
            found.append("icon theme: " + ", ".join(summary["icon_themes"]))
        if summary["colors"]:
            found.append("color scheme: " + ", ".join(summary["colors"]))
        if summary["fonts"]:
            found.append("%d font(s)" % summary["fonts"])
        if summary["icons"]:
            found.append("%d icon(s)" % summary["icons"])
        if not found:
            QMessageBox.information(self, "Import theme", "Nothing Caracal can use was found in "
                                    "that file (it looks for icon themes, .colors schemes, fonts "
                                    "and icons named after slots). Window decorations, Plasma "
                                    "styles and Kvantum themes don't apply to an app's contents.")
            return
        parent = self.parent()
        ctl = getattr(parent, "ctl", parent)
        if hasattr(ctl, "apply_explorer_settings"):
            ctl.apply_explorer_settings()
        QMessageBox.information(self, "Import theme", "Imported and applied:\n\n" +
                                "\n".join(found) + "\n\nChange anything here, then OK.")

    def _reload_theme(self):
        from caracal.explorer import theme as xtheme
        t = xtheme.reload()
        current = self.x_font.currentFont()
        self.x_font.setCurrentFont(current)   # the list now includes newly added fonts
        parent = self.parent()
        ctl = getattr(parent, "ctl", parent)
        if hasattr(ctl, "apply_explorer_settings"):
            ctl.apply_explorer_settings()
        added = ", ".join(t.fonts) if t.fonts else "none"
        QMessageBox.information(self, "Appearance", "Theme reloaded.\n\nFonts from the theme "
                                "folder: %s" % added)

    def _save_dialogs(self):
        if compat.WINDOWS:
            return
        from caracal import portal_setup
        want = self.x_dialogs.isChecked()
        want_all = want and self.x_dialogs_all.isChecked()
        notes = []
        try:
            if want != portal_setup.is_enabled():
                portal_setup.enable() if want else portal_setup.disable()
                if portal_setup.restart_portal():
                    notes.append("Open/Save dialogs in other apps now use %s. Apps that "
                                 "were already open may need a restart."
                                 % ("Caracal" if want else "the desktop's own dialog again"))
                else:
                    notes.append("Log out and back in for the Open/Save dialog change to "
                                 "take effect.")
            if want_all != portal_setup.other_apps_enabled():
                portal_setup.set_other_apps(want_all)
                notes.append("KDE/Qt and GTK apps switch %s the next time you log in."
                             % ("to Caracal's dialogs" if want_all else "back to their own "
                                "dialogs"))
        except OSError as exc:
            QMessageBox.warning(self, "Preferences", "Couldn't change the Open/Save dialog "
                                "setting: %s" % exc)
            return
        if notes:
            QMessageBox.information(self, "Preferences", "\n\n".join(notes))

    def _folder_icons(self):
        from caracal.explorer.dialogs import FolderIconsDialog
        dlg = FolderIconsDialog(self)
        dlg.exec()
        if not dlg.changed:
            return
        parent = self.parent()
        ctl = getattr(parent, "ctl", parent)
        if hasattr(ctl, "apply_explorer_settings"):
            ctl.apply_explorer_settings()
        for w in list(getattr(ctl, "explorers", []) or []):
            try:
                w.refresh_location_icons()
            except Exception:
                pass

    def _open_theme_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from caracal.explorer import theme as xtheme
        QDesktopServices.openUrl(QUrl.fromLocalFile(xtheme.ensure_theme_dir()))

    def _save_explorer(self):
        import json as _json
        from caracal.explorer import fm1, videoframes
        from caracal.explorer import theme as xtheme
        s = self.settings
        s.setValue("explorer_mode", self.x_mode.isChecked())
        s.setValue("tray_in_explorer_mode", self.x_tray.isChecked())
        s.setValue("explorer/layout", self.x_layout.currentData())
        s.setValue("explorer/tabs", self.x_tabs.isChecked())
        s.setValue("explorer/start", self.x_start.currentData())
        s.setValue("explorer/reopen_last", self.x_reopen.isChecked())
        s.setValue("explorer/title_app_name", self.x_title_name.isChecked())
        s.setValue("explorer/show_unmounted", self.x_unmounted.isChecked())
        s.setValue("explorer/single_click", self.x_click.currentData() == "single")
        s.setValue("explorer/show_ext", self.x_ext.isChecked())
        s.setValue("explorer/show_hidden", self.x_hidden.isChecked())
        s.setValue("explorer/confirm_delete", self.x_confirm.isChecked())
        s.setValue("explorer/group_counts", self.x_counts.isChecked())
        s.setValue("explorer/view_per_folder", self.x_view_folder.isChecked())
        s.setValue("explorer/video_local", self.x_video_local.currentData())
        s.setValue("explorer/video_remote", self.x_video_remote.currentData())
        if self.x_video_hw.isChecked() != videoframes.hw_decode(s):
            s.setValue(videoframes.KEY, self.x_video_hw.isChecked())
        s.setValue("explorer/picture_hover", self.x_pic_hover.currentData())
        s.setValue("quicklook/fit_picture", self.x_ql_fit_pic.currentData())
        s.setValue("quicklook/fit_video", self.x_ql_fit_vid.currentData())
        s.setValue("quicklook/volume", self.x_ql_volume.value())
        s.setValue("quicklook/volume_step", self.x_ql_vstep.value())
        s.setValue("quicklook/skip_seconds", self.x_ql_skip.value())
        s.setValue("quicklook/delete", self.x_ql_delete.currentData())
        s.setValue("quicklook/media_arrows", self.x_ql_arrows.currentData())
        s.setValue("quicklook/space_media", self.x_ql_space.currentData())
        for kind, cb in self.x_ql_open.items():
            s.setValue("quicklook/open_" + kind, cb.currentData())
        for k in ("start_full", "start_full_picture", "start_full_video"):
            s.remove("quicklook/" + k)
        s.setValue("quicklook/confirm_permanent", self.x_ql_confirm.isChecked())
        s.setValue("quicklook/wrap", self.x_ql_wrap.isChecked())
        s.setValue("quicklook/ding", self.x_ql_ding.isChecked())
        s.setValue("quicklook/skip_from_picture", self.x_ql_skip_pic.isChecked())
        s.setValue("quicklook/skip_from_video", self.x_ql_skip_vid.isChecked())
        s.setValue("explorer/folder_sizes", self.x_folder_sizes.currentData())
        s.setValue("explorer/restore_windows", self.x_restore.currentData())
        s.setValue("explorer/search_as_you_type", self.x_live_search.isChecked())
        s.setValue("explorer/search_match_view", self.x_match_view.isChecked())
        s.setValue("explorer/icon_fit_rows", self.x_fit_rows.currentData())
        s.setValue("explorer/sevenzip_menu", self.x_7zip.currentData())
        s.setValue("convert/default_after", self.x_convert_after.currentData())
        s.setValue("explorer/date_format", self.x_date.text().strip() or "M/d/yyyy h:mm AP")
        s.setValue("explorer/size_style", self.x_size.currentData())
        s.setValue("explorer/terminal", self.x_terminal.text().strip())
        s.setValue("explorer/resume_wait", self.x_resume_wait.value())
        s.setValue("locations/root", self.loc_root.currentData())
        s.setValue("explorer/speed_limit_mbs", self.x_speed.value())
        self.keys_editor.save()
        s.setValue("explorer/archive_max_mb", self.x_arch_max.value())
        s.setValue("lowspace/percent", self.low_space.value())
        s.setValue("offline/root", self.off_root.text().strip())
        s.setValue("offline/interval", self.off_every.value())
        s.setValue("offline/ask_where", self.off_ask.isChecked())
        s.setValue("offline/limit_gb", self.off_limit.value())
        from caracal import prefs_ui
        prefs_ui.save_features(s, self.feature_boxes)
        self.backup.save()
        self.shortcuts_page.save()
        for key, e in self.x_labels.items():
            s.setValue("explorer/label_" + key, e.text().strip())
        if self.x_default.isChecked() != fm1.is_default():
            err = fm1.set_default(s, self.x_default.isChecked())
            if err:
                QMessageBox.warning(self, "Preferences", err)
        self._save_dialogs()
        d = xtheme.ensure_theme_dir()
        path = os.path.join(d, "theme.json")
        try:
            with open(path, encoding="utf-8") as fh:
                data = _json.load(fh)
        except (OSError, ValueError):
            data = {}
        self.settings.setValue("app_icon", self.x_app_icon.currentData())
        self.settings.setValue("app_icon_file", self._app_icon_file)
        data.update({"mode": self.x_theme.currentData(),
                     "font_family": "" if self.x_font_default.isChecked() else self.x_font.currentFont().family(),
                     "font_size": self.x_font_size.value(), "row_height": self.x_row.value(),
                     "icon_theme": self.x_icons.currentData() or "",
                     "accent": self.x_accent.text().strip() or "#0067C0"})
        with open(path, "w", encoding="utf-8") as fh:
            _json.dump(data, fh, indent=2)

    def _tray_toggled(self, on):
        for w in (self.close_to_tray, self.tray_style, self.tray_status):
            w.setEnabled(on)       # notifications work without the tray (🔔 + pop-ups)

    def save_without_closing(self):
        """Store what's on screen (used before exporting). False if something is invalid."""
        self._closing = False
        try:
            return self._save()
        finally:
            self._closing = True

    def _save(self):
        root = self.mount_root.text().strip()
        if not root.startswith("/"):
            QMessageBox.warning(self, "Preferences", "The default folder must be an absolute path.")
            self.pages.show_page("Network drives")
            return False
        s = self.settings
        s.setValue("theme", self.theme.currentData())
        s.setValue("mount_root", "/" + root.strip("/"))
        s.setValue("watch_on_fail", self.w_on_fail.currentData())
        s.setValue("watch_retry_minutes", self.w_retry.value())
        s.setValue("watch_recover_dead", self.w_dead.isChecked())
        s.setValue("watch_sweep_all", self.w_sweep.isChecked())
        s.setValue("refresh_seconds", self.refresh.value())
        s.setValue("default_automount", self.automount.isChecked())
        s.setValue("default_start_at_boot", self.start_at_boot.isChecked())
        s.setValue("default_idle_minutes", self.idle.value())
        s.setValue("confirm_remove", self.confirm.isChecked())
        s.setValue("tray_enabled", self.tray_enabled.isChecked())
        s.setValue("close_to_tray", self.close_to_tray.isChecked())
        s.setValue("notify_failures", self.notify.isChecked())
        s.setValue("notify/keep_warnings", self.keep_warnings.isChecked())
        s.setValue("tray_icon_style", self.tray_style.currentData())
        s.setValue("tray_show_status", self.tray_status.isChecked())
        s.setValue("auto_check_updates", self.auto_updates.isChecked())
        s.setValue("update_check_hours", self.update_hours.value())
        s.setValue("update_dot_flash", self.update_flash.isChecked())
        s.setValue("index/rescan_minutes", self.rescan.value())
        s.setValue("index/full_hours", self.full.value())
        s.setValue("index/max_content_mb", self.max_content.value())
        s.setValue("index/watch_local", self.watch_local.isChecked())
        s.setValue("index/pause_on_battery", self.pause_battery.isChecked())
        s.setValue("index/yield_browse", self.yield_browse.isChecked())
        s.setValue("index/separate_process", self.separate_proc.isChecked())
        s.setValue("index/read_workers", self.read_workers.value())
        s.setValue("index/mount_ready", self.mount_ready.isChecked())
        s.setValue("index/skip_system", self.skip_system.isChecked())
        self.storage_choice = self.storage.currentData()
        self._save_explorer()
        s.sync()
        try:
            autostart.set_enabled(self.login.isChecked())
        except OSError as exc:
            QMessageBox.warning(self, "Preferences", "Could not change start at login: %s" % exc)
        if getattr(self, "_closing", True):
            self.accept()
        return True


def changelog_text():
    from caracal import whatsnew
    return whatsnew.changelog_text() or "# Changelog\n\nThe changelog file could not be found."


class ChangelogDialog(QDialog):
    """Local changelog. When an update is available its release notes go on top,
    with a button to install it (or open the download page)."""

    INSTALL = 2
    DOWNLOAD_PAGE = 3

    def __init__(self, parent=None, update=None, can_install=False, error=""):
        super().__init__(parent)
        self.setWindowTitle("%s %s — Changelog" % (APP_NAME, __version__))
        self.resize(580, 520)
        layout = QVBoxLayout(self)
        text = ""
        if update:
            text += "# Version %s is available\n\n%s\n\n---\n\n" % (
                update["version"], update.get("notes") or "_No release notes._")
        elif error:
            text += "_%s_\n\n---\n\n" % error
        text += changelog_text()
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        view.setMarkdown(text)
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        if update:
            if can_install:
                btn = buttons.addButton("Install %s" % update["version"],
                                        QDialogButtonBox.AcceptRole)
                btn.clicked.connect(lambda: self.done(self.INSTALL))
            else:
                btn = buttons.addButton("Open download page", QDialogButtonBox.AcceptRole)
                btn.clicked.connect(lambda: self.done(self.DOWNLOAD_PAGE))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
