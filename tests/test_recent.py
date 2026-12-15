# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest
from unittest import mock

from caracal.explorer import recent


class FakeSettings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


class RecentTest(unittest.TestCase):
    def test_merge_hide_clear(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": d}):
            a, b = os.path.join(d, "a.txt"), os.path.join(d, "b txt.odt")
            for p in (a, b):
                open(p, "w").close()
            with open(os.path.join(d, "recently-used.xbel"), "w") as fh:
                fh.write('<?xml version="1.0"?><xbel version="1.0">'
                         '<bookmark href="file://%s" modified="2020-01-01T10:00:00Z"/>'
                         '<bookmark href="file://%s" modified="2020-01-01T10:00:00Z"/>'
                         '</xbel>' % (b.replace(" ", "%20"), os.path.join(d, "gone.txt")))
            s = FakeSettings()
            recent.record(s, a)
            got = [p for p, _t in recent.files(s)]
            self.assertEqual(got, [a, b])            # newest first, missing files skipped
            recent.hide(s, b)
            self.assertEqual([p for p, _t in recent.files(s)], [a])
            recent.clear(s)
            self.assertEqual(recent.files(s), [])
            time.sleep(0.01)
            recent.record(s, b)                      # opening again brings it back
            self.assertEqual([p for p, _t in recent.files(s)], [b])
            s["explorer/recent_track"] = False
            recent.record(s, a)
            self.assertEqual([p for p, _t in recent.files(s)], [b])


if __name__ == "__main__":
    unittest.main()
