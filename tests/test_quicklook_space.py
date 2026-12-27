# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Space in a playing video (close / pause / double-Space), and turning up past 100 %."""

import os
import struct
import time
import unittest
from unittest import mock

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class _Player:
    """Stands in for QMediaPlayer: only the play state matters here."""

    def __init__(self):
        self.playing = True

    def playbackState(self):
        from PySide6.QtMultimedia import QMediaPlayer
        return QMediaPlayer.PlayingState if self.playing else QMediaPlayer.PausedState

    def pause(self):
        self.playing = False

    def play(self):
        self.playing = True


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class SpaceTest(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        self.app = QApplication.instance() or QApplication([])
        from caracal.explorer import quicklook
        self.ql = quicklook
        self.q = quicklook.QuickLook(None, lambda n: None)
        self.q.show()
        self.p = self.q._player = _Player()
        self.closed = []
        self.q.close = lambda: self.closed.append(1)

    def tearDown(self):
        self.ql._settings().remove("quicklook/space_media")
        self.q._player = None
        self.q._space_timer.stop()
        self.q.hide()

    def mode(self, m):
        self.ql._settings().setValue("quicklook/space_media", m)

    def test_default_pauses(self):
        self.q.space()
        self.assertFalse(self.p.playing)
        self.assertEqual(self.closed, [])

    def test_close_mode(self):
        self.mode("close")
        self.q.space()
        self.assertEqual(self.closed, [1])

    def test_pause_then_double_closes(self):
        self.mode("pause")
        self.q.space()
        self.assertFalse(self.p.playing)
        self.assertEqual(self.closed, [])
        self.q._last_space = time.monotonic() - 5     # a while later: resumes
        self.q.space()
        self.assertTrue(self.p.playing)
        self.q.space()                                # quickly again: closes
        self.assertEqual(self.closed, [1])

    def test_close_then_double_pauses(self):
        self.mode("pause_double")
        self.q.space()
        self.assertEqual(self.closed, [])             # waits for a second press
        self.q.space()
        self.assertFalse(self.p.playing)
        self.assertFalse(self.q._space_timer.isActive())
        self.q.space()
        self.q._space_timer.timeout.emit()            # no second press: closes
        self.assertEqual(self.closed, [1])

    def test_no_player_always_closes(self):
        self.mode("pause")
        self.q._player = None
        self.q.space()
        self.assertEqual(self.closed, [1])


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class BoostTest(unittest.TestCase):
    def test_amplify_int16_clips(self):
        from caracal.explorer.quicklook import Booster
        raw = struct.pack("<3h", 1000, 20000, -20000)
        out = struct.unpack("<3h", Booster.amplify(raw, 2.0, "h"))
        self.assertEqual(out, (2000, 32767, -32768))

    def test_no_sound_falls_back_to_100(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication.instance() or QApplication([])
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n: None)
        q._player = _Player()
        b = mock.Mock(received=False)
        b.problem.return_value = "no sound"
        q._booster = b
        q._audio = None                    # _apply_volume then just returns
        with mock.patch.object(quicklook, "_boost_failed", False):
            q._volume = 150
            q._check_boost(b)
            self.assertTrue(quicklook._boost_failed)
            self.assertEqual(q._volume, 100)
        q._player = None


    def test_crossing_100_mutes_the_player_and_back(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication.instance() or QApplication([])
        from caracal.explorer import quicklook
        q = quicklook.QuickLook(None, lambda n: None)
        q._player = _Player()
        q._audio = mock.Mock()
        b = mock.Mock(active=False)
        q._booster = b
        with mock.patch.object(quicklook, "_boost_failed", False):
            q._volume = 150
            q._apply_volume()
            self.assertTrue(b.active)
            self.assertEqual(b.gain, 1.5)
            q._audio.setMuted.assert_called_with(True)
            q._volume = 80
            q._apply_volume()
            self.assertFalse(b.active)
            q._audio.setMuted.assert_called_with(False)
            q._audio.setVolume.assert_called_with(0.8)
        q._player = None
        q._booster = None
        q._audio = None


if __name__ == "__main__":
    unittest.main()
