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
# containers with no rotation setting: turned by re-encoding into an MP4 copy
REENCODE = {"avi", "wmv", "asf", "flv", "mpg", "mpeg", "ts", "mts", "m2ts", "vob", "ogv", "divx"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _x(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def is_rotatable(path):
    return _x(path) in EXTS | REENCODE and not os.path.isdir(path)


def lossless(path):
    """Can it be turned without re-encoding (just its rotation setting)?"""
    return _x(path) in EXTS


def copy_path(path):
    """Where the re-encoded turned copy goes: "name (turned).mp4", numbered if taken."""
    base = os.path.splitext(path)[0] + " (turned)"
    p, n = base + ".mp4", 2
    while os.path.exists(p):
        p, n = "%s %d.mp4" % (base, n), n + 1
    return p


def reencode_command(exe, src, dst, clockwise, encoders=()):
    """ffmpeg command that turns src into an MP4 copy (H.264, high quality)."""
    vf = {90: "transpose=1", -90: "transpose=2", 180: "hflip,vflip"}[clockwise]
    video = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"] \
        if "libx264" in encoders or not encoders else ["-c:v", "mpeg4", "-q:v", "2"]
    return [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0",
            "-map", "0:a?", "-vf", vf] + video + ["-c:a", "aac", "-b:a", "192k",
                                                   "-movflags", "+faststart",
                                                   "-map_metadata", "0", dst]


class Cancelled(Exception):
    pass


def duration(path):
    """Seconds, or 0 when unknown."""
    probe = ffprobe()
    if not probe:
        return 0.0
    try:
        out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=nw=1:nk=1", path], capture_output=True,
                             text=True, timeout=30, creationflags=_NO_WINDOW).stdout
        return max(0.0, float(out.strip() or 0))
    except Exception:
        return 0.0


def reencode(path, clockwise, progress=None, cancelled=None):
    """AVI, WMV and the like: a turned MP4 copy next to the original. Returns its path.
    progress(fraction 0–1) as ffmpeg goes; cancelled() → True stops it (Cancelled)."""
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg isn't installed")
    from caracal import convert
    dst = copy_path(path)
    tmp = os.path.splitext(dst)[0] + ".caracal-rotating.mp4"
    total = duration(path)
    cmd = reencode_command(exe, path, tmp, clockwise, convert.ffmpeg_encoders())
    cmd[1:1] = ["-progress", "pipe:1", "-nostats"]
    try:
        import tempfile
        with tempfile.TemporaryFile() as errf:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, text=True,
                                    creationflags=_NO_WINDOW)
            for line in proc.stdout:
                if cancelled and cancelled():
                    proc.kill()
                    proc.wait()
                    raise Cancelled()
                k, _, v = line.strip().partition("=")
                if k == "out_time_us" and total > 0 and progress:
                    try:
                        progress(min(1.0, int(v) / 1e6 / total))
                    except ValueError:
                        pass
            proc.wait()
            errf.seek(0)
            err = errf.read().decode("utf-8", "replace").strip()
        if proc.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) == 0:
            raise RuntimeError(err.splitlines()[-1] if err else "ffmpeg failed")
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return dst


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


def run_many(paths, clockwise, report=None, cancelled=None):
    """(turned, errors, copies made). report(fraction, text) for a progress bar; cancelled()
    → True stops after (or during) the current file."""
    done, errors, copies = [], [], []
    n = len(paths)
    for i, p in enumerate(paths):
        if cancelled and cancelled():
            break
        label = "Turning %s%s" % (os.path.basename(p), " (%d of %d)" % (i + 1, n) if n > 1 else "")
        if report:
            report(i / n if n > 1 else -1, label)
        try:
            if lossless(p):
                rotate(p, clockwise)
            else:
                copies.append(reencode(
                    p, clockwise,
                    (lambda f, i=i: report((i + f) / n, "")) if report else None, cancelled))
            done.append(p)
        except Cancelled:
            break
        except Exception as e:      # noqa: BLE001 - shown to the user
            errors.append("%s: %s" % (os.path.basename(p), e))
    return done, errors, copies
