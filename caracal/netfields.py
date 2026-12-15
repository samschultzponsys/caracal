# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Wake-on-LAN and "Connect only on" fields shared by the drive and location dialogs."""

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from caracal import netaware


def network_fields(parent, spec):
    wol = QLineEdit(spec.get("wol_mac", ""))
    wol.setPlaceholderText("network card address (MAC) — optional, for a NAS that sleeps")
    wol.setToolTip("Caracal sends a Wake-on-LAN packet and waits for the server before "
                   "connecting. Find the address in the NAS's network settings.")
    nets = QLineEdit(", ".join(spec.get("networks") or []))
    nets.setPlaceholderText("any network")
    nets.setToolTip("Wi-Fi network names (or NetworkManager connections), comma-separated. "
                    "Elsewhere the drive isn't connected, so nothing waits for it to time out.")
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(nets, 1)
    here = QPushButton("This network")
    here.setToolTip("Fill in the network you're on now")

    def fill():
        active = netaware.active_networks() or set()
        names = netaware.normalize_networks(nets.text()) + sorted(active)
        nets.setText(", ".join(netaware.normalize_networks(names)))
    here.clicked.connect(fill)
    h.addWidget(here)
    return wol, nets, row


def network_values(wol, nets):
    raw = wol.text().strip()
    try:
        mac = netaware.normalize_mac(raw)
    except ValueError:
        mac = raw.lower()           # the save step reports it
    out = {"networks": netaware.normalize_networks(nets.text())}
    if mac:
        out["wol_mac"] = mac
    return out
