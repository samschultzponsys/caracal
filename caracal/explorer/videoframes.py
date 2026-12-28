# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Video frames as pictures, for quick look and hover to play.

Qt (seen in 6.12.1) crashes the whole program in QVideoFrame.toImage() when a frame
decoded by the graphics card can't be copied to memory: the first copy fails, the second
one "succeeds" with no data, and converting that reads address 0. So image() makes the
first copy itself and drops the frame if it fails, and on Linux videos are decoded by the
processor unless Preferences say otherwise (every frame is copied to memory anyway)."""

import logging
import os
import sys

from caracal import features

ENV = "QT_FFMPEG_DECODING_HW_DEVICE_TYPES"      # read once by Qt, at the first video
KEY = "explorer/video_hw_decode"

_prepared = False
_ours = False            # we set ENV (and take it away again, so opened apps don't get it)
_warned = False


def hw_decode(settings=None):
    """Whether the graphics card may decode videos (default: not on Linux)."""
    v = (settings or features._store()).value(KEY, None)
    if v is None:
        return not sys.platform.startswith("linux")
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def prepare():
    """Call before making a QMediaPlayer. The choice holds until Caracal restarts."""
    global _prepared, _ours
    if _prepared:
        return
    _prepared = True
    if ENV not in os.environ and not hw_decode():
        os.environ[ENV] = ","                   # an empty list: no hardware decoders
        _ours = True


def image(frame):
    """The frame as a QImage, or None when it has no picture (or can't be read)."""
    global _ours, _warned
    from PySide6.QtMultimedia import QVideoFrame
    if not frame.isValid():
        return None
    if _ours:                                   # decoding has started: Qt has read it
        _ours = False
        os.environ.pop(ENV, None)
    # Must be the first map of this frame: after a failed one, never touch it again.
    if not frame.map(QVideoFrame.MapMode.ReadOnly):
        if not _warned:
            _warned = True
            logging.getLogger("caracal").warning(
                "a video frame could not be read from the graphics card; if videos stay "
                "blank, turn off Preferences > Views and previews > Decode videos on the "
                "graphics card and restart Caracal")
        return None
    frame.unmap()                               # Qt keeps the copy, so toImage() reuses it
    img = frame.toImage()
    return None if img.isNull() else img
