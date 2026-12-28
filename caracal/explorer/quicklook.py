# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Quick look: Space on a file opens a large preview (picture, text, or the video playing
with sound); Space or Esc closes it, arrow keys step to the next/previous file and wrap
around at the ends of the folder (with a ding). Pictures and videos fill the window (by
height unless Preferences say otherwise); Ctrl+scroll zooms, dragging pans. For videos and
audio, scroll changes the volume and +/- change the speed. Reading happens in a worker
thread (widgets._preview_info), so a slow share can't freeze it."""

import os
import time

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSizePolicy, QSlider, QStackedWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

from caracal import paths as pth
from caracal import features
from caracal.background import run_async
from caracal.explorer import theme, thumbs, videoframes
from caracal.model import format_size

AUDIO_EXTS = {"mp3", "flac", "ogg", "oga", "opus", "wav", "m4a", "aac", "wma", "aiff", "aif",
              "ape", "wv", "mka", "mid", "midi"}

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
    MEDIA = True
except ImportError:
    MEDIA = False
try:
    from PySide6.QtMultimedia import QAudioBufferOutput, QAudioFormat, QAudioSink, QMediaDevices
    BOOST = MEDIA
except ImportError:
    BOOST = False

MAX_VOLUME = 200 if BOOST else 100     # scrolling past 100 % goes through Booster
_boost_failed = False                  # Booster got no sound once: stay at 100 % from then on
boost_problem = ""                     # and why


class Booster(QObject):
    """Volume over 100 %: Qt's audio output stops at 100 %, so the player's sound is taken
    as it plays (QAudioBufferOutput, in real time), turned up here and played through an
    audio sink. Only used while the volume is over 100 %; loud peaks are clipped.

    The sink is opened for the format the sound actually arrives in (the first buffer
    says), so nothing has to be converted or resampled here; a QObject, so the sound is
    handled on the UI thread, where the sink lives."""

    KINDS = {}                       # QAudioFormat sample format -> array type code

    def __init__(self, parent):
        super().__init__(parent)
        if not Booster.KINDS:
            Booster.KINDS = {QAudioFormat.Float: "f", QAudioFormat.Int16: "h",
                             QAudioFormat.Int32: "i"}
        self.dev = QMediaDevices.defaultAudioOutput()
        if self.dev.isNull():
            raise OSError("there's no sound output device")
        # ask for the sound card's own rate and channels, as floats
        fmt = self.dev.preferredFormat()
        if fmt.sampleRate() <= 0 or fmt.channelCount() <= 0:
            fmt = QAudioFormat()
            fmt.setSampleRate(48000)
            fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Float)
        self.fmt = fmt
        self.kind = "f"
        self.gain = 1.0
        self.received = False        # sound arrived from the player
        self.active = False          # over 100 %: play it (the player's own output is muted)
        self.wrote = 0               # bytes the sink took since it was last made active
        self.failed = ""             # why the sink couldn't open
        self.sink = None
        self.io = None
        self._pending = b""
        self.out = QAudioBufferOutput(fmt, parent)
        self.out.audioBufferReceived.connect(self._buffer, Qt.QueuedConnection)

    def _open(self, fmt):
        """The sink, for the format the sound comes in. "" when it's playing, else why not."""
        kind = self.KINDS.get(fmt.sampleFormat())
        if kind is None:
            return "the sound comes as %s samples" % getattr(fmt.sampleFormat(), "name", "?")
        desc = "%d Hz, %d channels, %s" % (fmt.sampleRate(), fmt.channelCount(),
                                           getattr(fmt.sampleFormat(), "name", "?"))
        if not self.dev.isFormatSupported(fmt):
            return "the sound card won't play %s" % desc
        self.fmt, self.kind = QAudioFormat(fmt), kind
        self.sink = QAudioSink(self.dev, self.fmt, self)
        self.sink.setBufferSize(self.fmt.bytesForDuration(400000))   # 0.4 s
        self.io = self.sink.start()
        # (an idle sink says "underrun" until the first sound arrives: that's fine)
        # (compared by name: PySide6 6.8+ returns QtAudio.Error, which doesn't equal the old
        # QAudio.NoError, so a comparison failed on every working sound card)
        if self.io is None or getattr(self.sink.error(), "name", "") not in ("NoError",
                                                                              "UnderrunError"):
            err = getattr(self.sink.error(), "name", self.sink.error())
            self.sink.stop()
            self.io = None
            return "the sound card wouldn't open %s (%s)" % (desc, err)
        return ""

    @staticmethod
    def amplify(data, gain, kind="f"):
        from array import array
        a = array(kind)
        a.frombytes(bytes(data))
        if gain != 1.0:
            if kind == "f":
                a = array("f", [1.0 if v > 1.0 else -1.0 if v < -1.0 else v
                                for v in (x * gain for x in a)])
            else:
                top = 32767 if kind == "h" else 2147483647
                low = -top - 1
                a = array(kind, [top if v > top else low if v < low else int(v)
                                 for v in (x * gain for x in a)])
        return a.tobytes()

    def _buffer(self, buf):
        if self.failed:
            return
        self.received = True
        if not self.active:
            self._pending = b""
            return
        if self.sink is None:
            self.failed = self._open(buf.format())
            if self.failed:
                return
        if self.io is None:
            return
        try:
            data = self._pending + self.amplify(buf.constData(), self.gain, self.kind)
            n = self.io.write(data)
            n = len(data) if n is None or n < 0 else n
            self.wrote += n
            # what didn't fit waits for the next buffer (at most a second of it)
            self._pending = data[n:][-self.fmt.bytesForDuration(1000000):]
        except Exception:
            pass

    def problem(self):
        """Why no boosted sound is playing ("" while it is)."""
        if self.failed:
            return self.failed
        if not self.received:
            return "the player isn't passing the sound on"
        if not self.wrote:
            return "the sound card took none of it (%s)" % (
                getattr(self.sink.error(), "name", "?") if self.sink is not None else "-")
        return ""

    def stop(self):
        try:
            self.out.audioBufferReceived.disconnect(self._buffer)
        except Exception:
            pass
        self.io = None
        if self.sink is not None:
            self.sink.stop()
            self.sink.deleteLater()
        self.out.deleteLater()

FITS = ("height", "fit", "width")          # how a picture/video fills the window
RATES = (0.5, 0.67, 0.75, 1.0, 1.25, 1.5, 2.0)   # playback speeds for - and +


def _settings():
    return features._store()


def setting(key, default, settings=None):
    """A quick look preference ("quicklook/<key>") as the type of `default`."""
    v = (settings or _settings()).value("quicklook/" + key, default)
    if isinstance(default, bool):
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")
    if isinstance(default, int):
        try:
            return int(v)
        except (TypeError, ValueError):
            return default
    return v


def clock(ms):
    """1:05 or 1:02:05 from milliseconds."""
    s = max(0, int(ms // 1000))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else \
        "%d:%02d" % (s // 60, s % 60)


def skip_seconds(settings=None):
    """Seconds a double tap of ← / → jumps in a video or song (0: off)."""
    return max(0, min(600, setting("skip_seconds", 10, settings)))


SPACE_MODES = ("close", "pause", "pause_double")


def space_mode(settings=None):
    """Space while a video or song plays: "close" (Space closes), "pause" (Space pauses
    and resumes, a double Space closes) or "pause_double" (Space closes, a double Space
    pauses and resumes)."""
    m = setting("space_media", "pause", settings)
    return m if m in SPACE_MODES else "pause"


def arrow_mode(settings=None):
    """← / → in a video or song: "tap" (one tap = next file, double tap = skip) or "mpv"
    (← / → skip, ↑ / ↓ skip a minute, Page Up / Page Down change files)."""
    m = setting("media_arrows", "tap", settings)
    return m if m in ("tap", "mpv") else "tap"


class SeekBar(QSlider):
    """The time bar under a video: a click jumps right there (Qt's slider only moved one
    tiny "page" per click), dragging seeks a few times a second instead of on every pixel
    (each seek makes the player decode from the nearest key frame again, which was the
    glitching), and letting go seeks to the exact spot."""

    def __init__(self, on_seek, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.on_seek = on_seek
        self._last = 0.0
        self.setRange(0, 0)
        self.setPageStep(10000)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.timeout.connect(lambda: self.on_seek(self.value()))
        self.sliderMoved.connect(self._moved)
        self.setMinimumHeight(22)
        self._style()
        self.sliderReleased.connect(lambda: (self._pending.stop(), self.on_seek(self.value())))

    def _style(self):
        """A dot that stands out on dark and light themes: the accent colour with a ring in
        the text colour (white on dark, near-black on light), on a visible track."""
        pal = self.palette()
        text = pal.color(pal.ColorRole.WindowText)
        dark = text.lightness() > 128
        acc = pal.color(pal.ColorRole.Highlight)
        track = "rgba(255,255,255,70)" if dark else "rgba(0,0,0,55)"
        ring = "#ffffff" if dark else "#1a1a1a"
        css = ("QSlider::groove:horizontal{height:6px;border-radius:3px;background:%s;}"
               "QSlider::sub-page:horizontal{height:6px;border-radius:3px;background:%s;}"
               "QSlider::handle:horizontal{width:12px;height:12px;margin:-5px 0;"
               "border-radius:8px;background:%s;border:2px solid %s;}"
               % (track, acc.name(), acc.name(), ring))
        if css != self.styleSheet():
            self.setStyleSheet(css)

    def changeEvent(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.PaletteChange:
            self._style()
        super().changeEvent(e)

    def _value_at(self, x):
        from PySide6.QtWidgets import QStyle, QStyleOptionSlider
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        span = max(1, groove.width() - handle.width())
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                              int(x - groove.x() - handle.width() / 2), span)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.maximum() > 0:
            from PySide6.QtWidgets import QStyle, QStyleOptionSlider
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
            if not handle.contains(e.position().toPoint()):
                self.setValue(self._value_at(e.position().x()))
                self.on_seek(self.value())
                # keep the button down on the handle, so the same press can drag on
        super().mousePressEvent(e)

    def _moved(self, value):
        now = time.monotonic()
        if now - self._last >= 0.15:
            self._last = now
            self.on_seek(value)
        else:
            self._pending.start(150)


def media_kind(path):
    """'picture', 'video', 'audio' or '' (anything else) from the file name."""
    name = os.path.basename(path or "")
    if thumbs.is_picture(name):
        return "picture"
    if thumbs.is_video(name):
        return "video"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return "audio" if ext in AUDIO_EXTS else ""


def skips(kind, settings=None):
    """Kinds the arrow keys step over, starting from a file of this kind: from a picture,
    videos and music (quicklook/skip_from_picture); from a video, pictures and music
    (quicklook/skip_from_video). Other files are never skipped."""
    if kind == "picture" and setting("skip_from_picture", True, settings):
        return {"video", "audio"}
    if kind == "video" and setting("skip_from_video", True, settings):
        return {"picture", "audio"}
    return set()


def fit_mode(kind, settings=None):
    """'height', 'fit' or 'width' for 'picture' or 'video'."""
    v = setting("fit_" + kind, "height" if kind == "picture" else "fit", settings)
    return v if v in FITS else ("height" if kind == "picture" else "fit")


_ding = None


def ding(volume=1.0):
    """A short chime when the arrows wrap around the folder (written once to the cache)."""
    global _ding
    try:
        from PySide6.QtMultimedia import QSoundEffect
    except ImportError:
        QApplication.beep()
        return
    if _ding is None:
        from PySide6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or \
            os.path.expanduser("~/.cache/caracal")
        path = os.path.join(base, "ding.wav")
        if not os.path.exists(path):
            try:
                os.makedirs(base, exist_ok=True)
                _write_ding(path)
            except OSError:
                QApplication.beep()
                return
        _ding = QSoundEffect(QApplication.instance())
        _ding.setSource(QUrl.fromLocalFile(path))
    _ding.setVolume(max(0.05, min(1.0, volume)) * 0.6)
    _ding.play()


def _write_ding(path):
    import math
    import struct
    import wave
    rate, secs = 44100, 0.45
    frames = bytearray()
    for i in range(int(rate * secs)):
        t = i / rate
        env = math.exp(-t * 9) * min(1.0, t * 400)
        v = env * (0.6 * math.sin(2 * math.pi * 1318.5 * t) + 0.3 * math.sin(2 * math.pi * 2637 * t))
        frames += struct.pack("<h", int(max(-1, min(1, v)) * 30000))
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    os.replace(tmp, path)


class ZoomView(QWidget):
    """Draws a picture or video frame filling the view (by height, whole or by width);
    Ctrl+scroll zooms around the pointer, dragging pans once it's bigger than the view.
    A plain scroll goes to on_wheel (volume for videos) or pans a zoomed picture."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMouseTracking(True)
        self.img = None
        self.fit = "height"
        self.zoom = 1.0          # on top of the fit
        self.pan = QPointF(0, 0)  # from centred
        self.on_wheel = None
        self.on_double = None    # double-click when not zoomed (quick look: full screen)
        self._drag = None

    def set_image(self, img, fit=None, keep=False):
        self.img = img
        if fit:
            self.fit = fit
        if not keep:
            self.zoom, self.pan = 1.0, QPointF(0, 0)
        self._clamp()
        self.update()

    def clear(self):
        self.img = None
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()

    def reset(self):
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()

    def _scale(self):
        iw, ih = max(1, self.img.width()), max(1, self.img.height())
        vw, vh = max(1, self.width()), max(1, self.height())
        base = vh / ih if self.fit == "height" else vw / iw if self.fit == "width" else \
            min(vw / iw, vh / ih)
        return base * self.zoom

    def _rect(self):
        sc = self._scale()
        w, h = self.img.width() * sc, self.img.height() * sc
        return QRectF((self.width() - w) / 2 + self.pan.x(),
                      (self.height() - h) / 2 + self.pan.y(), w, h)

    def _clamp(self):
        if self.img is None:
            return
        sc = self._scale()
        mx = max(0.0, (self.img.width() * sc - self.width()) / 2)
        my = max(0.0, (self.img.height() * sc - self.height()) / 2)
        self.pan = QPointF(max(-mx, min(mx, self.pan.x())), max(-my, min(my, self.pan.y())))

    def zoom_by(self, factor, at=None):
        if self.img is None:
            return
        at = QPointF(self.width() / 2, self.height() / 2) if at is None else QPointF(at)
        r = self._rect()
        sc = self._scale()
        pt = (at - r.topLeft()) / sc                # image point under the pointer
        self.zoom = max(0.1, min(40.0, self.zoom * factor))
        sc2 = self._scale()
        w, h = self.img.width() * sc2, self.img.height() * sc2
        left = at - pt * sc2
        self.pan = QPointF(left.x() - (self.width() - w) / 2, left.y() - (self.height() - h) / 2)
        self._clamp()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0))
        if self.img is not None and not self.img.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(self._rect(), self.img)
        p.end()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._clamp()

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if e.modifiers() & Qt.ControlModifier:
            if steps:
                self.zoom_by(1.15 ** steps, e.position())
            e.accept()
            return
        if self.on_wheel is not None and self.on_wheel(steps):
            e.accept()
            return
        if self.img is not None:                    # pan a zoomed picture
            d = e.angleDelta()
            self.pan += QPointF(d.x(), d.y()) / 2
            self._clamp()
            self.update()
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.img is not None:
            self._drag = (e.position(), QPointF(self.pan))
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            start, pan = self._drag
            self.pan = pan + (e.position() - start)
            self._clamp()
            self.update()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.unsetCursor()
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.on_double is not None and abs(self.zoom - 1.0) < 1e-6 and self.pan.isNull():
            self.on_double()
            return
        self.reset()


def step_view(view, n, selected, tries=4, wrap=False):
    """Press Down/Up (Right/Left in icon views) in view n times' worth and return the
    selected path; group headers are skipped. None at the ends, unless wrap: then it goes
    round to the first (or last) item."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QListView
    icons = isinstance(view, QListView) and view.viewMode() == QListView.IconMode
    key = (Qt.Key_Right if n > 0 else Qt.Key_Left) if icons else \
        (Qt.Key_Down if n > 0 else Qt.Key_Up)
    before = view.currentIndex()
    if wrap:
        QApplication.sendEvent(view, QKeyEvent(QEvent.KeyPress, Qt.Key_Home if n > 0
                                               else Qt.Key_End, Qt.NoModifier))
        if view.currentIndex() == before:
            return None
        before = view.currentIndex()
        paths = selected()
        if len(paths) == 1:
            return paths[0]
    for _ in range(tries):
        QApplication.sendEvent(view, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
        if view.currentIndex() == before:
            return None                     # at the end
        before = view.currentIndex()
        paths = selected()
        if len(paths) == 1:
            return paths[0]
    return None


class QuickLook(QDialog):
    def __init__(self, parent, step, video_modes=("thumb", "thumb"), independent=False):
        """step(n, wrap=False) -> path of the file n places from the current one (moving the
        selection there), or None at the ends (wrap: go round to the other end).
        independent: a window of its own (from Explorer) — the Explorer it came from and
        other windows can be brought in front of it and used while it plays; the owner's
        keyboard shortcuts (Ctrl+N…) still work from it. Not from a modal dialog."""
        super().__init__(None if independent else parent)
        self.owner = parent
        if independent:
            self.setWindowFlag(Qt.Window, True)
        self.setObjectName("QuickLook")
        self.step = step
        self.video_modes = video_modes
        self.path = None
        self._gen = 0
        self._img = None
        self._player = None
        self._audio = None
        self.is_dir = None           # path -> True for a folder (the arrows step over them)
        self._browse = ""            # what the arrows are browsing: "picture", "video" or ""
        self._volume = None          # this session's volume (starts at the Preferences one)
        self._resume = None          # (path, ms): where the last video stopped
        self._last_space = 0.0       # for a double Space (Preferences: Space in a video)
        self._space_timer = QTimer(self)
        self._space_timer.setSingleShot(True)
        self._space_timer.timeout.connect(lambda: self.close())
        self._playing_path = None
        self.on_delete = None        # (path, permanent) -> None: Delete / Shift+Delete
        self._rate = 1.0
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 6)
        v.setSpacing(4)
        self.stack = QStackedWidget()
        self.image = ZoomView()
        self.image.on_wheel = self._wheel
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(QFont("monospace"))
        self.info = QLabel()
        self.info.setAlignment(Qt.AlignCenter)
        self.info.setWordWrap(True)
        self.rich = QTextBrowser()
        self.rich.setOpenExternalLinks(True)
        self._hl = None
        for w in (self.image, self.text, self.info, self.rich):
            self.stack.addWidget(w)
        v.addWidget(self.stack, 1)
        self.osd = QLabel(self.stack)            # "Volume 60%", "Speed 0.75×"
        self.osd.setStyleSheet("background: rgba(0,0,0,170); color: white; padding: 6px 12px;"
                               " border-radius: 6px; font-size: 14pt;")
        self.osd.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.osd.hide()
        self._osd_timer = QTimer(self)
        self._osd_timer.setSingleShot(True)
        self._osd_timer.timeout.connect(self.osd.hide)
        self.seek = SeekBar(self._seek_to)
        self.seek.hide()
        v.addWidget(self.seek)
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        self.seek.setContentsMargins(8, 0, 8, 0)
        self.caption = QLabel()
        self.caption.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.caption, 1)
        self.time_lbl = QLabel()
        self.time_lbl.hide()
        row.addWidget(self.time_lbl)
        self.speed_lbl = QLabel()
        self.speed_lbl.hide()
        row.addWidget(self.speed_lbl)
        self._tap_dir = 0
        self._tap_streak = False
        self._tap_timer = QTimer(self)
        self._tap_timer.setSingleShot(True)
        self._tap_timer.timeout.connect(self._tap_done)
        self.play_btn = QPushButton("Pause")
        self.play_btn.clicked.connect(self._toggle_play)
        self.play_btn.hide()
        row.addWidget(self.play_btn)
        self.full_btn = QPushButton("Full screen")
        self.full_btn.setToolTip("Full screen (F11 or F; Esc or a double-click goes back)")
        self.full_btn.clicked.connect(self.toggle_full_screen)
        row.addWidget(self.full_btn)
        self.open_btn = QPushButton(theme.get().icon("open"), "Open")
        self.open_btn.clicked.connect(self._open)
        row.addWidget(self.open_btn)
        v.addLayout(row)
        # Space/Esc/arrows belong to quick look whatever has focus inside it (a text view
        # would page down on Space, a button would press itself).
        for w in (self.play_btn, self.full_btn, self.open_btn, self.seek):
            w.setFocusPolicy(Qt.NoFocus)
        for w in (self.image, self.text, self.text.viewport(), self.info, self.rich,
                  self.rich.viewport(), self.caption):
            w.installEventFilter(self)
        self.info.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        scr = (parent.screen() if parent is not None else QApplication.primaryScreen())
        g = scr.availableGeometry() if scr else None
        self.resize(QSize(int(g.width() * 0.6), int(g.height() * 0.7)) if g else QSize(900, 650))
        # a normal window: maximize and minimize buttons, on Windows and Linux desktops
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint |
                            Qt.WindowMinimizeButtonHint)
        self.setSizeGripEnabled(True)
        self.image.on_double = self.toggle_full_screen

    # -- showing ------------------------------------------------------------------------

    def show_path(self, path):
        self._stop_media()
        self.path = path
        self._gen += 1
        gen = self._gen
        name = pth.name(path) or path
        self.setWindowTitle(name)
        self.caption.setText(name)
        self.info.setText("Loading…")
        self.stack.setCurrentWidget(self.info)
        edge = max(self.width(), self.height(), 800)
        upscale = True
        if not thumbs.is_video(path):
            # pictures: enough pixels to zoom into, but small ones aren't blown up when read
            edge, upscale = 6000, False
        from caracal.explorer.widgets import _preview_info
        run_async(self, lambda: _preview_info([path], edge, self.video_modes, upscale=upscale),
                  lambda res, err: self._loaded(gen, res, err), busy=False)
        if not self.isVisible():
            self._volume = max(0, min(100, setting("volume", 100)))
            self._rate = 1.0
            self._browse = ""
            self.show_as_wanted(path, opening=True)
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def _loaded(self, gen, res, err):
        if gen != self._gen:
            return
        if err or not res:
            self.info.setText("Can't preview this file.\n%s" % (err or ""))
            return
        if res.get("error"):
            self.info.setText(res["error"])
            return
        bits = []
        if not res.get("is_dir"):
            bits.append(format_size(res.get("size", 0)))
        if res.get("mtime"):
            bits.append(time.strftime("%Y-%m-%d %H:%M", time.localtime(res["mtime"])))
        vid = res.get("video") or {}
        if vid.get("length") or vid.get("duration"):
            secs = int(vid.get("length") or vid["duration"])
            bits.append("%d:%02d" % (secs // 60, secs % 60))
        self.caption.setText("%s   —   %s" % (os.path.basename(self.path), "  ·  ".join(bits)))
        ext = self.path.rsplit(".", 1)[-1].lower() if "." in self.path else ""
        if ext in AUDIO_EXTS and MEDIA and not res.get("is_dir") and features.on("features/ql_audio"):
            self._play(self.path, audio_only=True)
            meta = res.get("video") or {}
            lines = [meta.get("title") or os.path.basename(self.path)]
            lines += [meta[k] for k in ("artist", "album") if meta.get(k)]
            self.info.setText("♪\n\n" + "\n".join(str(x) for x in lines))
            self.stack.setCurrentWidget(self.info)
            return
        if thumbs.is_video(self.path) and MEDIA and not res.get("is_dir"):
            self._play(self.path)
            if res.get("image") is not None:
                self._img = res["image"]
                self._fit()
            return
        if res.get("image") is not None:
            self._img = res["image"]
            self.stack.setCurrentWidget(self.image)
            self._fit()
        elif res.get("text") is not None:
            from caracal.explorer import codeview
            rich = features.on("features/ql_rich")
            lang = codeview.language(os.path.basename(self.path))
            if self._hl is not None:
                self._hl.setDocument(None)
                self._hl = None
            if rich and lang in codeview.MARKDOWN_EXTS:
                self.rich.setSearchPaths([os.path.dirname(self.path)])
                self.rich.setMarkdown(res["text"])
                self.stack.setCurrentWidget(self.rich)
                return
            self.text.setPlainText(res["text"])
            if rich and lang in codeview.CODE_EXTS:
                dark = self.palette().window().color().lightness() < 128
                self._hl = codeview.Highlighter(self.text.document(), lang, dark)
            self.stack.setCurrentWidget(self.text)
        else:
            icon = theme.file_info_icon(self.path) if not res.get("is_dir") else \
                theme.get().icon("folder")
            self.info.setPixmap(icon.pixmap(128, 128))
            self.stack.setCurrentWidget(self.info)

    def _fit(self):
        if self._img is None:
            return
        kind = "video" if self._player is not None else "picture"
        self.image.set_image(self._img, fit_mode(kind))
        self.stack.setCurrentWidget(self.image)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_osd()

    # -- video ----------------------------------------------------------------------------

    def _play(self, path, audio_only=False):
        start = 0
        if self._resume and self._resume[0] == path:
            start = self._resume[1]          # Space closed it by accident: carry on there
        self._resume = None                  # one spot only, for the last video played
        self._playing_path = path
        videoframes.prepare()
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        if self._volume is None:
            self._volume = max(0, min(100, setting("volume", 100)))
        self._player.setAudioOutput(self._audio)
        self._booster = None
        if BOOST and not _boost_failed:
            # Wired up before playing: switching the player over to it mid-play left it
            # passing on no sound at all (muted on Windows, stuck at 100 % from 11.1 on).
            # It only plays while the volume is over 100 %.
            try:
                self._booster = Booster(self)
                self._player.setAudioBufferOutput(self._booster.out)
            except Exception as exc:  # noqa: BLE001
                self._booster = None
                self._boost_fail(str(exc), note=False)
        self._apply_volume()
        self._player.setPlaybackRate(self._rate)
        self._show_rate()
        self._first_frame = True
        if not audio_only:
            self._sink = QVideoSink(self)
            self._sink.videoFrameChanged.connect(self._frame)
            self._player.setVideoOutput(self._sink)
            self._player.setLoops(QMediaPlayer.Infinite)
        self._player.durationChanged.connect(lambda d: self.seek.setRange(0, max(0, d)))
        self._player.positionChanged.connect(self._position)
        self.seek.show()
        self.time_lbl.setText("")
        self.time_lbl.show()
        self._player.setSource(QUrl.fromLocalFile(path))
        if start > 0:
            pl = self._player

            done = []

            def seek_once(*_a, pl=pl):
                d = pl.duration()
                if done or d <= 0 or self._player is not pl or not pl.isSeekable():
                    return
                done.append(1)
                if start < d - 1000:
                    pl.setPosition(int(start))
                    # some backends drop a seek made while still opening: check, try again

                    def again(pl=pl):
                        if self._player is pl and pl.position() < start - 3000:
                            pl.setPosition(int(start))
                    QTimer.singleShot(400, again)
            pl.durationChanged.connect(seek_once)
            pl.seekableChanged.connect(seek_once)
            pl.mediaStatusChanged.connect(seek_once)
        self._player.play()
        self.play_btn.setText("Pause")
        self.play_btn.show()
        if not audio_only:
            self.image.clear()
            self.stack.setCurrentWidget(self.image)

    def _position(self, pos):
        if self._holding:
            return
        if not self.seek.isSliderDown():
            self.seek.setValue(pos)
        if self._player is not None:
            self.time_lbl.setText("%s / %s" % (clock(pos), clock(self._player.duration())))

    def _seek_to(self, ms):
        if self._player is not None:
            self._player.setPosition(int(ms))

    def _skip(self, direction, secs=None):
        """Double tap of ← / → (or one tap, like mpv): jump skip_seconds() back or forward
        in the video or song."""
        if self._player is None:
            return
        secs = secs or skip_seconds() or 10
        dur = self._player.duration()
        pos = self._player.position() + direction * secs * 1000
        pos = max(0, min(pos, dur - 500 if dur > 1000 else pos))
        self._player.setPosition(int(pos))
        self._note("%s%d s   %s" % ("+" if direction > 0 else "−", secs, clock(pos)))

    def _arrow(self, direction, auto_repeat):
        """← / → with a video or song: one tap = next/previous file (after a short wait),
        two quick taps = skip back/forward, and each further quick tap skips again.
        Held down: scrubs, faster the longer it's held; the dot on the time bar follows
        and the video jumps there a few times a second, exactly where you let go."""
        if auto_repeat:
            self._hold(direction)
            return
        if self._tap_timer.isActive() and self._tap_dir == direction:
            self._tap_timer.stop()
            self._skip(direction)
            self._tap_streak = True
            self._tap_timer.start(self._tap_wait())
            return
        self._tap_dir = direction
        self._tap_streak = False
        self._tap_timer.start(self._tap_wait())

    def _hold(self, direction):
        if self._player is None:
            return
        self._tap_timer.stop()
        self._tap_dir = 0
        now = time.monotonic()
        if not self._holding:
            self._holding = True
            self._hold_start = now
            self._hold_pos = self._player.position()
            self._hold_last = now
        held = now - self._hold_start
        # seconds of video per second held: 10 s/s, then 30, then 60 after 3 s
        rate = 10 if held < 1.5 else 30 if held < 3 else 60
        dt = min(0.2, now - self._hold_last) or 0.03
        self._hold_last = now
        dur = self._player.duration()
        pos = self._hold_pos + direction * rate * dt * 1000
        self._hold_pos = max(0, min(pos, dur - 500 if dur > 1000 else pos))
        self.seek.setValue(int(self._hold_pos))
        self.seek._moved(int(self._hold_pos))
        self.time_lbl.setText("%s / %s" % (clock(self._hold_pos), clock(dur)))
        self._note("%s %s" % ("»" if direction > 0 else "«", clock(self._hold_pos)))

    def keyReleaseEvent(self, e):
        if e.key() in (Qt.Key_Left, Qt.Key_Right) and not e.isAutoRepeat() and self._holding:
            self._holding = False
            self.seek._pending.stop()
            self._seek_to(self._hold_pos)
            return
        super().keyReleaseEvent(e)

    _holding = False
    _hold_pos = 0

    @staticmethod
    def _tap_wait():
        return max(200, min(400, QApplication.doubleClickInterval()))

    def _tap_done(self):
        if not self._tap_streak and self._tap_dir:
            self.go(self._tap_dir)
        self._tap_streak = False
        self._tap_dir = 0

    def _frame(self, frame):
        img = videoframes.image(frame)
        if img is None:
            return
        # the first frame sets the fit; later ones keep the zoom and pan
        self.image.set_image(img, fit_mode("video"), keep=not self._first_frame)
        self._first_frame = False

    # -- volume, speed, on-screen notes -------------------------------------------------

    def _wheel(self, steps):
        """Plain scroll over a video (or the audio panel): volume. True when used."""
        if self._player is None or not steps:
            return False
        # Preferences: % per wheel notch (default 1). Touchpads send fractions of a notch:
        # they add up instead of being rounded away.
        step = max(1, min(20, setting("volume_step", 1)))
        self._vol_acc = getattr(self, "_vol_acc", 0.0) + step * steps
        whole = int(self._vol_acc)
        if not whole:
            return True
        self._vol_acc -= whole
        self._volume = max(0, min(100 if _boost_failed else MAX_VOLUME,
                                  (self._volume or 0) + whole))
        self._apply_volume()
        if _boost_failed and self._volume >= 100 and boost_problem:
            self._note("Volume 100%% (can't go higher: %s)" % boost_problem, 6000)
        else:
            self._note("Volume %d%%" % self._volume)
        return True

    def _apply_volume(self):
        """Up to 100 %: the player's own audio output. Over: the Booster plays the sound
        turned up, and the player's own output is muted (it keeps the video in time)."""
        if self._player is None or self._audio is None:
            return
        v = self._volume or 0
        b = self._booster
        if v > 100 and b is not None and not _boost_failed:
            if not b.active:
                b.active, b.wrote = True, 0
                QTimer.singleShot(1500, lambda b=b: self._check_boost(b))
            b.gain = v / 100.0
            self._audio.setMuted(True)
            return
        if v > 100:
            self._volume = v = 100
        if b is not None and b.active:
            b.active = False
        self._audio.setMuted(False)
        self._audio.setVolume(min(100, v) / 100.0)

    def _check_boost(self, b):
        """Over 100 % sends the sound through Booster. If none has arrived after a moment
        of playing (a media backend without that support, as on some Windows setups), go
        back to the normal output at 100 % rather than stay silent."""
        if self._booster is not b or self._player is None or not b.active:
            return
        if self._player.playbackState() != QMediaPlayer.PlayingState:
            QTimer.singleShot(1500, lambda b=b: self._check_boost(b))
            return
        why = b.problem()
        if not why:
            return
        self._volume = 100
        self._boost_fail(why)
        self._apply_volume()

    def _boost_fail(self, why, note=True):
        """Past 100 % can't work on this computer: stay at 100 % for this run of Caracal and
        say why (on screen and in the log)."""
        global _boost_failed, boost_problem
        _boost_failed, boost_problem = True, why
        import logging
        logging.getLogger("caracal").warning("volume over 100%%: %s", why)
        if note:
            self._note("Volume 100%% (can't go higher: %s)" % why, 6000)

    def _change_rate(self, d):
        if self._player is None:
            return
        i = min(range(len(RATES)), key=lambda k: abs(RATES[k] - self._rate))
        self._rate = RATES[max(0, min(len(RATES) - 1, i + d))]
        self._player.setPlaybackRate(self._rate)
        self._show_rate()
        self._note("Speed %s×" % ("%g" % self._rate))

    def _show_rate(self):
        self.speed_lbl.setText("%g×" % self._rate)
        self.speed_lbl.setVisible(self._rate != 1.0)

    def _note(self, text, ms=1200):
        self.osd.setText(text)
        self.osd.adjustSize()
        self._place_osd()
        self.osd.show()
        self.osd.raise_()
        self._osd_timer.start(ms)

    def _place_osd(self):
        if hasattr(self, "osd"):
            self.osd.move((self.stack.width() - self.osd.width()) // 2, 16)

    def _toggle_play(self):
        if self._player is None:
            return
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
            self.play_btn.setText("Play")
        else:
            self._player.play()
            self.play_btn.setText("Pause")

    def _stop_media(self):
        self._img = None
        self.image.clear()
        self.info.setPixmap(QPixmap())
        self.play_btn.hide()
        self.speed_lbl.hide()
        self.seek.hide()
        self.seek.setRange(0, 0)
        self.time_lbl.hide()
        self._tap_timer.stop()
        self._tap_dir = 0
        self._holding = False
        if self._player is not None:
            pos, dur = self._player.position(), self._player.duration()
            if self._playing_path and pos > 1000 and (dur <= 0 or pos < dur - 2000):
                self._resume = (self._playing_path, pos)
            self._playing_path = None
            self._player.stop()
            if getattr(self, "_booster", None) is not None:
                self._player.setAudioBufferOutput(None)
                self._booster.stop()
            self._player.deleteLater()
            self._player = None
        self._booster = None
        self._audio = None

    # -- keys -----------------------------------------------------------------------------

    def _open(self):
        from PySide6.QtGui import QDesktopServices
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        t = e.type()
        if t == QEvent.Wheel and obj is self.info and not e.modifiers() & Qt.ControlModifier:
            if self._wheel(e.angleDelta().y() / 120.0):
                return True
        if t == QEvent.KeyRelease and e.key() in (Qt.Key_Left, Qt.Key_Right) and self._holding:
            self.keyReleaseEvent(e)
            return True
        if t in (QEvent.KeyPress, QEvent.ShortcutOverride) and self._ours(obj, e):
            if t == QEvent.ShortcutOverride:
                e.accept()
            else:
                self.keyPressEvent(e)
            return True
        return super().eventFilter(obj, e)

    @staticmethod
    def open_mode(path, settings=None):
        """Preferences → how quick look opens for this kind of file: "window", "max",
        "full" or "last" (as it was when it last closed)."""
        kind = media_kind(path)
        kind = kind if kind in ("picture", "video") else "other"
        old = "full" if kind != "other" and (setting("start_full_" + kind, False, settings)
                                             or setting("start_full", False, settings)) \
            else "window"                                   # 10.0 / 10.1 check boxes
        mode = setting("open_" + kind, old, settings)
        if mode == "last":
            mode = setting("last_state", "window", settings)
        return mode if mode in ("window", "max", "full") else "window"

    def show_as_wanted(self, path, opening=False):
        """Show quick look as Preferences say for this file. Already open (behind the
        Explorer): only Maximized / Full screen are applied, a plain window stays as is."""
        mode = self.open_mode(path)
        if mode == "full":
            if not self.isFullScreen():
                self._was_max = self.isMaximized()
                self.showFullScreen()
                self.full_btn.setText("Exit full screen")
        elif mode == "max":
            if self.isFullScreen():
                self.toggle_full_screen()
            self.showMaximized()
        elif opening:
            self.showNormal()

    def start_at(self, path, ms):
        """The next time this video plays, start at ms (from the hover preview)."""
        self._resume = (path, int(ms)) if ms > 0 else None

    def _delete(self, permanent):
        """Delete in quick look: to the Trash (or Recycle Bin), or permanently with
        Shift+Delete or the setting; then on to the next file (or the one before)."""
        mode = setting("delete", "trash")
        if mode == "off" or self.on_delete is None or not self.path:
            return
        permanent = permanent or mode == "delete"
        old = self.path
        if permanent and setting("confirm_permanent", True):
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Delete", "Permanently delete “%s”?\n\nThis can't "
                                    "be undone." % os.path.basename(old)) != QMessageBox.Yes:
                return
        self._stop_media()
        self._resume = None
        self.go(1)
        if self.path == old:
            self.go(-1)
        self.on_delete(old, permanent)
        if self.path == old:
            self.close()

    def toggle_full_screen(self):
        """F11 / F / double-click / the Full screen button; Esc leaves it first."""
        if self.isFullScreen():
            self.showMaximized() if self._was_max else self.showNormal()
            self.full_btn.setText("Full screen")
        else:
            self._was_max = self.isMaximized()
            self.showFullScreen()
            self.full_btn.setText("Exit full screen")
        self.raise_()
        self.activateWindow()
        self.setFocus()
        QTimer.singleShot(50, self._fit)

    _was_max = False

    def _ours(self, obj, e):
        """Keys quick look handles whatever has focus inside it."""
        k, mods = e.key(), e.modifiers() & ~(Qt.KeypadModifier | Qt.ShiftModifier)
        if k in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus, Qt.Key_Underscore, Qt.Key_0):
            if mods == Qt.ControlModifier:
                return self.stack.currentWidget() is self.image
            return not mods and self._player is not None and k != Qt.Key_0
        if k == Qt.Key_Delete and not mods:           # Shift+Delete too
            return True
        if e.modifiers() & ~Qt.KeypadModifier:
            return False
        text_view = obj in (self.text, self.text.viewport(), self.rich, self.rich.viewport())
        if k in (Qt.Key_F11, Qt.Key_Delete):
            return True
        if k in (Qt.Key_PageUp, Qt.Key_PageDown) and self._player is not None:
            return True
        return k in (Qt.Key_Space, Qt.Key_Escape, Qt.Key_Left, Qt.Key_Right, Qt.Key_Return,
                     Qt.Key_Enter) + (() if text_view else (Qt.Key_Up, Qt.Key_Down, Qt.Key_F))

    def go(self, n, limit=20000):
        """Arrow keys: the next/previous file, round to the other end at the last one.
        From a picture, videos and music are stepped over (and from a video, pictures and
        music) when those settings are on; with nothing else of the kind, nothing changes."""
        # Browsing pictures stays browsing pictures past documents and folders: the skip
        # used to look only at the file being left, so after a PDF or a folder the next
        # video played even with "skip videos and music" on.
        here = media_kind(self.path)
        if here in ("picture", "video"):
            self._browse = here
        skip = skips(here if here in ("picture", "video") else self._browse)
        wrapped = False
        moved = 0
        nxt = None
        for _ in range(limit):
            nxt = self.step(n)
            if nxt is None and setting("wrap", True) and not wrapped:
                try:
                    nxt = self.step(n, wrap=True)
                except TypeError:              # a caller without wrap support
                    nxt = None
                wrapped = nxt is not None
            if nxt is None:
                break
            moved += 1
            if nxt == self.path:               # all the way round: nothing else to show
                nxt = None
                break
            if self._folder(nxt):                # nothing to preview: step over folders
                continue
            if media_kind(nxt) not in skip:
                break
        else:
            nxt = None
        if nxt is None:
            if not wrapped:                    # put the selection back on this file
                for _ in range(moved):
                    self.step(-n)
            return
        if wrapped and setting("ding", True):
            ding((self._volume if self._volume is not None else 100) / 100.0)
        self.show_path(nxt)

    def _folder(self, path):
        if self.is_dir is None:
            return False
        try:
            return bool(self.is_dir(path))
        except Exception:
            return False

    def keyPressEvent(self, e):
        k = e.key()
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if ctrl and k in (Qt.Key_Plus, Qt.Key_Equal):
            self.image.zoom_by(1.25)
        elif ctrl and k in (Qt.Key_Minus, Qt.Key_Underscore):
            self.image.zoom_by(0.8)
        elif ctrl and k == Qt.Key_0:
            self.image.reset()
        elif k in (Qt.Key_Plus, Qt.Key_Equal):
            self._change_rate(1)
        elif k in (Qt.Key_Minus, Qt.Key_Underscore):
            self._change_rate(-1)
        elif k == Qt.Key_Escape and self.isFullScreen():
            self.toggle_full_screen()
        elif k in (Qt.Key_F11, Qt.Key_F):
            self.toggle_full_screen()
        elif k == Qt.Key_Delete:
            self._delete(bool(e.modifiers() & Qt.ShiftModifier))
        elif k == Qt.Key_Space:
            if not e.isAutoRepeat():
                self.space()
        elif k == Qt.Key_Escape:
            self.close()
        elif self._player is not None and arrow_mode() == "mpv" and \
                k in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Up, Qt.Key_Down):
            d = 1 if k in (Qt.Key_Right, Qt.Key_Up) else -1
            if k in (Qt.Key_Up, Qt.Key_Down):
                if not e.isAutoRepeat():
                    self._skip(d, 60)
            elif e.isAutoRepeat():
                self._hold(d)
            else:
                self._skip(d)
        elif k in (Qt.Key_PageDown, Qt.Key_PageUp) and self._player is not None:
            if not e.isAutoRepeat():
                self.go(1 if k == Qt.Key_PageDown else -1)
        elif k in (Qt.Key_Right, Qt.Key_Left) and self._player is not None and skip_seconds():
            self._arrow(1 if k == Qt.Key_Right else -1, e.isAutoRepeat())
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Left, Qt.Key_Up):
            if not e.isAutoRepeat():         # holding an arrow doesn't race through files
                self.go(1 if k in (Qt.Key_Right, Qt.Key_Down) else -1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._open()
            self.close()
        elif k == Qt.Key_P and self._player is not None:
            self._toggle_play()
        elif not self._owner_shortcut(e):
            super().keyPressEvent(e)

    def space(self):
        """Space (here or in the window behind): close, or pause / resume a video or song,
        as Preferences → Space in a video or song says."""
        mode = space_mode()
        if self._player is None or mode == "close":
            self.close()
            return
        gap = max(150, QApplication.doubleClickInterval()) / 1000.0
        now = time.monotonic()
        if mode == "pause":                      # Space pauses, a double Space closes
            if now - self._last_space < gap:
                self._last_space = 0.0
                self.close()
            else:
                self._last_space = now
                self._toggle_play()
            return
        if self._space_timer.isActive():         # Space closes, a double Space pauses
            self._space_timer.stop()
            self._toggle_play()
        else:
            self._space_timer.start(int(gap * 1000))

    def _owner_shortcut(self, e):
        """A key quick look doesn't use: the owner window's action with that shortcut
        (Ctrl+N new window, Ctrl+T new tab…), when quick look is a window of its own."""
        if self.owner is None or self.parent() is not None:
            return False
        if not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        from PySide6.QtGui import QAction, QKeySequence
        seq = QKeySequence(e.keyCombination())
        for act in self.owner.findChildren(QAction):
            if act.isEnabled() and any(s.matches(seq) == QKeySequence.ExactMatch
                                       for s in act.shortcuts()):
                act.trigger()
                return True
        return False

    def closeEvent(self, e):
        if self.isVisible():                     # for "Same as last time"
            _settings().setValue("quicklook/last_state", "full" if self.isFullScreen() else
                                 "max" if self.isMaximized() else "window")
        if self.isFullScreen():                  # the next preview opens as a window again
            self.toggle_full_screen()
        self._space_timer.stop()
        self._last_space = 0.0
        self._stop_media()
        super().closeEvent(e)
