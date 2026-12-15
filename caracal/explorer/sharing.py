# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Give access to… — share a folder over the network (SMB) through the helper."""

import os
import socket

import shiboken6
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QLineEdit, QRadioButton, QVBoxLayout)

from caracal.helper_client import HelperClient

SHARES_CONF = "/etc/samba/caracal-shares.conf"


def current_shares(path=SHARES_CONF):
    """{name: folder} of folders shared with Give access to (the file is world-readable)."""
    out, cur = {}, None
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    cur = line[1:-1]
                elif cur and line.startswith("path = "):
                    out[cur] = line[7:]
    except OSError:
        pass
    return out


def share_of(folder, shares=None):
    real = os.path.realpath(folder)
    for name, p in (current_shares() if shares is None else shares).items():
        if p == real:
            return name
    return None


def can_share(folder):
    try:
        return os.path.isdir(folder) and os.stat(folder).st_uid == os.getuid() and \
            not os.path.ismount(folder) and folder.rstrip("/") != os.path.expanduser("~")
    except OSError:
        return False


class ShareDialog(QDialog):
    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder = folder
        self.existing = share_of(folder)
        self.helper = HelperClient(self)
        self.helper.finished.connect(self._done)
        self.setWindowTitle("Give access to — %s" % os.path.basename(folder.rstrip("/")))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(self.existing or os.path.basename(folder.rstrip("/"))[:64])
        form.addRow("Share name:", self.name)
        lay.addLayout(form)
        user = os.environ.get("USER") or ""
        self.me_read = QRadioButton("Only me, to look at (sign in as “%s”)" % user)
        self.me_change = QRadioButton("Only me, to look at and change")
        self.guests = QRadioButton("Anyone on this network, to look at (no sign-in)")
        grp = QButtonGroup(self)
        for b in (self.me_read, self.me_change, self.guests):
            grp.addButton(b)
            lay.addWidget(b)
        self.me_change.setChecked(True)
        self.set_pw = QCheckBox("Set my Samba password (needed the first time)")
        self.set_pw.setChecked(not self.existing)
        lay.addWidget(self.set_pw)
        pwf = QFormLayout()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        pwf.addRow("Samba password:", self.pw)
        pwf.addRow("Again:", self.pw2)
        lay.addLayout(pwf)
        self.set_pw.toggled.connect(lambda on: (self.pw.setEnabled(on), self.pw2.setEnabled(on)))
        self.guests.toggled.connect(lambda g: self.set_pw.setEnabled(not g))
        self.note = QLabel("Caracal installs Samba if needed and opens the firewall for it. "
                           "Other computers find the folder at \\\\%s\\<share name>."
                           % socket.gethostname())
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = bb.addButton("Share" if not self.existing else "Save",
                               QDialogButtonBox.AcceptRole)
        if self.existing:
            stop = bb.addButton("Stop sharing", QDialogButtonBox.DestructiveRole)
            stop.clicked.connect(self._stop)
        bb.accepted.connect(self._share)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_text = ""
        self.resize(500, 0)

    def _share(self):
        req = {"name": self.name.text().strip(), "path": self.folder,
               "access": "change" if self.me_change.isChecked() else "read",
               "guest": self.guests.isChecked()}
        if self.set_pw.isChecked() and self.set_pw.isEnabled():
            if self.pw.text() != self.pw2.text():
                self.note.setText("The passwords don't match.")
                return
            req["password"] = self.pw.text()
        self.setEnabled(False)
        self.note.setText("Sharing… (you may be asked for your administrator password)")
        self._action = "share"
        self.helper.run("smb-share", req)

    def _stop(self):
        self.setEnabled(False)
        self._action = "stop"
        self.helper.run("smb-unshare", {"name": self.existing})

    def _done(self, ok, err, reply):
        if not shiboken6.isValid(self):
            return
        self.setEnabled(True)
        if not ok:
            self.note.setText(err)
            return
        if self._action == "stop":
            self.result_text = "Stopped sharing %s." % os.path.basename(self.folder)
        else:
            host = reply.get("host") or socket.gethostname()
            addr = "\\\\%s\\%s" % (host, reply.get("name", self.name.text()))
            QGuiApplication.clipboard().setText(addr)
            self.result_text = "Shared as %s (smb://%s/%s) — address copied." % (
                addr, host, reply.get("name", ""))
        self.accept()
