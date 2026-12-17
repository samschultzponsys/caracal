# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Quick look: Space on a file opens a large preview (picture, text, or the video playing
with sound); Space or Esc closes it, arrow keys step to the next/previous file. Reading
happens in a worker thread (widgets._preview_info), so a slow share can't freeze it."""

import os
import time

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSizePolicy, QSlider, QStackedWidget, QTextBrowser,
                               QVBoxLayout)

from caracal import paths as pth
from caracal import features
from caracal.background import run_async
from caracal.explorer import theme, thumbs
from caracal.model import format_size

AUDIO_EXTS = {"mp3", "flac", "ogg", "oga", "opus", "wav", "m4a", "aac", "wma", "aiff", "aif",
              "ape", "wv", "mka", "mid", "midi"}

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
    MEDIA = True
except ImportError:
    MEDIA = False


def step_view(view, n, selected, tries=4):
    """Press Down/Up (Right/Left in icon views) in view n times' worth and return the
    selected path; group headers are skipped. None at the ends."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QListView
    icons = isinstance(view, QListView) and view.viewMode() == QListView.IconMode
    key = (Qt.Key_Right if n > 0 else Qt.Key_Left) if icons else \
        (Qt.Key_Down if n > 0 else Qt.Key_Up)
    before = view.currentIndex()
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
    def __init__(self, parent, step, video_modes=("thumb", "thumb")):
        """step(n) -> path of the file n places from the current one (moving the selection
        there), or None at the ends."""
        super().__init__(parent)
        self.setObjectName("QuickLook")
        self.step = step
        self.video_modes = video_modes
        self.path = None
        self._gen = 0
        self._img = None
        self._player = None
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        self.stack = QStackedWidget()
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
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
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(lambda v: self._player and self._player.setPosition(v))
        self.seek.hide()
        v.addWidget(self.seek)
        row = QHBoxLayout()
        self.caption = QLabel()
        self.caption.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.caption, 1)
        self.play_btn = QPushButton("Pause")
        self.play_btn.clicked.connect(self._toggle_play)
        self.play_btn.hide()
        row.addWidget(self.play_btn)
        self.open_btn = QPushButton(theme.get().icon("open"), "Open")
        self.open_btn.clicked.connect(self._open)
        row.addWidget(self.open_btn)
        v.addLayout(row)
        # Space/Esc/arrows belong to quick look whatever has focus inside it (a text view
        # would page down on Space, a button would press itself).
        for w in (self.play_btn, self.open_btn, self.seek):
            w.setFocusPolicy(Qt.NoFocus)
        for w in (self.image, self.text, self.text.viewport(), self.info, self.rich,
                  self.rich.viewport(), self.caption):
            w.installEventFilter(self)
        self.setFocusPolicy(Qt.StrongFocus)
        scr = (parent.screen() if parent is not None else QApplication.primaryScreen())
        g = scr.availableGeometry() if scr else None
        self.resize(QSize(int(g.width() * 0.6), int(g.height() * 0.7)) if g else QSize(900, 650))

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
        from caracal.explorer.widgets import _preview_info
        run_async(self, lambda: _preview_info([path], edge, self.video_modes),
                  lambda res, err: self._loaded(gen, res, err), busy=False)
        if not self.isVisible():
            self.show()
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
        pm = QPixmap.fromImage(self._img)
        size = self.image.size()
        if pm.width() > size.width() or pm.height() > size.height():
            pm = pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image.setPixmap(pm)
        self.stack.setCurrentWidget(self.image)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.stack.currentWidget() is self.image and self._player is None:
            self._fit()

    # -- video ----------------------------------------------------------------------------

    def _play(self, path, audio_only=False):
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        if not audio_only:
            self._sink = QVideoSink(self)
            self._sink.videoFrameChanged.connect(self._frame)
            self._player.setVideoOutput(self._sink)
            self._player.setLoops(QMediaPlayer.Infinite)
        self._player.durationChanged.connect(lambda d: self.seek.setRange(0, max(0, d)))
        self._player.positionChanged.connect(
            lambda pos: self.seek.isSliderDown() or self.seek.setValue(pos))
        self.seek.show()
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()
        self.play_btn.setText("Pause")
        self.play_btn.show()
        if not audio_only:
            self.stack.setCurrentWidget(self.image)

    def _frame(self, frame):
        img = frame.toImage()
        if img.isNull():
            return
        self.image.setPixmap(QPixmap.fromImage(img).scaled(
            self.image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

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
        self.info.setPixmap(QPixmap())
        self.play_btn.hide()
        self.seek.hide()
        self.seek.setRange(0, 0)
        if self._player is not None:
            self._player.stop()
            self._player.deleteLater()
            self._player = None

    # -- keys -----------------------------------------------------------------------------

    def _open(self):
        from PySide6.QtGui import QDesktopServices
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) and not e.modifiers() and \
                e.key() in (Qt.Key_Space, Qt.Key_Escape, Qt.Key_Left, Qt.Key_Right,
                            Qt.Key_Return, Qt.Key_Enter) + (() if obj in (
                                self.text, self.text.viewport(), self.rich, self.rich.viewport())
                                                            else (Qt.Key_Up, Qt.Key_Down)):
            if e.type() == QEvent.ShortcutOverride:
                e.accept()
            else:
                self.keyPressEvent(e)
            return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Space, Qt.Key_Escape):
            self.close()
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Left, Qt.Key_Up):
            nxt = self.step(1 if k in (Qt.Key_Right, Qt.Key_Down) else -1)
            if nxt:
                self.show_path(nxt)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._open()
            self.close()
        elif k == Qt.Key_P and self._player is not None:
            self._toggle_play()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        self._stop_media()
        super().closeEvent(e)
