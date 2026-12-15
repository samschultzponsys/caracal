# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Quick picture actions: rotate, resize (as copies) and convert. JPEG photos keep their
EXIF details (date taken, camera, GPS) with the orientation reset, so they don't turn twice."""

import os
import struct

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QImageReader, QImageWriter, QTransform

EDIT_EXTS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif", "heic", "heif", "avif"}
FORMATS = {"jpg": ("JPEG", "jpg"), "png": ("PNG", "png"), "webp": ("WEBP", "webp")}
SIZES = (800, 1280, 1920, 2560, 3840)


class PictureError(Exception):
    pass


def editable(path):
    return path.rsplit(".", 1)[-1].lower() in EDIT_EXTS and os.path.isfile(path)


def _is_jpeg(path):
    return path.rsplit(".", 1)[-1].lower() in ("jpg", "jpeg")


def _load(path):
    r = QImageReader(path)
    r.setAutoTransform(True)        # apply the camera's orientation first
    img = r.read()
    if img.isNull():
        raise PictureError("%s: %s" % (os.path.basename(path), r.errorString()))
    return img


# -- EXIF (JPEG APP1) -----------------------------------------------------------

def exif_segment(path):
    """The raw APP1 "Exif" segment (marker included) of a JPEG, or None."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(256 * 1024)
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xD9, 0xDA):
            break
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
            return data[i:i + 2 + length]
        i += 2 + length
    return None


def reset_orientation(segment):
    """The segment with IFD0's Orientation (0x0112) set to 1 (normal)."""
    seg = bytearray(segment)
    tiff = 10                       # FF E1 len(2) "Exif\0\0"
    if len(seg) < tiff + 8:
        return bytes(seg)
    order = seg[tiff:tiff + 2]
    e = "<" if order == b"II" else ">" if order == b"MM" else None
    if e is None:
        return bytes(seg)
    ifd = tiff + struct.unpack(e + "I", seg[tiff + 4:tiff + 8])[0]
    if ifd + 2 > len(seg):
        return bytes(seg)
    n = struct.unpack(e + "H", seg[ifd:ifd + 2])[0]
    for k in range(n):
        ent = ifd + 2 + k * 12
        if ent + 12 > len(seg):
            break
        if struct.unpack(e + "H", seg[ent:ent + 2])[0] == 0x0112:
            seg[ent + 8:ent + 10] = struct.pack(e + "H", 1)
    return bytes(seg)


def put_exif(path, segment):
    """Insert an EXIF segment right after SOI of a JPEG we just wrote."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] != b"\xff\xd8":
        return
    i = 2
    # skip a JFIF APP0 Qt writes, drop any APP1 Exif it wrote
    out = bytearray(b"\xff\xd8")
    while i + 4 <= len(data) and data[i] == 0xFF and data[i + 1] in (0xE0, 0xE1):
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if data[i + 1] == 0xE0:
            out += data[i:i + 2 + length]
        i += 2 + length
    out += segment + data[i:]
    tmp = path + ".caracal-part"
    with open(tmp, "wb") as fh:
        fh.write(out)
    os.replace(tmp, path)


def _save(img, dest, fmt, exif_from=None, quality=92):
    tmp = dest + ".caracal-part"
    w = QImageWriter(tmp, fmt.encode())
    if fmt in ("JPEG", "WEBP"):
        w.setQuality(quality)
        if fmt == "JPEG" and img.hasAlphaChannel():
            flat = QImage(img.size(), QImage.Format_RGB32)
            flat.fill(Qt.white)
            from PySide6.QtGui import QPainter
            p = QPainter(flat)
            p.drawImage(0, 0, img)
            p.end()
            img = flat
    if not w.write(img):
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise PictureError("%s: %s" % (os.path.basename(dest), w.errorString()))
    os.replace(tmp, dest)
    seg = exif_from if isinstance(exif_from, bytes) else \
        exif_segment(exif_from) if exif_from and _is_jpeg(exif_from) else None
    if fmt == "JPEG" and seg:
        put_exif(dest, reset_orientation(seg))


def _format_of(path):
    ext = path.rsplit(".", 1)[-1].lower()
    return {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "bmp": "BMP",
            "tif": "TIFF", "tiff": "TIFF", "gif": "PNG"}.get(ext)


def unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s (%d)%s" % (base, n, ext)):
        n += 1
    return "%s (%d)%s" % (base, n, ext)


def rotate(path, degrees):
    """Turn a picture in place (90 = right, -90 = left)."""
    fmt = _format_of(path)
    if fmt is None or path.lower().endswith(".gif"):
        raise PictureError("%s can't be turned here." % os.path.basename(path))
    img = _load(path).transformed(QTransform().rotate(degrees), Qt.SmoothTransformation)
    st = os.stat(path)
    backup = path + ".caracal-orig"
    os.replace(path, backup)
    try:
        _save(img, path, fmt, exif_from=exif_segment(backup) if _is_jpeg(path) else None,
              quality=95)
        os.chmod(path, st.st_mode & 0o7777)
    except Exception:
        os.replace(backup, path)
        raise
    os.unlink(backup)
    return path


def resize(path, max_edge):
    """A smaller copy next to the original: "name (1920 px).jpg"."""
    img = _load(path)
    if max(img.width(), img.height()) <= max_edge:
        raise PictureError("%s is already %d×%d." % (os.path.basename(path), img.width(), img.height()))
    small = img.scaled(max_edge, max_edge, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    fmt = _format_of(path) or "JPEG"
    base, ext = os.path.splitext(path)
    if fmt not in ("JPEG", "PNG", "WEBP", "BMP", "TIFF"):
        fmt, ext = "JPEG", ".jpg"
    dest = unique("%s (%d px)%s" % (base, max_edge, ext if path[-4:].lower() != ".gif" else ".png"))
    _save(small, dest, fmt if not dest.endswith(".png") else "PNG", exif_from=path)
    return dest


def convert(path, to):
    """A copy in another format ("jpg", "png", "webp")."""
    fmt, ext = FORMATS[to]
    base = os.path.splitext(path)[0]
    dest = unique("%s.%s" % (base, ext))
    _save(_load(path), dest, fmt, exif_from=path)
    return dest


def run_many(fn, paths, *args):
    done, errors = [], []
    for p in paths:
        try:
            done.append(fn(p, *args))
        except (PictureError, OSError) as exc:
            errors.append(str(exc))
    return done, errors
