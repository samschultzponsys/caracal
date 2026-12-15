"""Duplicate files and space use: the Qt-free work behind "Find duplicate files…" and
"Space map…". Sizes come from the fast-search index when a folder is indexed (no walk
over the network); identical sizes are then confirmed by content fingerprints."""

import hashlib
import os
import stat

from caracal import indexdb

CHUNK = 1 << 20
EDGE = 64 * 1024


class Stopped(Exception):
    pass


def _walk(root, should_stop, skip_hidden=True):
    """Yield (path, size, mtime) for regular files under root, without following links."""
    stack = [root]
    while stack:
        if should_stop():
            raise Stopped()
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                if skip_hidden and e.name.startswith("."):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        yield e.path, st.st_size, st.st_mtime
                except OSError:
                    continue


def _from_index(conn, drive_id, mount_point, rel, min_size):
    """(path, size, mtime) rows for files under rel in an indexed root."""
    mp = mount_point.rstrip("/")
    if rel:
        rows = conn.execute(
            "SELECT d.path, f.name, f.size, f.mtime FROM files f JOIN dirs d ON d.id=f.dir "
            "WHERE f.drive=? AND f.is_dir=0 AND f.size>=? AND (d.path=? OR d.path LIKE ? ESCAPE '\\')",
            (drive_id, min_size, rel, rel.replace("\\", "\\\\").replace("%", "\\%")
             .replace("_", "\\_") + "/%"))
    else:
        rows = conn.execute(
            "SELECT d.path, f.name, f.size, f.mtime FROM files f JOIN dirs d ON d.id=f.dir "
            "WHERE f.drive=? AND f.is_dir=0 AND f.size>=?", (drive_id, min_size))
    for folder, name, size, mtime in rows:
        yield os.path.join(mp, folder, name) if folder else os.path.join(mp, name), size or 0, mtime or 0


def gather(roots, min_size=1, should_stop=lambda: False, index=None, progress=None):
    """{size: [(path, mtime)]} for every file of at least min_size under roots.
    index: optional [(root_path, db_path, drive_id, mount_point)] covering some roots."""
    by_size = {}
    seen = set()
    count = 0
    for root in roots:
        root = os.path.abspath(root).rstrip("/") or "/"
        src, conn = None, None
        for ipath, db_path, drive_id, mp in index or ():
            if ipath == root:
                conn = indexdb.connect(db_path, readonly=True)
                if conn is not None:
                    rel = "" if root == mp.rstrip("/") else os.path.relpath(root, mp)
                    src = list(_from_index(conn, drive_id, mp, rel, min_size))
                    conn.close()
                break
        if src is None:
            src = _walk(root, should_stop)
        for path, size, mtime in src:
            if size < min_size or path in seen:
                continue
            seen.add(path)
            by_size.setdefault(size, []).append((path, mtime))
            count += 1
            if progress and count % 500 == 0:
                if should_stop():
                    raise Stopped()
                progress(phase="list", files=count)
    return by_size


def _edges(path, size):
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        h.update(f.read(EDGE))
        if size > 2 * EDGE:
            f.seek(-EDGE, os.SEEK_END)
            h.update(f.read(EDGE))
    return h.digest()


def _full(path, should_stop):
    h = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as f:
        while True:
            if should_stop():
                raise Stopped()
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.digest()


def _split(paths, key):
    groups = {}
    for p in paths:
        try:
            groups.setdefault(key(p), []).append(p)
        except OSError:
            continue
    return [g for g in groups.values() if len(g) > 1]


def find(roots, min_size=1, should_stop=lambda: False, index=None, progress=None):
    """Groups of identical files: [{"size", "paths": [...], "wasted"}], biggest waste first.
    Same size → same first/last 64 KB → same full fingerprint."""
    by_size = gather(roots, min_size, should_stop, index, progress)
    candidates = [(s, [p for p, _ in v]) for s, v in by_size.items() if len(v) > 1]
    total = sum(s * len(v) for s, v in candidates) or 1
    done = 0
    out = []
    for size, paths in sorted(candidates, reverse=True):
        if should_stop():
            raise Stopped()
        groups = _split(paths, lambda p: _edges(p, size)) if size else [paths]
        if size > 2 * EDGE:
            groups = [g2 for g in groups for g2 in _split(g, lambda p: _full(p, should_stop))]
        for g in groups:
            out.append({"size": size, "paths": sorted(g), "wasted": size * (len(g) - 1)})
        done += size * len(paths)
        if progress:
            progress(phase="compare", fraction=done / total, groups=len(out))
    out.sort(key=lambda g: (-g["wasted"], g["paths"][0]))
    return out


# -- space map ------------------------------------------------------------------------

def tree(root, should_stop=lambda: False, max_depth=6, progress=None):
    """{"name", "path", "size", "children": [...], "files": n} sizes summed bottom-up.
    Below max_depth only totals are kept, so huge shares stay small in memory."""
    count = [0]

    def walk(path, depth):
        node = {"name": os.path.basename(path) or path, "path": path, "size": 0,
                "files": 0, "children": []}
        try:
            it = os.scandir(path)
        except OSError:
            return node
        with it:
            entries = list(it)
        for e in entries:
            if should_stop():
                raise Stopped()
            try:
                if e.is_dir(follow_symlinks=False):
                    child = walk(e.path, depth + 1)
                    node["size"] += child["size"]
                    node["files"] += child["files"]
                    if depth < max_depth:
                        node["children"].append(child)
                    continue
                st = e.stat(follow_symlinks=False)
                if not stat.S_ISREG(st.st_mode):
                    continue
            except OSError:
                continue
            node["size"] += st.st_size
            node["files"] += 1
            count[0] += 1
            if depth < max_depth:
                node["children"].append({"name": e.name, "path": e.path, "size": st.st_size,
                                         "files": 1, "children": None})
            if progress and count[0] % 1000 == 0:
                progress(files=count[0])
        if node["children"]:
            node["children"].sort(key=lambda c: -c["size"])
        return node

    return walk(os.path.abspath(root), 0)


def squarify(sizes, x, y, w, h):
    """Squarified treemap: rectangles (x, y, w, h) for sizes (sorted biggest first),
    in the same order. Zero sizes get empty rectangles."""
    rects = [(x, y, 0.0, 0.0)] * len(sizes)
    items = [(s, i) for i, s in enumerate(sizes) if s > 0]
    total = float(sum(s for s, _ in items))
    if not items or w <= 0 or h <= 0:
        return rects
    scale = w * h / total
    areas = [(s * scale, i) for s, i in items]

    def worst(row, side):
        s = sum(a for a, _ in row)
        mx, mn = max(a for a, _ in row), min(a for a, _ in row)
        return max(side * side * mx / (s * s), (s * s) / (side * side * mn))

    row = []
    while areas:
        side = min(w, h)
        a = areas[0]
        if not row or worst(row + [a], side) <= worst(row, side):
            row.append(a)
            areas.pop(0)
            if areas:
                continue
        # lay out row along the short side
        s = sum(r for r, _ in row)
        if w >= h:
            cw = s / h if h else 0
            cy = y
            for r, i in row:
                rh = r / cw if cw else 0
                rects[i] = (x, cy, cw, rh)
                cy += rh
            x, w = x + cw, w - cw
        else:
            ch = s / w if w else 0
            cx = x
            for r, i in row:
                rw = r / ch if ch else 0
                rects[i] = (cx, y, rw, ch)
                cx += rw
            y, h = y + ch, h - ch
        row = []
    return rects


def index_sources(idx, roots):
    """[(root, db_path, drive_id, mount_point)] for roots inside the fast-search index."""
    out = []
    if idx is None:
        return out
    for root in roots:
        for drive_id in idx.covering(root):
            d = idx.drives.get(drive_id)
            if d is None or not idx.status().get(drive_id, {}).get("last_scan"):
                continue
            out.append((os.path.abspath(root).rstrip("/"), idx.db_path, drive_id, d.mount_point))
            break
    return out
