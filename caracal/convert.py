# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Convert pictures, music and videos to other formats (right-click → Convert to).

Nothing is bundled: each conversion runs a program the system already has. Pictures use the
best tool that can do the job — the format's own encoder (cjxl, avifenc, heif-enc, cwebp),
ImageMagick, FFmpeg, or Qt itself — and go through a PNG in between when the encoder can't read
the original. Music and video use FFmpeg (a Caracal dependency).

Every output is written to a hidden ".name.caracal-part-XXXXXX.ext" file next to where it ends up and
only renamed into place once it's complete. verify() opens the new file and checks it against the
original (picture size, length, which streams are there, and — with full=True — decodes all of
it); "Convert and remove original" only removes the original when that passes.

No Qt at import time; Qt is used only as a last-resort picture codec, in a worker thread."""

import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from functools import lru_cache

# -- what can be converted --------------------------------------------------------------------

IMAGE_EXTS = {"jpg", "jpeg", "jpe", "jfif", "png", "webp", "bmp", "tif", "tiff", "gif", "heic", "heif",
              "hif", "avif", "jxl", "ico", "tga", "ppm", "pgm", "pbm", "pnm", "psd", "svg",
              "dng", "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf", "srw", "pef"}
RAW_EXTS = {"dng", "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf", "srw", "pef", "psd", "svg"}
AUDIO_EXTS = {"mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus", "wma", "alac", "aiff", "aif",
              "ape", "wv", "mka", "ac3", "dts", "amr", "caf", "mp2", "spx", "tta"}
VIDEO_EXTS = {"mp4", "m4v", "mkv", "webm", "mov", "avi", "wmv", "flv", "mpg", "mpeg", "ts", "mts",
              "m2ts", "3gp", "3g2", "ogv", "vob", "mxf", "divx", "asf", "f4v"}


@dataclass(frozen=True)
class Target:
    key: str        # unique id, e.g. "jxl", "mp4-hevc"
    kind: str       # image / audio / video
    label: str      # menu text
    ext: str        # file extension written
    note: str = ""  # shown in the menu after the label


IMAGE_TARGETS = (
    Target("jpg", "image", "JPEG", "jpg", "works everywhere"),
    Target("png", "image", "PNG", "png", "lossless"),
    Target("webp", "image", "WebP", "webp", "small, for the web"),
    Target("avif", "image", "AVIF", "avif", "smallest"),
    Target("jxl", "image", "JPEG XL", "jxl", "JPEGs repacked without loss"),
    Target("heic", "image", "HEIC", "heic", "Apple photos"),
    Target("tiff", "image", "TIFF", "tiff", "lossless, for print"),
    Target("gif", "image", "GIF", "gif"),
    Target("bmp", "image", "BMP", "bmp"),
)
AUDIO_TARGETS = (
    Target("mp3", "audio", "MP3", "mp3", "plays everywhere"),
    Target("m4a", "audio", "AAC (.m4a)", "m4a", "Apple, phones"),
    Target("opus", "audio", "Opus", "opus", "smallest"),
    Target("ogg", "audio", "Ogg Vorbis", "ogg"),
    Target("flac", "audio", "FLAC", "flac", "lossless"),
    Target("wav", "audio", "WAV", "wav", "uncompressed"),
)
VIDEO_TARGETS = (
    Target("mp4", "video", "MP4 (H.264)", "mp4", "plays everywhere"),
    Target("mp4-hevc", "video", "MP4 (H.265 / HEVC)", "mp4", "half the size"),
    Target("webm", "video", "WebM (VP9)", "webm", "for the web"),
    Target("mkv-av1", "video", "MKV (AV1)", "mkv", "smallest, slow"),
    Target("mkv", "video", "MKV (same streams)", "mkv", "fast, no quality loss"),
    Target("gif", "video", "Animated GIF", "gif", "short clips"),
)
TARGETS = {("image", t.key): t for t in IMAGE_TARGETS}
TARGETS.update({("audio", t.key): t for t in AUDIO_TARGETS})
TARGETS.update({("video", t.key): t for t in VIDEO_TARGETS})

QUALITIES = ("small", "balanced", "high")
IMAGE_QUALITY = {"small": 75, "balanced": 88, "high": 95}


def ext_of(path):
    name = os.path.basename(path)
    return name.rsplit(".", 1)[-1].lower() if "." in name.lstrip(".") else ""


def kind_of(path):
    """"image", "audio", "video" or None, from the file name."""
    e = ext_of(path)
    if e in IMAGE_EXTS:
        return "image"
    if e in AUDIO_EXTS:
        return "audio"
    if e in VIDEO_EXTS:
        return "video"
    return None


def same_format(path, target):
    e = ext_of(path)
    if target.kind == "image":
        alias = {"jpeg": "jpg", "jpe": "jpg", "jfif": "jpg", "tif": "tiff", "heif": "heic", "hif": "heic"}
        return alias.get(e, e) == target.key
    if target.key == "mkv":
        return False  # a remux of an MKV is still useful (fixes broken files), but pointless
    return e == target.ext and target.key not in ("mp4-hevc", "mkv-av1")


# -- tools ------------------------------------------------------------------------------------

# tool -> (Fedora package, Debian/Ubuntu package)
PACKAGES = {
    "magick": ("ImageMagick", "imagemagick"),
    "cjxl": ("libjxl-utils", "libjxl-tools"),
    "djxl": ("libjxl-utils", "libjxl-tools"),
    "avifenc": ("libavif-tools", "libavif-bin"),
    "avifdec": ("libavif-tools", "libavif-bin"),
    "heif-enc": ("libheif-tools", "libheif-examples libheif-plugin-x265"),
    "heif-dec": ("libheif-tools", "libheif-examples"),
    "cwebp": ("libwebp-tools", "webp"),
    "dwebp": ("libwebp-tools", "webp"),
    "ffmpeg": ("ffmpeg-free", "ffmpeg"),
}


@lru_cache(maxsize=None)
def which(tool):
    if tool == "magick":
        p = shutil.which("magick")
        if p:
            return p
        p = shutil.which("convert")     # ImageMagick 6 (Debian/Ubuntu)
        if p and "imagemagick" in _quiet([p, "-version"]).lower():
            return p
        return None
    if tool == "heif-dec":
        return shutil.which("heif-dec") or shutil.which("heif-convert")
    return shutil.which(tool)


def _quiet(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.stdout + p.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


@lru_cache(maxsize=None)
def magick_formats():
    """{FORMAT: "rw+"} from ImageMagick's format list."""
    exe = which("magick")
    if not exe:
        return {}
    out = _quiet([exe, "-list", "format"], timeout=20)
    fmts = {}
    for line in out.splitlines():
        m = re.match(r"\s*([A-Z0-9-]+)\*?\s+(?:[A-Z0-9-]+\s+)?([r-][w-][+-])\s", line)
        if m:
            fmts[m.group(1)] = m.group(2)
    return fmts


_MAGICK_NAME = {"jpg": "JPEG", "jpeg": "JPEG", "jpe": "JPEG", "jfif": "JPEG", "tif": "TIFF",
                "tiff": "TIFF", "heif": "HEIC", "hif": "HEIC", "heic": "HEIC"}


def magick_can(ext, mode):
    flags = magick_formats().get(_MAGICK_NAME.get(ext, ext.upper()), "---")
    return flags[0] == "r" if mode == "r" else flags[1] == "w"


@lru_cache(maxsize=None)
def ffmpeg_encoders():
    exe = which("ffmpeg")
    if not exe:
        return frozenset()
    names = set()
    for line in _quiet([exe, "-hide_banner", "-encoders"], timeout=20).splitlines():
        m = re.match(r"\s*[VAS][.A-Z]{5}\s+(\S+)", line)
        if m:
            names.add(m.group(1))
    return frozenset(names)


def ff_has(*encoders):
    have = ffmpeg_encoders()
    for e in encoders:
        if e in have:
            return e
    return None


@lru_cache(maxsize=None)
def qt_formats():
    """(readable, writable) lower-case formats of this Qt."""
    try:
        from PySide6.QtGui import QImageReader, QImageWriter
    except ImportError:
        return frozenset(), frozenset()
    r = {bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}
    w = {bytes(f).decode().lower() for f in QImageWriter.supportedImageFormats()}
    return frozenset(r), frozenset(w)


def _qt_ext(ext):
    return {"jpeg": "jpg", "jpe": "jpg", "jfif": "jpg", "tif": "tiff", "hif": "heif"}.get(ext, ext)


def _qt_reads(ext):
    e = _qt_ext(ext)
    r = qt_formats()[0]
    return e in r or (e == "jpg" and "jpeg" in r) or (e == "heic" and "heif" in r)


def _qt_writes(ext):
    e = _qt_ext(ext)
    w = qt_formats()[1]
    return e in w or (e == "jpg" and "jpeg" in w)


def install_hint(tools):
    from caracal import deps
    fed = deps.is_fedora_like()
    pkgs = sorted({PACKAGES[t][0 if fed else 1] for t in tools if t in PACKAGES})
    return ("sudo dnf install " if fed else "sudo apt install ") + " ".join(pkgs) if pkgs else ""


# Encoders per picture format, best first. Each is (tool, direct inputs it reads).
ENCODERS = {
    "jxl": (("cjxl", {"jpg", "png", "gif", "ppm", "pgm", "pnm", "apng", "exr"}), ("magick", None),
            ("ffmpeg:libjxl", None)),
    "avif": (("avifenc", {"jpg", "png", "y4m"}), ("magick", None),
             ("ffmpeg:libsvtav1|libaom-av1", None), ("heif-enc", {"jpg", "png", "y4m"})),
    "heic": (("heif-enc", {"jpg", "png", "y4m"}), ("magick", None)),
    "webp": (("cwebp", {"jpg", "png", "tiff", "webp"}), ("magick", None), ("ffmpeg:libwebp", None),
             ("qt", None)),
    "jpg": (("magick", None), ("qt", None), ("ffmpeg:mjpeg", None)),
    "png": (("magick", None), ("qt", None), ("ffmpeg:png", None)),
    "tiff": (("magick", None), ("qt", None), ("ffmpeg:tiff", None)),
    "bmp": (("magick", None), ("qt", None), ("ffmpeg:bmp", None)),
    "gif": (("magick", None), ("ffmpeg:gif", None)),
}
DECODERS = {"heic": ("heif-dec", "magick", "qt", "ffmpeg"), "avif": ("avifdec", "magick", "qt", "heif-dec", "ffmpeg"),
            "jxl": ("djxl", "magick", "qt", "ffmpeg"), "webp": ("dwebp", "qt", "magick", "ffmpeg")}


def heif_encoders():
    """Sections of `heif-enc --list-encoders` that have an encoder: {"HEIC", "AVIF", ...}."""
    return _heif_codecs("heif-enc", "encoders")


def heif_decoders():
    return _heif_codecs("heif-dec", "decoders")


@lru_cache(maxsize=None)
def _heif_codecs(tool, what):
    exe = which(tool)
    if not exe:
        return frozenset()
    have, section = set(), None
    for line in _quiet([exe, "--list-" + what]).splitlines():
        m = re.match(r"(\w[\w ]*) %s:" % what, line.strip())
        if m:
            section = m.group(1).split()[0].upper()
        elif line.strip().startswith("-") and section:
            have.add(section)
    if not have and ("list-" + what) not in _quiet([exe, "--help"]):
        return frozenset({"HEIC", "AVIF"})    # old heif-enc: can't ask, assume
    return frozenset(have)


def _encoder_ok(tool, target):
    if tool == "heif-enc":
        return {"heic": "HEIC", "avif": "AVIF"}.get(target) in heif_encoders()
    if tool == "qt":
        return _qt_writes(target)
    if tool == "magick":
        return bool(which("magick")) and magick_can(target, "w")
    if tool.startswith("ffmpeg:"):
        return bool(which("ffmpeg")) and bool(ff_has(*tool[7:].split("|")))
    return bool(which(tool))


def _decoder_ok(tool, ext):
    if tool == "heif-dec":
        return {"heic": "HEIC", "avif": "AVIF"}.get(ext) in heif_decoders()
    if tool == "qt":
        return _qt_reads(ext)
    if tool == "magick":
        return bool(which("magick")) and magick_can(ext, "r")
    if tool == "ffmpeg":
        return bool(which("ffmpeg")) and ext not in RAW_EXTS
    return bool(which(tool))


def _norm(ext):
    return {"jpeg": "jpg", "jpe": "jpg", "jfif": "jpg", "tif": "tiff", "heif": "heic", "hif": "heic"}.get(ext, ext)


def can_read_image(ext):
    ext = _norm(ext)
    tools = DECODERS.get(ext, ("qt", "magick", "ffmpeg"))
    return any(_decoder_ok(t, ext) for t in tools)


def availability(target, sources=()):
    """(ok, why_not, install_command) for converting to target."""
    if target.kind in ("audio", "video"):
        if not which("ffmpeg"):
            return False, "FFmpeg isn't installed.", install_hint(["ffmpeg"])
        need = {"mp4": ("libx264", "libopenh264", "h264_vaapi"), "mp4-hevc": ("libx265", "hevc_vaapi"),
                "webm": ("libvpx-vp9",), "mkv-av1": ("libsvtav1", "libaom-av1", "librav1e"),
                "mp3": ("libmp3lame", "libshine"), "m4a": ("aac", "libfdk_aac"),
                "opus": ("libopus", "opus"), "ogg": ("libvorbis", "vorbis"), "gif": ("gif",)}
        enc = need.get(target.key)
        if enc and not ff_has(*enc):
            if target.key == "mp4-hevc":
                return False, ("Your FFmpeg can't make H.265 video (Fedora: install ffmpeg from "
                               "RPM Fusion)."), ""
            return False, "Your FFmpeg can't make %s." % target.label, ""
        return True, "", ""
    tools = ENCODERS[target.key]
    if target.key == "heic" and which("heif-enc") and "HEIC" not in heif_encoders():
        # ImageMagick uses the same libheif, so it can't either
        from caracal import deps
        return False, ("Your libheif has no HEIC encoder (%s)." % (
            "install libheif-freeworld from RPM Fusion" if deps.is_fedora_like()
            else "install libheif-plugin-x265")), ""
    if not any(_encoder_ok(t, target.key) for t, _ in tools):
        names = [t for t, _ in tools if t in PACKAGES]
        return False, "Needs a program that can write %s." % target.label, install_hint(names[:1])
    bad = [s for s in sources if kind_of(s) == "image" and not can_read_image(ext_of(s))]
    if bad and len(bad) == len([s for s in sources if kind_of(s) == "image"]):
        e = _norm(ext_of(bad[0]))
        dec = DECODERS.get(e, ("magick",))
        return False, "Can't read %s pictures yet." % e.upper(), install_hint([dec[0]])
    return True, "", ""


# -- running ----------------------------------------------------------------------------------

class ConvertError(Exception):
    pass


class Cancelled(Exception):
    pass


class Job:
    """Shared between the worker threads and the UI: cancel() stops the running programs."""

    def __init__(self):
        self.cancelled = False
        self._procs = set()
        self._lock = threading.Lock()

    def cancel(self):
        self.cancelled = True
        with self._lock:
            for p in list(self._procs):
                try:
                    p.kill()
                except OSError:
                    pass

    def run(self, cmd, timeout=None, progress=None, duration=None):
        """Run cmd; raise ConvertError with its last error lines when it fails. With progress
        and duration, cmd is an FFmpeg command and progress(fraction) is called as it goes."""
        if self.cancelled:
            raise Cancelled()
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, errors="replace")
        except OSError as exc:
            raise ConvertError("%s: %s" % (os.path.basename(cmd[0]), exc.strerror)) from exc
        with self._lock:
            self._procs.add(p)
        err = []
        t = threading.Thread(target=lambda: err.extend(p.stderr.readlines()[-2000:]), daemon=True)
        t.start()
        try:
            for line in p.stdout:
                if progress and duration and line.startswith("out_time_us="):
                    try:
                        progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / duration))
                    except ValueError:
                        pass
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise ConvertError("%s took too long." % os.path.basename(cmd[0]))
        finally:
            with self._lock:
                self._procs.discard(p)
        t.join(5)
        if self.cancelled:
            raise Cancelled()
        if p.returncode != 0:
            lines = [ln.strip() for ln in err if ln.strip()]
            raise ConvertError(lines[-1][:300] if lines else
                               "%s stopped with code %d" % (os.path.basename(cmd[0]), p.returncode))
        return "".join(err)


@dataclass
class Options:
    quality: str = "balanced"          # small / balanced / high
    out_dir: str = ""                  # "" = next to the original
    remove_original: bool = False
    remove_to_trash: bool = True       # False = delete for good
    keep_dates: bool = True
    full_check: bool = True            # decode the whole new file before removing the original
    jxl_lossless_jpeg: bool = True     # JPEG → JPEG XL repacks without loss


@dataclass
class Result:
    source: str
    output: str = ""
    error: str = ""
    verified: bool = False     # the new file passed the check
    removed: bool = False      # original removed after the check passed
    kept_reason: str = ""      # why the original was kept in remove mode
    skipped: bool = False
    notes: list = field(default_factory=list)


def unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s (%d)%s" % (base, n, ext)):
        n += 1
    return "%s (%d)%s" % (base, n, ext)


def dest_for(src, target, out_dir=""):
    d = out_dir or os.path.dirname(src)
    base = os.path.splitext(os.path.basename(src))[0]
    return os.path.join(d, "%s.%s" % (base, target.ext))


# several files convert at once: picking a free name and moving into it happen under this lock
# (and each run has its own part file) so two "photo.*" can't both become "photo.jpg"
_PLACE = threading.Lock()


def part_for(dest):
    d, name = os.path.split(dest)
    base, ext = os.path.splitext(name)
    return os.path.join(d, ".%s.caracal-part-%s%s" % (base, os.urandom(3).hex(), ext))


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# -- probing ----------------------------------------------------------------------------------

def ffprobe(path, job=None):
    exe = shutil.which("ffprobe")
    if not exe:
        raise ConvertError("ffprobe isn't installed.")
    cmd = [exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL, errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConvertError("Couldn't read %s: %s" % (os.path.basename(path), exc)) from exc
    if out.returncode != 0:
        raise ConvertError("Not a readable media file: %s" % (out.stderr.strip().splitlines() or ["?"])[-1])
    try:
        return json.loads(out.stdout or "{}")
    except ValueError as exc:
        raise ConvertError("Couldn't read %s." % os.path.basename(path)) from exc


def media_info(path, info=None):
    """{duration, video: bool, audio: bool, width, height, fps} (attached cover pictures don't
    count as video)."""
    info = info or ffprobe(path)
    streams = info.get("streams", [])
    vids = [s for s in streams if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")]
    auds = [s for s in streams if s.get("codec_type") == "audio"]
    dur = None
    for cand in [info.get("format", {}).get("duration")] + [s.get("duration") for s in vids + auds]:
        try:
            dur = float(cand)
            if dur > 0:
                break
        except (TypeError, ValueError):
            continue
    v = vids[0] if vids else {}
    fps = None
    try:
        num, den = (v.get("avg_frame_rate") or "0/1").split("/")
        fps = float(num) / float(den) if float(den) else None
    except (ValueError, ZeroDivisionError):
        pass
    return {"duration": dur, "video": bool(vids), "audio": bool(auds), "audio_count": len(auds),
            "width": v.get("width"), "height": v.get("height"), "fps": fps,
            "vcodec": v.get("codec_name"), "acodecs": [a.get("codec_name") for a in auds]}


def jpeg_orientation(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read(256 * 1024)
    except OSError:
        return 1
    if data[:2] != b"\xff\xd8":
        return 1
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xD9, 0xDA):
            break
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
            t = i + 10
            e = "<" if data[t:t + 2] == b"II" else ">"
            try:
                ifd = t + struct.unpack(e + "I", data[t + 4:t + 8])[0]
                n = struct.unpack(e + "H", data[ifd:ifd + 2])[0]
                for k in range(n):
                    ent = ifd + 2 + k * 12
                    if struct.unpack(e + "H", data[ent:ent + 2])[0] == 0x0112:
                        return struct.unpack(e + "H", data[ent + 8:ent + 10])[0]
            except struct.error:
                return 1
            return 1
        i += 2 + length
    return 1


def _qt_read(path):
    from PySide6.QtGui import QImageReader
    r = QImageReader(path)
    r.setAutoTransform(True)
    img = r.read()
    if img.isNull():
        raise ConvertError(r.errorString())
    return img


def decode_image(path, job, tmpdir, prefer=None, only=False):
    """A PNG of the picture (camera orientation applied). Returns its path."""
    ext = _norm(ext_of(path))
    out = os.path.join(tmpdir, "decoded.png")
    tools = DECODERS.get(ext, ("qt", "magick", "ffmpeg") if ext not in RAW_EXTS else ("magick",))
    if only:
        tools = tuple(prefer)
    elif prefer:
        tools = tuple(t for t in prefer if t in tools) + tuple(t for t in tools if t not in prefer)
    errors = []
    for tool in tools:
        if not _decoder_ok(tool, ext):
            continue
        _unlink(out)
        try:
            if tool == "qt":
                img = _qt_read(path)
                if not img.save(out, "PNG"):
                    raise ConvertError("Qt couldn't write a PNG")
            elif tool == "magick":
                job.run([which("magick"), path + ("[0]" if ext in ("gif", "tiff", "psd") else ""),
                         "-auto-orient", out], timeout=600)
            elif tool == "heif-dec":
                exe = which("heif-dec")
                if os.path.basename(exe) == "heif-dec":
                    job.run([exe, "-o", out, path], timeout=600)
                else:
                    job.run([exe, path, out], timeout=600)
            elif tool == "djxl":
                job.run([which("djxl"), path, out], timeout=600)
            elif tool == "avifdec":
                job.run([which("avifdec"), path, out], timeout=600)
            elif tool == "dwebp":
                job.run([which("dwebp"), path, "-o", out], timeout=600)
            elif tool == "ffmpeg":
                job.run([which("ffmpeg"), "-v", "error", "-y", "-i", path, "-frames:v", "1",
                         "-update", "1", out], timeout=600)
            if os.path.isfile(out) and os.path.getsize(out) > 0:
                return out
            # heif-dec writes decoded-1.png etc. for files with several pictures
            for name in sorted(os.listdir(tmpdir)):
                if name.startswith("decoded") and name.endswith(".png"):
                    os.replace(os.path.join(tmpdir, name), out)
                    return out
            errors.append("%s made nothing" % tool)
        except Cancelled:
            raise
        except (ConvertError, OSError) as exc:
            errors.append("%s: %s" % (tool, exc))
    raise ConvertError("Couldn't read the picture (%s)." % ("; ".join(errors) or "no program can"))


def image_size(path, job, full=False):
    """(width, height) as shown (orientation applied where the tool does). full=True decodes
    every pixel with a strict decoder (see check_image) rather than reading just the header."""
    if full:
        return check_image(path, job)
    ext = _norm(ext_of(path))
    if _qt_reads(ext):
        from PySide6.QtGui import QImageReader
        r = QImageReader(path)
        r.setAutoTransform(True)
        s = r.size()
        if s.isValid():
            t = r.transformation()
            from PySide6.QtGui import QImageIOHandler
            swap = bool(t & QImageIOHandler.TransformationRotate90)
            return (s.height(), s.width()) if swap else (s.width(), s.height())
    if which("magick") and magick_can(ext, "r"):
        dims = _magick_dims(path, decode=False)
        if dims:
            return dims
    if which("ffmpeg") and ext not in RAW_EXTS:
        try:
            info = media_info(path)
            if info["width"]:
                return info["width"], info["height"]
        except ConvertError:
            pass
    with tempfile.TemporaryDirectory(prefix="caracal-size-") as tmp:
        png = decode_image(path, job, tmp)
        img = _qt_read(png)
        return img.width(), img.height()


def _magick_dims(path, decode):
    exe = which("magick")
    frame = path + "[0]"
    if decode:
        cmd = [exe, frame, "-auto-orient", "-format", "%w %h", "info:"]
    elif os.path.basename(exe) == "magick":
        cmd = [exe, "identify", "-format", "%w %h\n", frame]
    else:
        cmd = [shutil.which("identify") or "identify", "-format", "%w %h\n", frame]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"\s*(\d+) (\d+)", p.stdout)
    if p.returncode == 0 and m:
        return int(m.group(1)), int(m.group(2))
    if decode:
        raise ConvertError((p.stderr.strip().splitlines() or ["ImageMagick couldn't read it"])[-1][:300])
    return None


# Decoders trusted to fail on a damaged file, best first (FFmpeg happily "decodes" a cut-off
# JPEG XL or GIF, and Qt a cut-off JPEG, so they aren't listed for those).
STRICT = {"jxl": ("djxl", "magick"), "webp": ("dwebp", "magick", "ffmpeg"),
          "heic": ("heif-dec", "magick"), "avif": ("avifdec", "heif-dec", "magick", "ffmpeg"),
          "png": ("magick", "ffmpeg", "qt"), "jpg": ("magick", "ffmpeg", "qt"),
          "gif": ("magick", "qt"), "tiff": ("magick", "ffmpeg", "qt"), "bmp": ("magick", "ffmpeg", "qt")}


def _tail_ok(path, ext):
    """Cheap end-of-file check for formats with a closing marker."""
    if ext not in ("jpg", "png", "gif"):
        return True
    with open(path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(path) - 64))
        tail = fh.read().rstrip(b"\x00\r\n ")
    if ext == "jpg":
        return tail.endswith(b"\xff\xd9")
    if ext == "png":
        return b"IEND" in tail[-12:]
    return tail.endswith(b";")


def check_image(path, job):
    """Decode every pixel of path; return (width, height). Raises ConvertError if it's damaged
    or nothing here can read it strictly."""
    ext = _norm(ext_of(path))
    if not _tail_ok(path, ext):
        raise ConvertError("the file is cut short")
    tools = STRICT.get(ext, ("magick", "qt"))
    for tool in tools:
        if not _decoder_ok(tool, ext):
            continue
        if tool == "magick":
            return _magick_dims(path, decode=True)
        if tool == "ffmpeg":
            info = media_info(path)
            job.run([which("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-i", path,
                     "-f", "null", "-"], timeout=600)
            if not info["width"]:
                raise ConvertError("no picture in it")
            return info["width"], info["height"]
        if tool == "qt":
            img = _qt_read(path)
            return img.width(), img.height()
        with tempfile.TemporaryDirectory(prefix="caracal-check-") as tmp:
            png = decode_image(path, job, tmp, prefer=(tool,), only=True)
            img = _qt_read(png)
            return img.width(), img.height()
    dec = [t for t in tools if t in PACKAGES]
    raise ConvertError("nothing here can fully read %s files to check them%s" % (
        ext.upper(), (" — " + install_hint(dec[:1])) if dec else ""))


# -- pictures ---------------------------------------------------------------------------------

def _quality(opts):
    return IMAGE_QUALITY.get(opts.quality, 88)


def _encode_image(src, dest, target, opts, job, tmpdir):
    """Write src as target (picture) to dest. Tries each encoder in turn."""
    q = _quality(opts)
    s_ext = _norm(ext_of(src))
    rotated = s_ext == "jpg" and jpeg_orientation(src) not in (0, 1)
    errors = []
    png = None
    order = list(ENCODERS[target.key])
    if s_ext == "gif" and target.key in ("webp", "avif", "jxl"):
        order.sort(key=lambda td: td[0] not in ("magick", "cjxl"))   # keep the animation
    for tool, direct in order:
        if job.cancelled:
            raise Cancelled()
        if not _encoder_ok(tool, target.key):
            continue
        _unlink(dest)
        try:
            # the input this encoder gets: the original when it can read it (without losing the
            # camera's turn), else a decoded PNG
            def decoded():
                nonlocal png
                png = png or decode_image(src, job, tmpdir)
                return png
            if tool == "magick":
                inp = src if magick_can(s_ext, "r") else decoded()
            elif tool == "qt":
                inp = src if _qt_reads(s_ext) else decoded()
            elif tool == "cjxl" and s_ext == "jpg" and opts.jxl_lossless_jpeg:
                inp = src                          # repack the JPEG itself, bit for bit
            elif tool.startswith("ffmpeg"):
                inp = src if s_ext in ("png", "bmp", "ppm") else decoded()
            else:
                inp = src if direct and s_ext in direct and not rotated else decoded()
            if tool == "cjxl":
                cmd = [which("cjxl"), inp, dest]
                if inp == src and s_ext == "jpg" and opts.jxl_lossless_jpeg:
                    cmd += ["--lossless_jpeg=1"]
                else:
                    cmd += ["-q", str(q)]
                job.run(cmd, timeout=1800)
            elif tool == "avifenc":
                job.run([which("avifenc"), "-q", str(q), "-s", "6", inp, dest], timeout=1800)
            elif tool == "heif-enc":
                cmd = [which("heif-enc"), "-q", str(q), inp, "-o", dest]
                if target.key == "avif":
                    cmd.insert(1, "--avif")
                job.run(cmd, timeout=1800)
            elif tool == "cwebp":
                job.run([which("cwebp"), "-quiet", "-q", str(q), "-metadata", "exif,icc,xmp",
                         inp, "-o", dest], timeout=1800)
            elif tool == "magick":
                frame = inp + ("[0]" if target.key not in ("gif", "webp") and
                               s_ext in ("gif", "tiff", "psd", "ico") else "")
                cmd = [which("magick"), frame, "-auto-orient"]
                if target.key in ("jpg", "webp", "avif", "heic", "jxl"):
                    cmd += ["-quality", str(q)]
                if target.key == "jpg":
                    cmd += ["-background", "white", "-alpha", "remove", "-alpha", "off"]
                cmd.append("%s:%s" % (_MAGICK_NAME.get(target.key, target.key.upper()), dest))
                job.run(cmd, timeout=1800)
            elif tool.startswith("ffmpeg:"):
                enc = ff_has(*tool[7:].split("|"))
                cmd = [which("ffmpeg"), "-v", "error", "-y", "-i", inp, "-frames:v", "1"]
                if enc == "libjxl":
                    d = 0.0 if q >= 100 else round(0.1 + (100 - q) * 0.09, 2)
                    cmd += ["-c:v", enc, "-distance", str(d)]
                elif enc == "libwebp":
                    cmd += ["-c:v", enc, "-quality", str(q)]
                elif enc in ("libsvtav1", "libaom-av1"):
                    cmd += ["-c:v", enc, "-crf", str(min(63, round((100 - q) * 2))),
                            "-pix_fmt", "yuv420p", "-still-picture", "1"]
                    if enc == "libaom-av1":
                        cmd += ["-cpu-used", "6", "-row-mt", "1"]
                elif enc == "mjpeg":
                    cmd += ["-c:v", enc, "-q:v", str(max(2, round((100 - q) / 5))), "-pix_fmt", "yuvj444p"]
                else:
                    cmd += ["-c:v", enc]
                if target.key in ("avif",):
                    cmd += ["-f", "avif"]
                elif target.key in ("png", "bmp", "tiff", "jpg", "webp", "jxl", "gif"):
                    cmd += ["-update", "1", "-f", "image2"]
                cmd.append(dest)
                job.run(cmd, timeout=1800)
            elif tool == "qt":
                img = _qt_read(inp)
                from PySide6.QtGui import QImageWriter
                fmt = {"jpg": "jpeg"}.get(target.key, target.key)
                if target.key == "jpg" and img.hasAlphaChannel():
                    from PySide6.QtGui import QImage, QPainter
                    from PySide6.QtCore import Qt
                    flat = QImage(img.size(), QImage.Format_RGB32)
                    flat.fill(Qt.white)
                    pt = QPainter(flat)
                    pt.drawImage(0, 0, img)
                    pt.end()
                    img = flat
                w = QImageWriter(dest, fmt.encode())
                w.setQuality(q)
                if not w.write(img):
                    raise ConvertError(w.errorString())
            if os.path.isfile(dest) and os.path.getsize(dest) > 0:
                if tool == "qt" and target.key == "jpg":
                    _copy_exif(src, dest)
                return tool
            errors.append("%s made an empty file" % tool)
        except Cancelled:
            raise
        except (ConvertError, OSError) as exc:
            errors.append("%s: %s" % (tool if not tool.startswith("ffmpeg") else "FFmpeg", exc))
    _unlink(dest)
    raise ConvertError("; ".join(errors) or "No program here can write %s." % target.label)


def _copy_exif(src, dest):
    """Qt drops EXIF: put the original's back (orientation reset, the pixels are already turned)."""
    if _norm(ext_of(src)) != "jpg":
        return
    try:
        from caracal.explorer import pictures
        seg = pictures.exif_segment(src)
        if seg:
            pictures.put_exif(dest, pictures.reset_orientation(seg))
    except (OSError, ImportError):
        pass


# -- music and video --------------------------------------------------------------------------

AUDIO_RATES = {  # quality -> (mp3 kbit, aac kbit, opus kbit, vorbis -q)
    "small": (128, 128, 96, 3), "balanced": (192, 192, 128, 5), "high": (320, 256, 192, 8)}


def _audio_args(key, quality):
    mp3, aac, opus, vorbis = AUDIO_RATES.get(quality, AUDIO_RATES["balanced"])
    if key == "mp3":
        return ["-c:a", ff_has("libmp3lame", "libshine"), "-b:a", "%dk" % mp3]
    if key == "m4a":
        return ["-c:a", ff_has("libfdk_aac", "aac"), "-b:a", "%dk" % aac]
    if key == "opus":
        enc = ff_has("libopus", "opus")
        return ["-c:a", enc, "-b:a", "%dk" % opus] + (["-strict", "-2"] if enc == "opus" else [])
    if key == "ogg":
        enc = ff_has("libvorbis", "vorbis")
        return ["-c:a", enc, "-q:a", str(vorbis)] + (["-strict", "-2", "-ac", "2"] if enc == "vorbis" else [])
    if key == "flac":
        return ["-c:a", "flac"]
    if key == "wav":
        return ["-c:a", "pcm_s16le"]
    raise ConvertError("Unknown audio format %s" % key)


def _audio_cmd(src, part, target, opts, src_info):
    ff = which("ffmpeg")
    base = [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src, "-map_metadata", "0"]
    art = target.key in ("mp3", "m4a", "flac") and _has_cover(src_info)
    maps = ["-map", "0:a:0"]
    if art:
        maps += ["-map", "0:v:0", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
    else:
        maps += ["-vn"]
    fmt = {"m4a": "ipod", "opus": "opus", "ogg": "ogg", "mp3": "mp3", "flac": "flac", "wav": "wav"}[target.key]
    extra = ["-id3v2_version", "3"] if target.key == "mp3" else []
    return base + maps + ["-sn", "-dn"] + _audio_args(target.key, opts.quality) + extra + \
        ["-f", fmt, "-progress", "pipe:1", "-nostats", part], art


def _has_cover(info):
    return bool(info) and info.get("_cover", False)


VIDEO_CRF = {  # quality -> crf per encoder
    "libx264": {"small": 26, "balanced": 23, "high": 19},
    "libx265": {"small": 30, "balanced": 27, "high": 23},
    "libvpx-vp9": {"small": 37, "balanced": 32, "high": 27},
    "libsvtav1": {"small": 40, "balanced": 34, "high": 28},
    "libaom-av1": {"small": 38, "balanced": 32, "high": 26},
}


def _video_cmd(src, part, target, opts, info):
    ff = which("ffmpeg")
    q = opts.quality if opts.quality in QUALITIES else "balanced"
    cmd = [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src, "-map_metadata", "0"]
    key = target.key
    if key == "mkv":
        return cmd + ["-map", "0", "-c", "copy", "-f", "matroska", "-progress", "pipe:1",
                      "-nostats", part]
    if key == "gif":
        w = min(640, info.get("width") or 640)
        vf = ("fps=12,scale=%d:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];"
              "[b][p]paletteuse=dither=bayer:bayer_scale=4" % w)
        return cmd + ["-map", "0:V:0", "-vf", vf, "-loop", "0", "-f", "gif", "-progress", "pipe:1",
                      "-nostats", part]
    pixels = (info.get("width") or 1920) * (info.get("height") or 1080)
    if key == "mp4":
        enc = ff_has("libx264", "libopenh264")
        if enc == "libx264":
            v = ["-c:v", enc, "-preset", "medium", "-crf", str(VIDEO_CRF[enc][q]), "-pix_fmt", "yuv420p"]
        elif enc == "libopenh264":
            rate = {"small": 2.5, "balanced": 4, "high": 6}[q] * pixels
            v = ["-c:v", enc, "-b:v", str(int(rate)), "-pix_fmt", "yuv420p"]
        else:
            raise ConvertError("Your FFmpeg can't make H.264 video.")
        a = ["-c:a", "aac", "-b:a", "192k"]
        tail = ["-movflags", "+faststart", "-f", "mp4"]
    elif key == "mp4-hevc":
        enc = ff_has("libx265")
        if not enc:
            raise ConvertError("Your FFmpeg can't make H.265 video.")
        v = ["-c:v", enc, "-preset", "medium", "-crf", str(VIDEO_CRF[enc][q]), "-pix_fmt", "yuv420p",
             "-tag:v", "hvc1", "-x265-params", "log-level=error"]
        a = ["-c:a", "aac", "-b:a", "192k"]
        tail = ["-movflags", "+faststart", "-f", "mp4"]
    elif key == "webm":
        v = ["-c:v", "libvpx-vp9", "-crf", str(VIDEO_CRF["libvpx-vp9"][q]), "-b:v", "0",
             "-row-mt", "1", "-deadline", "good", "-cpu-used", "2"]
        a = _audio_args("opus", "balanced")
        tail = ["-f", "webm"]
    elif key == "mkv-av1":
        enc = ff_has("libsvtav1", "libaom-av1")
        if enc == "libsvtav1":
            v = ["-c:v", enc, "-crf", str(VIDEO_CRF[enc][q]), "-preset", "8"]
        elif enc == "libaom-av1":
            v = ["-c:v", enc, "-crf", str(VIDEO_CRF[enc][q]), "-b:v", "0", "-cpu-used", "6", "-row-mt", "1"]
        else:
            raise ConvertError("Your FFmpeg can't make AV1 video.")
        v += ["-pix_fmt", "yuv420p10le" if enc == "libsvtav1" else "yuv420p"]
        a = _audio_args("opus", "balanced")
        tail = ["-f", "matroska"]
    else:
        raise ConvertError("Unknown video format %s" % key)
    maps = ["-map", "0:V:0", "-map", "0:a?"]      # V: not a cover picture
    even = ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]   # 4:2:0 video needs even sizes
    return cmd + maps + even + v + a + ["-sn", "-dn"] + tail + ["-progress", "pipe:1", "-nostats", part]


def _source_info(src):
    raw = ffprobe(src)
    info = media_info(src, raw)
    info["_cover"] = any(s.get("codec_type") == "video" and (s.get("disposition") or {}).get("attached_pic")
                         for s in raw.get("streams", []))
    return info


# -- checking ---------------------------------------------------------------------------------

def verify(src, out, target, job, src_info=None, full=True):
    """Raise ConvertError when out isn't a complete, readable copy of src as target."""
    if not os.path.isfile(out):
        raise ConvertError("The new file isn't there.")
    if os.path.getsize(out) == 0:
        raise ConvertError("The new file is empty.")
    if target.kind == "image":
        try:
            want = src_info if src_info else image_size(src, job)
        except ConvertError as exc:
            raise ConvertError("Couldn't read the original's size to compare (%s)." % exc) from exc
        try:
            got = image_size(out, job, full=full)
        except ConvertError as exc:
            raise ConvertError("The new picture can't be opened (%s)." % exc) from exc
        if tuple(got) != tuple(want) and tuple(got) != tuple(reversed(want)):
            raise ConvertError("The new picture is %d×%d but the original is %d×%d." % (*got, *want))
        return
    info = src_info or media_info(src)
    try:
        new = media_info(out)
    except ConvertError as exc:
        raise ConvertError("The new file can't be opened (%s)." % exc) from exc
    if target.kind == "video":
        if not new["video"]:
            raise ConvertError("The new file has no picture.")
        if target.key != "gif" and info.get("audio") and not new["audio"]:
            raise ConvertError("The new file has no sound.")
        if target.key not in ("gif",) and info.get("audio_count", 0) > new.get("audio_count", 0):
            raise ConvertError("The new file has %d sound track(s), the original %d."
                               % (new["audio_count"], info["audio_count"]))
    elif not new["audio"]:
        raise ConvertError("The new file has no sound.")
    d0, d1 = info.get("duration"), new.get("duration")
    if d0 and d0 > 0.5:
        if not d1:
            raise ConvertError("The new file's length can't be read.")
        slack = max(1.5, d0 * (0.03 if target.key == "gif" else 0.01))
        if abs(d1 - d0) > slack:
            raise ConvertError("The new file is %s long but the original is %s." % (_hms(d1), _hms(d0)))
    if full:
        job.run([which("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-i", out, "-map", "0:v?",
                 "-map", "0:a?", "-f", "null", "-"], timeout=max(600, int((d0 or 0) * 3)))


def _hms(s):
    s = int(round(s))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


# -- one file ---------------------------------------------------------------------------------

def convert_one(src, target, opts, job, progress=None, trash=None):
    """Convert src; returns a Result. trash(path) moves a file to the Trash (needed only for
    remove_original with remove_to_trash). Never raises for ordinary failures."""
    res = Result(src)
    if same_format(src, target):
        res.skipped = True
        res.error = "Already %s." % target.label
        return res
    d = opts.out_dir or os.path.dirname(src)
    dest = unique(dest_for(src, target, d))
    part = part_for(dest)
    st = None
    try:
        st = os.stat(src)
        if target.kind == "image":
            with tempfile.TemporaryDirectory(prefix="caracal-convert-") as tmp:
                tool = _encode_image(src, part, target, opts, job, tmp)
                if progress:
                    progress(0.8)
                if tool == "cjxl" and opts.jxl_lossless_jpeg and _norm(ext_of(src)) == "jpg":
                    res.notes.append("repacked without loss")
                try:
                    src_size = image_size(src, job)
                except ConvertError:
                    src_size = None
                _check(res, opts, lambda: verify(src, part, target, job, src_info=src_size,
                                                 full=opts.full_check and opts.remove_original))
        else:
            info = _source_info(src)
            if target.kind == "audio" and not info["audio"]:
                raise ConvertError("There's no sound in this file.")
            if target.kind == "video" and not info["video"]:
                raise ConvertError("There's no picture in this file.")
            dur = info.get("duration")
            prog = (lambda f: progress(f * 0.85)) if progress else None
            if target.kind == "audio":
                cmd, art = _audio_cmd(src, part, target, opts, info)
                try:
                    job.run(cmd, progress=prog, duration=dur)
                except ConvertError:
                    if not art:
                        raise
                    info["_cover"] = False          # the cover picture didn't fit: try without
                    cmd, _ = _audio_cmd(src, part, target, opts, info)
                    job.run(cmd, progress=prog, duration=dur)
                    res.notes.append("cover picture left out")
            else:
                job.run(_video_cmd(src, part, target, opts, info), progress=prog, duration=dur)
            if progress:
                progress(0.87)
            _check(res, opts, lambda: verify(src, part, target, job, src_info=info,
                                             full=opts.full_check and opts.remove_original))
        if job.cancelled:
            raise Cancelled()
        try:
            os.chmod(part, st.st_mode & 0o777)
        except OSError:
            pass
        if opts.keep_dates:
            try:
                os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass
        with _PLACE:
            dest = unique(dest)        # something may have appeared meanwhile
            os.replace(part, dest)
        res.output = dest
    except Cancelled:
        _unlink(part)
        res.error = "Cancelled."
        return res
    except (ConvertError, OSError) as exc:
        _unlink(part)
        res.error = str(exc) or exc.__class__.__name__
        return res
    if opts.remove_original:
        _remove_original(res, opts, trash)
    if progress:
        progress(1.0)
    return res


FATAL = ("isn't there", "is empty", "can't be opened", "has no picture", "has no sound")


def _check(res, opts, fn):
    """Run the check. Removing the original: any doubt fails. Keeping it: only an unreadable
    file fails; a smaller doubt (say, half a second shorter) becomes a note."""
    try:
        fn()
        res.verified = True
    except ConvertError as exc:
        if opts.remove_original or any(f in str(exc) for f in FATAL):
            raise
        res.notes.append(str(exc))


def _remove_original(res, opts, trash):
    src = res.source
    try:
        # last look: the original hasn't changed since we read it
        if not os.path.isfile(src):
            res.kept_reason = "the original has gone"
            return
        if opts.remove_to_trash:
            if trash is None:
                raise OSError("no Trash available")
            trash(src)
        else:
            os.unlink(src)
        res.removed = True
    except OSError as exc:
        res.kept_reason = "couldn't remove it (%s)" % (exc.strerror or exc)
        return
    # "photo.jpg" → "photo (2).jpg" happened only because the original was there: tidy it
    want = dest_for(src, _target_of(res.output), os.path.dirname(res.output))
    with _PLACE:
        if res.output != want and not os.path.exists(want):
            try:
                os.rename(res.output, want)
                res.output = want
            except OSError:
                pass


def _target_of(path):
    e = ext_of(path)
    return Target(e, "", e, e)


def plan(paths, target):
    """(to_convert, skipped) for the chosen target: only files of its kind (videos may become
    audio), not already in that format."""
    todo, skip = [], []
    for p in paths:
        k = kind_of(p)
        ok = (k == target.kind) or (target.kind == "audio" and k == "video")
        if not ok:
            skip.append((p, "not a %s" % {"image": "picture", "audio": "music file",
                                           "video": "video"}[target.kind]))
        elif same_format(p, target):
            skip.append((p, "already %s" % target.label))
        else:
            todo.append(p)
    return todo, skip


def workers_for(target, count):
    if target.kind == "video":
        return 1
    cpus = os.cpu_count() or 2
    return max(1, min(count, max(1, cpus // 2), 4))


def warm():
    """Ask the programs what they can do now (in a background thread) so the menu opens fast."""
    for fn in (magick_formats, ffmpeg_encoders, heif_encoders, heif_decoders, qt_formats):
        try:
            fn()
        except Exception:  # noqa: BLE001 - only a head start
            pass
