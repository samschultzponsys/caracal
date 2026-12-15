# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Scheduled folder backups (no Qt).

A job copies a folder to another place (a network drive, a USB disk…) on a schedule while
Caracal runs in the tray. Two modes:
- "snapshots": each run makes <dest>/<YYYY-MM-DD HH.MM>/, a full browsable copy; files that
  didn't change are hard links to the previous snapshot, so they take no extra space
  (falls back to copying where the destination can't hard-link). The newest `keep` stay.
- "mirror": <dest> is made to match the folder (files removed from the folder are removed
  from the backup too).
Jobs live in QSettings "backup/jobs" (JSON) and are passed in and out as dicts."""

import json
import os
import shutil
import time
import uuid

SCHEDULES = ("hourly", "daily", "weekly")
STAMP = "%Y-%m-%d %H.%M"
SKIP = (".caracal-", ".~lock.")


class BackupError(Exception):
    pass


def new_job(source, dest, name=None):
    return {"id": uuid.uuid4().hex, "name": name or os.path.basename(source.rstrip("/")) or source,
            "source": source, "dest": dest, "mode": "snapshots", "schedule": "daily",
            "time": "12:00", "weekday": 0, "keep": 10, "enabled": True,
            "last_run": 0, "last_result": "", "created": time.time()}


def load(settings):
    try:
        jobs = json.loads(settings.value("backup/jobs", "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [j for j in jobs if isinstance(j, dict) and j.get("id")]


def save(settings, jobs):
    settings.setValue("backup/jobs", json.dumps(jobs))


def validate(job):
    src, dest = job.get("source", ""), job.get("dest", "")
    if not src or not os.path.isabs(src) or not dest or not os.path.isabs(dest):
        raise BackupError("Choose the folder to back up and where to put the backup.")
    s, d = os.path.realpath(src).rstrip("/") + "/", os.path.realpath(dest).rstrip("/") + "/"
    if d.startswith(s) or s.startswith(d):
        raise BackupError("The backup can't go inside the folder it backs up (or the other "
                          "way round).")
    if job.get("schedule") not in SCHEDULES:
        raise BackupError("Unknown schedule.")
    if job.get("mode") not in ("snapshots", "mirror"):
        raise BackupError("Unknown backup type.")
    return job


def _at(job, day_ts):
    """Timestamp of the job's time of day on the day containing day_ts."""
    hh, _, mm = str(job.get("time") or "12:00").partition(":")
    t = time.localtime(day_ts)
    try:
        h, m = int(hh), int(mm)
    except ValueError:
        h, m = 12, 0
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, m, 0, 0, 0, -1))


def next_run(job, now=None):
    """The first scheduled time after the last run (or after the job was made). A time in
    the past means it's due now, e.g. the computer was off at the scheduled time."""
    now = time.time() if now is None else now
    base = float(job.get("last_run") or job.get("created") or now)
    sched = job.get("schedule")
    if sched == "hourly":
        return base + 3600
    noon = _noon(base)
    if sched == "weekly":
        d = (int(job.get("weekday") or 0) - time.localtime(noon).tm_wday) % 7
        t = _at(job, noon + d * 86400)
        return t if t > base else _at(job, noon + (d + 7) * 86400)
    t = _at(job, base)
    return t if t > base else _at(job, noon + 86400)


def _noon(ts):
    t = time.localtime(ts)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1))


def due(job, now=None):
    now = time.time() if now is None else now
    return bool(job.get("enabled", True)) and next_run(job, now) <= now


def _skip(name):
    return name.startswith(SKIP) or name.endswith((".caracal-part", "~"))


def _files(root, should_stop):
    for dirpath, dirs, files in os.walk(root):
        if should_stop():
            raise BackupError("Stopped.")
        dirs[:] = sorted(d for d in dirs if not _skip(d))
        rel_dir = os.path.relpath(dirpath, root)
        yield rel_dir, True, None
        for f in sorted(files):
            if _skip(f):
                continue
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            yield os.path.normpath(os.path.join(rel_dir, f)), False, st


def _copy(src, dst):
    tmp = dst + ".caracal-part"
    shutil.copy2(src, tmp, follow_symlinks=False)
    os.replace(tmp, dst)


def snapshots(dest):
    try:
        names = os.listdir(dest)
    except OSError:
        return []
    out = []
    for n in names:
        try:
            time.strptime(n, STAMP)
        except ValueError:
            continue
        if os.path.isdir(os.path.join(dest, n)):
            out.append(n)
    return sorted(out)


def run(job, should_stop=lambda: False, progress=lambda n, b: None, now=None):
    """Run one backup. Returns {"files", "copied", "linked", "bytes", "errors", "where"}."""
    validate(job)
    src, dest = job["source"], job["dest"]
    if not os.path.isdir(src):
        raise BackupError("%s isn't available (is the drive connected?)." % src)
    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as exc:
        raise BackupError("Can't write to %s: %s" % (dest, exc.strerror or exc))
    stats = {"files": 0, "copied": 0, "linked": 0, "bytes": 0, "errors": []}
    if job.get("mode") == "mirror":
        target, prev = dest, dest
    else:
        stamp = time.strftime(STAMP, time.localtime(now or time.time()))
        old = snapshots(dest)
        prev = os.path.join(dest, old[-1]) if old else None
        target = os.path.join(dest, stamp)
        if os.path.exists(target):
            target += " (2)"
        work = target + ".caracal-part"
        shutil.rmtree(work, ignore_errors=True)
    out = target if job.get("mode") == "mirror" else work
    seen = set()
    for rel, is_dir, st in _files(src, should_stop):
        if should_stop():
            raise BackupError("Stopped.")
        dst = os.path.normpath(os.path.join(out, rel))
        seen.add(os.path.normpath(rel))
        if is_dir:
            os.makedirs(dst, exist_ok=True)
            continue
        stats["files"] += 1
        s = os.path.join(src, rel)
        try:
            if os.path.islink(s):
                if os.path.lexists(dst):
                    os.unlink(dst)
                os.symlink(os.readlink(s), dst)
                continue
            p = os.path.join(prev, rel) if prev else None
            same = False
            if p:
                try:
                    ps = os.lstat(p)
                    same = ps.st_size == st.st_size and int(ps.st_mtime) == int(st.st_mtime)
                except OSError:
                    same = False
            if same and job.get("mode") == "mirror":
                continue
            if same:
                try:
                    os.link(p, dst)
                    stats["linked"] += 1
                    continue
                except OSError:
                    pass            # no hard links here (e.g. some network shares): copy
            _copy(s, dst)
            stats["copied"] += 1
            stats["bytes"] += st.st_size
            progress(stats["files"], stats["bytes"])
        except OSError as exc:
            stats["errors"].append("%s: %s" % (rel, exc.strerror or exc))
    if job.get("mode") == "mirror":
        _prune_mirror(out, seen, stats)
    else:
        os.replace(work, target)
        keep = max(1, int(job.get("keep") or 10))
        for name in snapshots(dest)[:-keep]:
            shutil.rmtree(os.path.join(dest, name), ignore_errors=True)
    stats["where"] = target
    return stats


def _prune_mirror(out, seen, stats):
    for dirpath, dirs, files in os.walk(out, topdown=False):
        for f in files + dirs:
            p = os.path.join(dirpath, f)
            rel = os.path.normpath(os.path.relpath(p, out))
            if rel in seen or _skip(f) and not f.endswith(".caracal-part"):
                continue
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    os.rmdir(p) if not os.listdir(p) else None
                else:
                    os.unlink(p)
            except OSError as exc:
                stats["errors"].append("%s: %s" % (rel, exc.strerror or exc))


def summary(stats):
    text = "%d file%s, %d copied" % (stats["files"], "" if stats["files"] == 1 else "s",
                                     stats["copied"])
    if stats.get("linked"):
        text += ", %d unchanged" % stats["linked"]
    if stats["errors"]:
        text += ", %d problem%s" % (len(stats["errors"]), "" if len(stats["errors"]) == 1 else "s")
    return text
