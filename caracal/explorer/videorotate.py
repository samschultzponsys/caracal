# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Right-click a video → Video → Rotate right / left / 180°.

Lossless and quick: ffmpeg copies the streams unchanged and only sets the video's rotation
(the "display matrix" every player, phone and Caracal's own preview follow), so a 4 GB
video turns in seconds and loses nothing. Rotations add up (right twice = 180°).
"""
import os
import subprocess
from functools import lru_cache

EXTS = {"mp4", "m4v", "mov", "3gp", "mkv", "webm"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def is_rotatable(path):
    return os.path.splitext(path)[1].lower().lstrip(".") in EXTS and not os.path.isdir(path)


def ffmpeg():
    from caracal import convert
    return convert.which("ffmpeg")


def ffprobe():
    exe = ffmpeg()
    if not exe:
        return None
    cand = os.path.join(os.path.dirname(exe), "ffprobe" + (".exe" if os.name == "nt" else ""))
    if os.path.isfile(cand):
        return cand
    import shutil
    return shutil.which("ffprobe")


@lru_cache(maxsize=None)
def _has_display_rotation(exe):
    try:
        out = subprocess.run([exe, "-hide_banner", "-h", "full"], capture_output=True,
                             text=True, timeout=20, creationflags=_NO_WINDOW).stdout
    except Exception:
        return False
    return "display_rotation" in out


def current_rotation(path):
    """The video's rotation now, in degrees counter-clockwise (ffmpeg's display matrix)."""
    probe = ffprobe()
    if not probe:
        return 0
    try:
        out = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream_side_data=rotation:stream_tags=rotate",
                              "-of", "default=nw=1", path], capture_output=True, text=True,
                             timeout=30, creationflags=_NO_WINDOW).stdout
    except Exception:
        return 0
    for line in out.splitlines():
        k, _, v = line.partition("=")
        try:
            if k.strip() == "rotation":
                return int(round(float(v)))
            if k.strip().endswith("rotate"):          # old tag: clockwise
                return -int(round(float(v)))
        except ValueError:
            continue
    return 0


def normalize(deg):
    """-180 < deg <= 180."""
    deg %= 360
    return deg - 360 if deg > 180 else deg


def command(exe, src, dst, ccw, display_rotation=True):
    """ffmpeg command that copies src to dst with rotation `ccw` (degrees counter-clockwise)."""
    if display_rotation:
        return [exe, "-hide_banner", "-loglevel", "error", "-y", "-display_rotation:v:0",
                str(ccw), "-i", src, "-map", "0", "-c", "copy", "-map_metadata", "0", dst]
    # ffmpeg before 6.1: the old "rotate" tag (clockwise), MP4/MOV only
    return [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0",
            "-c", "copy", "-map_metadata", "0", "-metadata:s:v:0", "rotate=%d" % (-ccw % 360),
            dst]


def rotate(path, clockwise):
    """Turn one video `clockwise` degrees (90, -90, 180). Replaces the file. Raises on error."""
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg isn't installed")
    new = normalize(current_rotation(path) - clockwise)
    base, ext = os.path.splitext(path)
    tmp = base + ".caracal-rotating" + ext
    try:
        r = subprocess.run(command(exe, path, tmp, new, _has_display_rotation(exe)),
                           capture_output=True, text=True, timeout=3600,
                           creationflags=_NO_WINDOW)
        if r.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) == 0:
            raise RuntimeError((r.stderr or "ffmpeg failed").strip().splitlines()[-1]
                               if (r.stderr or "").strip() else "ffmpeg failed")
        try:
            st = os.stat(path)
            os.chmod(tmp, st.st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def run_many(paths, clockwise):
    done, errors = [], []
    for p in paths:
        try:
            rotate(p, clockwise)
            done.append(p)
        except Exception as e:      # noqa: BLE001 - shown to the user
            errors.append("%s: %s" % (os.path.basename(p), e))
    return done, errors
