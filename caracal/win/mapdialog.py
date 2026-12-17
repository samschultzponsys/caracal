# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Map network drive (Windows): letter, folder, reconnect at sign-in, other credentials."""

import re

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QLineEdit, QVBoxLayout)

from caracal.model import parse_address
from caracal.win import netdrives

KINDS = (("smb", "Windows share / Samba (SMB)"), ("nfs", "NFS export"),
         ("webdav", "WebDAV (Nextcloud, SharePoint, …)"), ("sftp", "SFTP (SSH server)"))
HINTS = {
    "smb": r"\\server\share",
    "nfs": r"server:/export  or  \\server\export",
    "webdav": "https://server/remote.php/dav/files/me",
    "sftp": "sftp://user@server/path",
}


def remote_from(kind, text):
    """(remote path to map, user from the address) for what the user typed."""
    text = (text or "").strip()
    if kind == "webdav" and text.lower().startswith(("http://", "https://")):
        return text, ""        # WNet takes WebDAV URLs as they are
    if text.startswith("\\\\") and kind in ("smb", "nfs", "webdav"):
        return text.rstrip("\\"), ""
    if kind == "sftp":
        rest = re.sub(r"^(sftp|ssh|scp)://", "", text, flags=re.I)
        host, _, path = rest.replace("\\", "/").partition("/")
        user, _, server = host.rpartition("@")
        server = server.split(":")[0]           # SSHFS-Win takes no port in the path
        return (netdrives.unc_for("sftp", server, path, user), user) if server else ("", "")
    addr = parse_address(text, kind)
    if not addr.valid:
        return "", ""
    user = getattr(addr, "username", "") or ""
    return netdrives.unc_for(kind, addr.server, addr.share, user), user


class MapDriveDialog(QDialog):
    def __init__(self, parent=None, address="", kind=None, drive=None):
        super().__init__(parent)
        self.setWindowTitle("Map network drive" if drive is None else "Change %s" % drive.name)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        intro = QLabel("What network folder would you like to map?")
        lay.addWidget(intro)
        form = QFormLayout()
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(label, k)
        self.letter = QComboBox()
        letters = netdrives.free_letters()
        if drive is not None:
            letters = [drive.spec["letter"]] + letters
        for c in letters:
            self.letter.addItem("%s:" % c, c)
        self.folder = QLineEdit(address)
        self.name = QLineEdit(drive.name if drive is not None else "")
        self.name.setPlaceholderText("Optional, e.g. Spazcat Drive")
        self.reconnect = QCheckBox("Reconnect at sign-in")
        self.reconnect.setChecked(True if drive is None else drive.enabled)
        self.other = QCheckBox("Connect using different credentials")
        self.user = QLineEdit()
        self.user.setPlaceholderText(r"DOMAIN\user or user")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.remember = QCheckBox("Remember my credentials (Windows Credential Manager)")
        self.remember.setChecked(True)
        form.addRow("Type:", self.kind)
        form.addRow("Drive:", self.letter)
        form.addRow("Folder:", self.folder)
        form.addRow("Name:", self.name)
        form.addRow(self.reconnect)
        form.addRow(self.other)
        form.addRow("User name:", self.user)
        form.addRow("Password:", self.password)
        form.addRow(self.remember)
        lay.addLayout(form)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #DC2626;")
        lay.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Finish")
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.other.toggled.connect(self._creds)
        self.kind.currentIndexChanged.connect(self._kind)
        if drive is not None:
            self.kind.setCurrentIndex(max(0, [k for k, _l in KINDS].index(drive.kind)
                                          if drive.kind in dict(KINDS) else 0))
            self.folder.setText(drive.spec.get("remote", ""))
            if drive.spec.get("username"):
                self.other.setChecked(True)
                self.user.setText(drive.spec["username"])
        else:
            guess = kind or _guess_kind(address)
            if guess in dict(KINDS):
                self.kind.setCurrentIndex([k for k, _l in KINDS].index(guess))
        self._creds(self.other.isChecked())
        self._kind()

    def _creds(self, on):
        for w in (self.user, self.password, self.remember):
            w.setEnabled(on)

    def _kind(self, *_a):
        k = self.kind.currentData()
        self.folder.setPlaceholderText("Example: " + HINTS[k])
        notes = {
            "nfs": "" if netdrives.nfs_available() else
            "NFS needs Windows' optional “Client for NFS” (Windows Pro or Enterprise: "
            "Settings → Optional features → More Windows features → Services for NFS).",
            "sftp": "" if netdrives.sshfs_available() else
            "SFTP drives need SSHFS-Win and WinFsp (free) installed first.",
            "webdav": "Uses Windows' WebClient service. HTTPS only, unless the server allows "
                      "basic sign-in over HTTP.",
        }
        self.note.setText(notes.get(k, ""))

    def _ok(self):
        remote, user = remote_from(self.kind.currentData(), self.folder.text())
        if not remote:
            self.error.setText("Type the folder's address, for example %s"
                               % HINTS[self.kind.currentData()])
            return
        self.result_remote = remote
        self.result_user = self.user.text().strip() if self.other.isChecked() else user
        self.accept()

    def request(self):
        """(letter, remote, user, password, persistent, remember, name)."""
        return (self.letter.currentData(), self.result_remote, self.result_user,
                self.password.text() if self.other.isChecked() else "",
                self.reconnect.isChecked(), self.remember.isChecked(), self.name.text().strip())


def _guess_kind(address):
    low = (address or "").lower()
    if low.startswith(("sftp://", "ssh://", "scp://")):
        return "sftp"
    if low.startswith(("http://", "https://", "dav")):
        return "webdav"
    if low.startswith("nfs://") or (":/" in low and not low.startswith(("smb:", "\\\\"))):
        return "nfs"
    return "smb"
