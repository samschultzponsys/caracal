# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Folder contents model with Explorer behavior: columns Name / Date modified / Type / Size,
optional grouping (date buckets like "Yesterday", "Earlier this week", type, name, size),
Windows-style sizes ("1,234 KB") and dates, theme icons, async thumbnails, rename, drag and
drop routed through FileOperation. Loads in a background thread so slow network folders
don't freeze the window, and reloads when the folder changes."""

import math
import os
import re
import stat
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from PySide6.QtCore import (QAbstractItemModel, QDateTime, QFileInfo, QFileSystemWatcher,
                            QMimeData, QMimeDatabase, QModelIndex, QObject, QSize, Qt, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QApplication
import shiboken6

from caracal import paths as pth
from caracal import compat
from caracal import fsinfo
from caracal.explorer import columns as cols, metadata, theme, thumbs
from caracal.explorer.columns import (COLUMNS, DATE, NAME, SIZE, TYPE, date_bucket,  # noqa: F401
                                      name_bucket, size_bucket)

THUMB_EXTS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff", "svg", "ico", "xpm",
              "heic", "avif"}
GROUP_ROLE = Qt.UserRole + 10
MARK_COLORS = {"only": "#30a46c", "newer": "#0090ff", "older": "#f76b15", "differ": "#e5484d"}
MARK_TEXT = {"only": "Only on this side", "newer": "Newer on this side",
             "older": "Older on this side (the other side is newer)",
             "differ": "Same date, different size"}


@dataclass
class Entry:
    name: str
    path: str
    is_dir: bool
    size: int
    mtime: float
    hidden: bool
    type_name: str = ""
    group: int = 0          # index into the model's group list
    atime: float = 0.0
    mode: int = 0o644
    uid: int = 0
    gid: int = 0
    is_link: bool = False
    link: str = None        # symlink target, read on demand
    meta: dict = None       # extra details (picture/media/document), loaded in the background
    dir_size: int = None    # folders: total size, worked out in the background (foldersize)
    dir_size_partial: bool = False
    tags: list = None       # user.xdg.tags, read in the background (None = not read yet)


def win_size(n):
    """Windows Explorer style: always KB, rounded up, with separators."""
    return "%s KB" % format(int(math.ceil(n / 1024.0)), ",")


_RELAYS = []


def _feature(key, settings):
    from caracal import features
    return features.on(key, settings)


class _Relay(QObject):
    """Carries worker-thread results to the GUI thread. Holds the model weakly and checks
    it's still alive, so results that arrive after a window closed are just dropped."""
    loaded = Signal(int, str, list, str)
    thumb = Signal(str, QImage)
    meta = Signal(int, list)
    partial = Signal(int, str, list, int)
    dirsize = Signal(int, str, object, bool)
    tags = Signal(int, list)
    ownicon = Signal(str, object)

    def __init__(self, owner):
        super().__init__()
        self._owner = weakref.ref(owner)
        self.loaded.connect(lambda *a: self._call("_loaded", a))
        self.thumb.connect(lambda *a: self._call("_thumb_ready", a))
        self.meta.connect(lambda *a: self._call("_meta_ready", a))
        self.partial.connect(lambda *a: self._call("_partial", a))
        self.dirsize.connect(lambda *a: self._call("_dirsize_ready", a))
        self.tags.connect(lambda *a: self._call("_tags_ready", a))
        self.ownicon.connect(lambda *a: self._call("_own_icon_ready", a))

    def _call(self, name, args):
        owner = self._owner()
        if owner is not None and shiboken6.isValid(owner):
            getattr(owner, name)(*args)


BADGE_COLORS = {"online": "#3b82f6", "partial": "#3b82f6", "uploading": "#f59e0b"}
GHOST = 0.45            # opacity of a file that's only on the server


def sync_badge(icon, status, edge=64):
    """How a cloud file's icon shows where it is. On this device: unchanged (no mark).
    On the server only (or partly): the icon faded, and from 32 px up a small blue cloud in
    the bottom-right corner. Waiting to upload: an amber up arrow there (a dot when tiny)."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap
    if status not in BADGE_COLORS:
        return icon
    out = QIcon()
    color = QColor(BADGE_COLORS[status])
    for size in (16, 24, 32, 48, edge, 128, 256):
        base = icon.pixmap(size, size)
        if base.isNull():
            continue
        pm = QPixmap(base.size())
        pm.setDevicePixelRatio(base.devicePixelRatio())
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        w = base.width() / base.devicePixelRatio()
        if status != "uploading":
            p.setOpacity(GHOST)
        p.drawPixmap(0, 0, base)
        p.setOpacity(1.0)
        if status == "uploading" and w < 28:
            d = max(5.0, w * 0.34)
            p.setPen(QPen(QColor("white"), 1.0))
            p.setBrush(color)
            p.drawEllipse(QRectF(w - d - 0.5, w - d - 0.5, d, d))
        elif w >= 28:
            d = w * 0.42
            r = QRectF(w - d - 0.5, w - d - 0.5, d, d)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(r)
            c = r.center()
            k = d / 2
            if status == "uploading":
                pen = QPen(color, max(1.5, d / 7))
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                arrow = QPainterPath(QPointF(c.x() - k * .38, c.y() - k * .02))
                arrow.lineTo(c.x(), c.y() - k * .45)
                arrow.lineTo(c.x() + k * .38, c.y() - k * .02)
                p.drawPath(arrow)
                p.drawLine(QPointF(c.x(), c.y() + k * .48), QPointF(c.x(), c.y() - k * .4))
            else:
                def blob(x, y, rad):
                    q = QPainterPath()
                    q.addEllipse(QPointF(c.x() + k * x, c.y() + k * y), k * rad, k * rad)
                    return q
                base = QPainterPath()
                base.addRoundedRect(QRectF(c.x() - k * .62, c.y() - k * .02, k * 1.24, k * .44),
                                    k * .22, k * .22)
                cloud = base.united(blob(-.28, -.02, .3)).united(blob(.12, -.12, .38))
                p.setBrush(color)
                p.drawPath(cloud)
        p.end()
        out.addPixmap(pm)
    return out


class DirModel(QAbstractItemModel):
    directoryLoaded = Signal(str)
    progress = Signal()          # loading count / details progress changed (status bar)
    repaint = Signal()           # many cells' text changed, not their size: views repaint

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.root = ""
        self.entries = []           # all entries (filtered for hidden)
        self.groups = []            # [(label, [Entry...])] when grouped
        self.group_by = "none"
        self.sort_col = NAME
        self.sort_order = Qt.AscendingOrder
        self.show_hidden = False
        self.hide_ext = False
        self.thumb_size = 0
        self.on_drop = None
        self.on_rename = None
        self.loading = False
        self.error = ""             # why the folder couldn't be read ("" = fine)
        self.all_entries = []
        self.filters = {}           # column -> set of bucket labels to show (header filters)
        self.entry_filter = None    # extra test per Entry (file dialogs: type filters)
        self.visible_cols = {NAME, DATE, TYPE, SIZE}
        self.cache_lookup = None    # path -> (rows, root id) from the search index, or None
        self.timing = {}            # last load: index_s (shown from index), share_s (live)
        self.stale_error = ""       # live listing failed; the index's copy is shown
        self.from_index = False     # showing the index's listing while the live one loads
        self.stopped = ""           # user stopped the load: "index" (index's copy) / "partial"
        self._gen = 0
        self._by_path = {}
        self._meta_cache = {}       # (path, mtime) -> details dict
        self._meta_pending = set()
        self._meta_pool = ThreadPoolExecutor(max_workers=3)
        self._mime = QMimeDatabase()
        self._types = {}
        self._thumbs = {}
        self._small_thumbs = {}     # from before zooming in, shown until the bigger ones come
        self._too_small = set()     # being loaded at the old size when the user zoomed in
        self._pending = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._video_pool = ThreadPoolExecutor(max_workers=2)   # slow ones: don't hold up pictures
        self._size_pool = ThreadPoolExecutor(max_workers=2)    # folder sizes
        self._sizes_changed = set()
        self._thumbs_changed = set()
        self._thumbs_timer = QTimer(self)
        self._thumbs_timer.setSingleShot(True)
        self._thumbs_timer.timeout.connect(self._flush_thumbs)
        self._sizes_timer = QTimer(self)
        self._sizes_timer.setSingleShot(True)
        self._sizes_timer.timeout.connect(self._flush_sizes)
        self._tag_pool = ThreadPoolExecutor(max_workers=1)     # file tags (xattrs)
        self._own_pool = None       # Windows: programs' / shortcuts' own icons (made when needed)
        self._own_pending = set()
        self._tag_icons = {}
        self.video_modes = ("thumb", "thumb")   # (local, network): off / thumb / play
        self._relay = _Relay(self)
        _RELAYS.append(self._relay)   # outlives the model: worker threads may still emit
        self._meta_timer = QTimer(self)        # re-sort/regroup once details trickle in
        self._meta_timer.setSingleShot(True)
        self._meta_timer.timeout.connect(self._rebuild)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _p: self._reload_timer.start(300))
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.timeout.connect(self.reload)

    # -- cloud sync status ------------------------------------------------------------

    SYNC_TIPS = {"online": "On the server only (downloads when opened)",
                 "local": "On this device", "partial": "Partly on this device",
                 "uploading": "Waiting to upload"}

    def set_sync(self, statuses):
        if statuses == getattr(self, "sync", {}):
            return
        self.sync = dict(statuses)
        if self.entries:
            self.repaint.emit()          # badges only: no row changes size

    def _badged(self, icon, e):
        st = getattr(self, "sync", {}).get(e.name) if not e.is_dir else None
        if st not in BADGE_COLORS or not getattr(self, "sync_marks", True):
            return icon
        cache = self.__dict__.setdefault("_badge_cache", {})
        key = (icon.cacheKey(), st)
        if key not in cache:
            if len(cache) > 2000:
                cache.clear()
            cache[key] = sync_badge(icon, st)
        return cache[key]

    # -- loading -------------------------------------------------------------------

    def setRootPath(self, path):
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        self.root = path
        self.error = ""
        self.stale_error = ""
        self.filters = {}
        self.marks = {}             # name -> compare mark ("only"/"newer"/"older"/"differ")
        self.sync = {}              # name -> cloud status (cloudfiles.ONLINE/LOCAL/…)
        self.beginResetModel()
        self.entries, self.groups, self.all_entries = [], [], []
        self._by_path = {}
        self._thumbs.clear()
        self._small_thumbs.clear()
        self.endResetModel()
        if path:
            self.reload()
        return QModelIndex()

    def rootPath(self):
        return self.root

    def reload(self):
        if not self.root:
            return
        self.marks = {}             # a compare's marks are stale once the folder changes
        self._gen += 1
        gen, root = self._gen, self.root
        self.stopped = ""
        self.loading = True
        self.load_started = time.monotonic()
        self.from_index = False
        self.timing = {"root": root, "index_s": None, "share_s": None, "index_root": None}
        if not self.all_entries and self.cache_lookup is not None:
            self._show_cached(root)
            if self.from_index:
                self.timing["index_s"] = time.monotonic() - self.load_started
        self._refreshing = bool(self.all_entries)
        self._next_partial = 0.0
        self.loaded_count = 0
        self.progress.emit()
        from caracal import threads
        threads.user_busy(3.0)              # the search index waits while this opens
        threading.Thread(target=self._scan, args=(gen, root), daemon=True).start()

    def _show_cached(self, root):
        """Indexed folder: show the index's listing right away (a local database read),
        while the live listing from the share loads and then replaces it."""
        try:
            hit = self.cache_lookup(root)
        except Exception:
            hit = None
        if not hit or not hit[0]:
            return
        self.timing["index_root"] = hit[1]
        uid, gid = compat.getuid(), compat.getgid()
        entries = []
        for name, is_dir, size, mtime in hit[0]:
            e = Entry(name, os.path.join(root, name), is_dir, 0 if is_dir else size, mtime,
                      name.startswith("."), mode=0o40755 if is_dir else 0o100644,
                      uid=uid, gid=gid)
            e.type_name = self.type_name(e)
            e.meta = self._meta_cache.get((e.path, e.mtime))
            entries.append(e)
        self.all_entries = entries
        self._by_path = {e.path: e for e in entries}
        self.from_index = True
        self._rebuild()

    def _scan(self, gen, root):
        from caracal.threads import user_busy as busy
        out = []
        err = ""
        last, sent = time.monotonic(), 0
        def entry(e):
            try:
                st = e.stat(follow_symlinks=True)
            except OSError:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    return None
            is_dir = stat.S_ISDIR(st.st_mode)
            try:
                link = e.is_symlink()
            except OSError:
                link = False
            return Entry(e.name, e.path, is_dir, 0 if is_dir else st.st_size,
                         st.st_mtime, e.name.startswith("."), atime=st.st_atime,
                         mode=st.st_mode, uid=st.st_uid, gid=st.st_gid, is_link=link)

        def results(it):
            """Entries in folder order. On a network share each item's details are a round
            trip to the server (and a subfolder that's its own export or dataset is
            mounted on first touch), so 8 are fetched at once there (8.8)."""
            if not fsinfo.is_remote(root):
                for e in it:
                    yield entry(e)
                return
            from caracal.threads import Lister
            items = list(it)                # reading the names alone is quick
            if not items:
                return
            with Lister(entry, items, 8) as lister:
                for i in range(len(items)):
                    yield lister.result(i)
                    if gen != self._gen:
                        return

        try:
            with os.scandir(root) as it:
                for item in results(it):
                    if gen != self._gen:
                        return              # navigated away: stop reading the share
                    now = time.monotonic()
                    if now - last > 0.25:
                        busy(2.0)               # still reading: the index keeps waiting
                        # show what we have so far (big or slow folders fill in as they load)
                        self._relay.partial.emit(gen, root, out[sent:], len(out))
                        last, sent = now, len(out)
                    if item is not None:
                        out.append(item)
        except PermissionError:
            err = "You don't currently have permission to access this folder."
        except FileNotFoundError:
            err = "This folder doesn't exist anymore. It may have been moved or deleted."
        except OSError as exc:
            err = "This folder can't be opened: %s" % (exc.strerror or exc)
        self._relay.loaded.emit(gen, root, out, err)

    def _partial(self, gen, root, chunk, count):
        if gen != self._gen or root != self.root:
            return
        self.loaded_count = count
        if chunk and not getattr(self, "_refreshing", False):
            for e in chunk:
                e.type_name = self.type_name(e)
                e.meta = self._meta_cache.get((e.path, e.mtime))
                self._by_path[e.path] = e
            self.all_entries = self.all_entries + chunk
            # Re-sorting and redrawing gets slower as a big folder fills in: space the
            # updates out (at least 6x as long as the last one took, and 1 s past a few
            # thousand items) so the window keeps responding while it loads.
            now = time.monotonic()
            if now >= getattr(self, "_next_partial", 0.0):
                self._rebuild()
                took = time.monotonic() - now
                gap = max(0.25, took * 6, 1.0 if len(self.all_entries) > 3000 else 0.0)
                self._next_partial = time.monotonic() + gap
        self.progress.emit()

    def _loaded(self, gen, root, entries, err=""):
        if gen != self._gen or root != self.root:
            return
        if getattr(self, "timing", None) and self.timing.get("root") == root:
            self.timing["share_s"] = time.monotonic() - self.load_started
            self.timing["share_failed"] = bool(err)
        if err and self.from_index and self.all_entries:
            # the share didn't answer: keep showing the index's copy, and say so
            self.loading = False
            self.stale_error = err
            self.progress.emit()
            self.directoryLoaded.emit(root)
            return
        self.stale_error = ""
        self.loading = False
        self.from_index = False
        self.loaded_count = len(entries)
        from caracal import threads
        threads.user_busy(1.5)              # and while its icons and details come in
        if not err and root not in self.watcher.directories() and \
                not fsinfo.is_unresponsive(root):
            self.watcher.addPath(root)
        self.error = err
        for e in entries:
            e.type_name = self.type_name(e)
            e.meta = self._meta_cache.get((e.path, e.mtime))
        self.all_entries = entries
        self._by_path = {e.path: e for e in entries}
        self._rebuild()
        self._request_meta()
        self._request_dir_sizes()
        self.request_tags()
        self.progress.emit()
        self.directoryLoaded.emit(root)

    def group_col(self):
        return cols.index_of(self.group_by) if self.group_by != "none" else -1

    def passes_filters(self, e, skip=None):
        for col, allowed in self.filters.items():
            if col != skip and cols.bucket(col, e)[1] not in allowed:
                return False
        return True

    def _rebuild(self):
        self.beginResetModel()
        self.entries = [e for e in self.all_entries
                        if (self.show_hidden or not e.hidden) and self.passes_filters(e)
                        and (self.entry_filter is None or self.entry_filter(e))]
        self._sort_entries(self.entries)
        self.groups = []
        gcol = self.group_col()
        if gcol >= 0:
            buckets = {}
            for e in self.entries:
                buckets.setdefault(cols.bucket(gcol, e), []).append(e)
            keys = sorted(buckets)
            if self.sort_col == gcol and self.sort_order == Qt.DescendingOrder and \
                    COLUMNS[gcol].kind != "date":
                keys.reverse()
            elif COLUMNS[gcol].kind == "date" and self.sort_col == gcol and \
                    self.sort_order == Qt.AscendingOrder:
                keys.reverse()
            self.groups = [(k[1], buckets[k]) for k in keys]
            for gi, (_label, items) in enumerate(self.groups):
                for e in items:
                    e.group = gi
        self.endResetModel()

    def _sort_entries(self, items):
        rev = self.sort_order == Qt.DescendingOrder
        col = self.sort_col if 0 <= self.sort_col < len(COLUMNS) else NAME
        present = [e for e in items if cols.value(col, e) not in (None, "")]
        missing = [e for e in items if cols.value(col, e) in (None, "")]
        present.sort(key=lambda e: cols.sort_key(col, e), reverse=rev)
        missing.sort(key=lambda e: _natural(e.name))
        items[:] = present + missing
        if cols.folders_first(col):
            items.sort(key=lambda e: not e.is_dir)   # folders first, like Explorer

    def set_filter(self, col, labels):
        if labels:
            self.filters[col] = set(labels)
        else:
            self.filters.pop(col, None)
        self._request_meta()
        self.request_tags()
        self._rebuild()

    def clear_filters(self):
        self.filters = {}
        self._rebuild()

    def filter_values(self, col):
        """[(label, count)] for the header filter of `col`, in Explorer's order. Counts
        respect the other columns' filters, so the lists narrow each other down."""
        counts = {}
        for e in self.all_entries:
            if (self.show_hidden or not e.hidden) and self.passes_filters(e, skip=col):
                k = cols.bucket(col, e)
                counts[k] = counts.get(k, 0) + 1
        return [(k[1], counts[k]) for k in sorted(counts)]

    # -- extra details (pictures, media, documents) -------------------------------------

    def meta_needed(self):
        if not _feature("features/meta_columns", self.settings):
            return False
        want = set(self.visible_cols) | {self.sort_col, self.group_col()} | set(self.filters)
        return any(0 <= c < len(COLUMNS) and COLUMNS[c].meta for c in want)

    def set_visible_columns(self, visible):
        self.visible_cols = set(visible)
        self._request_meta()
        self._request_dir_sizes()
        self.request_tags()

    # -- tags (user.xdg.tags) ---------------------------------------------------------------

    def tags_on(self):
        return self.settings_bool("tags", True)   # Preferences → Features → Tags

    def tags_wanted(self):
        """Read tags when the Tags column is shown, sorted, grouped or filtered by, or (on
        local disks only, where it's cheap) for the colour tint (explorer/tag_tint)."""
        if not self.tags_on() or not self.root or self.root.startswith("caracal:"):
            return False
        tcol = cols.index_of("tags")
        if tcol in ({self.sort_col, self.group_col()} | set(self.visible_cols) | set(self.filters)):
            return True
        return self.settings_bool("tag_tint", True) and not fsinfo.is_remote(self.root)

    def request_tags(self):
        if not self.tags_wanted():
            return
        pend = self.__dict__.setdefault("_tags_pending", set())
        if getattr(self, "_tags_gen", None) != self._gen:
            pend.clear()
            self._tags_gen = self._gen
        todo = [e.path for e in self.all_entries if e.tags is None and e.path not in pend]
        pend.update(todo)
        gen = self._gen
        for i in range(0, len(todo), 200):
            self._tag_pool.submit(self._load_tags, gen, todo[i:i + 200])

    def _load_tags(self, gen, paths):
        from caracal.explorer import tags
        out = []
        for p in paths:
            if gen != self._gen:
                return
            out.append((p, tags.get(p)))
        self._relay.tags.emit(gen, out)

    def _tags_ready(self, gen, results):
        if gen != self._gen:
            return
        changed = False
        for path, t in results:
            e = self._by_path.get(path)
            if e is not None and (e.tags or []) != (t or []):
                e.tags = t
                changed = True
        if not changed:
            return          # nothing tagged in this batch (the usual case): no repaint
        tcol = cols.index_of("tags")
        if tcol in (self.sort_col, self.group_col()) or tcol in self.filters:
            self._meta_timer.start(400)
        else:
            self._emit_all_changed()

    def set_entry_tags(self, path, new):
        """After the window changed a file's tags: show them straight away."""
        e = self._by_path.get(path)
        if e is None:
            return
        e.tags = list(new)
        idx = self.index_for_path(path)
        if idx.isValid():
            self.dataChanged.emit(idx.siblingAtColumn(0),
                                  idx.siblingAtColumn(self.columnCount() - 1))

    def tag_color(self, e):
        """Colour (QColor) of the first coloured tag on e, or None."""
        if not e.tags or not self.settings_bool("tag_tint", True):
            return None
        from caracal.explorer import tags
        table = getattr(self, "_tag_table", None)
        if table is None:
            table = self._tag_table = tags.colors(self.settings)
        for t in e.tags:
            c = table.get(t.lower())
            if c:
                return QColor(c)
        return None

    def tag_icon(self, e):
        """A row of coloured dots for the Tags column."""
        from caracal.explorer import tags
        if not e.tags:
            return None
        table = getattr(self, "_tag_table", None)
        if table is None:
            table = self._tag_table = tags.colors(self.settings)
        colours = tuple(table[t.lower()] for t in e.tags if t.lower() in table)[:5]
        if not colours:
            return None
        icon = self._tag_icons.get(colours)
        if icon is None:
            from PySide6.QtGui import QPainter
            d = 10
            pm = QPixmap(d * len(colours) - 3 * (len(colours) - 1) + 2, d + 2)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            for i, c in enumerate(colours):
                p.setPen(QColor(0, 0, 0, 90))
                p.setBrush(QColor(c))
                p.drawEllipse(1 + i * (d - 3), 1, d - 1, d - 1)
            p.end()
            icon = self._tag_icons[colours] = QIcon(pm)
        return icon

    def reload_tag_colors(self):
        self._tag_table = None
        self._tag_icons = {}
        self._emit_all_changed()

    # -- folder sizes (Size column) -------------------------------------------------------

    def _request_dir_sizes(self):
        from caracal.explorer import foldersize
        if SIZE not in self.visible_cols or not self.root or \
                not foldersize.wanted(self.settings, self.root):
            return
        gen = self._gen
        for e in self.all_entries:
            if not e.is_dir or e.dir_size is not None or e.is_link:
                continue
            hit = foldersize.cached(e.path)
            if hit:
                e.dir_size, e.dir_size_partial = hit[0], not hit[1]
                continue
            self._size_pool.submit(self._measure_dir, gen, e.path)

    def _measure_dir(self, gen, path):
        from caracal.explorer import foldersize
        if gen != self._gen:
            return
        size, complete = foldersize.measure(path, lambda: gen != self._gen)
        self._relay.dirsize.emit(gen, path, size, complete)

    def _dirsize_ready(self, gen, path, size, complete):
        if gen != self._gen:
            return
        e = self._by_path.get(path)
        if e is None:
            return
        e.dir_size, e.dir_size_partial = int(size), not complete
        # tell the view in batches: one dataChanged per folder made Qt measure the row again
        # each time (~265 data() calls) — thousands of subfolders froze the window (#1)
        self._sizes_changed.add(path)
        if not self._sizes_timer.isActive():
            self._sizes_timer.start(150)
        if self.sort_col == SIZE or self.group_col() == SIZE:
            self._meta_timer.start(400)

    def _flush_sizes(self):
        paths, self._sizes_changed = self._sizes_changed, set()
        spans = {}                  # group -> [first row, last row]
        for p in paths:
            idx = self.index_for_path(p)
            if not idx.isValid():
                continue
            g = idx.internalId()
            lo, hi = spans.get(g, (idx.row(), idx.row()))
            spans[g] = (min(lo, idx.row()), max(hi, idx.row()))
        if len(paths) > 40:
            # a big batch: dataChanged over a range makes Qt measure every row in it again
            # (4,000 rows: ~50 s). Row heights don't depend on the size text, so a repaint
            # (just the rows on screen) is enough.
            self.repaint.emit()
            return
        for g, (lo, hi) in spans.items():
            parent = self.index(g - 1, 0) if g else QModelIndex()
            self.dataChanged.emit(self.index(lo, SIZE, parent), self.index(hi, SIZE, parent),
                                  [Qt.DisplayRole])

    def _request_meta(self):
        if not self.meta_needed():
            return
        todo = [e for e in self.all_entries if e.meta is None and e.path not in self._meta_pending]
        if not todo:
            return
        gen = self._gen
        for i in range(0, len(todo), 40):
            chunk = [(e.path, e.is_dir, e.mtime) for e in todo[i:i + 40]]
            self._meta_pending.update(p for p, _d, _m in chunk)
            self._meta_pool.submit(self._load_meta, gen, chunk)

    def _load_meta(self, gen, chunk):
        out = []
        for path, is_dir, mtime in chunk:
            if gen != self._gen:
                out.append((path, mtime, None))
                continue
            out.append((path, mtime, metadata.read(path, is_dir)))
        self._relay.meta.emit(gen, out)

    def _meta_ready(self, gen, results):
        for path, mtime, info in results:
            self._meta_pending.discard(path)
            if info is None:
                continue
            if len(self._meta_cache) > 50000:
                self._meta_cache.clear()
            self._meta_cache[(path, mtime)] = info
            e = self._by_path.get(path)
            if e is not None and e.mtime == mtime:
                e.meta = info
        self.progress.emit()
        if gen != self._gen:
            return
        meta_order = {c for c in (self.sort_col, self.group_col(), *self.filters)
                      if 0 <= c < len(COLUMNS) and COLUMNS[c].meta}
        if meta_order:
            self._meta_timer.start(400)
        else:
            self._emit_all_changed()

    def stop_loading(self):
        """Stop reading the share for this folder and keep what's shown: the search
        index's copy, or the items listed so far. Returns False if nothing was running.
        (A read stuck in the kernel can't be interrupted; its result is just ignored.)"""
        was_loading = self.loading
        if not was_loading and not self._meta_pending:
            return False
        self._gen += 1                  # late scan / details results are dropped
        self._meta_pending.clear()
        if was_loading:
            self.loading = False
            self.stopped = "index" if self.from_index else "partial"
            if self.root in self.watcher.directories():
                self.watcher.removePath(self.root)
        self.progress.emit()
        if was_loading:
            self.directoryLoaded.emit(self.root)
        return True

    def details_left(self):
        return len(self._meta_pending)

    def _emit_all_changed(self):
        """Everything may look different (tags, details arrived): one repaint, at most every
        quarter second, however many batches arrive (each one made the view re-measure
        every row: a 3,000-file folder froze for seconds)."""
        if getattr(self, "_all_changed_soon", False):
            return
        self._all_changed_soon = True
        QTimer.singleShot(250, self, self._emit_all_changed_now)

    def _emit_all_changed_now(self):
        # details / tags for the whole folder came in: repaint (rows keep their size; a
        # ranged dataChanged made Qt re-measure every row of a big folder)
        self._all_changed_soon = False
        if self.entries:
            self.repaint.emit()

    def set_group_by(self, mode):
        self.group_by = mode
        self._rebuild()
        self.request_tags()

    def set_show_hidden(self, on):
        self.show_hidden = on
        self._rebuild()

    def sort(self, column, order=Qt.AscendingOrder):
        self.sort_col, self.sort_order = column, order
        self._rebuild()
        self.request_tags()

    def type_name(self, e):
        if e.is_dir:
            return "File folder"
        ext = e.name.rsplit(".", 1)[-1].lower() if "." in e.name.lstrip(".") else ""
        if ext not in self._types and pth.WINDOWS:
            from caracal.win import look
            self._types[ext] = look.type_name(ext) or ("%s File" % ext.upper() if ext else "File")
        if ext not in self._types:
            mt = self._mime.mimeTypeForFile(e.name, QMimeDatabase.MatchExtension)
            comment = mt.comment() if mt.isValid() and not mt.isDefault() else ""
            self._types[ext] = comment[:1].upper() + comment[1:] if comment else \
                ("%s File" % ext.upper() if ext else "File")
        return self._types[ext]

    # -- structure -------------------------------------------------------------------
    # Grouped: top level = groups (internalId 0), children = entries (internalId = group+1).
    # Flat: top level = entries (internalId 0, but no groups).

    def grouped(self):
        return bool(self.groups)

    def index(self, row, column=0, parent=QModelIndex()):
        if isinstance(row, str):        # index(path) convenience
            return self.index_for_path(row)
        if column < 0 or column >= len(COLUMNS) or row < 0:
            return QModelIndex()
        if not parent.isValid():
            n = len(self.groups) if self.grouped() else len(self.entries)
            return self.createIndex(row, column, 0) if row < n else QModelIndex()
        if self.grouped() and parent.internalId() == 0:
            g = parent.row()
            if g < len(self.groups) and row < len(self.groups[g][1]):
                return self.createIndex(row, column, g + 1)
        return QModelIndex()

    def parent(self, index=QModelIndex()):
        if not index.isValid() or index.internalId() == 0:
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, 0)

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            return len(self.groups) if self.grouped() else len(self.entries)
        if self.grouped() and parent.internalId() == 0 and parent.column() == 0:
            return len(self.groups[parent.row()][1])
        return 0

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def hasChildren(self, parent=QModelIndex()):
        return self.rowCount(parent) > 0

    def entry(self, index):
        if not index.isValid():
            return None
        if self.grouped():
            if index.internalId() == 0:
                return None
            items = self.groups[index.internalId() - 1][1]
            return items[index.row()] if index.row() < len(items) else None
        return self.entries[index.row()] if index.row() < len(self.entries) else None

    def is_group(self, index):
        return index.isValid() and self.grouped() and index.internalId() == 0

    def index_for_path(self, path):
        """The row of `path`. A path → row table, checked on use and rebuilt when the
        listing changed: a linear search per call made every folder size, thumbnail and
        icon that arrived cost a pass over the whole folder (4,000 subfolders with the Size
        column: over a minute of frozen window, issue #1)."""
        grouped = self.grouped()
        rows = getattr(self, "_row_map", None)
        if rows is not None:
            hit = rows.get(path)
            if hit is not None:
                gi, i = hit
                items = self.groups[gi - 1][1] if gi else self.entries
                if not grouped == bool(gi) or i >= len(items) or items[i].path != path:
                    hit = None
                if hit is not None:
                    return self.createIndex(i, 0, gi)
        # stale or unknown: rebuild the table (one pass), then look again
        rows = {}
        if not grouped:
            for i, e in enumerate(self.entries):
                rows[e.path] = (0, i)
        else:
            for gi, (_l, items) in enumerate(self.groups):
                for i, e in enumerate(items):
                    rows[e.path] = (gi + 1, i)
        self._row_map = rows
        hit = rows.get(path)
        if hit is None:
            return QModelIndex()
        return self.createIndex(hit[1], 0, hit[0])

    def filePath(self, index):
        e = self.entry(index)
        return e.path if e else ""

    def isDir(self, index):
        e = self.entry(index)
        return bool(e and e.is_dir)

    def fileInfo(self, index):
        return QFileInfo(self.filePath(index))

    def item_count(self):
        return len(self.entries)

    def total_count(self):
        return sum(1 for e in self.all_entries if self.show_hidden or not e.hidden)

    # -- data ----------------------------------------------------------------------

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and 0 <= section < len(COLUMNS):
            if role == Qt.DisplayRole:
                return COLUMNS[section].title
            if role == Qt.TextAlignmentRole and cols.right_aligned(section):
                return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if self.is_group(index):
            label, items = self.groups[index.row()]
            if role == Qt.DisplayRole and index.column() == 0:
                return "%s (%d)" % (label, len(items)) if self.settings_bool("group_counts") else label
            if role == GROUP_ROLE:
                return True
            if role == Qt.FontRole:
                f = QFont(QApplication.font())
                f.setPointSizeF(f.pointSizeF() * 1.15)
                return f
            return None
        e = self.entry(index)
        if e is None:
            return None
        col = index.column()
        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == NAME:
                if role == Qt.EditRole and _feature("features/rename_keep_ext", self.settings):
                    return e.name          # rename edits the full name; the extension isn't selected
                if self.hide_ext and not e.is_dir and "." in e.name.lstrip("."):
                    return e.name.rsplit(".", 1)[0]
                return e.name
            if role == Qt.EditRole:
                return None
            return cols.display(col, e, self)
        if role == Qt.DecorationRole and col == NAME:
            return self.icon_for(e)
        if role == Qt.BackgroundRole and getattr(self, "marks", None) and e.name in self.marks:
            c = QColor(MARK_COLORS[self.marks[e.name]])
            c.setAlpha(60)
            return c
        if role == Qt.BackgroundRole and e.tags:
            c = self.tag_color(e)
            if c is not None:
                c.setAlpha(45)
                return c
        if role == Qt.DecorationRole and e.tags and COLUMNS[col].key == "tags":
            return self.tag_icon(e)
        if role == Qt.ToolTipRole and col == NAME and getattr(self, "marks", None) and \
                e.name in self.marks:
            return MARK_TEXT[self.marks[e.name]]
        if role == Qt.TextAlignmentRole and cols.right_aligned(col):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole and col != NAME:
            return theme.color("subtle")
        if role == Qt.ToolTipRole and col == NAME and "/Trash/files/" in e.path or \
                role == Qt.ToolTipRole and col == NAME and "/.Trash-" in e.path:
            from caracal.explorer.fileops import trash_original
            orig, when = trash_original(e.path)
            if orig:
                return "%s\nOriginal location: %s\nDate deleted: %s" % (e.name, os.path.dirname(orig), when)
        if role == Qt.ToolTipRole and col == NAME:
            st = getattr(self, "sync", {}).get(e.name) if not e.is_dir and \
                getattr(self, "sync_marks", True) else None
            return "%s\nType: %s\nDate modified: %s%s%s%s" % (
                e.name, e.type_name, self.format_date(e.mtime),
                "" if e.is_dir else "\nSize: " + self.format_size(e.size),
                ("\nTags: " + ", ".join(e.tags)) if e.tags else "",
                ("\nStatus: " + self.SYNC_TIPS[st]) if st else "")
        return None

    def icon_for(self, e, thumbs_ok=True):
        """The thumbnail of an Entry (asked for in the background the first time), or the
        icon of its type."""
        if self.thumb_size and thumbs_ok and not e.is_dir:
            ext = e.name.rsplit(".", 1)[-1].lower()
            pdf = ext == "pdf" and self._pdf_thumbs()
            pics = ext in THUMB_EXTS and _feature("features/thumbnails", self.settings)
            other = ext in thumbs.OTHER_EXTS and _feature("features/thumbs_more", self.settings)
            if pics or ext in thumbs.VIDEO_EXTS or pdf or other:
                icon = self._thumbs.get(e.path)
                if icon is not None:
                    return self._badged(icon, e)
                self._request_thumb(e, ext in thumbs.VIDEO_EXTS, pdf=pdf, other=other)
                icon = self._small_thumbs.get(e.path)
                if icon is not None:         # zoomed in: the smaller one until it's ready
                    return self._badged(icon, e)
        if pth.WINDOWS:
            from caracal.win import look
            target = look.own_icon_target(e.path, e.is_dir) if look.windows_icons_on() \
                else None
            if target:
                done, own = look.own_icon_cached(target)
                if done and own is not None:
                    return self._badged(own, e)
                if not done:
                    self._request_own_icon(target)   # the type icon until it's in
        return self._badged(theme.get().name_icon(e.name, e.is_dir), e)

    def settings_bool(self, key, default=False):
        v = self.settings.value("explorer/" + key, default)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")

    def format_date(self, ts):
        fmt = self.settings.value("explorer/date_format", "M/d/yyyy h:mm AP") or "M/d/yyyy h:mm AP"
        return QDateTime.fromSecsSinceEpoch(int(ts)).toString(fmt)

    def format_size(self, n):
        if self.settings.value("explorer/size_style", "windows") == "auto":
            from caracal.model import format_size
            return format_size(n)
        return win_size(n)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemIsDropEnabled
        if self.is_group(index):
            return Qt.ItemIsEnabled
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled
        if index.column() == NAME:
            f |= Qt.ItemIsEditable
        if self.isDir(index):
            f |= Qt.ItemIsDropEnabled
        return f

    def setData(self, index, value, role=Qt.EditRole):
        e = self.entry(index)
        if role != Qt.EditRole or e is None or index.column() != NAME:
            return False
        new_name = str(value).strip()
        if not new_name or "/" in new_name:
            return False
        if self.hide_ext and not e.is_dir and "." in e.name.lstrip(".") and \
                not _feature("features/rename_keep_ext", self.settings):
            new_name += "." + e.name.rsplit(".", 1)[1]
        if new_name == e.name:
            return False
        new = os.path.join(os.path.dirname(e.path), new_name)
        if os.path.lexists(new):
            return False
        try:
            os.rename(e.path, new)
        except OSError:
            return False
        if self.on_rename:
            self.on_rename(e.path, new)
        e.name, e.path = new_name, new
        self.dataChanged.emit(index, index)
        self.reload()
        return True

    # -- thumbnails ----------------------------------------------------------------------

    def _pdf_thumbs(self):
        """PDF first-page thumbnails: explorer/pdf_thumbs (default on) and pdftoppm there."""
        if not hasattr(self, "_pdf_on"):
            v = self.settings.value("explorer/pdf_thumbs", True)
            on = v if isinstance(v, bool) else str(v).lower() in ("true", "1")
            self._pdf_on = bool(on and thumbs.pdf_tool())
        return self._pdf_on

    def _request_own_icon(self, path):
        """Windows: look up a program's / shortcut's own icon on a worker thread (opening
        hundreds of installers on the window's thread froze Downloads for a minute)."""
        if path in self._own_pending:
            return
        self._own_pending.add(path)
        if self._own_pool is None:
            self._own_pool = ThreadPoolExecutor(max_workers=2)
        relay = self._relay

        def work():
            from caracal.win import look
            try:
                index = look.own_icon_index(path)
            except Exception:
                index = None
            try:
                relay.ownicon.emit(path, index)
            except RuntimeError:
                pass
        self._own_pool.submit(work)

    def _own_icon_ready(self, path, index):
        from caracal.win import look
        self._own_pending.discard(path)
        look.store_own_icon(path, index)
        if getattr(self, "_own_redraw", False):
            return
        self._own_redraw = True      # many icons arrive together: one repaint for all of them
        QTimer.singleShot(60, self, self._own_icons_redraw)

    def _own_icons_redraw(self):
        # a repaint, not dataChanged over every row: Qt re-measures each row of a ranged
        # dataChanged (a big Downloads folder froze for 8 s in 10.4); icons never change
        # a row's size
        self._own_redraw = False
        self.repaint.emit()

    def _thumb_edge(self):
        """Thumbnail size in real pixels: on a scaled display (125 %, 150 %…) the icon
        size times the scale, so Large and Extra large thumbnails are sharp and full size."""
        try:
            from PySide6.QtGui import QGuiApplication
            dpr = max(1.0, QGuiApplication.primaryScreen().devicePixelRatio())
        except Exception:
            dpr = 1.0
        return int(round(self.thumb_size * min(dpr, 3.0)))

    def _request_thumb(self, e, video=False, pdf=False, other=False):
        if pdf or other:
            pass
        elif video:
            if self.video_mode_for(e.path) == "off":
                return
        elif e.size > 64 * 1024 * 1024:
            return
        if fsinfo.is_unresponsive(e.path):
            return
        server = getattr(self, "server_thumb", None)
        if server is not None:
            st = getattr(self, "sync", {}).get(e.name)
            if st is None:
                return          # wait for the sync status: don't download just for a thumbnail
            if st == "online":
                with self._lock:
                    if e.path in self._pending:
                        return
                    self._pending.add(e.path)
                self._pool.submit(self._load_server_thumb, server, e.path, self._thumb_edge(), video)
                return
        with self._lock:
            if e.path in self._pending:
                return
            self._pending.add(e.path)
        if other:
            self._video_pool.submit(self._load_other_thumb, e.path, self._thumb_edge(), e.mtime)
        elif pdf:
            self._video_pool.submit(self._load_pdf_thumb, e.path, self._thumb_edge(), e.mtime)
        elif video:
            self._video_pool.submit(self._load_video_thumb, e.path, self._thumb_edge(), e.mtime)
        else:
            self._pool.submit(self._load_thumb, e.path, self._thumb_edge())

    def _load_server_thumb(self, fetch, path, edge, video):
        """The cloud server's preview of a file that's only on the server."""
        img = None
        try:
            data = fetch(path, max(64, edge))
            if data:
                img = QImage.fromData(data)
                if img.isNull():
                    img = None
                elif max(img.width(), img.height()) > edge:
                    img = img.scaled(edge, edge, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                if img is not None and video:
                    img = thumbs.add_play_badge(img)
        except Exception:
            img = None
        self._relay.thumb.emit(path, img if img is not None else QImage())

    def _load_video_thumb(self, path, edge, mtime):
        img = None
        try:
            img = thumbs.video_frame(path, edge, mtime)
            if img is not None:
                img = thumbs.add_play_badge(img)
        except Exception:      # a bad file must not kill the worker
            img = None
        self._relay.thumb.emit(path, img if img is not None else QImage())

    def _load_other_thumb(self, path, edge, mtime):
        """HEIC/AVIF (Qt first), camera RAW, STL/OBJ models; falls back to a system thumbnailer."""
        img = None
        try:
            ext = path.rsplit(".", 1)[-1].lower()
            if ext in thumbs.HEIF_EXTS:
                reader = QImageReader(path)
                if reader.canRead():
                    img = reader.read()
            if img is None or img.isNull():
                mime = QMimeDatabase().mimeTypeForFile(path, QMimeDatabase.MatchExtension).name()
                img = thumbs.other_thumb(path, edge, mtime, mime)
        except Exception:
            img = None
        self._relay.thumb.emit(path, img if img is not None and not img.isNull() else QImage())

    def _load_pdf_thumb(self, path, edge, mtime):
        try:
            img = thumbs.pdf_page(path, edge, mtime)
        except Exception:
            img = None
        self._relay.thumb.emit(path, img if img is not None else QImage())

    def _load_thumb(self, path, edge):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and (sz.width() > edge or sz.height() > edge):
            reader.setScaledSize(sz.scaled(QSize(edge, edge), Qt.KeepAspectRatio))
        self._relay.thumb.emit(path, reader.read())

    def _thumb_ready(self, path, img):
        with self._lock:
            self._pending.discard(path)
        if path in self._too_small:
            self._too_small.discard(path)
            if not img.isNull():
                self._small_thumbs[path] = QIcon(QPixmap.fromImage(img))
            self._thumbs_changed.add(path)      # painted again: asks for the bigger one
            if not self._thumbs_timer.isActive():
                self._thumbs_timer.start(80)
            return
        self._small_thumbs.pop(path, None)
        # failed: the plain type icon, from the name alone (never touches a slow share)
        self._thumbs[path] = QIcon(QPixmap.fromImage(img)) if not img.isNull() \
            else theme.get().name_icon(os.path.basename(path), False)
        # batched like folder sizes: every view on the model (also the hidden Details one)
        # re-measured the row for each thumbnail of a big picture folder
        self._thumbs_changed.add(path)
        if not self._thumbs_timer.isActive():
            self._thumbs_timer.start(80)

    def _flush_thumbs(self):
        paths, self._thumbs_changed = self._thumbs_changed, set()
        if len(paths) > 40:
            self.repaint.emit()
            return
        for p in paths:
            idx = self.index_for_path(p)
            if idx.isValid():
                self.dataChanged.emit(idx, idx, [Qt.DecorationRole])

    THUMB_STEPS = (48, 96, 160, 256, 384, 512, 768, 1024)

    def set_thumb_size(self, size):
        """Icons are shown at `size` px: load thumbnails at least that big. The ones there
        stay on screen until the bigger ones are ready, so zooming doesn't blink."""
        edge = next((s for s in self.THUMB_STEPS if size <= s), self.THUMB_STEPS[-1])
        if edge > self.thumb_size:
            with self._lock:
                self._too_small |= self._pending
            self._small_thumbs.update(self._thumbs)
            self._thumbs = {}
            self.repaint.emit()
        self.thumb_size = edge

    def clear_thumbs(self):
        self._thumbs.clear()
        self._small_thumbs.clear()
        self.__dict__.pop("_pdf_on", None)
        self.video_modes = thumbs.video_modes(self.settings)

    def video_mode_for(self, path):
        """'off', 'thumb' or 'play' for a video at `path` (local vs network setting)."""
        return thumbs.mode_for(self.video_modes, path)

    # -- drag and drop --------------------------------------------------------------------

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        paths = sorted({self.filePath(i) for i in indexes if self.entry(i)})
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        md.setText("\n".join(paths))
        return md

    def supportedDragActions(self):
        # the Open/Save dialog lets files be dragged out, but never moved away
        return getattr(self, "drag_actions", None) or (Qt.CopyAction | Qt.MoveAction | Qt.LinkAction)

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction | Qt.LinkAction

    def canDropMimeData(self, data, action, row, column, parent):
        return data.hasUrls()

    def dropMimeData(self, data, action, row, column, parent):
        if not data.hasUrls() or self.on_drop is None:
            return False
        e = self.entry(parent)
        dest = e.path if (e and e.is_dir) else self.root
        sources = [pth.native(u.toLocalFile()) for u in data.urls() if u.isLocalFile()]
        sources = [s for s in sources if s != dest and (os.path.dirname(s) != dest)]
        if not sources:
            return False
        mods = QApplication.keyboardModifiers()
        if mods & Qt.ControlModifier:
            kind = "copy"
        elif mods & Qt.ShiftModifier:
            kind = "move"
        else:
            from caracal.explorer.fileops import same_device
            kind = "move" if all(same_device(s, dest) for s in sources) else "copy"
        self.on_drop(kind, sources, dest)
        return False   # FileOperation does the work (with progress)


_DIGITS = re.compile(r"(\d+)")


def _natural(name):
    """Natural sort: 'file 2' before 'file 10', case-insensitive (like Explorer)."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in
            _DIGITS.split(name.lower()) if t != ""]
