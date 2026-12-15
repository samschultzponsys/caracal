# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Video and PDF thumbnails. Videos: a frame from about 10% into the video, made by ffmpegthumbnailer
(fast, preferred) or ffmpeg, and kept in the freedesktop thumbnail cache
(~/.cache/thumbnails), which Nautilus, Dolphin and others share, so a video another file
manager already showed comes up instantly. Safe to call from worker threads (QImage only,
no QPixmap)."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import urllib.parse

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF

VIDEO_EXTS = {"mp4", "m4v", "mkv", "webm", "avi", "mov", "wmv", "flv", "mpg", "mpeg", "m2ts",
              "mts", "ts", "3gp", "ogv", "vob", "divx", "asf", "rm", "rmvb", "f4v"}
# freedesktop cache folders by size (spec 0.9: normal, large, x-large, xx-large)
BUCKETS = ((128, "normal"), (256, "large"), (512, "x-large"), (1024, "xx-large"))
TIMEOUT = 30            # seconds for one video (a slow share can take a while to seek)


def is_video(name):
    return "." in name and name.rsplit(".", 1)[-1].lower() in VIDEO_EXTS


def tool():
    """'ffmpegthumbnailer', 'ffmpeg' or None, by what's installed."""
    for exe in ("ffmpegthumbnailer", "ffmpeg"):
        if shutil.which(exe):
            return exe
    return None


def _cache_base():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                        "thumbnails")


def file_uri(path):
    # same escaping as GLib's g_filename_to_uri, so the cache file names match other apps'
    return "file://" + urllib.parse.quote(os.path.abspath(path), safe="/!$&'()*+,;=:@-._~")


def _bucket(edge):
    for size, name in BUCKETS:
        if edge <= size:
            return size, name
    return BUCKETS[-1]


def cache_path(path, edge):
    size, name = _bucket(edge)
    digest = hashlib.md5(file_uri(path).encode()).hexdigest()
    return os.path.join(_cache_base(), name, digest + ".png"), size


def _from_cache(cpath, mtime):
    img = QImage()
    if not os.path.isfile(cpath) or not img.load(cpath):
        return None
    try:
        if int(float(img.text("Thumb::MTime") or -1)) != int(mtime):
            return None          # the video changed since this was made
    except ValueError:
        return None
    return img


def _save_cache(img, cpath, path, mtime, size):
    try:
        os.makedirs(os.path.dirname(cpath), mode=0o700, exist_ok=True)
        img = QImage(img)
        img.setText("Thumb::URI", file_uri(path))
        img.setText("Thumb::MTime", str(int(mtime)))
        img.setText("Thumb::Size", str(size))
        img.setText("Software", "Caracal")
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(cpath), suffix=".png")
        os.close(fd)
        os.chmod(tmp, 0o600)
        if img.save(tmp, "PNG"):
            os.replace(tmp, cpath)       # atomic, so other apps never read half a file
        else:
            os.remove(tmp)
    except OSError:
        pass


def _run(args, out_file=None):
    try:
        proc = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    img = QImage()
    if proc.returncode != 0:
        return None
    if out_file:
        return img if img.load(out_file) else None
    return img if proc.stdout and img.loadFromData(proc.stdout) else None


def _make(path, size):
    exe = tool()
    if exe == "ffmpegthumbnailer":
        # -t 10%: skip black intros
        with tempfile.TemporaryDirectory(prefix="caracal-thumb-") as tmp:
            out = os.path.join(tmp, "t.png")
            return _run([exe, "-i", path, "-o", out, "-c", "png", "-s", str(size), "-t", "10%"],
                        out_file=out)
    if exe == "ffmpeg":
        scale = "scale=w=%d:h=%d:force_original_aspect_ratio=decrease" % (size, size)
        for at in ("00:00:05", "00:00:00"):        # short clips: fall back to the first frame
            img = _run([exe, "-nostdin", "-v", "error", "-ss", at, "-i", path, "-frames:v", "1",
                        "-vf", scale, "-f", "image2pipe", "-c:v", "png", "-"])
            if img is not None:
                return img
    return None


def video_frame(path, edge, mtime=None):
    """A QImage at most `edge` pixels on its long side, or None (no tool, not a video it
    can read, or it took too long)."""
    if mtime is None:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return None
    cpath, size = cache_path(path, edge)
    img = _from_cache(cpath, mtime)
    if img is None:
        img = _make(path, size)
        if img is None:
            return None
        _save_cache(img, cpath, path, mtime, size)
    if img.width() > edge or img.height() > edge:
        img = img.scaled(QSize(edge, edge), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


# -- PDFs: the first page, by pdftoppm (poppler-utils) ------------------------------------

def is_pdf(name):
    return name.lower().endswith(".pdf")


def pdf_tool():
    return shutil.which("pdftoppm")


def pdf_page(path, edge, mtime=None):
    """The first page of a PDF as a QImage at most `edge` pixels on its long side, or None.
    Cached in the shared freedesktop thumbnail cache like videos."""
    exe = pdf_tool()
    if not exe:
        return None
    if mtime is None:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return None
    cpath, size = cache_path(path, edge)
    img = _from_cache(cpath, mtime)
    if img is None:
        with tempfile.TemporaryDirectory(prefix="caracal-pdf-") as tmp:
            out = os.path.join(tmp, "page")
            img = _run([exe, "-f", "1", "-l", "1", "-scale-to", str(size), "-png", "-singlefile",
                        path, out], out_file=out + ".png")
        if img is None or img.isNull():
            return None
        if img.hasAlphaChannel():           # transparent pages: white paper, like viewers
            bg = QImage(img.size(), QImage.Format_RGB32)
            bg.fill(QColor("white"))
            p = QPainter(bg)
            p.drawImage(0, 0, img)
            p.end()
            img = bg
        _save_cache(img, cpath, path, mtime, size)
    if img.width() > edge or img.height() > edge:
        img = img.scaled(QSize(edge, edge), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


def add_play_badge(img):
    """A small play triangle in the corner, so videos stand out from pictures."""
    img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    d = max(12, min(img.width(), img.height()) // 4)
    m = max(2, d // 6)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 150))
    x, y = m, img.height() - d - m
    p.drawEllipse(x, y, d, d)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawPolygon(QPolygonF([QPointF(x + d * 0.38, y + d * 0.28), QPointF(x + d * 0.38, y + d * 0.72),
                             QPointF(x + d * 0.75, y + d * 0.5)]))
    p.end()
    return img


# -- settings: per location kind, "off" / "thumb" / "play" (thumbnail + hover to play) ----

MODES = ("off", "thumb", "play")


def video_modes(settings):
    """(local mode, network mode) from Preferences → Explorer."""
    local = settings.value("explorer/video_local", "thumb")
    remote = settings.value("explorer/video_remote", "thumb")
    return (local if local in MODES else "thumb", remote if remote in MODES else "thumb")


def mode_for(modes, path):
    from caracal import fsinfo
    return modes[1] if fsinfo.is_remote(path) else modes[0]
