# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""9.0: the "use NFS, it's faster" tips only point at exports this computer may mount."""

import unittest

from caracal import fastpath


class AllowedHereTest(unittest.TestCase):
    def test_client_lists(self):
        a = fastpath.allowed_here
        names = {"fedora"}
        self.assertTrue(a("*", "10.0.1.25", names))
        self.assertTrue(a("(everyone)", "10.0.1.25", names))
        self.assertTrue(a("10.0.1.0/24", "10.0.1.25", names))
        self.assertTrue(a("10.0.2.9,10.0.1.25", "10.0.1.25", names))
        self.assertTrue(a("fedora", "10.0.1.25", names))
        self.assertFalse(a("10.0.2.0/24", "10.0.1.25", names))
        self.assertFalse(a("10.0.1.30", "10.0.1.25", names))
        self.assertIsNone(a("", "10.0.1.25", names))
        self.assertIsNone(a("@trusted", "10.0.1.25", names))     # a netgroup: can't tell
        self.assertIsNone(a("*.lan", "10.0.1.25", names))

    def test_alternative_reports_allowed(self):
        from unittest import mock
        with mock.patch.object(fastpath, "nfs_exports", return_value=["/mnt/user/ultratemp"]), \
                mock.patch.object(fastpath, "my_address", return_value="10.0.1.25"), \
                mock.patch.dict(fastpath._clients,
                                {"nas": {"/mnt/user/ultratemp": "10.0.1.30"}}):
            res = fastpath.nfs_alternative("nas", "ultratemp")
        self.assertEqual(res["export"], "/mnt/user/ultratemp")
        self.assertFalse(res["allowed"])
        self.assertEqual(res["my_ip"], "10.0.1.25")


if __name__ == "__main__":
    unittest.main()
