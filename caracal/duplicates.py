# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The same server mounted twice: a Caracal location plus an older `rclone mount` service
(or a hand-made FUSE mount, or a second Caracal location for the same server). Finds them
and merges them into one folder, and moves a location to another folder (e.g. /mnt).

Nothing here deletes files: an old mount folder is only removed with rmdir, which fails on
anything that isn't empty. An outside service is stopped and disabled but its unit file is
kept, so `systemctl --user enable --now <unit>` brings it back. Qt-free."""

import os
import re
import stat as _stat
import subprocess
import time
from urllib.parse import urlsplit

from caracal import paths as pth
from caracal import fsinfo, user_mounts


def host_of(text):
    """Lower-case server name from a URL, user@host:path or host:path ("" if none)."""
    text = (text or "").strip()
    if not text:
        return ""
    if "://" in text:
        host = urlsplit(text).hostname or ""
    else:
        m = re.match(r"^(?:[^@/]+@)?([^:/\s]+)", text)
        host = m.group(1) if m else ""
    host = host.lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def section_host(section):
    """Server of an rclone config section (webdav url, sftp/ftp host)."""
    if not isinstance(section, dict):
        return ""
    return host_of(section.get("url") or section.get("host") or section.get("endpoint") or "")


def location_host(loc):
    s = loc.spec
    kind = s.get("type")
    if kind in ("cloud", "webdav"):
        return host_of(s.get("url") or s.get("server"))
    if kind == "rclone":
        try:
            sections = user_mounts.read_rclone_config(user_mounts.rclone_conf(loc.id))
        except Exception:
            sections = {}
        for sec in sections.values():
            h = section_host(sec)
            if h:
                return h
        return ""
    return host_of(s.get("host"))


def _mount_host(m, units_by_mp):
    """Server of a mount from /proc/self/mountinfo."""
    unit = units_by_mp.get(m["path"])
    if unit is not None:
        return section_host(unit.get("section"))
    src = m.get("source", "")
    if m["fstype"] == "fuse.rclone":
        name = src.split(":", 1)[0]
        return section_host(user_mounts.read_rclone_config().get(name))
    return host_of(src)


def sync_folders(config_home=None):
    """Folders the Nextcloud / ownCloud desktop app keeps a synced copy in:
    [{app, url, host, path}] from ~/.config/Nextcloud/nextcloud.cfg (owncloud.cfg)."""
    base = config_home or os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    out = []
    for app, rel in (("Nextcloud", ("Nextcloud", "nextcloud.cfg")),
                     ("ownCloud", ("ownCloud", "owncloud.cfg"))):
        try:
            with open(os.path.join(base, *rel), encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        urls, paths, section = {}, [], ""
        for line in lines:
            line = line.strip()
            if line.startswith("["):
                section = line.strip("[]")
                continue
            if section != "Accounts" or "=" not in line:
                continue
            key, _, val = line.partition("=")
            parts = key.split("\\")
            if len(parts) == 2 and parts[1] == "url":
                urls[parts[0]] = val
            elif len(parts) >= 4 and parts[1] in ("Folders", "FoldersWithPlaceholders",
                                                  "Multifolders") and parts[-1] == "localPath":
                paths.append((parts[0], val))
        for acct, path in paths:
            url = urls.get(acct, "")
            out.append({"app": app, "url": url, "host": host_of(url),
                        "path": (path.rstrip("/") or "/")})
    return out


def find(locations, units=None, mounts=None, syncs=None):
    """[{loc, other_kind, other_label, mount_point, unit, other_loc, host}] — each a second
    mount of a Caracal location's server. other_kind: "unit" (an rclone service), "mount"
    (any other mount) or "location" (another Caracal location)."""
    if units is None:
        units = user_mounts.find_rclone_mounts()
    if mounts is None:
        from caracal import mountcheck
        mounts = mountcheck.network_mounts()
    ours = {}
    for loc in locations:
        h = location_host(loc)
        if h:
            ours.setdefault(h, []).append(loc)
    out = []
    seen_mp = {loc.mount_point for loc in locations}
    units_by_mp = {u["mount_point"]: u for u in units}
    for u in units:
        if not u.get("active") and not fsinfo.is_mounted(u["mount_point"]):
            continue
        h = section_host(u.get("section"))
        if h in ours and u["mount_point"] not in seen_mp:
            out.append({"loc": ours[h][0], "other_kind": "unit", "unit": u["unit"],
                        "other_label": "the service %s" % u["unit"], "other_loc": None,
                        "mount_point": u["mount_point"], "host": h})
            seen_mp.add(u["mount_point"])
    for m in mounts:
        if m["path"] in seen_mp:
            continue
        h = _mount_host(m, units_by_mp)
        if h in ours:
            out.append({"loc": ours[h][0], "other_kind": "mount", "unit": None,
                        "other_label": "another %s mount" % m["fstype"].replace("fuse.", ""),
                        "other_loc": None, "mount_point": m["path"], "host": h})
            seen_mp.add(m["path"])
    for f in (sync_folders() if syncs is None else syncs):
        if f["host"] in ours and f["path"] not in seen_mp:
            out.append({"loc": ours[f["host"]][0], "other_kind": "sync", "unit": None,
                        "other_label": "the %s desktop app (a synced copy)" % f["app"],
                        "app": f["app"], "other_loc": None, "mount_point": f["path"],
                        "host": f["host"]})
            seen_mp.add(f["path"])
    for h, locs in ours.items():
        # two Caracal locations for the same server *and* the same folder on it
        by_target = {}
        for loc in locs:
            by_target.setdefault(_target(loc), []).append(loc)
        for group in by_target.values():
            keep = _best(group)
            for other in group:
                if other is not keep:
                    out.append({"loc": keep, "other_kind": "location", "unit": None,
                                "other_label": "the location “%s”" % other.name,
                                "other_loc": other, "mount_point": other.mount_point,
                                "host": h})
    return out


def _target(loc):
    s = loc.spec
    return (s.get("url") or "").rstrip("/") or "%s:%s:%s" % (
        s.get("user", ""), s.get("remote_name", ""), (s.get("path") or "/").rstrip("/"))


def _best(group):
    """Of several locations for the same place keep the connected one, then the oldest."""
    return sorted(group, key=lambda l: (l.state != "connected", l.mount_point))[0]


def suggested_folder(loc, prefer="mnt"):
    """/mnt/<Name> (or ~/<Name>) for a location, e.g. Spazcat Drive -> /mnt/SpazcatDrive."""
    leaf = re.sub(r"[^A-Za-z0-9]+", "", (loc.name or "").title()) or "Drive"
    base = "/mnt" if prefer == "mnt" else os.path.expanduser("~")
    return os.path.join(base, leaf)


def folder_free(path, allow=()):
    """Can a location be mounted at path? (missing, or an empty folder that isn't a mount,
    or one of `allow`, which are about to be freed)."""
    if path in allow:
        return True
    if fsinfo.is_mounted(path):
        return False
    if not os.path.exists(path):
        return True
    try:
        return os.path.isdir(path) and not os.listdir(path)
    except OSError:
        return False


def _wait_unmounted(path, secs=10):
    for _ in range(int(secs * 2)):
        fsinfo.invalidate()
        if not fsinfo.is_mounted(path):
            return True
        time.sleep(0.5)
    return False


def _rmdir_if_empty(path):
    try:
        if path and os.path.isdir(path) and not fsinfo.is_mounted(path) and not os.listdir(path):
            os.rmdir(path)
            return True
    except OSError:
        pass
    return False


def stop_other(dup):
    """Take the second mount away (keeping everything needed to bring it back). Raises
    LocationError with a reason when it can't."""
    LocationError = user_mounts.LocationError
    mp = dup["mount_point"]
    if dup["other_kind"] == "unit":
        user_mounts.systemctl("disable", "--now", dup["unit"], check=False)
    elif dup["other_kind"] == "location":
        other = dup["other_loc"]
        if user_mounts.pending_uploads(other.id):
            raise LocationError("“%s” still has files uploading. Try again once they're "
                                "done." % other.name)
        user_mounts.remove(other)
    else:
        tool = user_mounts.fusermount()
        r = subprocess.run([tool, "-u", mp] if tool else ["umount", mp],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode != 0 and fsinfo.is_mounted(mp):
            raise LocationError("Couldn't unmount %s: %s. If it belongs to another user or "
                                "to the system, use File → Check network mounts." % (
                                    mp, (r.stderr or "").strip() or "busy"))
    if not _wait_unmounted(mp):
        raise LocationError("%s is still mounted. Close programs using it and try again." % mp)
    _rmdir_if_empty(mp)


def move(loc, new_mp):
    """Mount a location at new_mp instead (the folder must be missing or empty; a /mnt
    folder must already exist and be yours — the helper's user-folder makes it). Returns
    the saved Location."""
    old = loc.mount_point
    new_mp = "/" + new_mp.strip("/")
    if new_mp == old:
        return loc
    if not folder_free(new_mp):
        raise user_mounts.LocationError("%s isn't empty. Choose an empty or new folder." % new_mp)
    if not user_mounts.stop_and_wait(loc.unit):
        raise user_mounts.LocationError(
            "%s is still finishing its uploads. Nothing was moved; it stops by itself in a "
            "moment, then try again (right-click it → Move to another folder…)." % loc.name)
    _wait_unmounted(old)
    spec = dict(loc.spec)
    spec["mount_point"] = new_mp
    try:
        saved = user_mounts.save(spec, None, connect=True)
    except user_mounts.LocationError:
        user_mounts.systemctl("start", loc.unit, check=False)   # leave it as it was
        raise
    _rmdir_if_empty(old)
    return saved


def rewrite_paths(settings, old, new):
    """Point pins, indexed folders, saved searches and per-folder views at the new folder."""
    import json
    if not old or old == new:
        return

    def fix(p):
        if p == old:
            return new
        if isinstance(p, str) and pth.under(p, old):
            return new + p[len(old):]
        return p

    for key in ("explorer/pinned", "index/folders"):
        raw = settings.value(key, "")
        try:
            data = json.loads(raw) if isinstance(raw, str) and raw else raw
        except ValueError:
            continue
        if isinstance(data, list):
            data = [fix(p) if isinstance(p, str) else
                    ({**p, "path": fix(p.get("path"))} if isinstance(p, dict) else p)
                    for p in data]
            settings.setValue(key, json.dumps(data) if isinstance(raw, str) else data)
    raw = settings.value("explorer/saved_searches", "")
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        items = []
    if isinstance(items, list) and items:
        for it in items:
            if isinstance(it, dict) and it.get("folder"):
                it["folder"] = fix(it["folder"])
        settings.setValue("explorer/saved_searches", json.dumps(items))
    raw = settings.value("explorer/folder_prefs", "")
    try:
        prefs = json.loads(raw or "{}")
    except ValueError:
        prefs = {}
    if isinstance(prefs, dict) and prefs:
        settings.setValue("explorer/folder_prefs", json.dumps({fix(k): v for k, v in prefs.items()}))


# -- tidy up: a drive left in a stray folder, and old mount folders left behind -------------

def _norm(name):
    """"SpazcatDrive2" / "Spazcat Drive" / "spazcat-drive" -> "spazcatdrive"."""
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower()).rstrip("0123456789")


def tidy(locations, prefer="mnt", kept=(), old_mounts=(), extra_skip=(), home=None,
         bases=None):
    """Things worth tidying, as [{kind, path, loc, target?, empty?}]:

    kind "move": a location mounted in a numbered folder (~/SpazcatDrive2) or in the home
    folder while new drives go in /mnt; target is where it would go.
    kind "leftover": a folder that isn't mounted and isn't any location's, but is named
    like one of them (SpazcatDrive, SpazcatDrive2) or is one they used to be mounted at.
    empty says whether it may simply be removed; a folder with files in it is only shown.
    Paths in `kept` were answered "leave it" and are never listed again."""
    home = home or os.path.expanduser("~")
    bases = bases or [home, "/mnt"]
    kept = set(kept)
    mps = {l.mount_point for l in locations}
    skip = mps | kept | set(extra_skip)
    out = []
    for loc in locations:
        mp = loc.mount_point
        if mp in kept or not mp:
            continue
        parent, leaf = os.path.split(mp)
        numbered = bool(re.search(r"\d$", leaf)) and _norm(leaf) == _norm(loc.name)
        in_home = prefer == "mnt" and parent == home
        if not (numbered or in_home):
            continue
        target = suggested_folder(loc, prefer)
        if target == mp or not folder_free(target):
            alt = os.path.join(parent, re.sub(r"\d+$", "", leaf))
            target = alt if alt != mp and folder_free(alt) else ""
        rename = ""
        if numbered:
            alt = os.path.join(parent, re.sub(r"\d+$", "", leaf))
            rename = alt if folder_free(alt) else ""
        if rename and rename != target:
            out.append({"kind": "move", "path": mp, "loc": loc, "target": rename,
                        "also": target})
        elif target:
            out.append({"kind": "move", "path": mp, "loc": loc, "target": target, "also": ""})
    names = {_norm(l.name): l for l in locations}
    names.update({_norm(os.path.basename(l.mount_point)): l for l in locations})
    names.pop("", None)
    olds = {p: None for p in old_mounts}
    candidates = []
    for base in bases:
        try:
            entries = os.listdir(base)
        except OSError:
            continue
        for e in entries:
            p = os.path.join(base, e)
            if not e.startswith(".") and _norm(e) in names:
                candidates.append((p, names[_norm(e)]))
    for p in olds:
        if os.path.isdir(p):
            lo = next((l for l in locations if _norm(os.path.basename(p)) in
                       (_norm(l.name), _norm(os.path.basename(l.mount_point)))), None)
            candidates.append((p, lo))
    seen = set()
    for p, loc in candidates:
        if p in seen or p in skip or any(p.startswith(s + "/") for s in skip if s):
            continue
        seen.add(p)
        try:
            if not os.path.isdir(p) or os.path.islink(p) or fsinfo.is_mounted(p):
                continue
            empty = not os.listdir(p)
        except OSError:
            continue
        out.append({"kind": "leftover", "path": p, "loc": loc, "empty": empty})
    return out


def remove_leftover(path):
    """Remove an empty leftover folder. False if it has anything in it (nothing is
    deleted then) or is mounted."""
    return _rmdir_if_empty(path)


# -- merging a leftover folder into its drive ------------------------------------------------

MERGE_MTIME_SLACK = 2.0          # FAT, SMB and WebDAV round modification times


def _list_dir(path):
    """{name: (is_regular_file, size, mtime)} for one folder on the drive (one listing, so a
    cloud drive asks its server once per folder, not once per file). {} if it's missing."""
    out = {}
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=True)
                except OSError:
                    continue
                out[e.name] = (_stat.S_ISREG(st.st_mode), st.st_size, st.st_mtime)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    return out


def plan_merge(src, dst, should_stop=lambda: False, progress=lambda done, total: None,
               workers=8):
    """Compare a leftover folder with the drive it was named after, without downloading
    anything: the folder is walked locally, then each matching folder on the drive is listed
    once (several at a time). progress(files_compared, files_total) is called as it goes.
    Returns {"copy": [rel], "differ": [rel], "same": [rel], "skipped": [rel], "bytes": n}:
    copy = not on the drive; differ = on the drive with another size or date (both are kept);
    same = already there; skipped = links and special files, which are left alone."""
    from concurrent.futures import ThreadPoolExecutor
    plan = {"copy": [], "differ": [], "same": [], "skipped": [], "bytes": 0}
    groups = []                                     # (rel_dir, [(name, size, mtime)])
    total = 0
    for dirpath, dirs, files in os.walk(src):
        if should_stop():
            raise InterruptedError
        dirs.sort()
        rel_dir = os.path.relpath(dirpath, src)
        rel_dir = "" if rel_dir == "." else rel_dir
        mine = []
        for name in sorted(files):
            rel = os.path.join(rel_dir, name)
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                plan["skipped"].append(rel)
                continue
            if not _stat.S_ISREG(st.st_mode):
                plan["skipped"].append(rel)
                continue
            mine.append((name, st.st_size, st.st_mtime))
        if mine:
            groups.append((rel_dir, mine))
            total += len(mine)
    progress(0, total)
    done = 0

    def look(group):
        if should_stop():
            raise InterruptedError
        rel_dir, _mine = group
        return _list_dir(os.path.join(dst, rel_dir))

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = []
        for g in groups:
            futures.append(pool.submit(look, g))
        for (rel_dir, mine), fut in zip(groups, futures):
            listing = fut.result()
            for name, size, mtime in mine:
                rel = os.path.join(rel_dir, name)
                there = listing.get(name)
                if there is None or not there[0]:
                    if there is not None:          # a folder or link of that name: keep both
                        plan["differ"].append(rel)
                    else:
                        plan["copy"].append(rel)
                    plan["bytes"] += size
                elif there[1] == size and abs(there[2] - mtime) <= MERGE_MTIME_SLACK:
                    plan["same"].append(rel)
                else:
                    plan["differ"].append(rel)
                    plan["bytes"] += size
            done += len(mine)
            progress(done, total)
            if should_stop():
                for f in futures:
                    f.cancel()
                raise InterruptedError
    for k in ("copy", "differ", "same", "skipped"):
        plan[k].sort()
    return plan


def kept_copy_name(rel, folder_label, dst, when=None):
    """Where the folder's version of a file that differs goes, next to the drive's copy:
    'report (from old Spazcat Drive folder 2026-12-17).pdf', numbered if that is taken."""
    d, name = os.path.split(rel)
    stem, ext = os.path.splitext(name)
    stamp = time.strftime("%Y-%m-%d", time.localtime(when or time.time()))
    label = folder_label.replace("/", "-")
    n = 1
    while True:
        extra = "" if n == 1 else " %d" % n
        cand = os.path.join(d, "%s (from %s %s%s)%s" % (stem, label, stamp, extra, ext))
        if not os.path.lexists(os.path.join(dst, cand)):
            return cand
        n += 1


def merge_into(src, dst, plan, folder_label, should_stop=lambda: False,
               progress=lambda done, total: None):
    """Copy what plan_merge found onto the drive: missing files to the same place, files that
    differ next to the drive's copy under kept_copy_name (the drive's own copy is never
    changed). Each copy is checked by size. Returns {"copied": n, "errors": [text]}."""
    import shutil
    jobs = [(rel, rel) for rel in plan["copy"]] + \
           [(rel, kept_copy_name(rel, folder_label, dst)) for rel in plan["differ"]]
    res = {"copied": 0, "errors": []}
    total, done = plan["bytes"], 0
    for rel, out in jobs:
        if should_stop():
            raise InterruptedError
        s, t = os.path.join(src, rel), os.path.join(dst, out)
        tmp = os.path.join(os.path.dirname(t), ".caracal-" + os.path.basename(t) + ".caracal-part")
        try:
            os.makedirs(os.path.dirname(t), exist_ok=True)
            shutil.copy2(s, tmp)
            if os.stat(tmp).st_size != os.stat(s).st_size:
                raise OSError("the copy on the drive has the wrong size")
            if os.path.lexists(t):                      # appeared meanwhile: keep both
                out = kept_copy_name(rel, folder_label, dst)
                t = os.path.join(dst, out)
            os.replace(tmp, t)
            res["copied"] += 1
            done += os.stat(s).st_size
        except OSError as exc:
            res["errors"].append("%s: %s" % (rel, exc.strerror or exc))
            try:
                os.unlink(tmp)
            except OSError:
                pass
        progress(done, total)
    return res
