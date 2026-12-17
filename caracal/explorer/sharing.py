# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Give access to… — share a folder over the network (SMB, NFS or both) through the helper.

The dialog asks which kinds of computers will open the folder (and can look around the
network to tick them), then recommends a protocol: NFS for Linux only, SMB for Windows,
Macs and phones, both for a mix. The person can always override it."""

import os
import socket

import shiboken6
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QRadioButton, QVBoxLayout)

from caracal import compat
from caracal import paths as pth
from caracal import shareplan
from caracal.helper_client import HelperClient

SHARES_CONF = shareplan.SMB_CONF


def current_shares(path=SHARES_CONF):
    """{name: folder} of folders shared over SMB with Give access to."""
    return shareplan.smb_shares(path)


def share_of(folder, shares=None):
    """The share name of a folder shared over SMB and/or NFS, or None."""
    if shares is not None:
        real = os.path.realpath(folder)
        return next((n for n, p in shares.items() if p == real), None)
    return shareplan.shared(folder)[0]


def can_share(folder):
    try:
        return os.path.isdir(folder) and os.stat(folder).st_uid == compat.getuid() and \
            not os.path.ismount(folder) and folder.rstrip("/") != os.path.expanduser("~")
    except OSError:
        return False


CHOICES = (("nfs", "NFS — Linux (fastest, no passwords)"),
           ("smb", "SMB — Windows, Macs, phones and Linux"),
           ("both", "Both — NFS for Linux, SMB for everything else"))


class ShareDialog(QDialog):
    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder = folder
        self.existing, self.protos_now, nfs_entry = shareplan.shared(folder)
        self.helper = HelperClient(self)
        self.helper.finished.connect(self._done)
        self._action = ""
        self._proto_touched = bool(self.existing)
        self.setWindowTitle("Give access to — %s" % pth.name(folder))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(self.existing or pth.name(folder)[:64])
        form.addRow("Share name:", self.name)
        lay.addLayout(form)
        self.name.textChanged.connect(self._update)

        who = QGroupBox("Who will open it?")
        wl = QVBoxLayout(who)
        row = QHBoxLayout()
        self.os_boxes = {}
        for key, label in shareplan.OSES:
            cb = QCheckBox(label)
            cb.toggled.connect(self._recommend)
            self.os_boxes[key] = cb
            row.addWidget(cb)
        row.addStretch(1)
        wl.addLayout(row)
        drow = QHBoxLayout()
        self.detect_btn = QPushButton("Look at my network")
        self.detect_btn.setToolTip("Finds Windows PCs, Macs, iPhones and Linux computers that "
                                   "announce themselves, and ticks them. Android phones "
                                   "don't announce themselves.")
        self.detect_btn.clicked.connect(self._detect)
        drow.addWidget(self.detect_btn)
        self.found = QLabel("")
        self.found.setWordWrap(True)
        drow.addWidget(self.found, 1)
        wl.addLayout(drow)
        lay.addWidget(who)

        pform = QFormLayout()
        self.proto = QComboBox()
        for key, label in CHOICES:
            self.proto.addItem(label, key)
        self.proto.activated.connect(lambda _i: (setattr(self, "_proto_touched", True),
                                                 self._update()))
        pform.addRow("Share using:", self.proto)
        self.why = QLabel("")
        self.why.setWordWrap(True)
        pform.addRow("", self.why)
        lay.addLayout(pform)

        user = os.environ.get("USER") or ""
        self.me_read = QRadioButton("Only me, to look at (sign in as “%s”)" % user)
        self.me_change = QRadioButton("Only me, to look at and change")
        self.guests = QRadioButton("Anyone on this network, to look at (no sign-in)")
        grp = QButtonGroup(self)
        for b in (self.me_read, self.me_change, self.guests):
            grp.addButton(b)
            lay.addWidget(b)
        self.me_change.setChecked(True)
        if nfs_entry and nfs_entry.get("access") == "read" and "smb" not in self.protos_now:
            self.me_read.setChecked(True)
        for b in (self.me_read, self.me_change, self.guests):
            b.toggled.connect(self._update)

        self.nfs_box = QGroupBox("NFS")
        nbox = QVBoxLayout(self.nfs_box)
        nl = QFormLayout()
        nbox.addLayout(nl)
        self.clients = QLineEdit(" ".join(nfs_entry["clients"]) if nfs_entry else "")
        self.clients.setPlaceholderText("Every computer on my network")
        self.clients.setToolTip("Computer names, addresses or networks (192.168.1.0/24), "
                                "separated by spaces. NFS has no passwords, so it only "
                                "answers these.")
        nl.addRow("Computers:", self.clients)
        self.nfs_note = QLabel("NFS has no sign-in: the computers above can open the folder, "
                               "and anything they write is saved as you.")
        self.nfs_note.setWordWrap(True)
        nbox.addWidget(self.nfs_note)
        lay.addWidget(self.nfs_box)

        self.smb_box = QGroupBox("SMB")
        sl = QVBoxLayout(self.smb_box)
        self.set_pw = QCheckBox("Set my Samba password (needed the first time)")
        self.set_pw.setChecked(not self.existing or "smb" not in self.protos_now)
        sl.addWidget(self.set_pw)
        pwf = QFormLayout()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        pwf.addRow("Samba password:", self.pw)
        pwf.addRow("Again:", self.pw2)
        sl.addLayout(pwf)
        self.set_pw.toggled.connect(self._update)
        lay.addWidget(self.smb_box)

        self.note = QLabel("")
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

        # starting point: what's shared now, else "Linux computers" (→ NFS)
        if self.existing:
            choice = "both" if len(self.protos_now) == 2 else self.protos_now[0]
            self.proto.setCurrentIndex(self.proto.findData(choice))
            if "nfs" in self.protos_now:
                self.os_boxes["linux"].setChecked(True)
            if "smb" in self.protos_now:
                self.os_boxes["windows"].setChecked(True)
        else:
            self.os_boxes["linux"].setChecked(True)
        self._recommend()
        self.setMinimumWidth(580)
        self.resize(580, 0)

    # -- choosing ---------------------------------------------------------------------

    def oses(self):
        return {k for k, cb in self.os_boxes.items() if cb.isChecked()}

    def choice(self):
        return self.proto.currentData()

    def _recommend(self, *_a):
        rec, why = shareplan.recommend(self.oses())
        if not self._proto_touched:
            self.proto.setCurrentIndex(self.proto.findData(rec))
        self._why = (rec, why)
        self._update()

    def _update(self, *_a):
        rec, why = getattr(self, "_why", shareplan.recommend(self.oses()))
        choice = self.choice()
        if choice == rec:
            self.why.setText("Recommended: " + why)
        else:
            self.why.setText("Recommended for these computers: %s — %s" % (rec.upper()
                             if rec != "both" else "both", why))
        protos = shareplan.protocols(choice)
        self.nfs_box.setVisible("nfs" in protos)
        self.smb_box.setVisible("smb" in protos)
        guest = self.guests.isChecked()
        self.set_pw.setEnabled(not guest)
        self.pw.setEnabled(self.set_pw.isChecked() and not guest)
        self.pw2.setEnabled(self.set_pw.isChecked() and not guest)
        if "nfs" in protos and not self.me_change.isChecked():
            self.nfs_note.setText("NFS has no sign-in: the computers above can open the folder "
                                  "to look at, not change.")
        elif "nfs" in protos:
            self.nfs_note.setText("NFS has no sign-in: the computers above can open the "
                                  "folder, and anything they write is saved as you.")
        host = socket.gethostname()
        where = []
        if "smb" in protos:
            where.append("\\\\%s\\%s" % (host, self.name.text().strip() or "…"))
        if "nfs" in protos:
            where.append("%s:%s" % (host, os.path.realpath(self.folder)))
        needs = " and ".join(n for p, n in (("smb", "Samba"), ("nfs", "the NFS server"))
                             if p in protos)
        self.note.setText("Caracal installs %s if needed and opens the firewall. Other computers "
                          "find it at %s." % (needs, " and ".join(where)))
        nfs_only = protos == ["nfs"]
        user = os.environ.get("USER") or ""
        if nfs_only and self.guests.isChecked():
            self.me_read.setChecked(True)
        self.guests.setVisible(not nfs_only)
        self.me_read.setText("They can look at it" if nfs_only else
                             "Only me, to look at (sign in as “%s”)" % user)
        self.me_change.setText("They can look at and change it" if nfs_only else
                               "Only me, to look at and change")
        if self.isVisible():
            self._fit()

    def _fit(self):
        """Word-wrapped labels make Qt under-size the dialog; size it for its real width."""
        w = max(self.width(), self.minimumWidth())
        h = self.layout().heightForWidth(w)
        if h > 0:
            self.setMinimumHeight(h)
            self.resize(w, h)

    def showEvent(self, ev):
        super().showEvent(ev)
        self._fit()

    def _detect(self):
        from caracal.background import run_async
        self.detect_btn.setEnabled(False)
        self.found.setText("Looking…")

        def done(res, err):
            if not shiboken6.isValid(self):
                return
            self.detect_btn.setEnabled(True)
            if err or not res:
                self.found.setText("Couldn't look around the network.")
                return
            bits = []
            for key, label in shareplan.OSES:
                hosts = res.get(key) or []
                if hosts:
                    self.os_boxes[key].setChecked(True)
                    bits.append("%s: %s" % (label, ", ".join(hosts[:4]) +
                                            (" +%d" % (len(hosts) - 4) if len(hosts) > 4 else "")))
            self.found.setText("; ".join(bits) if bits else
                               "Nothing announced itself. Tick the computers yourself.")
        run_async(self, shareplan.detect, done, busy=False)

    # -- doing ------------------------------------------------------------------------

    def _share(self):
        protos = shareplan.protocols(self.choice())
        req = {"name": self.name.text().strip(), "path": self.folder,
               "access": "change" if self.me_change.isChecked() else "read",
               "guest": self.guests.isChecked(), "protocols": protos}
        if "nfs" in protos:
            req["clients"] = self.clients.text().replace(",", " ").split()
        if "smb" in protos and self.set_pw.isChecked() and self.set_pw.isEnabled():
            if self.pw.text() != self.pw2.text():
                self.note.setText("The passwords don't match.")
                return
            req["password"] = self.pw.text()
        self.setEnabled(False)
        self.note.setText("Sharing… (you may be asked for your administrator password)")
        self._action = "share"
        self.helper.run("folder-share", req)

    def _stop(self):
        self.setEnabled(False)
        self._action = "stop"
        self.helper.run("folder-unshare", {"path": self.folder})

    def _done(self, ok, err, reply):
        if not shiboken6.isValid(self):
            return
        self.setEnabled(True)
        if not ok:
            self.note.setText(err)
            return
        if self._action == "stop":
            self.result_text = "Stopped sharing %s." % os.path.basename(self.folder)
            self.accept()
            return
        host = reply.get("host") or socket.gethostname()
        name = reply.get("name", self.name.text())
        protos = reply.get("protocols") or shareplan.protocols(self.choice())
        addrs = []
        if "smb" in protos:
            addrs.append("\\\\%s\\%s" % (host, name))
        if "nfs" in protos:
            addrs.append("%s:%s" % (host, reply.get("path") or os.path.realpath(self.folder)))
        QGuiApplication.clipboard().setText(addrs[0] if addrs else "")
        extra = ""
        if shareplan.sftp_available():
            extra = " Macs and Linux can also use sftp://%s%s." % (
                host, reply.get("path") or os.path.realpath(self.folder))
        self.result_text = "Shared as %s — %s copied.%s" % (" and ".join(addrs),
                                                           "address" if addrs else "", extra)
        self.accept()
