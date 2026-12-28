# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""NFS access rule generator dialog: pick this computer's LAN / VPN addresses and any
other machines, and copy a rule that lets only them into the export."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog,
                               QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox,
                               QVBoxLayout, QWidget)

from caracal import nfsrule

INTRO = ("NFS has no user name or password: the server lets in whichever addresses its rule "
         "names. Tick only your own computers here and paste the result on the server. "
         "Everyone else, even on your own network, is kept out.")
TIPS = ("<b>Keep the addresses fixed:</b> give this computer a DHCP reservation on your "
        "router so its LAN address never changes. VPN addresses (Tailscale, WireGuard) "
        "already stay fixed.<br><b>Unraid:</b> Shares → the share → NFS Security Settings → "
        "Export: Yes, Security: <i>Private</i>, Rule: paste the Unraid rule → Apply. "
        "<b>Plain Linux server:</b> add the line to /etc/exports, then run "
        "<code>exportfs -ra</code>. <b>Synology / TrueNAS / QNAP:</b> add one NFS "
        "permission per address from the list.<br>Anyone who takes over one of these addresses "
        "gets in too, so for more than that use SMB (user name and password).")


class NfsRuleDialog(QDialog):
    def __init__(self, parent=None, server="", export="", addresses=None):
        super().__init__(parent)
        self.setWindowTitle("NFS access rule")
        self.server = server
        lay = QVBoxLayout(self)
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        lay.addWidget(intro)

        addrs = nfsrule.local_addresses() if addresses is None else addresses
        route = nfsrule.route_address(server)
        mine = QGroupBox("This computer")
        ml = QVBoxLayout(mine)
        self.boxes = []
        for a in addrs:
            what = a["vpn"] or "LAN"
            text = "%s  —  %s%s" % (a["ip"], what, (" (%s)" % a["if"]) if a["if"] else "")
            if a["ip"] == route:
                text += "  ·  the address %s sees" % (server or "the server")
            cb = QCheckBox(text)
            cb.setProperty("ip", a["ip"])
            # the address the server sees is ticked; VPN addresses are offered, not assumed
            cb.setChecked(a["ip"] == route or (not route and not a["vpn"]))
            cb.toggled.connect(self._update)
            ml.addWidget(cb)
            self.boxes.append(cb)
        if not addrs:
            ml.addWidget(QLabel("Couldn't read this computer's addresses: type them below."))
        lay.addWidget(mine)

        form = QFormLayout()
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("e.g. 10.0.1.23, 100.101.5.9 (laptop's Tailscale)")
        self.extra.setToolTip("Other computers' exact addresses (LAN or VPN), separated by "
                              "commas or spaces. A network like 10.0.1.0/24 works but lets in "
                              "every device on it.")
        self.extra.textChanged.connect(self._update)
        form.addRow("Other computers:", self.extra)
        self.path = QLineEdit(export or "")
        self.path.setPlaceholderText("/mnt/user/share")
        self.path.textChanged.connect(self._update)
        form.addRow("Export path:", self.path)

        acc = QWidget()
        al = QHBoxLayout(acc)
        al.setContentsMargins(0, 0, 0, 0)
        self.rw = QRadioButton("Read and write")
        self.ro = QRadioButton("Read only")
        self.rw.setChecked(True)
        g = QButtonGroup(self)
        for b in (self.rw, self.ro):
            g.addButton(b)
            al.addWidget(b)
            b.toggled.connect(self._update)
        al.addStretch(1)
        form.addRow("Access:", acc)

        self.sq_all = QRadioButton("Everyone acts as one user (Unraid default)")
        self.sq_all.setToolTip("all_squash: files are created as the user below (Unraid: "
                               "nobody 99 / users 100), so they stay usable over SMB too.")
        self.sq_root = QRadioButton("Keep my Linux user (root squashed)")
        self.sq_root.setToolTip("root_squash: files belong to your own user ID on this "
                                "computer; root here becomes nobody on the server.")
        self.sq_all.setChecked(True)
        g2 = QButtonGroup(self)
        sq = QWidget()
        sl = QVBoxLayout(sq)
        sl.setContentsMargins(0, 0, 0, 0)
        for b in (self.sq_all, self.sq_root):
            g2.addButton(b)
            sl.addWidget(b)
            b.toggled.connect(self._update)
        ids = QHBoxLayout()
        self.uid = QSpinBox(maximum=2147483647, value=99)
        self.gid = QSpinBox(maximum=2147483647, value=100)
        for w in (self.uid, self.gid):
            w.valueChanged.connect(self._update)
        ids.addWidget(QLabel("User ID:"))
        ids.addWidget(self.uid)
        ids.addWidget(QLabel("Group ID:"))
        ids.addWidget(self.gid)
        ids.addStretch(1)
        sl.addLayout(ids)
        form.addRow("Users:", sq)
        lay.addLayout(form)

        self.outputs, self.out_boxes = {}, {}
        for key, label in (("rule", "Unraid rule (paste into the Rule box)"),
                           ("exports", "/etc/exports line (plain Linux server)"),
                           ("list", "Addresses, one per line (Synology, TrueNAS, QNAP)"),
                           ("fix", "Unraid: User Scripts fix, run “At Startup of Array”")):
            box = QGroupBox(label)
            self.out_boxes[key] = box
            bl = QHBoxLayout(box)
            text = QPlainTextEdit(readOnly=True)
            text.setMaximumHeight(60 if key == "rule" else 84)
            text.setToolTip("Copy this and paste it where the label says.")
            text.setLineWrapMode(QPlainTextEdit.WidgetWidth)
            copy = QPushButton("Copy")
            copy.clicked.connect(lambda _=False, k=key: self.copy(k))
            bl.addWidget(text, 1)
            bl.addWidget(copy, 0, Qt.AlignTop)
            lay.addWidget(box)
            self.outputs[key] = text

        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #c0392b;")
        lay.addWidget(self.warn)
        tips = QLabel(TIPS)
        tips.setWordWrap(True)
        tips.setTextFormat(Qt.RichText)
        lay.addWidget(tips)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(640, self.sizeHint().height())
        self._update()

    def hosts(self):
        picked = [cb.property("ip") for cb in self.boxes if cb.isChecked()]
        extra, bad = nfsrule.parse_hosts(self.extra.text())
        out = []
        for h in picked + extra:
            if h not in out:
                out.append(h)
        return out, bad

    def _opts(self, exports_file=False):
        return nfsrule.options("rw" if self.rw.isChecked() else "ro",
                               "all" if self.sq_all.isChecked() else "root",
                               self.uid.value(), self.gid.value(), exports_file)

    def texts(self):
        hosts, _bad = self.hosts()
        if not hosts:
            return {"rule": "", "exports": "", "list": "", "fix": ""}
        return {"rule": nfsrule.rule(hosts, self._opts()),
                "exports": nfsrule.exports_line(self.path.text().strip(), hosts,
                                                self._opts(exports_file=True)),
                "list": "\n".join(hosts), "fix": nfsrule.unraid_fix(hosts)}

    def _update(self, *_):
        for w in (self.uid, self.gid):
            w.setEnabled(self.sq_all.isChecked())
        for k, v in self.texts().items():
            self.outputs[k].setPlainText(v)
        hosts, bad = self.hosts()
        self.out_boxes["fix"].setVisible(len(hosts) > 1)
        probs = nfsrule.warnings(hosts, "all" if self.sq_all.isChecked() else "root")
        if len(hosts) > 1:
            probs.append("Unraid 7.1 and later remove the spaces between these entries when "
                         "you press Apply, and the share stops working (“access denied”). "
                         "Use one computer per share, or add the fix below with the User "
                         "Scripts plugin.")
        if bad:
            probs.insert(0, "Not an address: %s" % ", ".join(bad))
        self.warn.setText("<br>".join("⚠ " + p for p in probs))
        self.warn.setVisible(bool(probs))

    def copy(self, key):
        QApplication.clipboard().setText(self.outputs[key].toPlainText())
