"""The Qt-free work behind "Space map…", and file lists from the fast-search index for the
duplicate check (caracal.dupcheck): no walk over the network when a folder is indexed."""

import os
import stat

from caracal import paths as pth


class Stopped(Exception):
    pass


def from_index(conn, drive_id, mount_point, rel, min_size):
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
            out.append((pth.strip(os.path.abspath(root)), idx.db_path, drive_id, d.mount_point))
            break
    return out
