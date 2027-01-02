# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The duplicate check behind "Find duplicate files…": listing, matching (by name, by content
and by what pictures, songs and videos look or sound like) and safe removal. No widgets here.

Made for network shares: folders are listed and files read several at a time, a file is only
read when another one could match it, and then as little of it as settles the question. If a
share drops out, the check waits for it. What has been worked out goes to a journal, so an
interrupted check carries on; the journal is deleted when the check ends, and nothing else
is kept."""

import collections
import contextlib
import dataclasses
import errno
import hashlib
import json
import os
import re
import stat
import threading
import time
import uuid

from caracal import compat, dupfiles, fsinfo, mediaprint, threads
from caracal import paths as pth

KINDS = ("pictures", "video", "music", "other")
EXACT = ("", "name", "namesize", "quick", "full")
SMALL = 256 * 1024          # read in one go: that already proves they're the same
HEAD = 64 * 1024
SEGMENT = 64 * 1024 * 1024
PREVIEW = 256 * 1024        # where a photo's own small preview is
JUNK_DIRS = {"$recycle.bin", "system volume information", "@eadir", "#recycle", "@recycle",
             "#snapshot", "~snapshot", ".snapshot", ".snapshots", ".zfs", ".recycle.bin",
             ".recycle", "lost+found", ".trash", "@recently-snapshot", ".thumbnails"}
NET_ERRNOS = {errno.EIO, errno.ETIMEDOUT, errno.ENOTCONN, errno.EHOSTDOWN, errno.EHOSTUNREACH,
              errno.ENETUNREACH, errno.ENETDOWN, errno.ESTALE, errno.ECONNRESET,
              errno.ECONNABORTED, errno.ECONNREFUSED, errno.EAGAIN}
NET_WINERRORS = {51, 53, 54, 55, 59, 64, 65, 67, 121, 1167, 1225, 1231, 1232, 1236}
RETRY_EVERY = 5.0
# (folders listed at once, files read at once)
SPEEDS = {"gentle": {"net": (4, 2), "ssd": (4, 2), "hdd": (1, 1)},
          "normal": {"net": (16, 8), "ssd": (8, 6), "hdd": (2, 2)},
          "fast": {"net": (32, 16), "ssd": (16, 12), "hdd": (4, 3)}}


class Stopped(Exception):
    pass


@dataclasses.dataclass
class Options:
    roots: list = dataclasses.field(default_factory=list)
    skip: list = dataclasses.field(default_factory=list)
    subfolders: bool = True
    hidden: bool = False
    kinds: list = dataclasses.field(default_factory=lambda: list(KINDS))
    exact: str = "quick"
    similar_pictures: bool = False
    similar_videos: bool = False
    same_song: bool = False
    same_sound: bool = False
    similarity: int = 92
    min_size: int = 1
    max_size: int = 0
    after: float = 0          # modified on or after / before (epoch seconds, 0: any)
    before: float = 0
    previews: bool = True     # use the small preview inside photos first
    raw: bool = False         # compare camera RAW files with pictures too
    use_index: bool = True
    speed: str = "normal"
    ram_mb: int = 256
    gpu: bool = False

    def to_json(self):
        return dataclasses.asdict(self)

    @classmethod
    def from_json(cls, d):
        names = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})


class File:
    __slots__ = ("path", "size", "mtime", "kind", "ident", "info", "remote", "proven")

    def __init__(self, path, size, mtime, kind="other", ident=None, remote=False):
        self.path, self.size, self.mtime, self.kind = path, size, mtime, kind
        self.ident = ident        # (device, inode) when known
        self.remote = remote
        self.info = {}            # width, length, kbps, codec, title…
        self.proven = False       # all of it was compared

    def quality(self):
        i = self.info
        return ((i.get("width") or 0) * (i.get("height") or 0),
                mediaprint.is_lossless(i.get("codec")), i.get("kbps") or 0, self.size)


class Group:
    """Files that match. kind: identical, quick, name, namesize, picture, song, sound, video."""

    def __init__(self, kind, files, notes=None):
        self.kind, self.files, self.notes = kind, files, notes or {}

    @property
    def exact(self):
        return self.kind in ("identical", "quick")

    def best(self):
        """The file with the best quality, or None when that isn't known for all of them."""
        if self.exact:
            return self.files[0]
        key = {"picture": "width", "video": "width", "song": "kbps", "sound": "kbps"}.get(self.kind)
        if key is None or not all(f.info.get(key) for f in self.files):
            return None
        return max(self.files, key=File.quality)

    @property
    def wasted(self):
        return sum(f.size for f in self.files) - max(f.size for f in self.files)


# -- journal --------------------------------------------------------------------------------

def journal_dir():
    from caracal import indexstore
    return os.path.join(indexstore.data_dir(), "dupchecks")


class Journal:
    """What a running check has worked out, one JSON line each. Only this user can read it."""

    def __init__(self, path, facts=None):
        self.path = path
        self.facts = facts if facts is not None else {}
        self._lock = threading.Lock()
        self._fh = None
        self._flushed = time.monotonic()

    @classmethod
    def create(cls, options, folder=None):
        folder = folder or journal_dir()
        os.makedirs(folder, mode=0o700, exist_ok=True)
        j = cls(os.path.join(folder, uuid.uuid4().hex + ".jsonl"))
        j._open("x")
        j._fh.write(json.dumps({"v": 1, "started": time.time(),
                                "options": options.to_json()}) + "\n")
        j._fh.flush()
        return j

    def _open(self, mode):
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT |
                     (os.O_EXCL if mode == "x" else os.O_APPEND), 0o600)
        self._fh = os.fdopen(fd, "a", encoding="utf-8", errors="surrogateescape")

    @classmethod
    def load(cls, path):
        """(journal, options, started) of an interrupted check, or None if it's unreadable."""
        facts = {}
        try:
            with open(path, encoding="utf-8", errors="surrogateescape") as fh:
                head = json.loads(fh.readline())
                options = Options.from_json(head["options"])
                for line in fh:
                    try:
                        what, p, size, mtime, value = json.loads(line)
                    except ValueError:
                        continue                      # cut off by the crash
                    facts[(what, p, size, mtime)] = value
            j = cls(path, facts)
            j._open("a")
            j._fh.write("\n")                         # end a line that was cut off
            return j, options, head.get("started", 0)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def get(self, what, f):
        return self.facts.get((what, f.path, f.size, int(f.mtime)))

    def put(self, what, f, value):
        row = (what, f.path, f.size, int(f.mtime))
        with self._lock:
            self.facts[row] = value
            if self._fh is None:
                return
            try:
                self._fh.write(json.dumps([*row, value]) + "\n")
                if time.monotonic() - self._flushed > 1.0:
                    self._fh.flush()
                    self._flushed = time.monotonic()
            except (OSError, ValueError):
                pass                                  # disk full: the check goes on without

    def flush(self):
        with self._lock:
            if self._fh is not None:
                with contextlib.suppress(OSError, ValueError):
                    self._fh.flush()

    def close(self, delete):
        with self._lock:
            fh, self._fh = self._fh, None
            if fh is not None:
                with contextlib.suppress(OSError, ValueError):
                    fh.close()
            self.facts = {}
        if delete and self.path:
            with contextlib.suppress(OSError):
                os.unlink(self.path)


def leftovers(folder=None):
    """[(path, options, started)] of checks that were interrupted, oldest first."""
    folder = folder or journal_dir()
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".jsonl"):
            continue
        p = os.path.join(folder, n)
        try:
            with open(p, encoding="utf-8", errors="surrogateescape") as fh:
                head = json.loads(fh.readline())
            out.append((p, Options.from_json(head["options"]), head.get("started", 0)))
        except (OSError, ValueError, KeyError, TypeError):
            with contextlib.suppress(OSError):
                os.unlink(p)                          # nothing usable in it
    return sorted(out, key=lambda x: x[2])


# -- where things are -------------------------------------------------------------------------

def mount_sources():
    """{mount point: what is mounted there}, the same text for the same share or disk folder
    mounted twice."""
    out = {}
    if compat.WINDOWS:
        from caracal.win import netdrives, volumes
        for root in volumes.letters():
            letter = root[:2]
            with contextlib.suppress(Exception):
                unc = netdrives.remote_of(letter)
                if unc:
                    out[pth.strip(letter + "\\")] = unc.rstrip("\\").casefold()
        return out
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                left, _, right = line.partition(" - ")
                f, r = left.split(), right.split()
                if len(f) < 5 or len(r) < 2 or r[0] == "autofs":
                    continue
                mp, root, src = (fsinfo._unoctal(x) for x in (f[4], f[3], r[1]))
                if r[0] in fsinfo.REMOTE_FS:
                    src = src.rstrip("/")
                    if r[0] in ("cifs", "smb3", "smbfs"):
                        src = src.casefold()
                    if root != "/" and not src.casefold().endswith(root.casefold()):
                        src += root
                else:
                    src = f[2] + ":" + root.rstrip("/")
                out[mp] = src
    except OSError:
        pass
    return out


def medium(path):
    """"net", "hdd" or "ssd" (also when unknown)."""
    if fsinfo.is_remote(path):
        return "net"
    if not compat.WINDOWS:
        try:
            dev = os.stat(path).st_dev
            base = os.path.realpath("/sys/dev/block/%d:%d" % (os.major(dev), os.minor(dev)))
            for d in (base, os.path.dirname(base)):
                q = os.path.join(d, "queue", "rotational")
                if os.path.exists(q):
                    with open(q, encoding="ascii") as fh:
                        return "hdd" if fh.read().strip() == "1" else "ssd"
        except (OSError, ValueError):
            pass
    return "ssd"


_COPY = re.compile(r"(\s*-?\s*\bcopy(\s*\(?\d+\)?)?|\s*-\s*kopie|\s*\(\d+\)|\s*\[\d+\])$")


def plain_name(name):
    """"IMG_1 - Copy (2).JPEG" and "Copy of IMG_1.jpg" -> "img_1.jpg"."""
    stem, ext = os.path.splitext(name.casefold())
    stem = re.sub(r"^copy( \(\d+\))? of ", "", stem.strip())
    while True:
        cut = _COPY.sub("", stem).strip()
        if not cut or cut == stem:
            break
        stem = cut
    ext = {".jpeg": ".jpg", ".jpe": ".jpg", ".tiff": ".tif", ".mpeg": ".mpg"}.get(ext, ext)
    return stem + ext


# -- the check ----------------------------------------------------------------------------------

class _Ram:
    """File contents kept between steps, up to the memory the user granted."""

    def __init__(self, limit):
        self.limit, self.used = limit, 0
        self._d = collections.OrderedDict()
        self._lock = threading.Lock()

    def put(self, path, data):
        with self._lock:
            if len(data) > self.limit // 4 or path in self._d:
                return
            self._d[path] = data
            self.used += len(data)
            while self.used > self.limit:
                self.used -= len(self._d.popitem(last=False)[1])

    def pop(self, path):
        with self._lock:
            data = self._d.pop(path, None)
            self.used -= len(data) if data is not None else 0
            return data


class _Batch:
    """Same-size files being told apart together."""
    __slots__ = ("files", "stage", "left", "got", "width")

    def __init__(self, files, stage, width=1):
        self.files, self.stage, self.width = files, stage, width
        self.left = len(files)
        self.got = {}


class Check:
    def __init__(self, options, index=(), journal=None, report=None):
        self.o = options
        self.index = list(index or ())
        self.journal = journal or Journal(None)
        self._report_fn = report or (lambda d: None)
        self._stop = threading.Event()
        self._go = threading.Event()
        self._go.set()
        self._lock = threading.Lock()
        self._last = 0.0
        self.state = "running"          # running, paused, waiting
        self.waiting_for = ""
        self.step, self.steps = 0, 1
        self.phase, self.fraction, self.detail = "Starting", -1.0, ""
        self.read_bytes = 0
        self._rate = collections.deque(maxlen=40)
        self.errors = []                # "path: why" (the first 500)
        self.error_count = 0
        self.online_only = 0            # cloud placeholders that were left alone
        self.linked = 0                 # second names of one file: no space to win
        self.same_share = []            # folders that turned out to be the same place
        self.undecoded = 0
        self.files_seen = 0
        self.files = []
        block = 1 << 20 if options.ram_mb < 1024 else 4 << 20
        self._block = block
        self._ram = _Ram(max(0, options.ram_mb) << 20)
        self._media, self._gates, self._mp_cache = {}, {}, {}
        self._sources = {}

    # -- control ---------------------------------------------------------------------------

    def stop(self):
        self._stop.set()
        self._go.set()

    def stopping(self):
        return self._stop.is_set()

    def pause(self, on=True):
        if on:
            self._go.clear()
            self.journal.flush()
        else:
            self._go.set()
        self.report(force=True)

    @property
    def paused(self):
        return not self._go.is_set()

    def check(self):
        """Called between pieces of work, in every thread: stop, or hold while paused."""
        if self._stop.is_set():
            raise Stopped()
        if not self._go.is_set():
            self._go.wait()
            if self._stop.is_set():
                raise Stopped()

    def report(self, force=False, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        now = time.monotonic()
        with self._lock:
            if not force and now - self._last < 0.25:
                return
            self._last = now
            self._rate.append((now, self.read_bytes))
            t0, b0 = self._rate[0]
        rate = (self.read_bytes - b0) / (now - t0) if now - t0 > 0.5 else 0
        frac = -1.0
        if self.fraction >= 0:
            frac = (max(0, self.step - 1) + min(1.0, self.fraction)) / max(1, self.steps)
        self._report_fn({"state": "paused" if self.paused else self.state, "phase": self.phase,
                         "fraction": frac, "detail": self.detail, "rate": rate,
                         "step": self.step, "steps": self.steps, "waiting_for": self.waiting_for,
                         "errors": self.error_count, "read": self.read_bytes})

    def _begin(self, phase, fraction=0.0):
        self.report(force=True, step=self.step + 1, phase=phase, fraction=fraction, detail="")

    # -- helpers -----------------------------------------------------------------------------

    def _medium(self, path):
        mp = self._mount(path)
        if mp not in self._media:
            self._media[mp] = medium(path)
        return self._media[mp]

    def _mount(self, path):
        d = os.path.dirname(path)
        mp = self._mp_cache.get(d)
        if mp is None:
            mp = self._mp_cache[d] = fsinfo.mount_for(path)[0]
        return mp

    def _gate(self, path):
        """At most so many reads at once from one drive."""
        mp = self._mount(path)
        with self._lock:
            g = self._gates.get(mp)
        if g is None:
            n = SPEEDS[self.o.speed][self._medium(path)][1]
            with self._lock:
                g = self._gates.setdefault(mp, threading.BoundedSemaphore(n))
        return g

    def _workers(self, which, cpu=False):
        media = {}
        for r in self.o.roots:
            media[self._mount(pth.join(r, "x"))] = self._medium(pth.join(r, "x"))
        n = sum(SPEEDS[self.o.speed][m][which] for m in media.values()) or 2
        cores = os.cpu_count() or 2
        if self.o.speed != "fast":
            cores = max(1, cores - 1)
        return max(1, min(n, cores if cpu else 48))

    def _failed(self, path, exc):
        with self._lock:
            self.error_count += 1
            if len(self.errors) < 500:
                self.errors.append("%s: %s" % (path, getattr(exc, "strerror", None) or exc))

    def _net(self, path, fn):
        """fn(), and if the share the path is on has dropped out: wait for it, then again.
        Any other error is raised."""
        tries = 0
        while True:
            self.check()
            try:
                return fn()
            except OSError as exc:
                if not fsinfo.is_remote(path) and not self._was_remote(path):
                    raise
                lost = exc.errno in NET_ERRNOS or \
                    getattr(exc, "winerror", None) in NET_WINERRORS
                if not lost and not (exc.errno == errno.ENOENT and not self._root_there(path)):
                    raise
                tries += 1
                if tries > 3 and self._root_there(path):
                    raise                      # the share is fine, this file isn't
                self._wait_for(path)

    def _was_remote(self, path):
        return self._media.get(self._mp_cache.get(os.path.dirname(path))) == "net" or \
            any(r["remote"] and pth.under(path, p) for p, r in self._sources.items())

    def _root_of(self, path):
        best = ""
        for p in self._sources:
            if pth.under(path, p) and len(p) > len(best):
                best = p
        return best

    def _root_there(self, path):
        root = self._root_of(path)
        if not root:
            return True
        fsinfo.invalidate()
        if fsinfo.mount_for(root)[0] != self._sources[root]["mount"]:
            # unmounted: an automount comes back when touched, else the user reconnects it
            fsinfo.call(os.stat, root, default=None, timeout=4.0, mark_dead=False)
            fsinfo.invalidate()
            if fsinfo.mount_for(root)[0] != self._sources[root]["mount"]:
                return False
        return fsinfo.call(os.listdir if compat.WINDOWS else os.stat, root, default=None,
                           timeout=6.0, mark_dead=False) is not None

    def _wait_for(self, path):
        self.journal.flush()
        while True:
            with self._lock:
                self.state, self.waiting_for = "waiting", self._root_of(path) or path
            self.report(force=True)
            if self._stop.wait(RETRY_EVERY if not self._root_there(path) else 1.0):
                raise Stopped()
            self.check()
            if self._root_there(path):
                break
        with self._lock:
            self.state, self.waiting_for = "running", ""
        self.report(force=True)

    def _crew(self, tasks, fn, workers):
        """fn(task) for every task on `workers` threads. fn may return more tasks: those go
        first, so a group that's begun is finished (and its memory freed) early."""
        todo = collections.deque(tasks)
        if not todo:
            return
        cond = threading.Condition()
        busy = [0]
        failure = []

        def work():
            while True:
                with cond:
                    while not todo and busy[0] and not failure:
                        cond.wait(0.5)
                    if failure or not todo:
                        cond.notify_all()
                        return
                    task = todo.popleft()
                    busy[0] += 1
                more = None
                try:
                    self.check()
                    if self.o.speed != "fast":
                        threads.wait_while_busy(self.check)
                    more = fn(task)
                except BaseException as exc:  # noqa: BLE001 - raised again below
                    with cond:
                        failure.append(exc)
                finally:
                    with cond:
                        busy[0] -= 1
                        if more:
                            todo.extendleft(more)
                        cond.notify_all()
        crew = [threading.Thread(target=work, daemon=True, name="caracal-dupes")
                for _ in range(max(1, workers))]
        for t in crew:
            t.start()
        for t in crew:
            while t.is_alive():
                t.join(0.5)
                if self._stop.is_set():
                    # a thread stuck in a read on a dead share can't be ended: don't wait
                    t.join(1.0)
                    if t.is_alive():
                        raise Stopped()
        if failure:
            raise next((e for e in failure if not isinstance(e, Stopped)), failure[0])

    # -- listing -------------------------------------------------------------------------------

    def _wanted(self, name, size, mtime):
        o = self.o
        if size < max(1, o.min_size) or o.max_size and size > o.max_size:
            return None
        if o.after and mtime < o.after or o.before and mtime >= o.before:
            return None
        kind = mediaprint.file_kind(name)
        return kind if kind in o.kinds else None

    def _list(self):
        o = self.o
        self._begin("Listing files", -1.0)
        roots, problem = [], None
        for r in o.roots:
            r = pth.strip(os.path.abspath(r))
            mp = fsinfo.mount_for(r)[0]
            self._sources[r] = {"mount": mp, "remote": fsinfo.is_remote(r)}
            try:
                self._net(r, lambda r=r: os.listdir(r) if compat.WINDOWS else os.stat(r))
            except OSError as exc:
                self._failed(r, exc)
                problem = exc
                continue
            # an automount only shows its real file system once it has been touched
            fsinfo.invalidate()
            self._sources[r] = {"mount": fsinfo.mount_for(r)[0], "remote": fsinfo.is_remote(r)}
            roots.append(r)
        if problem and not roots:
            raise problem
        sources = mount_sources()

        def true_place(path):
            mp = fsinfo.mount_for(path)[0]
            src = sources.get(mp if not compat.WINDOWS else pth.strip(mp))
            rel = pth.relative(path, mp)
            if src is None:
                return pth.key(path)
            rel = "/".join(pth.parts(rel))
            if compat.WINDOWS:
                rel = rel.casefold()
            return src + ("/" + rel if rel else "")

        skip = [pth.key(pth.strip(os.path.abspath(s))) for s in o.skip]
        seen, lock, files = set(), threading.Lock(), []
        start = []
        for r in sorted(roots, key=len):          # a folder inside another is listed once
            place = true_place(r)
            if any(place == s or place.startswith(s.rstrip("/") + "/") for s, _ in start) \
                    and o.subfolders:
                outer = next(x for s, x in start if place == s or
                             place.startswith(s.rstrip("/") + "/"))
                if not pth.under(r, outer):
                    self.same_share.append((r, outer))
                continue
            start.append((place, r))
        index = {pth.key(x[0]): x for x in self.index} if o.use_index and o.subfolders else {}
        dirs = []
        for place, r in start:
            src = index.get(pth.key(r))
            if src and self._from_index(src, r, skip, files):
                continue
            dirs.append((r, place))

        def one(task):
            path, place = task
            with lock:
                if place in seen:
                    if len(self.same_share) < 50:
                        self.same_share.append((path, ""))
                    return None
                seen.add(place)
            try:
                found, subs = self._net(path, lambda: self._scan(path))
            except OSError as exc:
                self._failed(path, exc)
                return None
            with lock:
                files.extend(found)
                self.files_seen = len(files)
            self.report(detail="%s found" % format(len(files), ","))
            if not o.subfolders:
                return None
            more = []
            for s in subs:
                if skip and pth.key(s) in skip:
                    continue
                more.append((s, true_place(s) if s in sources else
                             place.rstrip("/") + "/" + pth.name(s)))
            return more
        self._crew(dirs, one, self._workers(0))
        self.files = files
        self.files_seen = len(files)

    def _scan(self, path):
        found, subs = [], []
        o = self.o
        remote = self._was_remote(pth.join(path, "x")) or fsinfo.is_remote(path)
        with os.scandir(path) as it:
            for e in it:
                name = e.name
                if name.casefold() in JUNK_DIRS or name.startswith((".Trash-", ".caracal-")) \
                        or name.endswith(".caracal-part"):
                    continue
                if not o.hidden and name.startswith("."):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not (hasattr(e, "is_junction") and e.is_junction()):
                            if not o.hidden and compat.WINDOWS and \
                                    e.stat(follow_symlinks=False).st_file_attributes & 2:
                                continue
                            subs.append(e.path)
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue                          # deleted this moment
                except OSError as exc:
                    if exc.errno in NET_ERRNOS and remote:
                        raise
                    self._failed(e.path, exc)
                    continue
                kind = self._wanted(name, st.st_size, st.st_mtime)
                if kind is None:
                    continue
                attrs = getattr(st, "st_file_attributes", 0)
                if attrs & 2 and not o.hidden:
                    continue
                if attrs & (0x400000 | 0x40000 | 0x1000):     # reading would download it
                    with self._lock:
                        self.online_only += 1
                    continue
                ident = (st.st_dev, st.st_ino) if st.st_ino else None
                found.append(File(e.path, st.st_size, st.st_mtime, kind, ident, remote))
        return found, subs

    def _from_index(self, src, root, skip, files):
        """List an indexed folder from the search index: no walk over the network."""
        from caracal import indexdb
        _root, db, drive_id, mp = src
        conn = indexdb.connect(db, readonly=True)
        if conn is None:
            return False
        rel = "/".join(pth.parts(pth.relative(root, mp)))
        remote = fsinfo.is_remote(root)
        try:
            n = 0
            for path, size, mtime in dupfiles.from_index(conn, drive_id, mp, rel, self.o.min_size):
                n += 1
                if n % 2000 == 0:
                    self.check()
                    self.report(detail="%s found in the search index" % format(len(files), ","))
                path = pth.native(path)
                bits = pth.parts(pth.relative(path, root))
                if any(b.casefold() in JUNK_DIRS or b.startswith((".Trash-", ".caracal-")) or
                       (not self.o.hidden and b.startswith(".")) for b in bits):
                    continue
                kind = self._wanted(bits[-1] if bits else "", size, mtime)
                if kind is None or skip and any(pth.under(pth.key(path), s) for s in skip):
                    continue
                files.append(File(path, size, mtime, kind, None, remote))
        finally:
            conn.close()
        self.files_seen = len(files)
        return n > 0

    # -- by name ------------------------------------------------------------------------------

    def _by_name(self):
        self._begin("Comparing names")
        names = collections.defaultdict(list)
        for f in self.files:
            names[plain_name(pth.name(f.path))].append(f)
        out = []
        for fs in names.values():
            if len(fs) < 2:
                continue
            if self.o.exact == "name":
                out.append(Group("name", fs))
                continue
            left = []
            by = collections.defaultdict(list)
            for f in fs:
                by[f.size].append(f)
            for g in by.values():
                if len(g) > 1:
                    out.append(Group("namesize", g, {f.path: "Same name and size" for f in g}))
                else:
                    left += g
            by = collections.defaultdict(list)
            for f in left:
                by[int(f.mtime)].append(f)
            out += [Group("namesize", g, {f.path: "Same name and date" for f in g})
                    for g in by.values() if len(g) > 1]
        return out

    # -- by content ----------------------------------------------------------------------------

    def _open(self, f):
        """The file, opened; raises if it isn't what the listing said any more."""
        fh = open(f.path, "rb", buffering=0)
        try:
            st = os.fstat(fh.fileno())
            if st.st_size != f.size or not stat.S_ISREG(st.st_mode):
                raise OSError(errno.EBUSY, "changed during the check")
            if st.st_ino:
                f.ident = (st.st_dev, st.st_ino)
            return fh
        except BaseException:
            fh.close()
            raise

    def _read(self, fh, n):
        out = bytearray(n)
        view, got = memoryview(out), 0
        while got < n:
            self.check()
            k = fh.readinto(view[got:got + self._block])
            if not k:
                raise OSError(errno.EBUSY, "changed during the check")
            got += k
            with self._lock:
                self.read_bytes += k
        return out

    def _look(self, f, stage):
        """One stage's fingerprint of one file, as a short text."""
        old = self.journal.get(stage, f)
        if old is not None and (f.ident or stage != "head"):
            return old
        with self._gate(f.path):
            value = self._net(f.path, lambda: self._look_now(f, stage))
        self.journal.put(stage, f, value)
        return value

    def _look_now(self, f, stage):
        h = hashlib.blake2b(digest_size=20)
        with self._open(f) as fh:
            if stage == "head":
                data = self._read(fh, f.size if f.size <= SMALL else HEAD)
                h.update(data)
                if f.size <= SMALL and f.kind == "pictures" and self.o.similar_pictures:
                    self._ram.put(f.path, bytes(data))
            elif stage == "spots":
                for at in (f.size // 4, f.size // 2, f.size * 3 // 4, f.size - HEAD):
                    fh.seek(at)
                    h.update(self._read(fh, min(HEAD, f.size - at)))
            else:                                     # one 64 MB piece
                i = int(stage[1:])
                n = min(SEGMENT, f.size - i * SEGMENT)
                fh.seek(i * SEGMENT)
                keep = f.kind == "pictures" and self.o.similar_pictures and i == 0 and \
                    f.size <= SEGMENT
                if keep:
                    data = self._read(fh, n)
                    h.update(data)
                    self._ram.put(f.path, bytes(data))
                else:
                    buf = bytearray(min(self._block, n))
                    view, left = memoryview(buf), n
                    while left:
                        self.check()
                        k = fh.readinto(view[:min(len(buf), left)])
                        if not k:
                            raise OSError(errno.EBUSY, "changed during the check")
                        h.update(view[:k])
                        left -= k
                        with self._lock:
                            self.read_bytes += k
                        self.report()
                    if hasattr(os, "posix_fadvise") and f.size > SEGMENT:
                        with contextlib.suppress(OSError):   # leave the memory to others
                            os.posix_fadvise(fh.fileno(), i * SEGMENT, n, os.POSIX_FADV_DONTNEED)
        return h.hexdigest()

    def _by_content(self):
        full = self.o.exact == "full"
        self._begin("Comparing contents")
        sizes = collections.defaultdict(list)
        for f in self.files:
            sizes[f.size].append(f)
        out, lock = [], threading.Lock()
        groups = []
        for s, fs in sizes.items():
            fs = self._unlinked(fs)
            if len(fs) > 1:
                groups.append(fs)
        groups.sort(key=lambda fs: fs[0].size)          # small, quick answers first
        # progress by work: a look costs about as much as a megabyte
        LOOK = 1 << 20
        work = {"total": sum(len(g) for g in groups) * (LOOK * 2), "done": 0}

        def add(done=0, total=0):
            with lock:
                work["done"] += done
                work["total"] += total
                fr = work["done"] / max(1, work["total"])
            self.report(fraction=fr, detail="%s groups so far" % format(len(out), ","))

        def finish(fs, proven):
            for f in fs:
                f.proven = proven
            g = Group("identical" if proven else "quick", fs)
            with lock:
                out.append(g)

        def next_stage(b):
            """All of a batch's files have answered: split it and go on with each part."""
            parts = collections.defaultdict(list)
            for f in b.files:
                v = b.got.get(f.path)
                if v is not None:
                    parts[v].append(f)
            more = []
            size = b.files[0].size
            for fs in parts.values():
                if b.stage == -2:
                    fs = self._unlinked(fs)          # second names of one file show up now
                if b.stage == -2 and size <= SMALL:
                    add(done=LOOK * len(fs))
                    if len(fs) > 1:
                        finish(fs, True)
                    continue
                if len(fs) < 2:
                    if b.stage == -2:
                        add(done=LOOK * len(fs))
                    continue
                if b.stage == -2:
                    nb = _Batch(fs, -1)
                elif not full:
                    finish(fs, False)
                    continue
                else:
                    at = 0 if b.stage == -1 else b.stage + b.width
                    if at * SEGMENT >= size:
                        finish(fs, True)
                        continue
                    width = 1 if b.stage == -1 else min(8, b.width * 2)
                    width = min(width, (size - at * SEGMENT + SEGMENT - 1) // SEGMENT)
                    nb = _Batch(fs, at, width)
                    nb.left = len(fs) * width
                    add(total=len(fs) * min(width * SEGMENT, size - at * SEGMENT))
                if nb.stage < 0:
                    more += [(nb, f, None) for f in fs]
                else:
                    more += [(nb, f, nb.stage + k) for k in range(nb.width) for f in fs]
            return more

        def one(task):
            b, f, seg = task
            stage = {-2: "head", -1: "spots"}.get(b.stage) or "s%d" % seg
            try:
                v = self._look(f, stage)
            except OSError as exc:
                self._failed(f.path, exc)
                v = None
            with lock:
                if seg is None:
                    b.got[f.path] = v
                elif v is None:
                    b.got[f.path] = None
                else:
                    have = b.got.setdefault(f.path, {})
                    if have is not None:
                        have[seg] = v
                b.left -= 1
                last = b.left == 0
                if last and seg is not None:
                    b.got = {p: None if d is None else tuple(d[k] for k in sorted(d))
                             for p, d in b.got.items()}
            add(done=LOOK if seg is None else min(SEGMENT, f.size - seg * SEGMENT))
            return next_stage(b) if last else None

        tasks = []
        for fs in groups:
            b = _Batch(fs, -2)
            tasks += [(b, f, None) for f in fs]
        self._crew(tasks, one, self._workers(1))
        return out

    def _unlinked(self, fs):
        """Without second names (hard links, a share mounted twice) of a file already there."""
        seen, out, twins = set(), [], {}
        for f in fs:
            if f.ident:
                if f.ident in seen:
                    self.linked += 1
                    continue
                seen.add(f.ident)
                if f.remote:             # same number and date on two connections: one file
                    k = (f.ident[1], int(f.mtime), f.size)
                    if twins.setdefault(k, f.ident[0]) != f.ident[0]:
                        self.linked += 1
                        continue
            out.append(f)
        return out

    # -- lookalikes --------------------------------------------------------------------------

    def _fact(self, what, f, fn):
        """fn() for a file, remembered in the journal. None if it can't be read."""
        old = self.journal.get(what, f)
        if old is not None:
            return old or None
        try:
            with self._gate(f.path):
                v = self._net(f.path, fn)
        except mediaprint.ToolStopped:
            raise Stopped() from None
        except Stopped:
            raise
        except Exception as exc:  # noqa: BLE001 - one odd file mustn't end the whole check
            self._failed(f.path, exc)
            return None
        if v is None and f.remote and not self._root_there(f.path):
            self._wait_for(f.path)          # a tool failed because the share went away
            return self._fact(what, f, fn)
        self.journal.put(what, f, v or 0)
        return v

    def _each(self, files, fn, phase_part=(0.0, 1.0), cpu=True):
        done, total, a, b = [0], max(1, len(files)), *phase_part

        def one(f):
            fn(f)
            with self._lock:
                done[0] += 1
            self.report(fraction=a + (b - a) * done[0] / total,
                        detail="%s of %s" % (format(done[0], ","), format(total, ",")))
        self._crew(files, one, self._workers(1, cpu))

    def _pictures(self, files):
        from caracal.explorer import thumbs
        self._begin("Comparing pictures")
        if not self.o.raw:
            files = [f for f in files if
                     f.path.rsplit(".", 1)[-1].lower() not in thumbs.RAW_EXTS]
        limit = mediaprint.allowed_bits(self.o.similarity)
        prints, sure = {}, set()

        def save(f, p):
            if p:
                prints[f.path] = (int(p[0], 16), bytes.fromhex(p[1]))
                if p[2]:
                    f.info.update(width=p[2], height=p[3])

        def preview(f):
            def read():
                with self._open(f) as fh:
                    head = bytes(self._read(fh, min(PREVIEW, f.size)))
                p = mediaprint.picture_preview(head)
                return p and ["%032x" % p[0], p[1].hex(), p[2], p[3]]
            p = self._fact("preview", f, read)
            if p:
                save(f, p)

        def whole(f):
            def read():
                data = self._ram.pop(f.path)
                if data is None and f.size <= 96 << 20 and \
                        f.path.rsplit(".", 1)[-1].lower() not in thumbs.RAW_EXTS:
                    with self._open(f) as fh:
                        data = bytes(self._read(fh, f.size))
                got = mediaprint.decode(f.path, data)
                if got is None:
                    return None
                p = mediaprint.bits_of(got[0])
                return ["%032x" % p[0], p[1].hex(), got[1], got[2]] if p else ["", "", 0, 0]
            p = self._fact("picture", f, read)
            sure.add(f.path)
            if p and p[0]:
                save(f, p)
            else:
                prints.pop(f.path, None)
                if p is None:
                    with self._lock:
                        self.undecoded += 1

        quick = self.o.previews and any(f.path.lower().endswith((".jpg", ".jpeg")) for f in files)
        if quick:
            jpg = [f for f in files if f.path.lower().endswith((".jpg", ".jpeg", ".jpe"))]
            self._each(jpg, preview, (0.0, 0.4), cpu=False)
            self._each([f for f in files if f.path not in prints], whole, (0.4, 0.7))
            have = [f for f in files if f.path in prints]
            loose = set()
            for a, b in self._near(have, prints, min(23, limit + 6), slack=8):
                loose.update((a.path, b.path))
            self._each([f for f in have if f.path in loose and f.path not in sure], whole,
                       (0.7, 0.98))
            files = [f for f in have if f.path in loose and f.path in sure]
        else:
            self._each(files, whole, (0.0, 0.95))
        files = [f for f in files if f.path in prints]
        files.sort(key=File.quality, reverse=True)
        near = collections.defaultdict(dict)
        for a, b in self._near(files, prints, limit, shape=True):
            d = (prints[a.path][0] ^ prints[b.path][0]).bit_count()
            near[a.path][b.path] = near[b.path][a.path] = 100 - 100.0 * d / mediaprint.BITS
        return self._stars("picture", files, near)

    def _near(self, files, prints, limit, slack=0, shape=False):
        """Pairs of files whose picture fingerprints differ in at most `limit` bits."""
        cmax = 6 + limit * 0.8 + slack
        n = len(files)
        P = [prints[f.path] for f in files]
        ratio = [f.info["width"] / f.info["height"] if f.info.get("height") else 0 for f in files]

        def ok(i, j):
            if (P[i][0] ^ P[j][0]).bit_count() > limit:
                return False
            if shape and ratio[i] and ratio[j] and \
                    abs(ratio[i] - ratio[j]) > 0.04 * max(ratio[i], ratio[j]):
                return False
            return mediaprint.colour_gap(P[i][1], P[j][1]) <= cmax
        if n <= 3000:
            bits = [p[0] for p in P]
            for i in range(n):
                self.check()
                x = bits[i]
                for j in range(i + 1, n):
                    if (x ^ bits[j]).bit_count() <= limit and ok(i, j):
                        yield files[i], files[j]
            return
        # Many pictures: eight 16-bit slices; two fingerprints within `limit` bits have a slice
        # within limit // 8 bits, so only those need a full comparison.
        reach = limit // 8
        flips = [0] + [1 << a for a in range(16)] if reach >= 1 else [0]
        if reach >= 2:
            flips += [1 << a | 1 << b for a in range(16) for b in range(a)]
        tables = [collections.defaultdict(list) for _ in range(8)]
        for i, (h, _c) in enumerate(P):
            if i % 200 == 0:
                self.check()
            found = set()
            for s in range(8):
                key, table = h >> (16 * s) & 0xFFFF, tables[s]
                for fl in flips:
                    hit = table.get(key ^ fl)
                    if hit:
                        found.update(hit)
                table[key].append(i)
            for j in found:
                if ok(i, j):
                    yield files[j], files[i]

    def _stars(self, kind, files, near):
        """Groups around the best file: everything in one is like its first file (so a chain
        of small differences can't pull in something else). files: best first."""
        used, out = set(), []
        byp = {f.path: f for f in files}
        for f in files:
            if f.path in used or f.path not in near:
                continue
            mates = [byp[p] for p in near[f.path] if p in byp and p not in used and p != f.path]
            if not mates:
                continue
            mates.sort(key=lambda m: -near[f.path][m.path])
            used.add(f.path)
            used.update(m.path for m in mates)
            notes = {m.path: "%d %% alike" % int(near[f.path][m.path]) for m in mates}
            g = Group(kind, [f] + mates, notes)
            notes[f.path] = "Best quality" if g.best() is f else "The others are like this one"
            out.append(g)
        return out

    def _probe_all(self, files, part=(0.0, 1.0)):
        def one(f):
            info = self._fact("probe", f, lambda: mediaprint.probe(f.path, self.stopping) or None)
            if info:
                f.info.update(info)
            else:
                with self._lock:
                    self.undecoded += 1
        # mostly waiting for the drive, little work for the processor
        self._each([f for f in files if "length" not in f.info], one, part, cpu=False)

    def _songs(self, files):
        self._begin("Comparing song details")
        self._probe_all(files)
        by = collections.defaultdict(list)
        for f in files:
            k = mediaprint.song_key(f.info)
            if k and f.info.get("length"):
                by[k].append(f)
        out = []
        for fs in by.values():
            fs.sort(key=File.quality, reverse=True)
            near = collections.defaultdict(dict)
            for i, a in enumerate(fs):
                for b in fs[i + 1:]:
                    if abs(a.info["length"] - b.info["length"]) <= 3:
                        near[a.path][b.path] = near[b.path][a.path] = 100
            for g in self._stars("song", fs, near):
                first = g.notes[g.files[0].path]
                g.notes = {f.path: "Same artist, title and length" for f in g.files}
                g.notes[g.files[0].path] = first
                out.append(g)
        return out

    def _sounds(self, files):
        self._begin("Comparing sound")
        self._probe_all(files, (0.0, 0.2))
        files = [f for f in files if f.info.get("length", 0) >= 10]
        prints = {}

        def one(f):
            p = self._fact("sound", f, lambda: mediaprint.sound_print(f.path, self.stopping))
            if p:
                prints[f.path] = p
        # only songs with another about as long can be the same recording
        self._each(self._close_lengths(files, 7, 0.0), one, (0.2, 0.95))
        files = sorted((f for f in files if f.path in prints), key=File.quality, reverse=True)
        where = collections.defaultdict(list)
        near = collections.defaultdict(dict)
        least = self.o.similarity / 100.0 - 0.22          # 92 % on the slider: 0.70 here
        for i, f in enumerate(files):
            self.check()
            p = prints[f.path]
            votes = collections.Counter()
            for at, v in enumerate(p):
                hits = where.get(v >> 12)
                if hits and len(hits) < 400:               # silence is in every song
                    for j, at2 in hits:
                        votes[j, at2 - at] += 1
            best = {}
            for (j, off), n in votes.most_common(200):
                if n >= 3 and j not in best and \
                        abs(files[j].info["length"] - f.info["length"]) <= 7:
                    best[j] = mediaprint.sound_match(prints[files[j].path], p, off)
            for j, m in best.items():
                if m >= least:
                    near[f.path][files[j].path] = near[files[j].path][f.path] = 100 * m
            for at, v in enumerate(p):
                where[v >> 12].append((i, at))
        return self._stars("sound", files, near)

    @staticmethod
    def _close_lengths(files, seconds, share):
        """Files with another one about as long."""
        fs = sorted((f for f in files if f.info.get("length")), key=lambda f: f.info["length"])
        keep = set()
        for a, b in zip(fs, fs[1:]):
            if b.info["length"] - a.info["length"] <= max(seconds, share * b.info["length"]):
                keep.update((a.path, b.path))
        return [f for f in fs if f.path in keep]

    def _videos(self, files):
        self._begin("Comparing videos")
        self._probe_all(files, (0.0, 0.3))
        files = [f for f in files if f.info.get("length", 0) >= 1]
        frames = {}
        gpu = self.o.gpu

        def one(f):
            def look():
                fr = mediaprint.video_frames(f.path, f.info["length"], gpu, self.stopping)
                if not any(fr):
                    return None
                return [["%032x" % x[0], x[1].hex()] if x else None for x in fr]
            v = self._fact("frames", f, look)
            if v:
                frames[f.path] = [(int(x[0], 16), bytes.fromhex(x[1])) if x else None for x in v]
        self._each(self._close_lengths(files, 1.0, 0.002), one, (0.3, 0.98))
        files = sorted((f for f in files if f.path in frames), key=lambda f: f.info["length"])
        limit = mediaprint.allowed_bits(self.o.similarity) * 1.3
        near = collections.defaultdict(dict)
        for i, a in enumerate(files):
            self.check()
            for b in files[i + 1:]:
                la, lb = a.info["length"], b.info["length"]
                if lb - la > max(1.0, 0.002 * lb):
                    break
                gap = mediaprint.frames_gap(frames[a.path], frames[b.path])
                if gap and gap[0] <= limit and gap[1] <= 8 + limit * 0.8:
                    s = 100 - 100.0 * gap[0] / mediaprint.BITS
                    near[a.path][b.path] = near[b.path][a.path] = s
        files.sort(key=File.quality, reverse=True)
        return self._stars("video", files, near)

    # -- all of it ------------------------------------------------------------------------------

    def run(self):
        """The groups, most space to win first. Raises Stopped."""
        o = self.o
        looks = [(o.similar_pictures, "pictures", self._pictures),
                 (o.same_song, "music", self._songs), (o.same_sound, "music", self._sounds),
                 (o.similar_videos, "video", self._videos)]
        looks = [(k, fn) for on, k, fn in looks if on and k in o.kinds]
        self.steps = 1 + bool(o.exact) + len(looks)
        self._list()
        self.check()
        groups = []
        if o.exact in ("name", "namesize"):
            groups = self._by_name()
        elif o.exact:
            groups = self._by_content()
        named = groups if o.exact in ("name", "namesize") else []
        groups = [] if named else groups
        for kind, fn in looks:
            # one of each set of identical files is enough; the others join its group after
            extra = {f.path for g in groups if g.exact for f in g.files[1:]}
            files = self._unlinked([f for f in self.files if f.kind == kind and
                                    f.path not in extra])
            groups = _merge(groups, fn(files))
        self._ram = _Ram(0)
        for g in groups:
            if g.exact:
                for f in g.files:
                    g.notes.setdefault(f.path, "Identical" if g.kind == "identical"
                                       else "Same size and samples")
        groups += named
        groups.sort(key=lambda g: (-g.wasted, g.files[0].path))
        self.files = []
        return groups


def _merge(groups, new):
    """Lookalike groups take in the groups (identical copies, the same song…) they share a
    file with, so no file is in two of them."""
    owner = {f.path: g for g in groups for f in g.files}
    gone = set()
    for n in new:
        mine = {f.path for f in n.files}
        for shared in list(n.files):
            g = owner.get(shared.path)
            if g is None or g is n:
                continue
            gone.add(id(g))
            for f in g.files:
                if f.path not in mine:
                    mine.add(f.path)
                    n.files.append(f)
                    n.notes[f.path] = "Identical to %s" % pth.name(shared.path) if g.exact \
                        else g.notes.get(f.path, "")
                    f.info = f.info or dict(shared.info)
                owner[f.path] = n
        for p in mine:
            owner[p] = n
    return [g for g in groups + new if id(g) not in gone]


# -- removing ------------------------------------------------------------------------------------

def same_file(a, b):
    """Is b really a itself, seen through another folder? True, False, or None for "maybe"
    (the caller then checks that b survives renaming a). Across mounts it changes a's date
    for a moment and looks whether b's follows: two connections to one share, or an Unraid
    user share and the disk share under it, can't be told apart any other way."""
    sa, sb = os.stat(a), os.stat(b)
    if sa.st_ino and (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino):
        return None if sa.st_nlink > 1 and not pth.same(a, b) else True
    if sa.st_dev == sb.st_dev:
        return False
    if int(sa.st_mtime) != int(sb.st_mtime) or sa.st_size != sb.st_size:
        return None
    try:
        os.utime(a, ns=(sa.st_atime_ns, sa.st_mtime_ns - 7_000_000_000))
    except OSError:
        return True if sa.st_ino == sb.st_ino else None
    try:
        with open(b, "rb") as fh:           # opening asks the server, a plain stat may not
            fh.read(1)
            return True if int(os.fstat(fh.fileno()).st_mtime) != int(sb.st_mtime) else None
    finally:
        os.utime(a, ns=(sa.st_atime_ns, sa.st_mtime_ns))


def same_content(a, b, check=lambda: None, tick=lambda n: None):
    block = 4 << 20
    with open(a, "rb", buffering=0) as fa, open(b, "rb", buffering=0) as fb:
        if os.fstat(fa.fileno()).st_size != os.fstat(fb.fileno()).st_size:
            return False
        ba, bb = bytearray(block), bytearray(block)
        while True:
            check()
            n = _fill(fa, ba)
            if n != _fill(fb, bb) or memoryview(ba)[:n] != memoryview(bb)[:n]:
                return False
            tick(n)
            if n < block:
                return True


def _fill(fh, buf):
    view, got = memoryview(buf), 0
    while got < len(buf):
        k = fh.readinto(view[got:])
        if not k:
            break
        got += k
    return got


SAME = "it is the same file as the copy to keep, seen through another folder"


def remove(f, keeper, permanent, exact, compare, trash, delete,
           check=lambda: None, tick=lambda n: None):
    """Remove one extra copy, if its keeper is really there and really another file.
    f, keeper: File. Returns (what trash() returned or None, "") or (None, why it was kept).
    exact: both are supposed to hold the same; compare: read both to make sure."""
    path = f.path
    try:
        st, ks = os.stat(path, follow_symlinks=False), os.stat(keeper.path)
    except OSError as exc:
        return None, "it or the copy to keep can't be read (%s)" % (exc.strerror or exc)
    if st.st_size != f.size or abs(st.st_mtime - f.mtime) > 2:
        return None, "it changed since the check"
    if ks.st_size != keeper.size or abs(ks.st_mtime - keeper.mtime) > 2 or \
            exact and ks.st_size != st.st_size:
        return None, "the copy to keep changed since the check"
    same = same_file(path, keeper.path)
    if same:
        return None, SAME
    if not _opens(keeper.path):
        return None, "the copy to keep can't be opened"
    if compare and not same_content(path, keeper.path, check, tick):
        return None, "the contents turned out to be different"
    check()
    if permanent:
        if same is None:         # does the keeper survive a rename?
            tmp = path + ".caracal-del"
            os.rename(path, tmp)
            if not _opens(keeper.path):
                os.rename(tmp, path)
                return None, SAME
            try:
                delete(tmp)
            except OSError:
                os.rename(tmp, path)
                raise
        else:
            delete(path)
        return None, ""
    where = trash(path)
    if same is None and where and not _opens(keeper.path):
        from caracal.explorer import fileops
        fileops.restore_from_trash(where)
        return None, SAME
    return where, ""


def _opens(path):
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False
