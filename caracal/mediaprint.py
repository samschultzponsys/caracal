# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Fingerprints of what a picture, video or song looks or sounds like, for the duplicate
check's "lookalikes". Pictures are decoded by Qt (QImage only, safe in worker threads);
videos and music go through ffprobe/ffmpeg. Nothing here is written to disk or cached."""

import array
import json
import math
import os
import re
import shutil
import struct
import subprocess
import time
import unicodedata

from caracal import compat

BITS = 128               # picture fingerprint length
FRAMES = (0.10, 0.25, 0.40, 0.55, 0.70, 0.85)      # where in a video to look
SOUND_SECONDS = 120
LOSSLESS = ("flac", "alac", "ape", "wavpack", "tta", "pcm_", "wmalossless", "mlp", "truehd")
# file types (here, not in explorer/thumbs.py: listing files must work without Qt)
VIDEO_EXTS = {"mp4", "m4v", "mkv", "webm", "avi", "mov", "wmv", "flv", "mpg", "mpeg", "m2ts",
              "mts", "ts", "3gp", "ogv", "vob", "divx", "asf", "rm", "rmvb", "f4v"}
RAW_EXTS = {"cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "dng", "orf", "rw2", "raf",
            "pef", "srw", "x3f", "3fr", "erf", "kdc", "mrw", "iiq", "rwl"}
HEIF_EXTS = {"heic", "heif", "avif", "jxl"}


class ToolStopped(Exception):
    pass


def run_tool(args, should_stop=lambda: False, timeout=60):
    """stdout of a command-line tool at low priority, or None if it failed or took too long.
    Raises ToolStopped as soon as should_stop() says so."""
    kw = {}
    if compat.WINDOWS:
        kw["creationflags"] = 0x08000000 | 0x00004000       # no console, below normal
    elif shutil.which("nice"):
        args = ["nice", "-n", "10"] + args
    try:
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, **kw)
    except OSError:
        return None
    deadline = time.monotonic() + timeout
    while True:
        try:
            out, _ = p.communicate(timeout=0.5)
            return out if p.returncode == 0 else None
        except subprocess.TimeoutExpired:
            stop = should_stop()
            if stop or time.monotonic() > deadline:
                p.kill()
                try:
                    p.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    pass                  # stuck in a read on a dead share: let it go
                if stop:
                    raise ToolStopped()
                return None


def _input(path):
    # only local files: a playlist renamed to .ts must not fetch anything
    return ["-protocol_whitelist", "file,pipe", "-i", "file:" + path]


# -- pictures -------------------------------------------------------------------------

def bits_of(img):
    """(fingerprint, colours): 128 bits of "is it brighter to the right / below" on an 8×8
    grid, and a 4×4 colour summary. None for a picture with nothing in it (one flat colour)."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImage
    if img is None or img.isNull():
        return None
    if img.hasAlphaChannel():
        flat = QImage(img.size(), QImage.Format_RGB32)
        flat.fill(0xffffffff)
        from PySide6.QtGui import QPainter
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    small = img.convertToFormat(QImage.Format_RGB32).scaled(
        QSize(36, 36), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    raw = bytes(small.constBits())          # BGRx, 36 px = 144 bytes a row, no padding
    grid = [[0] * 9 for _ in range(9)]
    cols = [[0, 0, 0] for _ in range(16)]
    for y in range(36):
        row = raw[y * 144:(y + 1) * 144]
        for x in range(36):
            b, g, r = row[x * 4], row[x * 4 + 1], row[x * 4 + 2]
            grid[y // 4][x // 4] += 299 * r + 587 * g + 114 * b
            c = cols[(y // 9) * 4 + x // 9]
            c[0] += r
            c[1] += g
            c[2] += b
    flat = [v for line in grid for v in line]
    if max(flat) - min(flat) < 4 * 16 * 1000:          # under 4 of 255 levels apart
        return None
    h = 0
    for y in range(8):
        for x in range(8):
            h = h << 2 | (grid[y][x] < grid[y][x + 1]) << 1 | (grid[y][x] < grid[y + 1][x])
    return h, bytes(v // 81 for c in cols for v in c)


def colour_gap(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def allowed_bits(similarity):
    """How many of the 128 bits may differ at this similarity (percent)."""
    return max(0, int(round(BITS * (100 - similarity) / 100.0)))


def _oriented(img, tr):
    from PySide6.QtGui import QImageIOHandler, QTransform
    T = QImageIOHandler.Transformation
    v = tr.value if hasattr(tr, "value") else int(tr)
    if v & T.TransformationMirror.value:
        img = img.transformed(QTransform().scale(-1, 1))
    if v & T.TransformationFlip.value:
        img = img.transformed(QTransform().scale(1, -1))
    if v & T.TransformationRotate90.value:
        img = img.transformed(QTransform().rotate(90))
    return img


def _reader(data):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf)
    r._keep = (ba, buf)
    return r


def exif_thumb_bytes(head):
    """The small JPEG a camera keeps in a photo's first bytes, or None."""
    pos = 2
    if head[:2] != b"\xff\xd8":
        return None
    while pos + 4 <= len(head) and head[pos] == 0xFF:
        marker, length = head[pos + 1], struct.unpack(">H", head[pos + 2:pos + 4])[0]
        if marker == 0xDA:
            return None
        if marker == 0xE1 and head[pos + 4:pos + 10] == b"Exif\0\0":
            t = head[pos + 10:pos + 2 + length]
            try:
                e = "<" if t[:2] == b"II" else ">"
                at = struct.unpack(e + "I", t[4:8])[0]
                n = struct.unpack(e + "H", t[at:at + 2])[0]
                at = struct.unpack(e + "I", t[at + 2 + 12 * n:at + 6 + 12 * n])[0]
                if not at:
                    return None
                n = struct.unpack(e + "H", t[at:at + 2])[0]
                tags = {}
                for i in range(min(n, 64)):
                    tag, _typ, _cnt, val = struct.unpack(e + "HHII", t[at + 2 + 12 * i:at + 14 + 12 * i])
                    tags[tag] = val
                start, size = tags.get(0x0201, 0), tags.get(0x0202, 0)
                out = t[start:start + size]
                return out if size > 200 and len(out) == size and out[:2] == b"\xff\xd8" else None
            except (struct.error, IndexError):
                return None
        pos += 2 + length
    return None


def picture_preview(head):
    """(fingerprint, colours, width, height) from the photo's own small preview, using only
    its first bytes; None when it has none (or its size can't be told)."""
    thumb = exif_thumb_bytes(head)
    if not thumb:
        return None
    full = _reader(head)
    size, tr = full.size(), full.transformation()
    img = _reader(thumb).read()
    if img.isNull() or not size.isValid() or size.height() < 1 or size.width() < 1:
        return None
    # 4:3 previews of 3:2 photos have black bars: cut to the photo's own shape
    want = size.width() / size.height()
    w, h = img.width(), img.height()
    if w / h > want * 1.02:
        nw = max(1, round(h * want))
        img = img.copy((w - nw) // 2, 0, nw, h)
    elif w / h < want / 1.02:
        nh = max(1, round(w / want))
        img = img.copy(0, (h - nh) // 2, w, nh)
    img = _oriented(img, tr)
    print_ = bits_of(img)
    if print_ is None:
        return None
    turned = bool((tr.value if hasattr(tr, "value") else int(tr)) & 4)
    wh = (size.height(), size.width()) if turned else (size.width(), size.height())
    return print_ + wh


def decode(path, data=None, edge=160):
    """(QImage about `edge` px, full width, full height) turned the right way up, or None.
    data: the file's bytes, if already read."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader
    from caracal.explorer import thumbs
    ext = path.rsplit(".", 1)[-1].lower()
    if ext not in thumbs.RAW_EXTS:
        r = _reader(data) if data is not None else QImageReader(path)
        r.setAutoTransform(True)
        size = r.size()
        if size.isValid() and max(size.width(), size.height()) > edge:
            r.setScaledSize(size.scaled(QSize(edge, edge), _keep_aspect()))
        img = r.read()
        if not img.isNull():
            if not size.isValid():
                size = img.size()
            tr = r.transformation()
            turned = bool((tr.value if hasattr(tr, "value") else int(tr)) & 4)
            w, h = size.width(), size.height()
            return (img, h, w) if turned else (img, w, h)
    if ext in thumbs.RAW_EXTS:
        img = thumbs._raw_preview(path)
    elif ext in thumbs.HEIF_EXTS:
        img = thumbs._convert(path, 1024)
    else:
        img = None
    if img is None or img.isNull():
        return None
    return (img, *_dimensions(path))


def _dimensions(path):
    """The full size of a RAW or HEIC picture from exiftool or ImageMagick, (0, 0) if unknown."""
    for args in (["exiftool", "-s3", "-ImageWidth", "-ImageHeight", path],
                 ["magick", "identify", "-ping", "-format", "%w %h ", path + "[0]"],
                 ["identify", "-ping", "-format", "%w %h ", path + "[0]"]):
        if shutil.which(args[0]):
            n = (run_tool(args, timeout=30) or b"").split()
            if len(n) >= 2 and n[0].isdigit() and n[1].isdigit():
                return int(n[0]), int(n[1])
    return 0, 0


def _keep_aspect():
    from PySide6.QtCore import Qt
    return Qt.KeepAspectRatio


# -- music and video details ------------------------------------------------------------

def probe(path, should_stop=lambda: False):
    """{"length", "width", "height", "codec", "kbps", "title", "artist", "album"} (what's
    known) from ffprobe; {} if it can't be read."""
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    out = run_tool([exe, "-v", "quiet", "-print_format", "json", "-show_format",
                    "-show_streams"] + _input(path), should_stop, timeout=60)
    try:
        d = json.loads(out or b"{}")
    except ValueError:
        return {}
    info, tags = {}, {}
    fmt = d.get("format") or {}
    for src in [s for s in d.get("streams", []) if s.get("codec_type") == "audio"] + [fmt]:
        tags.update({k.lower(): v for k, v in (src.get("tags") or {}).items() if v})
    try:
        info["length"] = float(fmt.get("duration"))
    except (TypeError, ValueError):
        pass
    try:
        info["kbps"] = int(fmt.get("bit_rate")) // 1000
    except (TypeError, ValueError):
        pass
    for s in d.get("streams", []):
        cover = (s.get("disposition") or {}).get("attached_pic")
        if s.get("codec_type") == "video" and not cover and s.get("width"):
            info.update(width=s["width"], height=s["height"], codec=s.get("codec_name", ""))
            break
    else:
        for s in d.get("streams", []):
            if s.get("codec_type") == "audio":
                info["codec"] = s.get("codec_name", "")
                break
    for k in ("title", "artist", "album"):
        v = tags.get(k) or (tags.get("album_artist") if k == "artist" else None)
        if v:
            info[k] = str(v)[:300]
    return info


def is_lossless(codec):
    return bool(codec) and codec.startswith(LOSSLESS)


_FEAT = re.compile(r"[\(\[]?\s*\b(feat|ft|featuring)\b\.?.*$")


def song_key(info):
    """(artist, title) without case, accents, punctuation and "feat. …"; None when untitled.
    "(live)", "(remix)" and the like stay: those are other recordings."""
    def norm(s):
        s = unicodedata.normalize("NFKD", s or "").casefold()
        s = _FEAT.sub("", "".join(c for c in s if not unicodedata.combining(c)))
        return " ".join(re.findall(r"\w+", s.replace("&", " and ")))
    title, artist = norm(info.get("title")), norm(info.get("artist"))
    if not title or not artist or re.fullmatch(r"(track|title|audiotrack)?\s*\d+", title):
        return None
    return artist, title


# -- video frames ---------------------------------------------------------------------

def video_frames(path, length, gpu=False, should_stop=lambda: False):
    """Fingerprints of six frames spread over the video: [(bits, colours) or None]."""
    from PySide6.QtGui import QImage
    exe = shutil.which("ffmpeg")
    out = []
    if not exe:
        return out
    for i, at in enumerate(FRAMES):
        args = [exe, "-nostdin", "-v", "error", "-threads", "2"]
        if gpu:
            args += ["-hwaccel", "auto"]
        raw = run_tool(args + ["-ss", "%.2f" % (length * at)] + _input(path) +
                       ["-an", "-sn", "-frames:v", "1", "-vf", "scale=36:36:flags=area,format=rgb24",
                        "-f", "rawvideo", "-"], should_stop)
        if raw and len(raw) == 36 * 36 * 3:
            out.append(bits_of(QImage(raw, 36, 36, 108, QImage.Format_RGB888).copy()))
        else:
            out.append(None)
            if i == 1 and out == [None, None]:
                break                          # can't be decoded: don't try four more times
    return out


def frames_gap(a, b):
    """(average differing bits, average colour gap) over the frames both have, or None if
    fewer than three can be compared."""
    pairs = [(x, y) for x, y in zip(a, b) if x and y]
    if len(pairs) < 3:
        return None
    return (sum((x[0] ^ y[0]).bit_count() for x, y in pairs) / len(pairs),
            sum(colour_gap(x[1], y[1]) for x, y in pairs) / len(pairs))


# -- sound (Chromaprint) -----------------------------------------------------------------

_sound_tool = {}


def sound_tool():
    """"ffmpeg" (built with Chromaprint), "fpcalc", or None."""
    key = (shutil.which("ffmpeg"), shutil.which("fpcalc"))
    if key not in _sound_tool:
        found = None
        if key[0] and b"chromaprint" in (run_tool([key[0], "-hide_banner", "-muxers"],
                                                  timeout=10) or b""):
            found = "ffmpeg"
        elif key[1]:
            found = "fpcalc"
        _sound_tool[key] = found
    return _sound_tool[key]


def sound_print(path, should_stop=lambda: False):
    """The first two minutes' sound as a list of 32-bit numbers (about 8 a second), or None."""
    tool = sound_tool()
    if tool == "ffmpeg":
        raw = run_tool([shutil.which("ffmpeg"), "-nostdin", "-v", "error", "-t",
                        str(SOUND_SECONDS)] + _input(path) +
                       ["-vn", "-sn", "-f", "chromaprint", "-fp_format", "raw", "-"],
                       should_stop, timeout=180)
        if not raw or len(raw) < 4 * 24:
            return None
        a = array.array("I")
        a.frombytes(raw[:len(raw) // 4 * 4])
        return list(a)
    if tool == "fpcalc":
        raw = run_tool([shutil.which("fpcalc"), "-raw", "-json", "-length", str(SOUND_SECONDS),
                        path], should_stop, timeout=180)
        try:
            fp = [v & 0xFFFFFFFF for v in json.loads(raw or b"{}").get("fingerprint", [])]
        except ValueError:
            return None
        return fp if len(fp) >= 24 else None
    return None


def sound_match(a, b, offset):
    """0–1: how alike two sound fingerprints are with b shifted by `offset`."""
    start, end = max(0, offset), min(len(a), len(b) + offset)
    n = end - start
    if n < 24 or n < 0.6 * min(len(a), len(b)):
        return 0.0
    wrong = sum((a[i] ^ b[i - offset]).bit_count() for i in range(start, end))
    # unrelated music differs in half the bits: make that 0
    return max(0.0, 1.0 - 2.0 * wrong / (32.0 * n))


def describe(info):
    """"4000 × 3000 · 3:45 · 320 kbps · FLAC" from whatever is known."""
    out = []
    if info.get("width"):
        out.append("%d × %d" % (info["width"], info["height"]))
    if info.get("length") and math.isfinite(info["length"]):
        s = int(round(info["length"]))
        out.append("%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600
                   else "%d:%02d" % (s // 60, s % 60))
    if info.get("kbps"):
        out.append("%d kbps" % info["kbps"])
    if info.get("codec"):
        out.append(info["codec"].upper())
    if info.get("title"):
        out.append(" – ".join(x for x in (info.get("artist"), info["title"]) if x))
    return " · ".join(out)


def missing_tools(pictures=False, video=False, song=False, sound=False):
    """Names of tools these checks need that aren't installed."""
    out = []
    if (video or song or sound) and not (shutil.which("ffprobe") and shutil.which("ffmpeg")):
        out.append("FFmpeg")
    elif sound and not sound_tool():
        out.append("Chromaprint (fpcalc)")
    return out


def file_kind(name):
    """"pictures", "video", "music" or "other", by extension."""
    ext = os.path.splitext(name)[1][1:].lower()
    if ext in PICTURES or ext in RAW_EXTS or ext in HEIF_EXTS:
        return "pictures"
    if ext in VIDEO_EXTS:
        return "video"
    return "music" if ext in MUSIC else "other"


PICTURES = {"jpg", "jpeg", "jpe", "jfif", "png", "gif", "bmp", "webp", "tif", "tiff", "heic",
            "heif", "hif", "avif", "jxl", "tga", "psd"}
MUSIC = {"mp3", "flac", "m4a", "m4b", "aac", "ogg", "oga", "opus", "wma", "wav", "aif", "aiff",
         "ape", "wv", "tta", "mka", "dsf", "dff", "mpc", "alac"}
