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


# -- more kinds: camera RAW, HEIC/AVIF, 3D models, and any freedesktop thumbnailer ---------

RAW_EXTS = {"cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "dng", "orf", "rw2", "raf",
            "pef", "srw", "x3f", "3fr", "erf", "kdc", "mrw", "iiq", "rwl"}
HEIF_EXTS = {"heic", "heif", "avif", "jxl"}
MODEL_EXTS = {"stl", "obj"}
OTHER_EXTS = RAW_EXTS | HEIF_EXTS | MODEL_EXTS
MAX_TRIANGLES = 300_000


def is_other(name):
    return name.rsplit(".", 1)[-1].lower() in OTHER_EXTS if "." in name else False


def _thumbnailers():
    """{mime type: Exec line} from /usr/share/thumbnailers (+ ~/.local/share/thumbnailers)."""
    out = {}
    dirs = [os.path.expanduser("~/.local/share/thumbnailers")] + \
        [os.path.join(d, "thumbnailers") for d in
         (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    for d in reversed(dirs):          # user ones win
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".thumbnailer"):
                continue
            exe, try_exec, mimes = "", "", []
            try:
                with open(os.path.join(d, n), encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        k, _, v = line.strip().partition("=")
                        if k == "Exec":
                            exe = v
                        elif k == "TryExec":
                            try_exec = v
                        elif k == "MimeType":
                            mimes = [m for m in v.split(";") if m]
            except OSError:
                continue
            if not exe or try_exec and not shutil.which(try_exec):
                continue
            for m in mimes:
                out[m] = exe
    return out


_THUMBNAILERS = {}


def system_thumbnailer(mime):
    if "all" not in _THUMBNAILERS:
        _THUMBNAILERS["all"] = _thumbnailers()
    return _THUMBNAILERS["all"].get(mime)


def _via_thumbnailer(path, size, mime):
    import shlex
    line = system_thumbnailer(mime) if mime else None
    if not line:
        return None
    with tempfile.TemporaryDirectory(prefix="caracal-thumb-") as tmp:
        out = os.path.join(tmp, "t.png")
        try:
            args = shlex.split(line)
        except ValueError:
            return None
        sub = {"%i": path, "%u": file_uri(path), "%o": out, "%s": str(size), "%%": "%"}
        args = [sub.get(a, a) for a in args]
        if not args or not shutil.which(args[0]):
            return None
        return _run(args, out_file=out)


def _raw_preview(path):
    """The JPEG a camera stores inside its RAW file (exiftool or dcraw)."""
    if shutil.which("exiftool"):
        for tag in ("-PreviewImage", "-JpgFromRaw", "-ThumbnailImage"):
            img = _run(["exiftool", "-b", tag, path])
            if img is not None and not img.isNull():
                return img
    if shutil.which("dcraw"):
        img = _run(["dcraw", "-c", "-e", path])
        if img is not None and not img.isNull():
            return img
    return None


def _convert(path, size):
    for exe in ("magick", "convert"):
        if shutil.which(exe):
            img = _run([exe, path + "[0]", "-auto-orient", "-thumbnail", "%dx%d" % (size, size),
                        "png:-"])
            if img is not None and not img.isNull():
                return img
    if shutil.which("heif-convert"):
        with tempfile.TemporaryDirectory(prefix="caracal-thumb-") as tmp:
            out = os.path.join(tmp, "t.png")
            return _run(["heif-convert", path, out], out_file=out)
    return None


def load_mesh(path, limit=MAX_TRIANGLES):
    """Triangles [(a, b, c)] of 3-tuples from an STL (binary or text) or OBJ file."""
    import struct
    tris = []
    ext = path.rsplit(".", 1)[-1].lower()
    with open(path, "rb") as fh:
        if ext == "stl":
            head = fh.read(84)
            if len(head) == 84:
                n = struct.unpack("<I", head[80:84])[0]
                size = os.fstat(fh.fileno()).st_size
                if 84 + n * 50 == size:            # binary
                    for _ in range(min(n, limit)):
                        rec = fh.read(50)
                        if len(rec) < 50:
                            break
                        v = struct.unpack("<12f", rec[:48])
                        tris.append((v[3:6], v[6:9], v[9:12]))
                    return tris
            fh.seek(0)
            verts = []
            for raw in fh:
                parts = raw.split()
                if parts[:1] == [b"vertex"] and len(parts) >= 4:
                    try:
                        verts.append(tuple(float(x) for x in parts[1:4]))
                    except ValueError:
                        continue
                    if len(verts) == 3:
                        tris.append(tuple(verts))
                        verts = []
                        if len(tris) >= limit:
                            break
            return tris
        verts = []
        for raw in fh:                                # OBJ
            if raw.startswith(b"v "):
                try:
                    verts.append(tuple(float(x) for x in raw.split()[1:4]))
                except ValueError:
                    verts.append((0.0, 0.0, 0.0))
            elif raw.startswith(b"f "):
                idx = []
                for tok in raw.split()[1:]:
                    try:
                        i = int(tok.split(b"/")[0])
                    except ValueError:
                        continue
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(idx) - 1):      # fan out polygons
                    try:
                        tris.append((verts[idx[0]], verts[idx[k]], verts[idx[k + 1]]))
                    except IndexError:
                        continue
                if len(tris) >= limit:
                    break
    return tris


def render_mesh(tris, size, color="#6a9fd4"):
    """A shaded view of a mesh from above-front-right, as a QImage (transparent background)."""
    import math
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    if not tris:
        return img
    # rotate: 35° around X (tilt toward the viewer), then -45° around Z… with Z up
    ax, az = math.radians(-60), math.radians(35)
    ca, sa, cz, sz = math.cos(ax), math.sin(ax), math.cos(az), math.sin(az)

    def tf(v):
        x, y, z = v
        x, y = x * cz - y * sz, x * sz + y * cz
        y, z = y * ca - z * sa, y * sa + z * ca
        return x, y, z
    pts = [tuple(tf(v) for v in t) for t in tris]
    xs = [p[0] for t in pts for p in t]
    ys = [p[1] for t in pts for p in t]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    span = max(maxx - minx, maxy - miny) or 1.0
    scale = size * 0.9 / span
    ox = (size - (maxx - minx) * scale) / 2
    oy = (size - (maxy - miny) * scale) / 2
    light = (0.3, -0.5, 0.8)
    ln = math.sqrt(sum(c * c for c in light))
    light = tuple(c / ln for c in light)
    base = QColor(color)
    faces = []
    for a, b, c in pts:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        shade = abs((nx * light[0] + ny * light[1] + nz * light[2]) / n)
        faces.append(((a[2] + b[2] + c[2]) / 3, shade, (a, b, c)))
    faces.sort(key=lambda f: f[0])          # far first (z towards the viewer is larger)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, len(faces) < 20000)
    p.setPen(Qt.NoPen)
    for _z, shade, tri in faces:
        k = 0.35 + 0.65 * shade
        p.setBrush(QColor(int(base.red() * k), int(base.green() * k), int(base.blue() * k)))
        p.drawPolygon(QPolygonF([QPointF(ox + (q[0] - minx) * scale,
                                         size - (oy + (q[1] - miny) * scale)) for q in tri]))
    p.end()
    return img


def other_thumb(path, edge, mtime=None, mime=None):
    """Thumbnail for RAW photos, HEIC/AVIF, STL/OBJ models, or anything a system
    thumbnailer handles (mime given). Cached like videos. None when nothing can draw it."""
    if mtime is None:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return None
    cpath, size = cache_path(path, edge)
    img = _from_cache(cpath, mtime)
    if img is None:
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        img = None
        if ext in MODEL_EXTS:
            try:
                img = render_mesh(load_mesh(path), size)
            except (OSError, ValueError, MemoryError):
                img = None
        elif ext in RAW_EXTS:
            img = _raw_preview(path)
        elif ext in HEIF_EXTS:
            from PySide6.QtGui import QImageReader
            r = QImageReader(path)
            r.setAutoTransform(True)
            img = r.read() if r.canRead() else None
            if img is None or img.isNull():
                img = _convert(path, size)
        if (img is None or img.isNull()) and mime:
            img = _via_thumbnailer(path, size, mime)
        if img is None or img.isNull():
            return None
        if img.width() > size or img.height() > size:
            img = img.scaled(QSize(size, size), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        _save_cache(img, cpath, path, mtime, size)
    if img.width() > edge or img.height() > edge:
        img = img.scaled(QSize(edge, edge), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


# -- pictures: hover to enlarge ---------------------------------------------------------

PICTURE_EXTS = {"jpg", "jpeg", "jpe", "jfif", "png", "gif", "webp", "bmp", "tif", "tiff", "ico",
                "svg", "svgz", "tga", "pbm", "pgm", "ppm", "xbm", "xpm"} | RAW_EXTS | HEIF_EXTS
PICTURE_MODES = ("all", "local", "off")


def is_picture(name):
    return "." in name and name.rsplit(".", 1)[-1].lower() in PICTURE_EXTS


def picture_hover(settings, path):
    """Should a picture at `path` pop up larger when hovered (Preferences → Views)?"""
    mode = settings.value("explorer/picture_hover", "all")
    if mode not in PICTURE_MODES or mode == "all":
        return True
    if mode == "off":
        return False
    from caracal import fsinfo
    return not fsinfo.is_remote(path)
