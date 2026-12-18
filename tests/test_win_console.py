# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Windows: background tools start without a console window (no ffmpeg flash)."""
import subprocess
import unittest
from unittest import mock

from caracal.win import boot


class FakePopen:
    def __init__(self, args, bufsize=-1, executable=None, stdin=None, stdout=None, stderr=None,
                 preexec_fn=None, close_fds=True, shell=False, cwd=None, env=None,
                 universal_newlines=None, startupinfo=None, creationflags=0, **kw):
        self.flags = creationflags


class NoConsoleTest(unittest.TestCase):
    def test_flags(self):
        class P(FakePopen):
            pass
        with mock.patch.object(subprocess, "Popen", P):
            boot.hide_console_windows()
            self.assertEqual(subprocess.Popen(["ffmpeg"]).flags, boot.CREATE_NO_WINDOW)
            self.assertEqual(subprocess.Popen(["cmd"], creationflags=0).flags, 0)  # a terminal
            boot.hide_console_windows()                     # twice: not wrapped again
            self.assertEqual(subprocess.Popen(["x"]).flags, boot.CREATE_NO_WINDOW)


if __name__ == "__main__":
    unittest.main()
