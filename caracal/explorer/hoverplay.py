# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Hover to play: rest the pointer on a video for a moment and it plays, muted and looping,
right over its thumbnail (or in a small box next to the pointer in Details and List).
Uses Qt Multimedia (ffmpeg backend). Frames are drawn into a plain label that ignores the
mouse, so clicks, double-clicks and drags still reach the file list underneath."""

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QLabel

try:
    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
    AVAILABLE = True
except ImportError:          # Qt Multimedia missing: thumbnails still work
    AVAILABLE = False

DELAY_MS = 700               # "hovered for a while"
POPUP = QSize(320, 180)      # box size where there's no thumbnail to cover


class HoverPlayer(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._watched = {}       # widget -> hit(pos) -> (path, QRect or None) | None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self._pending = None     # (widget, path, rect, pos)
        self._playing = None     # path
        self._screen = None
        self._player = None
        self._sink = None

    def watch(self, widget, hit):
        """hit(pos) -> (path, rect) when `pos` is on a video that should play on hover;
        rect is where to play it (None: a small box next to the pointer)."""
        self._watched[widget] = hit
        widget.setMouseTracking(True)
        widget.installEventFilter(self)

    # -- events -------------------------------------------------------------------------

    def eventFilter(self, obj, ev):
        hit = self._watched.get(obj)
        if hit is None:
            return False
        t = ev.type()
        if t == QEvent.MouseMove:
            pos = ev.position().toPoint()
            target = hit(pos) if AVAILABLE else None
            if target is None:
                self.stop()
            else:
                path, rect = target
                if self._playing == path:
                    pass
                elif not self._pending or self._pending[1] != path:
                    self.stop()
                    self._pending = (obj, path, rect, pos)
                    self._timer.start(DELAY_MS)
        elif t in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Wheel, QEvent.KeyPress,
                   QEvent.Hide, QEvent.FocusOut, QEvent.Resize):
            self.stop()
        return False

    # -- playing ------------------------------------------------------------------------

    def _ensure(self):
        if self._player is not None:
            return
        self._player = QMediaPlayer(self)            # no audio output: muted
        self._sink = QVideoSink(self)
        self._player.setVideoSink(self._sink)
        self._player.setLoops(QMediaPlayer.Infinite)
        self._sink.videoFrameChanged.connect(self._frame)
        self._player.errorOccurred.connect(lambda *_a: self.stop())
        self._player.durationChanged.connect(self._skip_intro)

    def _start(self):
        if self._pending is None:
            return
        widget, path, rect, pos = self._pending
        self._pending = None
        self._ensure()
        boxed = rect is None or rect.width() < 64
        if boxed:
            # no thumbnail to cover: a 16:9 box beside the pointer, kept inside the widget
            r = QRect(pos.x() + 16, pos.y() + 16, POPUP.width(), POPUP.height())
            area = widget.rect()
            if r.right() > area.right():
                r.moveRight(max(area.left(), pos.x() - 16))
            if r.bottom() > area.bottom():
                r.moveBottom(max(area.top(), pos.y() - 16))
            rect = r
        if self._screen is None or self._screen.parent() is not widget:
            if self._screen is not None:
                self._screen.deleteLater()
            self._screen = QLabel(widget)
            self._screen.setObjectName("HoverVideo")
            self._screen.setAlignment(Qt.AlignCenter)
            self._screen.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._screen.setFrameShape(QFrame.NoFrame)
        # over a thumbnail: transparent edges (the thumbnail shows around it); a box: black
        self._screen.setStyleSheet("background: %s;" % ("black" if boxed else "transparent"))
        self._screen.setGeometry(rect)
        self._screen.clear()
        self._playing = path
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()

    def _skip_intro(self, duration):
        if duration > 20000 and self._player.position() < 1000:
            self._player.setPosition(duration // 10)     # like the thumbnail: skip intros

    def _frame(self, frame):
        if self._playing is None or self._screen is None or not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        if not self._screen.isVisible():
            self._screen.show()
            self._screen.raise_()
        self._screen.setPixmap(QPixmap.fromImage(img).scaled(
            self._screen.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def stop(self):
        self._timer.stop()
        self._pending = None
        if self._playing is None:
            return
        self._playing = None
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        if self._screen is not None:
            self._screen.hide()
            self._screen.clear()
