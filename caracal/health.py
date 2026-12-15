# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Per-drive health: a short history of drops and reconnects, how fast the drive answers
(rolling), and an on-demand speed test. Kept in ~/.local/share/caracal/health.json (this
computer only; not part of settings export). Qt-free."""

import json
import os
import threading
import time

MAX_EVENTS = 60
MAX_SAMPLES = 120
_lock = threading.Lock()


def path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "caracal", "health.json")


def _load():
    try:
        with open(path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def _entry(data, drive_id):
    e = data.setdefault(drive_id, {})
    e.setdefault("events", [])
    e.setdefault("samples", [])
    return e


def record_state(drive_id, state, now=None):
    """Note a state change (connected / disconnected / failed / not responding). Repeats of
    the last state are ignored. Returns True when something was recorded."""
    now = now or time.time()
    with _lock:
        data = _load()
        e = _entry(data, drive_id)
        if e.get("last_state") == state:
            return False
        if e.get("last_state") is not None or state != "connected":
            e["events"].append([now, state])
            e["events"] = e["events"][-MAX_EVENTS:]
        e["last_state"] = state
        _save(data)
        return True


def record_latency(drive_id, seconds, now=None):
    now = now or time.time()
    with _lock:
        data = _load()
        e = _entry(data, drive_id)
        e["samples"].append([now, round(seconds, 4)])
        e["samples"] = e["samples"][-MAX_SAMPLES:]
        _save(data)


def summary(drive_id, now=None):
    """{events: [(time, state)], drops_24h, drops_7d, avg_ms, max_ms, samples, speed}."""
    now = now or time.time()
    e = _load().get(drive_id, {})
    events = [tuple(x) for x in e.get("events", [])]
    bad = ("disconnected", "failed", "not responding")
    samples = [s for _t, s in e.get("samples", [])]
    return {"events": events,
            "drops_24h": sum(1 for t, s in events if s in bad and now - t < 86400),
            "drops_7d": sum(1 for t, s in events if s in bad and now - t < 7 * 86400),
            "avg_ms": round(1000 * sum(samples) / len(samples), 1) if samples else None,
            "max_ms": round(1000 * max(samples), 1) if samples else None,
            "samples": len(samples), "speed": e.get("speed")}


def probe(mount_point, timeout=5.0):
    """Seconds a stat of the drive takes, or None if it didn't answer in time."""
    box = {}

    def run():
        t = time.monotonic()
        try:
            os.stat(mount_point)
            os.listdir(mount_point)
        except OSError:
            box["err"] = True
        box["t"] = time.monotonic() - t
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    if "t" not in box or box.get("err"):
        return None
    return box["t"]


def speed_test(folder, size=64 * 1024 * 1024, should_stop=lambda: False,
               progress=lambda phase, frac: None, drive_id=None):
    """Write `size` bytes to a temporary file in folder, read them back (bypassing the page
    cache as far as Linux allows), delete it. Returns {write_mbs, read_mbs}. A read-only
    drive is read-tested with its largest file up to `size`."""
    chunk = 1024 * 1024
    data = os.urandom(chunk)
    name = os.path.join(folder, ".caracal-speedtest-%d.tmp" % os.getpid())
    result = {}
    wrote = False
    try:
        t = time.monotonic()
        with open(name, "wb") as fh:
            wrote = True                      # from here on the file is ours to delete
            n = 0
            while n < size:
                if should_stop():
                    raise InterruptedError()
                fh.write(data)
                n += chunk
                progress("write", n / size)
            fh.flush()
            os.fsync(fh.fileno())
        result["write_mbs"] = round(size / 1e6 / max(1e-6, time.monotonic() - t), 1)
        target = name
    except PermissionError:
        target = _largest_file(folder)
        if target is None:
            raise
    except BaseException:
        if wrote:
            try:
                os.unlink(name)
            except OSError:
                pass
        raise
    try:
        with open(target, "rb") as fh:
            try:
                os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except (OSError, AttributeError):
                pass
            t = time.monotonic()
            n = 0
            while n < size:
                if should_stop():
                    raise InterruptedError()
                buf = fh.read(chunk)
                if not buf:
                    break
                n += len(buf)
                progress("read", n / size)
            result["read_mbs"] = round(n / 1e6 / max(1e-6, time.monotonic() - t), 1)
    finally:
        if wrote:
            try:
                os.unlink(name)
            except OSError:
                pass
    if drive_id:
        with _lock:
            data_ = _load()
            _entry(data_, drive_id)["speed"] = dict(result, at=time.time())
            _save(data_)
    return result


def _largest_file(folder):
    best = None
    try:
        with os.scandir(folder) as it:
            for e in it:
                try:
                    if e.is_file() and (best is None or e.stat().st_size > best[0]):
                        best = (e.stat().st_size, e.path)
                except OSError:
                    continue
    except OSError:
        return None
    return best[1] if best else None
