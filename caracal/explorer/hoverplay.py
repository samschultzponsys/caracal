# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Hover to play: rest the pointer on a video for a moment and it plays, muted and looping,
right over its thumbnail (or in a small box next to the pointer in Details and List).
Rest it on a picture and a larger copy pops up (read in a worker thread).
Videos use Qt Multimedia (ffmpeg backend). Frames are drawn into a plain label that ignores the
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
PICTURE = 480                # longest side of the enlarged picture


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
        self._gen = 0
        self._handoff = None     # (path, ms, when): Space pressed while a video played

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
            target = hit(pos)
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
        elif t == QEvent.KeyPress and ev.key() == Qt.Key_Space and not ev.modifiers() \
                and self._playing and self._player is not None:
            # quick look takes over from here, at the same spot (take_handoff)
            import time
            self._handoff = (self._playing, self._player.position(), time.monotonic())
            self.stop()
        elif t in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Wheel, QEvent.KeyPress,
                   QEvent.Hide, QEvent.FocusOut, QEvent.Resize):
            self.stop()
        return False

    # -- playing ------------------------------------------------------------------------

    def _ensure(self):
        if self._player is not None:
            return
        from caracal.explorer import videoframes
        videoframes.prepare()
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
        from caracal.explorer import thumbs
        if not thumbs.is_video(path):
            self._pending = None
            self._picture(widget, path, rect, pos)
            return
        if not AVAILABLE:
            self._pending = None
            return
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
        self._make_screen(widget)
        # over a thumbnail: transparent edges (the thumbnail shows around it); a box: black
        self._screen.setStyleSheet("background: %s;" % ("black" if boxed else "transparent"))
        self._screen.setGeometry(rect)
        self._screen.clear()
        self._playing = path
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()

    def _make_screen(self, widget):
        if self._screen is None or self._screen.parent() is not widget:
            if self._screen is not None:
                self._screen.deleteLater()
            self._screen = QLabel(widget)
            self._screen.setObjectName("HoverVideo")
            self._screen.setAlignment(Qt.AlignCenter)
            self._screen.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._screen.setFrameShape(QFrame.NoFrame)

    # -- pictures -------------------------------------------------------------------------

    def _picture(self, widget, path, rect, pos):
        """Read the picture in the background, then show it enlarged."""
        from caracal.background import run_async
        from caracal.explorer.widgets import _preview_info
        self._playing = path
        self._gen += 1
        gen = self._gen
        dpr = widget.devicePixelRatioF() or 1.0
        edge = int(PICTURE * dpr)
        run_async(self, lambda: _preview_info([path], edge, ("thumb", "thumb"), upscale=False),
                  lambda res, err: self._picture_loaded(gen, widget, path, rect, pos, res),
                  busy=False)

    def _picture_loaded(self, gen, widget, path, rect, pos, res):
        if gen != self._gen or self._playing != path or not res or res.get("image") is None:
            return
        try:
            if not widget.isVisible() or not widget.underMouse():
                return
        except RuntimeError:          # widget deleted meanwhile
            return
        img = res["image"]
        dpr = widget.devicePixelRatioF() or 1.0
        area = widget.rect().adjusted(4, 4, -4, -4)
        big = max(PICTURE, int(rect.width() * 1.6) if rect is not None else 0)
        box = QSize(min(big, area.width()), min(big, area.height()))
        size = QSize(img.width(), img.height()).scaled(box, Qt.KeepAspectRatio)
        if size.isEmpty():
            return
        if rect is not None and rect.width() >= 64:
            r = QRect(0, 0, size.width(), size.height())   # centred on the thumbnail
            r.moveCenter(rect.center())
        else:                                              # beside the pointer
            r = QRect(pos.x() + 16, pos.y() + 16, size.width(), size.height())
            if r.right() > area.right():
                r.moveRight(pos.x() - 16)
            if r.bottom() > area.bottom():
                r.moveBottom(pos.y() - 16)
        r.moveLeft(max(area.left(), min(r.left(), area.right() - r.width())))
        r.moveTop(max(area.top(), min(r.top(), area.bottom() - r.height())))
        self._make_screen(widget)
        self._screen.setStyleSheet("background: black; border: 1px solid rgba(128,128,128,160);")
        self._screen.setGeometry(r)
        pm = QPixmap.fromImage(img).scaled(size * dpr, Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        self._screen.setPixmap(pm)
        self._screen.show()
        self._screen.raise_()

    def _skip_intro(self, duration):
        if duration > 20000 and self._player.position() < 1000:
            self._player.setPosition(duration // 10)     # like the thumbnail: skip intros

    def _frame(self, frame):
        if self._playing is None or self._screen is None:
            return
        from caracal.explorer import videoframes
        img = videoframes.image(frame)
        if img is None:
            return
        if not self._screen.isVisible():
            self._screen.show()
            self._screen.raise_()
        self._screen.setPixmap(QPixmap.fromImage(img).scaled(
            self._screen.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def take_handoff(self):
        """(path, ms) of the video that was playing when Space was pressed just now."""
        import time
        h, self._handoff = self._handoff, None
        if self._playing and self._player is not None:      # still playing: take it now
            h = (self._playing, self._player.position(), time.monotonic())
            self.stop()
        if h and time.monotonic() - h[2] < 1.5:
            return h[0], h[1]
        return None

    def stop(self):
        self._timer.stop()
        self._pending = None
        if self._playing is None:
            return
        self._playing = None
        self._gen += 1
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        if self._screen is not None:
            self._screen.hide()
            self._screen.clear()
