import unittest
from unittest import mock

from caracal import netroute


class RouteTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(netroute.parse_route_get(
            "10.8.0.5 dev wg0 src 10.8.0.2 uid 1000 \n    cache \n"), ("wg0", "", "10.8.0.2"))
        self.assertEqual(netroute.parse_route_get(
            "8.8.8.8 via 192.168.1.1 dev enp3s0 src 192.168.1.20 uid 1000"),
            ("enp3s0", "192.168.1.1", "192.168.1.20"))
        self.assertEqual(netroute.parse_route_get(""), ("", "", ""))
        self.assertEqual(netroute.parse_nm_devices("wlp2s0:wifi\nVPN0:tun\nlo:loopback\n"),
                         {"wlp2s0": "wifi", "VPN0": "tun", "lo": "loopback"})

    def test_classify(self):
        c = netroute.classify
        self.assertEqual(c("192.168.1.10", "enp3s0"), "LAN")
        self.assertEqual(c("10.8.0.5", "wg0"), "VPN")
        self.assertEqual(c("10.8.0.5", "tun0"), "VPN")
        self.assertEqual(c("192.168.50.4", "myvpn", dev_types={"myvpn": "wireguard"}), "VPN")
        self.assertEqual(c("100.101.5.6", "eth0"), "VPN")            # Tailscale range
        self.assertEqual(c("8.8.8.8", "enp3s0", via="192.168.1.1"), "WAN")
        self.assertEqual(c("127.0.0.1", "lo"), "This PC")
        self.assertEqual(c("not-an-ip", "eth0"), "")
        self.assertEqual(netroute.describe({"kind": "VPN", "dev": "wg0"}), "Reached over VPN (wg0)")

    def test_route_cached(self):
        netroute.clear()
        calls = []

        def fake_run(*cmd):
            calls.append(cmd)
            return "10.8.0.5 dev wg0 src 10.8.0.2 uid 1000"
        with mock.patch.object(netroute, "_run", fake_run), \
                mock.patch.object(netroute.shutil, "which", lambda n: "/usr/bin/" + n):
            r = netroute.routes(["10.8.0.5", "10.8.0.5", ""])
            self.assertEqual(r["10.8.0.5"]["kind"], "VPN")
            n = len(calls)
            netroute.route("10.8.0.5")
            self.assertEqual(len(calls), n)                   # cached
        netroute.clear()


if __name__ == "__main__":
    unittest.main()
