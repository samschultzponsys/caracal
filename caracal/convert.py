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


PDF_EXTS = {"pdf"}
DOCUMENT_EXTS = {"doc", "docx", "odt", "rtf", "wpd", "pages", "fodt", "dotx", "dot", "ott",
                 "md", "markdown", "tex", "rst", "org"}
EBOOK_EXTS = {"epub", "mobi", "azw", "azw3", "fb2", "lit", "pdb", "lrf", "snb", "tcr"}
SPREADSHEET_EXTS = {"xls", "xlsx", "ods", "xlsm", "fods", "numbers", "ots", "xltx"}
PRESENTATION_EXTS = {"ppt", "pptx", "odp", "pps", "ppsx", "fodp", "key", "otp", "potx"}
OFFICE_KINDS = ("document", "spreadsheet", "presentation", "ebook")


@dataclass(frozen=True)
class Target:
    key: str        # unique id within its kind, e.g. "jxl", "mp4-hevc"
    kind: str       # image / audio / video / pdf / document / spreadsheet / presentation
    label: str      # menu text
    ext: str        # file extension written ("" = the original's)
    note: str = ""  # shown in the menu after the label
    fmt: str = ""   # the format actually made, when key is a preset ("jpg-share" → "jpg")
    suffix: str = ""          # added to the name: "photo (small).jpg"
    removable: bool = True    # offered under "Convert and remove original"
    srcs: tuple = ()          # kinds of file it takes (default: its own kind)
    preset: tuple = ()        # Options fields it forces, as (name, value) pairs
    folder: bool = False      # makes a folder of files (one per page)

    @property
    def format(self):
        return self.fmt or self.key

    @property
    def sources(self):
        return self.srcs or (self.kind,)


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
    Target("jpg-share", "image", "JPEG for sharing", "jpg", "1920 px, no location", fmt="jpg",
           suffix=" (small)", removable=False,
           preset=(("max_edge", 1920), ("strip", True), ("quality", "balanced"))),
)
AUDIO_TARGETS = (
    Target("mp3", "audio", "MP3", "mp3", "plays everywhere"),
    Target("m4a", "audio", "AAC (.m4a)", "m4a", "Apple, phones"),
    Target("opus", "audio", "Opus", "opus", "smallest"),
    Target("ogg", "audio", "Ogg Vorbis", "ogg"),
    Target("flac", "audio", "FLAC", "flac", "lossless"),
    Target("wav", "audio", "WAV", "wav", "uncompressed"),
)
AUDIO_TARGETS = tuple(Target(t.key, t.kind, t.label, t.ext, t.note, srcs=("audio", "video"))
                      for t in AUDIO_TARGETS)
VIDEO_TARGETS = (
    Target("mp4", "video", "MP4 (H.264)", "mp4", "plays everywhere"),
    Target("mp4-hevc", "video", "MP4 (H.265 / HEVC)", "mp4", "half the size"),
    Target("webm", "video", "WebM (VP9)", "webm", "for the web"),
    Target("mkv-av1", "video", "MKV (AV1)", "mkv", "smallest, slow"),
    Target("mkv", "video", "MKV (same streams)", "mkv", "fast, no quality loss"),
    Target("gif", "video", "Animated GIF", "gif", "short clips"),
    Target("mp4-share", "video", "MP4 for sharing", "mp4", "720p, small", fmt="mp4",
           suffix=" (small)", removable=False,
           preset=(("max_height", 720), ("quality", "small"), ("strip", True))),
    Target("nosound", "video", "Same video without sound", "", "fast, no quality loss",
           suffix=" (no sound)", removable=False),
    Target("frame", "video", "Picture from the video (JPEG)", "jpg", "a frame from 10% in",
           removable=False),
)
PDF_TARGETS = (
    Target("pages-png", "pdf", "PNG pictures, one per page", "png", folder=True, removable=False),
    Target("pages-jpg", "pdf", "JPEG pictures, one per page", "jpg", folder=True, removable=False),
    Target("split", "pdf", "Separate PDFs, one per page", "pdf", folder=True, removable=False),
    Target("txt", "pdf", "Text (.txt)", "txt", "the words only", removable=False),
    Target("docx", "pdf", "Word (.docx)", "docx", "editable, via LibreOffice", removable=False),
)
DOCUMENT_TARGETS = (
    Target("pdf", "document", "PDF", "pdf", "for sharing and printing"),
    Target("docx", "document", "Word (.docx)", "docx"),
    Target("odt", "document", "OpenDocument (.odt)", "odt"),
    Target("rtf", "document", "Rich text (.rtf)", "rtf"),
    Target("txt", "document", "Plain text (.txt)", "txt", "words only", removable=False),
    Target("md", "document", "Markdown (.md)", "md", removable=False),
    Target("html", "document", "Web page (.html)", "html", removable=False),
    Target("epub", "document", "E-book (.epub)", "epub", removable=False),
)
EBOOK_TARGETS = (
    Target("epub", "ebook", "EPUB", "epub", "most e-readers"),
    Target("azw3", "ebook", "Kindle (.azw3)", "azw3"),
    Target("mobi", "ebook", "Kindle, older (.mobi)", "mobi"),
    Target("pdf", "ebook", "PDF", "pdf", removable=False),
    Target("docx", "ebook", "Word (.docx)", "docx", removable=False),
    Target("txt", "ebook", "Plain text (.txt)", "txt", "words only", removable=False),
)
SPREADSHEET_TARGETS = (
    Target("pdf", "spreadsheet", "PDF", "pdf", "for sharing and printing", removable=False),
    Target("xlsx", "spreadsheet", "Excel (.xlsx)", "xlsx"),
    Target("ods", "spreadsheet", "OpenDocument (.ods)", "ods"),
    Target("csv", "spreadsheet", "CSV", "csv", "first sheet only", removable=False),
)
PRESENTATION_TARGETS = (
    Target("pdf", "presentation", "PDF", "pdf", "for sharing and printing", removable=False),
    Target("pptx", "presentation", "PowerPoint (.pptx)", "pptx"),
    Target("odp", "presentation", "OpenDocument (.odp)", "odp"),
)
ALL_TARGETS = (IMAGE_TARGETS + AUDIO_TARGETS + VIDEO_TARGETS + PDF_TARGETS + DOCUMENT_TARGETS
               + SPREADSHEET_TARGETS + PRESENTATION_TARGETS + EBOOK_TARGETS)
TARGETS = {(t.kind, t.key): t for t in ALL_TARGETS}
KIND_NAMES = {"image": "picture", "audio": "music file", "video": "video", "pdf": "PDF",
              "document": "document", "spreadsheet": "spreadsheet",
              "presentation": "presentation", "ebook": "e-book"}

QUALITIES = ("small", "balanced", "high")
IMAGE_QUALITY = {"small": 75, "balanced": 88, "high": 95}


def ext_of(path):
    name = os.path.basename(path)
    return name.rsplit(".", 1)[-1].lower() if "." in name.lstrip(".") else ""


def kind_of(path):
    """"image", "audio", "video", "pdf", "document", "spreadsheet", "presentation" or None,
    from the file name."""
    e = ext_of(path)
    for kind, exts in (("image", IMAGE_EXTS), ("audio", AUDIO_EXTS), ("video", VIDEO_EXTS),
                       ("pdf", PDF_EXTS), ("document", DOCUMENT_EXTS),
                       ("spreadsheet", SPREADSHEET_EXTS), ("presentation", PRESENTATION_EXTS),
                       ("ebook", EBOOK_EXTS)):
        if e in exts:
            return kind
    return None


def same_format(path, target):
    e = ext_of(path)
    if target.suffix or target.folder or target.kind == "pdf":
        return False
    if target.kind in OFFICE_KINDS:
        return e == target.ext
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
    "soffice": ("libreoffice-writer libreoffice-calc libreoffice-impress",
                "libreoffice-writer libreoffice-calc libreoffice-impress"),
    "pandoc": ("pandoc", "pandoc"),
    "ebook-convert": ("calibre", "calibre"),
    "pdftoppm": ("poppler-utils", "poppler-utils"),
    "pdftotext": ("poppler-utils", "poppler-utils"),
    "pdfseparate": ("poppler-utils", "poppler-utils"),
    "pdfunite": ("poppler-utils", "poppler-utils"),
}
WINGET = {"ffmpeg": "Gyan.FFmpeg", "magick": "ImageMagick.ImageMagick",
          "pandoc": "JohnMacFarlane.Pandoc", "ebook-convert": "calibre.calibre",
          "soffice": "TheDocumentFoundation.LibreOffice"}


@lru_cache(maxsize=None)
def which(tool):
    if tool == "soffice":
        p = shutil.which("soffice") or shutil.which("libreoffice")
        if not p and os.name == "nt":
            for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
                cand = os.path.join(base, "LibreOffice", "program", "soffice.exe")
                if base and os.path.isfile(cand):
                    return cand
        return p
    if tool == "magick" and os.name == "nt":
        return shutil.which("magick")     # Windows' own convert.exe formats disks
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
    if os.name == "nt":
        ids = sorted({WINGET[t] for t in tools if t in WINGET})
        return ("winget install " + " ".join(ids)) if ids else ""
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
    if target.kind in OFFICE_KINDS or (target.kind == "pdf" and target.key == "docx"):
        srcs = [s_ for s_ in sources if kind_of(s_) in target.sources] or [None]
        if not any(engines_for(s_ and ext_of(s_), target) for s_ in srcs):
            return False, "Needs %s." % _engine_hint(target), install_hint(_engine_pkgs(target))
        return True, "", ""
    if target.kind == "pdf":
        tool = {"pages-png": "pdftoppm", "pages-jpg": "pdftoppm", "split": "pdfseparate",
                "txt": "pdftotext"}[target.key]
        if tool == "pdfseparate" and craft("pdfcraft"):
            return True, "", ""
        if not which(tool):
            return False, "Needs %s (Poppler)." % tool, install_hint([tool])
        return True, "", ""
    if target.key == "frame" or target.key == "nosound":
        if not which("ffmpeg"):
            return False, "FFmpeg isn't installed.", install_hint(["ffmpeg"])
        return True, "", ""
    if target.kind in ("audio", "video"):
        if not which("ffmpeg"):
            return False, "FFmpeg isn't installed.", install_hint(["ffmpeg"])
        need = {"mp4": ("libx264", "libopenh264", "h264_vaapi"), "mp4-hevc": ("libx265", "hevc_vaapi"),
                "webm": ("libvpx-vp9",), "mkv-av1": ("libsvtav1", "libaom-av1", "librav1e"),
                "mp3": ("libmp3lame", "libshine"), "m4a": ("aac", "libfdk_aac"),
                "opus": ("libopus", "opus"), "ogg": ("libvorbis", "vorbis"), "gif": ("gif",)}
        enc = need.get(target.format)
        if enc and not ff_has(*enc):
            if target.key == "mp4-hevc":
                return False, ("Your FFmpeg can't make H.265 video (Fedora: install ffmpeg from "
                               "RPM Fusion)."), ""
            return False, "Your FFmpeg can't make %s." % target.label, ""
        return True, "", ""
    tools = ENCODERS[target.format]
    if target.format == "heic" and which("heif-enc") and "HEIC" not in heif_encoders():
        # ImageMagick uses the same libheif, so it can't either
        from caracal import deps
        return False, ("Your libheif has no HEIC encoder (%s)." % (
            "install libheif-freeworld from RPM Fusion" if deps.is_fedora_like()
            else "install libheif-plugin-x265")), ""
    if not any(_encoder_ok(t, target.format) for t, _ in tools):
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

    _tmp = None

    def tempdir(self):
        """A folder for this job's scratch files (LibreOffice's profile), removed by close()."""
        with self._lock:
            if self._tmp is None:
                self._tmp = tempfile.mkdtemp(prefix="caracal-job-")
            return self._tmp

    def close(self):
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def cancel(self):
        self.cancelled = True
        with self._lock:
            for p in list(self._procs):
                try:
                    p.kill()
                except OSError:
                    pass

    def run(self, cmd, timeout=None, progress=None, duration=None, env=None):
        """Run cmd; raise ConvertError with its last error lines when it fails. With progress
        and duration, cmd is an FFmpeg command and progress(fraction) is called as it goes."""
        if self.cancelled:
            raise Cancelled()
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, errors="replace",
                                 env=dict(os.environ, **env) if env else None)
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
    max_edge: int = 0                  # pictures: longest side in pixels (0 = as is)
    max_height: int = 0                # videos: 720 = 720p, the short side (0 = as is)
    strip: bool = False                # leave out location, camera and other details
    normalize: bool = False            # music/sound: even out the volume (EBU R128)
    office_tool: str = "auto"          # auto (a Craft app first) / craft / libreoffice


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
    if target.folder:
        return os.path.join(d, "%s (pages)" % base)
    return os.path.join(d, "%s%s.%s" % (base, target.suffix, target.ext or ext_of(src)))


# several files convert at once: picking a free name and moving into it happen under this lock
# (and each run has its own part file) so two "photo.*" can't both become "photo.jpg"
_PLACE = threading.Lock()


def part_for(dest, folder=False):
    d, name = os.path.split(dest)
    base, ext = os.path.splitext(name) if not folder else (name, "")
    return os.path.join(d, ".%s.caracal-part-%s%s" % (base, os.urandom(3).hex(), ext))


def _discard(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        _unlink(path)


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
            "vcodec": v.get("codec_name"), "acodecs": [a.get("codec_name") for a in auds],
            "sample_rate": _int((auds[0] if auds else {}).get("sample_rate"))}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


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
    fmt = target.format
    s_ext = _norm(ext_of(src))
    resize, strip = opts.max_edge > 0, opts.strip
    lossless = opts.jxl_lossless_jpeg and not resize and not strip
    rotated = s_ext == "jpg" and jpeg_orientation(src) not in (0, 1)
    errors = []
    png = None
    order = list(ENCODERS[fmt])
    if s_ext == "gif" and fmt in ("webp", "avif", "jxl"):
        order.sort(key=lambda td: td[0] not in ("magick", "cjxl"))   # keep the animation
    for tool, direct in order:
        if job.cancelled:
            raise Cancelled()
        if not _encoder_ok(tool, fmt):
            continue
        _unlink(dest)
        try:
            # the input this encoder gets: the original when it can read it (without losing the
            # camera's turn), else a decoded PNG
            def decoded():
                nonlocal png
                if not png:
                    png = decode_image(src, job, tmpdir)
                    if resize:
                        png = _shrink_png(png, opts.max_edge, tmpdir)
                return png
            if tool == "magick":
                inp = src if magick_can(s_ext, "r") else decoded()
            elif tool == "qt":
                inp = src if _qt_reads(s_ext) and not resize else decoded()
            elif tool == "cjxl" and s_ext == "jpg" and lossless:
                inp = src                          # repack the JPEG itself, bit for bit
            elif tool.startswith("ffmpeg"):
                inp = src if s_ext in ("png", "bmp", "ppm") and not resize else decoded()
            else:
                inp = src if direct and s_ext in direct and not (rotated or resize or strip) \
                    else decoded()
            if tool == "cjxl":
                cmd = [which("cjxl"), inp, dest]
                if inp == src and s_ext == "jpg" and lossless:
                    cmd += ["--lossless_jpeg=1"]
                else:
                    cmd += ["-q", str(q)]
                job.run(cmd, timeout=1800)
            elif tool == "avifenc":
                job.run([which("avifenc"), "-q", str(q), "-s", "6", inp, dest], timeout=1800)
            elif tool == "heif-enc":
                cmd = [which("heif-enc"), "-q", str(q), inp, "-o", dest]
                if fmt == "avif":
                    cmd.insert(1, "--avif")
                job.run(cmd, timeout=1800)
            elif tool == "cwebp":
                job.run([which("cwebp"), "-quiet", "-q", str(q), "-metadata", "icc" if strip else "exif,icc,xmp",
                         inp, "-o", dest], timeout=1800)
            elif tool == "magick":
                frame = inp + ("[0]" if fmt not in ("gif", "webp") and
                               s_ext in ("gif", "tiff", "psd", "ico") else "")
                cmd = [which("magick"), frame, "-auto-orient"]
                if resize and inp == src:
                    cmd += ["-resize", "%dx%d>" % (opts.max_edge, opts.max_edge)]
                if strip:
                    cmd += ["-strip"]
                if fmt in ("jpg", "webp", "avif", "heic", "jxl"):
                    cmd += ["-quality", str(q)]
                if fmt == "jpg":
                    cmd += ["-background", "white", "-alpha", "remove", "-alpha", "off"]
                cmd.append("%s:%s" % (_MAGICK_NAME.get(fmt, fmt.upper()), dest))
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
                if fmt in ("avif",):
                    cmd += ["-f", "avif"]
                elif fmt in ("png", "bmp", "tiff", "jpg", "webp", "jxl", "gif"):
                    cmd += ["-update", "1", "-f", "image2"]
                cmd.append(dest)
                job.run(cmd, timeout=1800)
            elif tool == "qt":
                img = _qt_read(inp)
                from PySide6.QtGui import QImageWriter
                fmt = {"jpg": "jpeg"}.get(fmt, fmt)
                if fmt == "jpg" and img.hasAlphaChannel():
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
                if tool == "qt" and fmt == "jpg" and not strip:
                    _copy_exif(src, dest)
                return tool
            errors.append("%s made an empty file" % tool)
        except Cancelled:
            raise
        except (ConvertError, OSError) as exc:
            errors.append("%s: %s" % (tool if not tool.startswith("ffmpeg") else "FFmpeg", exc))
    _unlink(dest)
    raise ConvertError("; ".join(errors) or "No program here can write %s." % target.label)


def _shrink_png(png, edge, tmpdir):
    """The decoded picture made to fit edge×edge (never bigger)."""
    from PySide6.QtCore import Qt
    img = _qt_read(png)
    if max(img.width(), img.height()) <= edge:
        return png
    out = os.path.join(tmpdir, "resized.png")
    small = img.scaled(edge, edge, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if not small.save(out, "PNG"):
        raise ConvertError("Couldn't make the picture smaller.")
    return out


def fitted(size, edge):
    """(w, h) after fitting into edge×edge without growing."""
    w, h = size
    if not edge or max(w, h) <= edge:
        return w, h
    f = edge / max(w, h)
    return max(1, round(w * f)), max(1, round(h * f))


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
    base = [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src,
            "-map_metadata", "-1" if opts.strip else "0"]
    art = target.key in ("mp3", "m4a", "flac") and _has_cover(src_info) and not opts.strip
    maps = ["-map", "0:a:0"]
    if art:
        maps += ["-map", "0:v:0", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
    else:
        maps += ["-vn"]
    fmt = {"m4a": "ipod", "opus": "opus", "ogg": "ogg", "mp3": "mp3", "flac": "flac", "wav": "wav"}[target.key]
    extra = ["-id3v2_version", "3"] if target.key == "mp3" else []
    extra += _loudnorm(opts, src_info, target.key)
    return base + maps + ["-sn", "-dn"] + _audio_args(target.key, opts.quality) + extra + \
        ["-f", fmt, "-progress", "pipe:1", "-nostats", part], art


def _loudnorm(opts, info, key):
    """Even out the volume (EBU R128, -16 LUFS: what streaming services use)."""
    if not opts.normalize:
        return []
    rate = 48000 if key in ("opus", "webm", "mkv-av1") else (info or {}).get("sample_rate") or 48000
    return ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", str(min(int(rate), 96000))]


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
    meta = ["-map_metadata", "-1", "-map_chapters", "-1"] if opts.strip else ["-map_metadata", "0"]
    key = target.format
    if key == "frame":
        at = "%.3f" % ((info.get("duration") or 0) * 0.1)
        return [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", at, "-i", src,
                "-map", "0:V:0", "-frames:v", "1", "-q:v", "2", "-update", "1", "-f", "image2",
                "-c:v", "mjpeg", "-pix_fmt", "yuvj444p", part]
    cmd = [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src] + meta
    if key == "nosound":
        return cmd + ["-map", "0", "-map", "-0:a", "-c", "copy", "-progress", "pipe:1",
                      "-nostats", part]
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
        a = ["-c:a", "aac", "-b:a", "128k" if q == "small" else "192k"]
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
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2"       # 4:2:0 video needs even sizes
    if opts.max_height:
        m = int(opts.max_height)                  # the short side, so phone videos work too
        vf = ("scale=w='if(gt(iw,ih),-2,min(iw,%d))':h='if(gt(iw,ih),min(ih,%d),-2)':"
              "flags=lanczos," % (m, m)) + vf
    if info.get("audio"):
        a = a + _loudnorm(opts, info, key)
    return cmd + maps + ["-vf", vf] + v + a + ["-sn", "-dn"] + tail + ["-progress", "pipe:1", "-nostats", part]


def _source_info(src):
    raw = ffprobe(src)
    info = media_info(src, raw)
    info["_cover"] = any(s.get("codec_type") == "video" and (s.get("disposition") or {}).get("attached_pic")
                         for s in raw.get("streams", []))
    return info


# -- checking ---------------------------------------------------------------------------------

def verify(src, out, target, job, src_info=None, full=True, tol=0):
    """Raise ConvertError when out isn't a complete, readable copy of src as target. tol: how
    many pixels a made-smaller picture may be off (rounding differs between programs)."""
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
        def near(a, b):
            return all(abs(x - y) <= tol for x, y in zip(a, b))
        if not near(got, want) and not near(got, tuple(reversed(want))):
            raise ConvertError("The new picture is %d×%d but the original is %d×%d." % (*got, *want))
        return
    info = src_info or media_info(src)
    if target.format == "frame":
        try:
            check_image(out, job)
        except ConvertError as exc:
            raise ConvertError("The new picture can't be opened (%s)." % exc) from exc
        return
    try:
        new = media_info(out)
    except ConvertError as exc:
        raise ConvertError("The new file can't be opened (%s)." % exc) from exc
    if target.format == "nosound":
        if not new["video"]:
            raise ConvertError("The new file has no picture.")
        if new["audio"]:
            raise ConvertError("The new file still has sound.")
    elif target.kind == "video":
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
    if target.preset:
        import dataclasses
        opts = dataclasses.replace(opts, **dict(target.preset))
    if not target.removable:
        import dataclasses
        opts = dataclasses.replace(opts, remove_original=False)
    d = opts.out_dir or os.path.dirname(src)
    dest = unique(dest_for(src, target, d))
    part = part_for(dest, target.folder)
    st = None
    try:
        st = os.stat(src)
        if target.kind == "pdf" or target.kind in OFFICE_KINDS:
            _document(src, part, target, opts, job, res, progress)
        elif target.kind == "image":
            with tempfile.TemporaryDirectory(prefix="caracal-convert-") as tmp:
                tool = _encode_image(src, part, target, opts, job, tmp)
                if progress:
                    progress(0.8)
                if tool == "cjxl" and opts.jxl_lossless_jpeg and _norm(ext_of(src)) == "jpg" \
                        and not opts.max_edge and not opts.strip:
                    res.notes.append("repacked without loss")
                try:
                    src_size = fitted(image_size(src, job), opts.max_edge)
                except ConvertError:
                    src_size = None
                tol = 1 if opts.max_edge else 0
                _check(res, opts, lambda: verify(src, part, target, job, src_info=src_size,
                                                 full=opts.full_check and opts.remove_original,
                                                 tol=tol))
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
            if not target.folder:
                os.chmod(part, st.st_mode & 0o777)
        except OSError:
            pass
        if opts.keep_dates and not target.folder:
            try:
                os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass
        with _PLACE:
            dest = unique(dest)        # something may have appeared meanwhile
            os.replace(part, dest)
        res.output = dest
    except Cancelled:
        _discard(part)
        res.error = "Cancelled."
        return res
    except (ConvertError, OSError) as exc:
        _discard(part)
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
        if kind_of(p) not in target.sources:
            skip.append((p, "not a %s" % KIND_NAMES[target.kind]))
        elif same_format(p, target):
            skip.append((p, "already %s" % target.label))
        else:
            todo.append(p)
    return todo, skip


def workers_for(target, count):
    if target.kind == "video" or target.kind in OFFICE_KINDS or \
            (target.kind == "pdf" and target.key == "docx"):
        return 1      # FFmpeg uses every core; LibreOffice runs one at a time
    cpus = os.cpu_count() or 2
    return max(1, min(count, max(1, cpus // 2), 4))


def warm():
    """Ask the programs what they can do now (in a background thread) so the menu opens fast."""
    for fn in (magick_formats, ffmpeg_encoders, heif_encoders, heif_decoders, qt_formats):
        try:
            fn()
        except Exception:  # noqa: BLE001 - only a head start
            pass


# -- PDFs and office documents ----------------------------------------------------------------

def pdf_pages(path):
    """Number of pages (pdfinfo), or None when pdfinfo isn't there."""
    exe = shutil.which("pdfinfo")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, path], capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"^Pages:\s+(\d+)", p.stdout, re.M)
    if p.returncode != 0 or not m:
        raise ConvertError("not a readable PDF (%s)" % ((p.stderr.strip().splitlines() or ["?"])[-1]))
    return int(m.group(1))


def check_pdf(path, pages=None):
    """Raise ConvertError unless path is a complete PDF (with `pages` pages, if given)."""
    with open(path, "rb") as fh:
        head = fh.read(5)
        fh.seek(max(0, os.path.getsize(path) - 2048))
        tail = fh.read()
    if head != b"%PDF-" or b"%%EOF" not in tail:
        raise ConvertError("the PDF is cut short")
    n = pdf_pages(path)
    if n is not None and pages is not None and n != pages:
        raise ConvertError("the PDF has %d pages, expected %d" % (n, pages))
    if n == 0:
        raise ConvertError("the PDF has no pages")
    return n


def _check_office(path, ext):
    import zipfile
    if ext == "pdf":
        check_pdf(path)
    elif ext in ("docx", "xlsx", "pptx", "odt", "ods", "odp"):
        try:
            with zipfile.ZipFile(path) as zf:
                bad = zf.testzip()
                names = set(zf.namelist())
        except (zipfile.BadZipFile, OSError) as exc:
            raise ConvertError("the new file is damaged (%s)" % exc) from exc
        if bad:
            raise ConvertError("the new file is damaged (%s)" % bad)
        if not ({"[Content_Types].xml", "mimetype"} & names):
            raise ConvertError("the new file isn't a document")
    elif ext in ("epub", "htmlz"):
        try:
            with zipfile.ZipFile(path) as zf:
                if zf.testzip() or not any(n.lower().endswith((".html", ".xhtml", ".htm"))
                                           for n in zf.namelist()):
                    raise ConvertError("the new e-book is damaged")
        except zipfile.BadZipFile as exc:
            raise ConvertError("the new e-book is damaged (%s)" % exc) from exc
    elif ext in ("azw3", "mobi"):
        with open(path, "rb") as fh:
            head = fh.read(68)
        if head[60:68] != b"BOOKMOBI":
            raise ConvertError("the new Kindle book is damaged")
    elif os.path.getsize(path) == 0:
        raise ConvertError("The new file is empty.")


def _soffice(src, ext, job, outdir, infilter=None):
    """LibreOffice → outdir/<name>.<ext>. Each job has its own LibreOffice profile, so this works
    while LibreOffice is open."""
    from urllib.parse import quote
    profile = os.path.join(job.tempdir(), "lo-profile")
    url = "file://" + quote(profile if os.name != "nt" else "/" + profile.replace("\\", "/"))
    filt = {"txt": "txt:Text (encoded):UTF8", "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1"
            }.get(ext, ext)
    cmd = [which("soffice"), "-env:UserInstallation=" + url, "--headless", "--norestore",
           "--nolockcheck"]
    if infilter:
        cmd.append("--infilter=" + infilter)
    job.run(cmd + ["--convert-to", filt, "--outdir", outdir, src], timeout=600)
    out = os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + "." + ext)
    if not os.path.isfile(out):
        raise ConvertError("LibreOffice couldn't convert it.")
    return out


def _document(src, part, target, opts, job, res, progress):
    """PDF and office conversions. Writes part (a file, or a folder for one-per-page)."""
    if target.kind in OFFICE_KINDS or target.key == "docx":
        _office(src, part, target, opts, job, res, progress)
        return
    if target.key == "txt":
        job.run([which("pdftotext"), "-layout", "-enc", "UTF-8", src, part], timeout=600)
        if not os.path.isfile(part):
            raise ConvertError("pdftotext made nothing.")
        if not open(part, "rb").read(4096).strip(b"\x0c\n\r\t "):
            res.notes.append("no text found — a scanned PDF has only pictures of pages")
        return
    pages = pdf_pages(src)
    os.makedirs(part)
    base = os.path.splitext(os.path.basename(src))[0]
    if target.key == "split":
        if which("pdfseparate"):
            job.run([which("pdfseparate"), src, os.path.join(part, base + " - page %d.pdf")],
                    timeout=1800)
        else:
            job.run(list(craft("pdfcraft")) + ["split", src, "--every", "1", "--out-dir", part],
                    timeout=1800)
    else:
        dpi = {"small": 100, "balanced": 150, "high": 300}.get(opts.quality, 150)
        cmd = [which("pdftoppm"), "-r", str(dpi)]
        cmd += ["-png"] if target.key == "pages-png" else ["-jpeg", "-jpegopt", "quality=90"]
        job.run(cmd + [src, os.path.join(part, base + " - page")], timeout=3600)
    made = sorted(os.listdir(part))
    if pages is not None and len(made) != pages:
        raise ConvertError("made %d files for %d pages" % (len(made), pages))
    if not made:
        raise ConvertError("nothing was made")
    for i, name in enumerate(made):
        f = os.path.join(part, name)
        try:
            if target.key == "split":
                check_pdf(f, 1)
            elif opts.full_check:
                check_image(f, job)
            elif not _tail_ok(f, _norm(ext_of(f))):
                raise ConvertError("cut short")
        except ConvertError as exc:
            raise ConvertError("%s: %s" % (name, exc)) from exc
        if progress:
            progress(0.8 + 0.2 * (i + 1) / len(made))
    res.verified = True
    res.notes.append("%d page%s" % (len(made), "" if len(made) == 1 else "s"))


# -- combine into one PDF ---------------------------------------------------------------------

PAGE_SIZES = ("fit", "a4", "letter")


def combine_pdf(paths, dest, job, page="fit", progress=None):
    """Pictures and PDFs, in the order given, as one PDF at dest (never overwritten: a free name
    is used). Returns a Result whose source is the first file."""
    res = Result(paths[0] if paths else "")
    dest = unique(dest)
    part = part_for(dest)
    try:
        with tempfile.TemporaryDirectory(prefix="caracal-combine-") as tmp:
            pieces, expect = [], 0
            run = []                       # consecutive pictures go in one Qt-made PDF
            n = len(paths)

            def flush():
                nonlocal expect
                if run:
                    out = os.path.join(tmp, "pics-%d.pdf" % len(pieces))
                    _pictures_pdf(list(run), out, job, tmp, page)
                    pieces.append(out)
                    expect += len(run)
                    run.clear()
            for i, p in enumerate(paths):
                if job.cancelled:
                    raise Cancelled()
                k = kind_of(p)
                if k == "pdf":
                    flush()
                    pieces.append(p)
                    np_ = pdf_pages(p)
                    expect = None if np_ is None or expect is None else expect + np_
                elif k == "image":
                    run.append(p)
                else:
                    res.notes.append("left out %s (not a picture or PDF)" % os.path.basename(p))
                if progress:
                    progress(0.8 * (i + 1) / max(1, n))
            flush()
            if not pieces:
                raise ConvertError("No pictures or PDFs to combine.")
            if len(pieces) == 1:
                shutil.copyfile(pieces[0], part)
            else:
                exe = which("pdfunite")
                if exe:
                    job.run([exe] + pieces + [part], timeout=1800)
                elif craft("pdfcraft"):
                    job.run(list(craft("pdfcraft")) + ["combine"] + pieces + ["--out", part],
                            timeout=1800)
                else:
                    raise ConvertError("Combining PDFs needs pdfunite (Poppler) or PdfCraft.")
            check_pdf(part, expect)
        res.verified = True
        with _PLACE:
            dest = unique(dest)
            os.replace(part, dest)
        res.output = dest
    except Cancelled:
        _unlink(part)
        res.error = "Cancelled."
    except (ConvertError, OSError) as exc:
        _unlink(part)
        res.error = str(exc)
    if progress:
        progress(1.0)
    return res


def _pictures_pdf(paths, out, job, tmp, page):
    """One page per picture, made with Qt (photos are stored as JPEG inside)."""
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter
    w = QPdfWriter(out)
    w.setCreator("Caracal")
    painter = None
    try:
        for i, p in enumerate(paths):
            if job.cancelled:
                raise Cancelled()
            ext = _norm(ext_of(p))
            src = p if _qt_reads(ext) else decode_image(p, job, tmp)
            img = _qt_read(src)
            if page == "fit":
                dpi = 150
                size = QPageSize(QSizeF(img.width() * 72 / dpi, img.height() * 72 / dpi),
                                 QPageSize.Point, "", QPageSize.ExactMatch)
                layout = QPageLayout(size, QPageLayout.Portrait, QMarginsF(0, 0, 0, 0))
            else:
                size = QPageSize(QPageSize.A4 if page == "a4" else QPageSize.Letter)
                orient = QPageLayout.Landscape if img.width() > img.height() else QPageLayout.Portrait
                layout = QPageLayout(size, orient, QMarginsF(28, 28, 28, 28), QPageLayout.Point)
            w.setPageLayout(layout)
            if painter is None:
                painter = QPainter(w)
                if not painter.isActive():
                    raise ConvertError("Couldn't write the PDF.")
            else:
                w.newPage()
            area = painter.viewport()
            scaled = QSizeF(img.width(), img.height()).scaled(QSizeF(area.width(), area.height()),
                                                              Qt.KeepAspectRatio)
            x = area.x() + (area.width() - scaled.width()) / 2
            y = area.y() + (area.height() - scaled.height()) / 2
            painter.drawImage(QRectF(x, y, scaled.width(), scaled.height()), img)
    finally:
        if painter is not None:
            painter.end()



# -- the Craft apps (WordCraft, PdfCraft) as alternatives to LibreOffice and Poppler --------
#
# WordCraft's command line (documented): `wordcraft-cli convert IN OUT [--strict]`, formats by
# extension; exit 0 written, 1 unreadable/usage, 3 refused by --strict (something would be
# left out). `wordcraft-cli text IN` prints the plain text. PdfCraft: `pdfcraft-cli combine
# A B --out C`, `pdfcraft-cli split IN --every N --out-dir DIR`. GridCraft and DeckCraft
# document no file conversion yet, so spreadsheets and presentations stay with LibreOffice.

WORDCRAFT_IN = {"docx", "doc", "odt", "rtf", "html", "htm", "md", "markdown", "tex", "txt"}
WORDCRAFT_OUT = {"docx", "pdf", "odt", "rtf", "html", "md", "tex", "txt", "png"}
PANDOC_FMT = {"md": "markdown", "markdown": "markdown", "docx": "docx", "odt": "odt",
              "rtf": "rtf", "html": "html", "htm": "html", "tex": "latex", "epub": "epub",
              "rst": "rst", "org": "org", "fb2": "fb2", "txt": "plain"}
PANDOC_IN = {"md", "markdown", "docx", "odt", "rtf", "html", "htm", "tex", "epub", "rst", "org",
             "fb2"}
PANDOC_OUT = {"md", "docx", "odt", "rtf", "html", "tex", "epub", "rst", "org", "fb2", "txt"}
LIBREOFFICE_IN = (DOCUMENT_EXTS | SPREADSHEET_EXTS | PRESENTATION_EXTS | {"html", "htm", "txt",
                                                                          "csv", "pdf"}) \
    - {"md", "markdown", "tex", "rst", "org"}
LIBREOFFICE_OUT = {"pdf", "docx", "odt", "rtf", "txt", "html", "epub", "xlsx", "ods", "csv",
                   "pptx", "odp"}
CALIBRE_IN = EBOOK_EXTS | {"docx", "odt", "rtf", "txt", "html", "htm", "md", "markdown", "pdf",
                           "htmlz", "txtz", "cbz", "cbr"}
CALIBRE_OUT = {"epub", "azw3", "mobi", "pdf", "docx", "txt", "fb2", "rtf", "htmlz", "pdb"}
ENGINE_NAMES = {"craft": "WordCraft", "pandoc": "Pandoc", "libreoffice": "LibreOffice",
                "calibre": "Calibre"}
OFFICE_TOOLS = ("auto", "craft", "pandoc", "libreoffice", "calibre")
MARKUP = {"md", "markdown", "tex", "rst", "org", "html", "htm", "fb2"}


@lru_cache(maxsize=None)
def craft(name):
    """The command (a tuple) that runs `<name>-cli`, or None. Looks on PATH, where the packages
    and tarballs put it, in ~/.cargo/bin, and inside an installed Flatpak."""
    exe = name + "-cli" + (".exe" if os.name == "nt" else "")
    p = shutil.which(exe)
    if p:
        return (p,)
    home = os.path.expanduser("~")
    title = name[:-5].title() + "Craft" if name.endswith("craft") else name
    for d in ("/opt/%s" % name, "/opt/%s" % title, "/usr/lib/%s" % name, "/usr/libexec/%s" % name,
              "/usr/lib64/%s" % name, os.path.join(home, ".cargo", "bin"),
              os.path.join(home, ".local", "bin"), os.path.join(home, ".local", "opt", name),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", title),
              os.path.join(os.environ.get("ProgramFiles", ""), title)):
        cand = os.path.join(d, exe)
        if d and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return (cand,)
    fp = shutil.which("flatpak")
    if fp:
        out = _quiet([fp, "list", "--app", "--columns=application"])
        for app in out.split():
            if app.lower().endswith("." + name):
                cmd = (fp, "run", "--filesystem=host", "--command=" + name + "-cli", app)
                if "convert" in _quiet(list(cmd) + ["--help"], timeout=30).lower():
                    return cmd
    return None


def _engine_ok(engine, src_ext, out, kind):
    def reads(exts):
        return src_ext is None or src_ext in exts
    if engine == "craft":
        return kind in ("document", "ebook") and bool(craft("wordcraft")) and out in WORDCRAFT_OUT \
            and reads(WORDCRAFT_IN)
    if engine == "pandoc":
        return kind in ("document", "ebook") and bool(which("pandoc")) and out in PANDOC_OUT \
            and reads(PANDOC_IN)
    if engine == "libreoffice":
        return bool(which("soffice")) and out in LIBREOFFICE_OUT and reads(LIBREOFFICE_IN)
    if engine == "calibre":
        return kind in ("document", "ebook") and bool(which("ebook-convert")) and \
            out in CALIBRE_OUT and reads(CALIBRE_IN)
    return False


def engines_for(src_ext, target, pref="auto"):
    """Programs that can make target from a src_ext file, best first. Automatic: WordCraft
    first when it's installed (it's what you chose to use), then Calibre for e-books, Pandoc for
    Markdown, HTML, LaTeX and the like, and LibreOffice for office layouts (it keeps pages,
    fonts and tables best). A chosen program goes first when it can do the job."""
    out, kind = target.ext, target.kind if target.kind != "pdf" else "document"
    if kind == "ebook" or out in ("epub", "azw3", "mobi", "fb2") or src_ext in EBOOK_EXTS:
        order = ["craft", "calibre", "pandoc", "libreoffice"]
    elif out in MARKUP or src_ext in MARKUP:
        order = ["craft", "pandoc", "libreoffice", "calibre"]
    else:
        order = ["craft", "libreoffice", "pandoc", "calibre"]
    if pref in order:
        order.remove(pref)
        order.insert(0, pref)
    return [e for e in order if _engine_ok(e, src_ext, out, kind)]


def _engine_hint(target):
    names = [ENGINE_NAMES[e] for e in ("craft", "pandoc", "libreoffice", "calibre")
             if _engine_ok_ignoring_install(e, target)]
    return " or ".join(names) if names else "a converter"


def _engine_ok_ignoring_install(engine, target):
    out, kind = target.ext, target.kind if target.kind != "pdf" else "document"
    table = {"craft": WORDCRAFT_OUT if kind in ("document", "ebook") else set(),
             "pandoc": PANDOC_OUT if kind in ("document", "ebook") else set(),
             "libreoffice": LIBREOFFICE_OUT,
             "calibre": CALIBRE_OUT if kind in ("document", "ebook") else set()}
    return out in table[engine]


def _engine_pkgs(target):
    tool = {"craft": None, "pandoc": "pandoc", "libreoffice": "soffice", "calibre": "ebook-convert"}
    return [tool[e] for e in ("pandoc", "libreoffice", "calibre")
            if tool[e] and _engine_ok_ignoring_install(e, target)][:1]


def _run_engine(engine, src, ext, job, outdir, target):
    base = os.path.splitext(os.path.basename(src))[0]
    out = os.path.join(outdir, base + "." + ext)
    if engine == "craft":
        cmd = list(craft("wordcraft")) + ["convert", src, out]
        if ext in ("pdf", "png"):
            cmd.append("--strict")       # refuse rather than leave out a character or picture
        job.run(cmd, timeout=600)
    elif engine == "pandoc":
        cmd = [which("pandoc"), "-f", PANDOC_FMT[ext_of(src)], "-t", PANDOC_FMT[ext], "-o", out,
               src]
        if ext in ("html", "tex", "rtf"):
            cmd.insert(1, "--standalone")
        if ext in ("md", "html", "rst", "org", "tex"):
            # keep the pictures: they go in a folder next to the new file
            media = os.path.join(outdir, base + " files")
            cmd.insert(1, "--extract-media=" + media)
        job.run(cmd, timeout=600)
    elif engine == "libreoffice":
        # a PDF opens in Draw by default; Writer's import makes it editable text
        return _soffice(src, ext, job, outdir,
                        infilter="writer_pdf_import" if ext_of(src) == "pdf" else None)
    elif engine == "calibre":
        env = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            # Calibre's PDF writer (Chromium) refuses to run as root without this
            env = {"QTWEBENGINE_CHROMIUM_FLAGS": "--no-sandbox"}
        job.run([which("ebook-convert"), src, out], timeout=1800, env=env)
    if not os.path.isfile(out):
        raise ConvertError("%s made nothing." % ENGINE_NAMES[engine])
    return out


def _office(src, part, target, opts, job, res, progress):
    order = engines_for(ext_of(src), target, opts.office_tool)
    if not order:
        raise ConvertError("Nothing here can convert %s to %s." % (ext_of(src).upper(), target.label))
    if opts.office_tool in ENGINE_NAMES and order[0] != opts.office_tool:
        res.notes.append("%s can't do this one" % ENGINE_NAMES[opts.office_tool])
    errors = []
    with tempfile.TemporaryDirectory(prefix="caracal-office-") as tmp:
        out = None
        for engine in order:
            for f in os.listdir(tmp):
                _discard(os.path.join(tmp, f))
            try:
                out = _run_engine(engine, src, target.ext, job, tmp, target)
                _check_office(out, target.ext)
                res.notes.append("made with %s" % ENGINE_NAMES[engine] + (
                    " (%s couldn't)" % ", ".join(e.split(":")[0] for e in errors) if errors else ""))
                break
            except Cancelled:
                raise
            except ConvertError as exc:
                errors.append("%s: %s" % (ENGINE_NAMES[engine], exc))
                out = None
        if out is None:
            raise ConvertError("; ".join(errors))
        if progress:
            progress(0.8)
        kind = target.kind if target.kind != "pdf" else "document"
        if target.ext not in ("png", "csv"):
            _check(res, opts, lambda: check_same_words(src, out, kind, job))
        shutil.move(out, part)
        extra = [f for f in os.listdir(tmp) if f.endswith(" files")]
        for f in extra:                        # pictures Pandoc saved beside a Markdown/HTML file
            dest = unique(os.path.join(os.path.dirname(part), f))
            shutil.move(os.path.join(tmp, f), dest)
            res.notes.append("pictures in “%s”" % os.path.basename(dest))


# -- does the new document say the same as the original? ------------------------------------

WORD_RE = re.compile(r"\w+", re.UNICODE)
TAG_RE = re.compile(r"<[^>]+>")
ZIP_TEXT = {
    "docx": re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$"),
    "xlsx": re.compile(r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$"),
    "pptx": re.compile(r"ppt/(slides/slide\d+|notesSlides/notesSlide\d+)\.xml$"),
    "odt": re.compile(r"content\.xml$"), "ods": re.compile(r"content\.xml$"),
    "odp": re.compile(r"content\.xml$"),
    "epub": re.compile(r".*\.x?html?$", re.I),
    "htmlz": re.compile(r".*\.x?html?$", re.I),
}


def _xml_text(data):
    import html as _html
    return _html.unescape(TAG_RE.sub(" ", data))


XLSX_T = re.compile(r"<t[^>]*>(.*?)</t>", re.S)
# e-book parts a converter rebuilds its own way (contents, title page, cover): not the text
EBOOK_FRAME = re.compile(r"(^|/)(nav|toc|titlepage|title_page|cover|copyright)[^/]*$", re.I)


def _zip_text(path, ext):
    import zipfile
    want = ZIP_TEXT[ext]
    parts = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            name = info.filename
            if not want.match(name) or info.file_size >= 200 * 1024 * 1024:
                continue
            if ext in ("epub", "htmlz") and EBOOK_FRAME.search(name):
                continue
            data = zf.read(info).decode("utf-8", "replace")
            if ext == "xlsx":
                # cell text only: not formulas, number formats or page-header settings
                data = " ".join(XLSX_T.findall(data))
            elif ext in ("ods", "odt", "odp"):
                body = data.find("<office:body")
                data = data[body:] if body >= 0 else data     # skip the style definitions
            parts.append(_xml_text(data))
    return " ".join(parts)


def document_text(path, job=None, kind=None):
    """The words in a document, or None when nothing here can read them."""
    e = ext_of(path)
    try:
        if e in ZIP_TEXT:
            return _zip_text(path, e)
        if e in ("txt", "md", "markdown", "csv", "tex", "rst", "org"):
            with open(path, "rb") as fh:
                return fh.read(64 * 1024 * 1024).decode("utf-8", "replace")
        if e in ("html", "htm", "fb2", "xml"):
            with open(path, "rb") as fh:
                return _xml_text(fh.read(64 * 1024 * 1024).decode("utf-8", "replace"))
        if e == "pdf" and which("pdftotext"):
            p = subprocess.run([which("pdftotext"), "-q", "-enc", "UTF-8", path, "-"],
                               capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
            if p.returncode == 0:
                return p.stdout.decode("utf-8", "replace")
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        return None
    except Exception as exc:  # zipfile.BadZipFile and friends
        raise ConvertError("can't read %s (%s)" % (os.path.basename(path), exc)) from exc
    if job is None:
        return None
    # anything else (legacy .doc/.xls/.ppt, RTF, Kindle books…): let a converter write it as
    # something readable, in a scratch folder
    kind = kind or kind_of(path) or "document"
    to = {"spreadsheet": "xlsx", "presentation": "pptx"}.get(kind, "txt")
    tgt = Target("text", kind if kind in OFFICE_KINDS else "document", "text", to)
    with tempfile.TemporaryDirectory(prefix="caracal-text-") as tmp:
        for engine in engines_for(e, tgt):
            try:
                made = _run_engine(engine, path, to, job, tmp, tgt)
                return document_text(made)
            except (ConvertError, OSError):
                continue
    return None


def compare_text(src_text, out_text, numbers=True):
    """(share of the original's words missing from the new file, how many words there were)."""
    from collections import Counter

    def words(t):
        w = [x.lower() for x in WORD_RE.findall(t or "")]
        return w if numbers else [x for x in w if not x.replace("_", "").isdigit()]
    a, b = Counter(words(src_text)), Counter(words(out_text))
    total = sum(a.values())
    if not total:
        return 0.0, 0
    missing = sum((a - b).values())
    return missing / total, total


MAX_MISSING = 0.02      # 2%: words split at line ends in PDFs, a field, a page number


def check_same_words(src, out, kind, job):
    """Raise ConvertError when the new document has lost words the original has."""
    a = document_text(src, job, kind)
    if a is None:
        raise ConvertError("Couldn't read the original's words to compare.")
    b = document_text(out, job, kind)
    if b is None:
        raise ConvertError("Couldn't read the new file's words to compare.")
    # spreadsheets: numbers are stored and shown differently (1.5 / 1.50), so compare words
    miss, total = compare_text(a, b, numbers=kind != "spreadsheet")
    if total and miss > MAX_MISSING and miss * total > 3:     # a title or two in a tiny file
        raise ConvertError("The new file is missing %d%% of the original's words." % round(miss * 100))
    return total


# -- installing what a conversion needs -------------------------------------------------------

# converter -> (what it's called, tools it provides, winget id or None). The names match the
# helper's CONVERTER_PACKAGES, which decides the actual packages.
CONVERTERS = {
    "imagemagick": ("ImageMagick", ("magick",), "ImageMagick.ImageMagick"),
    "jpegxl": ("JPEG XL tools", ("cjxl", "djxl"), None),
    "avif": ("AVIF tools", ("avifenc", "avifdec"), None),
    "heif": ("HEIC tools", ("heif-enc", "heif-dec"), None),
    "webp": ("WebP tools", ("cwebp", "dwebp"), None),
    "ffmpeg": ("FFmpeg", ("ffmpeg",), "Gyan.FFmpeg"),
    "poppler": ("Poppler PDF tools", ("pdftoppm", "pdftotext", "pdfseparate", "pdfunite"), None),
    "pandoc": ("Pandoc", ("pandoc",), "JohnMacFarlane.Pandoc"),
    "calibre": ("Calibre", ("ebook-convert",), "calibre.calibre"),
    "libreoffice-writer": ("LibreOffice Writer", ("soffice",), "TheDocumentFoundation.LibreOffice"),
    "libreoffice-calc": ("LibreOffice Calc", ("soffice",), "TheDocumentFoundation.LibreOffice"),
    "libreoffice-impress": ("LibreOffice Impress", ("soffice",), "TheDocumentFoundation.LibreOffice"),
}
_IMAGE_TOOL_CONVERTER = {"cjxl": "jpegxl", "djxl": "jpegxl", "avifenc": "avif", "avifdec": "avif",
                         "heif-enc": "heif", "heif-dec": "heif", "cwebp": "webp", "dwebp": "webp",
                         "magick": "imagemagick", "ffmpeg": "ffmpeg"}


def _fedora():
    from caracal import deps
    return deps.is_fedora_like()


def needs(target, sources=()):
    """Converters to install so target works for these files: [] when it already works or
    when nothing can be installed automatically (e.g. HEIC writing on Fedora needs RPM Fusion)."""
    ok, _why, _hint = availability(target, sources)
    if ok:
        return []
    win = os.name == "nt"

    def usable(names):
        return [n for n in names if not win or CONVERTERS[n][2]]
    if target.kind in ("audio", "video"):
        return usable(["ffmpeg"]) if not which("ffmpeg") else []
    if target.kind == "image":
        if target.format == "heic" and _fedora():
            return []          # Fedora's libheif can't write HEIC; that's libheif-freeworld
        want = []
        tools = ENCODERS[target.format]
        if not any(_encoder_ok(t, target.format) for t, _ in tools):
            for t, _ in tools:
                c = _IMAGE_TOOL_CONVERTER.get(t.split(":")[0])
                if c and usable([c]):
                    want.append(c)
                    break
        for src in sources:
            e = _norm(ext_of(src))
            if kind_of(src) == "image" and not can_read_image(e):
                if e == "heic" and _fedora():
                    continue   # Fedora's libheif can't read HEIC either (libheif-freeworld)
                for t in DECODERS.get(e, ("magick",)):
                    c = _IMAGE_TOOL_CONVERTER.get(t)
                    if c and usable([c]):
                        if c not in want:
                            want.append(c)
                        break
        return want
    if target.kind == "pdf" and target.key != "docx":
        return usable(["poppler"])
    # documents, e-books, spreadsheets, presentations: the smallest converter that can do it
    src_exts = {ext_of(s_) for s_ in sources if kind_of(s_) in target.sources} or {None}
    kind = target.kind if target.kind != "pdf" else "document"
    lo = {"spreadsheet": "libreoffice-calc", "presentation": "libreoffice-impress"}.get(
        kind, "libreoffice-writer")
    for conv, engine, outs, ins in (("pandoc", "pandoc", PANDOC_OUT, PANDOC_IN),
                                    ("calibre", "calibre", CALIBRE_OUT, CALIBRE_IN),
                                    (lo, "libreoffice", LIBREOFFICE_OUT, LIBREOFFICE_IN)):
        if engine in ("pandoc", "calibre") and kind not in ("document", "ebook"):
            continue
        if engine == "calibre" and kind != "ebook" and target.ext not in ("epub", "azw3", "mobi"):
            continue           # Calibre is big: only when it's the e-book tool
        if target.ext in outs and all(e is None or e in ins for e in src_exts) and usable([conv]):
            return [conv]
    return []


def describe(converters):
    return ", ".join(CONVERTERS[c][0] for c in converters)


def forget_tools():
    """Look for programs afresh (after installing some)."""
    for fn in (which, magick_formats, ffmpeg_encoders, _heif_codecs, craft, qt_formats):
        fn.cache_clear()
    if os.name == "nt":
        _refresh_windows_path()


def _refresh_windows_path():
    """winget adds programs to PATH for new processes only: read it again from the registry."""
    try:
        import winreg
    except ImportError:
        return
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE,
                       r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            continue
    if parts:
        os.environ["PATH"] = os.pathsep.join(parts + [os.environ.get("PATH", "")])


def winget_install(converters, job):
    """Windows: install with winget (it asks for permission itself when it needs to)."""
    exe = shutil.which("winget")
    if not exe:
        raise ConvertError("winget isn't available: install the programs yourself.")
    for c in converters:
        wid = CONVERTERS[c][2]
        if wid:
            job.run([exe, "install", "--id", wid, "-e", "--silent", "--accept-package-agreements",
                     "--accept-source-agreements"], timeout=3600)
    forget_tools()
