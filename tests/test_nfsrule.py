# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""9.2: NFS access rule generator (exact addresses only, LAN + VPN, copy-paste text)."""

import importlib.util
import json
import os
import subprocess
import unittest
import unittest.mock

from caracal import nfsrule

IP_JSON = json.dumps([
    {"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
    {"ifname": "enp3s0", "addr_info": [{"family": "inet", "local": "10.0.1.50", "prefixlen": 24}]},
    {"ifname": "tailscale0", "addr_info": [{"family": "inet", "local": "100.101.5.9",
                                            "prefixlen": 32}]},
    {"ifname": "wg0", "addr_info": [{"family": "inet", "local": "10.8.0.2", "prefixlen": 24}]},
    {"ifname": "docker0", "addr_info": [{"family": "inet", "local": "172.17.0.1",
                                         "prefixlen": 16}]}])


class RuleTest(unittest.TestCase):
    def test_local_addresses_marks_vpns_and_skips_bridges(self):
        def run(argv, **_k):
            return subprocess.CompletedProcess(argv, 0, IP_JSON, "")
        with unittest.mock.patch.object(nfsrule.shutil, "which", lambda _n: "/usr/sbin/ip"):
            addrs = nfsrule.local_addresses(run)
        self.assertEqual([(a["ip"], a["vpn"]) for a in addrs],
                         [("10.0.1.50", ""), ("100.101.5.9", "Tailscale"),
                          ("10.8.0.2", "WireGuard")])

    def test_rule_text(self):
        hosts, bad = nfsrule.parse_hosts("10.0.1.50, 100.101.5.9 10.0.1.23/32 nope")
        self.assertEqual(hosts, ["10.0.1.50", "100.101.5.9", "10.0.1.23"])
        self.assertEqual(bad, ["nope"])
        opts = nfsrule.options()
        self.assertEqual(opts, "rw,sec=sys,insecure,anonuid=99,anongid=100,all_squash")
        self.assertEqual(nfsrule.rule(hosts[:2], opts),
                         "10.0.1.50(%s) 100.101.5.9(%s)" % (opts, opts))
        line = nfsrule.exports_line("/mnt/user/My Share", ["10.0.1.50"],
                                    nfsrule.options("ro", "root", exports_file=True))
        self.assertEqual(line, '"/mnt/user/My Share" '
                               '10.0.1.50(ro,sec=sys,insecure,root_squash,sync,no_subtree_check)')

    def test_warnings(self):
        self.assertEqual(nfsrule.warnings(["10.0.1.50", "100.101.5.9"]), [])
        self.assertTrue(any("every device" in w for w in nfsrule.warnings(["10.0.1.0/24"])))
        self.assertTrue(any("public" in w for w in nfsrule.warnings(["8.8.8.8"])))
        self.assertTrue(nfsrule.warnings([]))
        self.assertTrue(any("root" in w for w in nfsrule.warnings(["10.0.1.5"], "none")))

    @unittest.skipIf(importlib.util.find_spec("PySide6") is None, "PySide6 not installed")
    def test_wide_clients(self):
        from caracal.dialogs import wide_clients
        self.assertTrue(wide_clients("10.0.1.0/24"))
        self.assertTrue(wide_clients("*"))
        self.assertTrue(wide_clients("(everyone)"))
        self.assertFalse(wide_clients("10.0.1.50,100.101.5.9"))
        self.assertFalse(wide_clients(""))


@unittest.skipIf(importlib.util.find_spec("PySide6") is None, "PySide6 not installed")
class DialogTest(unittest.TestCase):
    @unittest.skipUnless(__import__("shutil").which("bash") and os.name != "nt", "needs bash")
    def test_unraid_fix_puts_spaces_back(self):
        import re
        import subprocess
        import tempfile
        self.assertEqual(nfsrule.unraid_fix(["10.0.1.131"]), "")
        script = nfsrule.unraid_fix(["10.0.1.131", "192.168.1.3"])
        self.assertIn("exportfs -ra", script)
        cmd = re.search(r"^sed .*$", script, re.M).group(0)
        with tempfile.NamedTemporaryFile("w", suffix=".exports", delete=False) as fh:
            fh.write('"/mnt/user/a (old)" -fsid=1 10.0.1.131(rw,all_squash)192.168.1.3(rw)\n'
                     '"/mnt/user/b" 10.0.1.8/32(rw,async)\n')
        try:
            subprocess.run(["bash", "-c", cmd.replace("/etc/exports", fh.name)], check=True)
            with open(fh.name) as f:
                self.assertEqual(f.read(),
                                 '"/mnt/user/a (old)" -fsid=1 10.0.1.131(rw,all_squash) '
                                 '192.168.1.3(rw)\n"/mnt/user/b" 10.0.1.8/32(rw,async)\n')
        finally:
            os.remove(fh.name)

    def test_dialog(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from caracal.nfsrule_dialog import NfsRuleDialog
        addrs = [{"if": "enp3s0", "ip": "10.0.1.50", "prefix": 24, "vpn": ""},
                 {"if": "tailscale0", "ip": "100.101.5.9", "prefix": 32, "vpn": "Tailscale"}]
        d = NfsRuleDialog(None, "", "/mnt/user/ultratemp", addrs)
        t = d.texts()
        self.assertTrue(t["rule"].startswith("10.0.1.50(rw,"))
        self.assertNotIn("100.101.5.9", t["rule"])      # VPN offered, not assumed
        d.boxes[1].setChecked(True)
        d.extra.setText("10.0.1.23")
        d.ro.setChecked(True)
        t = d.texts()
        self.assertEqual(t["list"], "10.0.1.50\n100.101.5.9\n10.0.1.23")
        self.assertIn("100.101.5.9(ro,", t["rule"])
        self.assertTrue(t["exports"].startswith("/mnt/user/ultratemp 10.0.1.50(ro,"))
        d.copy("rule")
        self.assertEqual(QApplication.clipboard().text(), t["rule"])
        self.assertIn("exportfs -ra", t["fix"])
        self.assertIn("Unraid 7.1", d.warn.text())
        d.extra.setText("10.0.1.0/24")
        self.assertIn("every device", d.warn.text())
        d.close()


if __name__ == "__main__":
    unittest.main()
