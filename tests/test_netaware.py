# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import subprocess
import unittest
from unittest import mock

from caracal import netaware


class NetAwareTests(unittest.TestCase):
    def test_mac_and_packet(self):
        self.assertEqual(netaware.normalize_mac("00-11-32-AB-CD-EF"), "00:11:32:ab:cd:ef")
        self.assertEqual(netaware.normalize_mac("001132abcdef"), "00:11:32:ab:cd:ef")
        self.assertEqual(netaware.normalize_mac(""), "")
        with self.assertRaises(ValueError):
            netaware.normalize_mac("not a mac")
        pkt = netaware.magic_packet("00:11:32:ab:cd:ef")
        self.assertEqual(len(pkt), 102)
        self.assertEqual(pkt[:6], b"\xff" * 6)
        self.assertEqual(pkt[6:12], bytes.fromhex("001132abcdef"))

    def test_networks(self):
        self.assertEqual(netaware.normalize_networks("Home, Office\nHome"), ["Home", "Office"])
        out = "Home Wi-Fi:802-11-wireless\nWired connection 1:802-3-ethernet\nlo:loopback\n"
        wifi = "yes:Home Wi-Fi\nno:Neighbour\n"
        with mock.patch("subprocess.run", side_effect=[
                subprocess.CompletedProcess([], 0, out, ""), subprocess.CompletedProcess([], 0, wifi, "")]):
            active = netaware.active_networks()
        self.assertEqual(active, {"Home Wi-Fi", "Wired connection 1"})
        self.assertTrue(netaware.allowed({"networks": ["Home Wi-Fi"]}, active))
        self.assertFalse(netaware.allowed({"networks": ["Office"]}, active))
        self.assertTrue(netaware.allowed({}, active))
        self.assertTrue(netaware.allowed({"networks": ["Office"]}, None))   # can't tell: allow

    def test_server_of(self):
        self.assertEqual(netaware.server_of({"type": "smb", "server": "nas"}), ("nas", 445))
        self.assertEqual(netaware.server_of({"type": "cloud", "url": "https://c.lan:8443/dav"}), ("c.lan", 8443))
        self.assertEqual(netaware.server_of({"type": "sftp", "host": "h", "port": 2222}), ("h", 2222))

    def test_wake_and_wait(self):
        with mock.patch.object(netaware, "reachable", side_effect=[False, True]), \
                mock.patch.object(netaware, "wake", return_value=True) as w:
            self.assertTrue(netaware.wake_and_wait("00:11:32:ab:cd:ef", "nas", 445, timeout=5))
            w.assert_called_once()


if __name__ == "__main__":
    unittest.main()
