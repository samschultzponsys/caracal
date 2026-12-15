# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import collections
import unittest
from unittest import mock

from caracal import lowspace

GB = 1024 ** 3
DU = collections.namedtuple("DU", "total used free")


class LowSpaceTests(unittest.TestCase):
    def test_is_low(self):
        self.assertTrue(lowspace.is_low(100 * GB, 1 * GB, 10))       # under 2 GB
        self.assertTrue(lowspace.is_low(100 * GB, 5 * GB, 10))       # 5 %
        self.assertFalse(lowspace.is_low(100 * GB, 20 * GB, 10))
        self.assertFalse(lowspace.is_low(10000 * GB, 600 * GB, 10))  # 6 % but 600 GB free
        self.assertFalse(lowspace.is_low(0, 0, 10))

    def test_check(self):
        d = mock.Mock(state="connected", mount_point="/mnt/nas", kind="smb", id="d1")
        d.name = "NAS"
        c = mock.Mock(state="connected", mount_point="/mnt/cloud", kind="cloud", id="c1")
        c.name = "Cloud"
        with mock.patch.object(lowspace, "local_targets", return_value=[("This computer", "/")]), \
                mock.patch("shutil.disk_usage", return_value=DU(100 * GB, 99 * GB, 1 * GB)), \
                mock.patch.object(lowspace.fsinfo, "is_mounted", return_value=True), \
                mock.patch.object(lowspace.fsinfo, "call", return_value=DU(100 * GB, 50 * GB, 50 * GB)):
            low = lowspace.check([d], [c], 10, quota=lambda loc: (10 * GB, 0.5 * GB))
        self.assertEqual([k for k, *_ in low], ["local:/", "drive:c1"])


if __name__ == "__main__":
    unittest.main()
