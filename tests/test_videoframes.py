# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Video frames that can't be read from the graphics card must not reach toImage()."""

import os
import tempfile
import unittest
from unittest import mock

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat
    from caracal.explorer import videoframes
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class _BadFrame:
    """Like Qt's: the first map fails, and toImage() after that would crash."""

    def isValid(self):
        return True

    def map(self, _mode):
        return False

    def toImage(self):
        raise AssertionError("toImage() after a failed map crashes Qt")


@unittest.skipUnless(HAVE_QT, "needs PySide6 with Qt Multimedia")
class VideoFramesTest(unittest.TestCase):
    def setUp(self):
        for k, v in (("_prepared", False), ("_ours", False), ("_warned", False)):
            p = mock.patch.object(videoframes, k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(videoframes.ENV, None)

    def test_unreadable_frame_is_skipped(self):
        with self.assertLogs("caracal", "WARNING"):
            self.assertIsNone(videoframes.image(_BadFrame()))
        self.assertIsNone(videoframes.image(QVideoFrame()))

    def test_good_frame(self):
        from PySide6.QtCore import QSize
        f = QVideoFrame(QVideoFrameFormat(QSize(64, 48), QVideoFrameFormat.Format_BGRA8888))
        img = videoframes.image(f)
        self.assertEqual((img.width(), img.height()), (64, 48))
        self.assertFalse(f.isMapped())

    def test_software_decoding_unless_asked(self):
        with mock.patch.object(videoframes, "hw_decode", return_value=False):
            videoframes.prepare()
        self.assertEqual(os.environ[videoframes.ENV], ",")
        videoframes.image(mock.Mock(isValid=lambda: True, map=lambda m: False))
        self.assertNotIn(videoframes.ENV, os.environ)     # apps opened later don't get it

    def test_own_choice_wins(self):
        os.environ[videoframes.ENV] = "vaapi"
        with mock.patch.object(videoframes, "hw_decode", return_value=False):
            videoframes.prepare()
        self.assertEqual(os.environ[videoframes.ENV], "vaapi")

    def test_default_per_platform(self):
        with tempfile.TemporaryDirectory() as d:
            s = QSettings(os.path.join(d, "s.ini"), QSettings.IniFormat)
            with mock.patch.object(videoframes.sys, "platform", "linux"):
                self.assertFalse(videoframes.hw_decode(s))
                s.setValue(videoframes.KEY, True)
                self.assertTrue(videoframes.hw_decode(s))
            s.remove(videoframes.KEY)
            with mock.patch.object(videoframes.sys, "platform", "win32"):
                self.assertTrue(videoframes.hw_decode(s))


if __name__ == "__main__":
    unittest.main()
