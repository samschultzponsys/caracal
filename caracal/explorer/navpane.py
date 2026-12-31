# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Left navigation pane: Home/Quick access, This PC, Network, Trash."""

import os

from PySide6.QtCore import (QMimeData, QModelIndex, QPersistentModelIndex, QPoint, QSize, Qt,
                            Signal)
from PySide6.QtGui import QDrag, QPainter, QPalette, QPen, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QApplication, QStyledItemDelegate, QTreeView

from caracal import paths as pth
from caracal import features, fsinfo, netroute
from caracal.background import run_async
from caracal.explorer import places, theme

LOC = Qt.UserRole
LAZY = Qt.UserRole + 1          # folder path whose subfolders load on expand
PINNED = Qt.UserRole + 2        # draw a pin at the right edge (Quick access)
SPACER = Qt.UserRole + 3        # blank gap between sections
PIN_MIME = "application/x-caracal-pin"   # a pinned folder dragged to a new place
LOADING = Qt.UserRole + 4       # placeholder row while subfolders load
STATUS = Qt.UserRole + 5        # network drive dot: "up", "busy", "down"

_WATCH = {"t": 0.0, "data": {}}
_COLOR_NAMES = ("red", "orange", "yellow", "green", "blue", "purple", "gray")


def dot_icon(color):
    """A small filled circle in a tag's colour."""
    from PySide6.QtGui import QColor, QIcon, QPixmap
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    if color:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(0, 0, 0, 90))
        p.setBrush(QColor(color))
        p.drawEllipse(2, 2, 10, 10)
        p.end()
    return QIcon(pm)


def watchdog_state():
    """What the root watchdog last found for each system drive (cached a few seconds)."""
    import json
    import time
    if time.monotonic() - _WATCH["t"] > 5:
        try:
            with open("/var/lib/caracal/watchdog.json", encoding="utf-8") as fh:
                data = json.load(fh)
            _WATCH["data"] = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _WATCH["data"] = {}
        _WATCH["t"] = time.monotonic()
    return _WATCH["data"]


LABEL_DEFAULTS = {"quick": "Quick access", "home": "Home", "thispc": "This PC",
                  "network": "Network", "trash": "Trash", "homefolder": "Home folder"}


class PinDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if index.data(SPACER):
            return
        super().paint(painter, option, index)
        dot = index.data(STATUS)
        if dot:
            from PySide6.QtGui import QColor, QPen
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            r = option.rect
            icon = option.decorationSize
            # bottom-right corner of the icon, like an overlay badge
            x = r.left() + 4 + icon.width() - 5
            y = r.top() + (r.height() + icon.height()) // 2 - 6
            color = {"up": "#2fb344", "busy": "#e8a317", "down": "#d93025"}[dot]
            painter.setPen(QPen(theme.color("content") if "content" in theme.get().colors()
                                else QColor("white"), 1.5))
            painter.setBrush(QColor(color))
            painter.drawEllipse(x, y, 7, 7)
            painter.restore()
        if index.data(PINNED):
            r = option.rect
            x, y = r.right() - 16, r.top() + (r.height() - 12) // 2
            if theme.get().has_icon("pin"):
                theme.get().icon("pin").paint(painter, x, y, 12, 12)
            else:
                # simple push-pin glyph
                from PySide6.QtGui import QPen
                painter.save()
                painter.setRenderHint(painter.RenderHint.Antialiasing)
                painter.setPen(QPen(theme.color("subtle"), 1.4))
                painter.drawLine(x + 3, y + 1, x + 9, y + 1)
                painter.drawRect(x + 4, y + 1, 4, 5)
                painter.drawLine(x + 2, y + 6, x + 10, y + 6)
                painter.drawLine(x + 6, y + 6, x + 6, y + 11)
                painter.restore()

    def sizeHint(self, option, index):
        if index.data(SPACER):
            return QSize(10, 10)
        sz = super().sizeHint(option, index)
        # Explorer's navigation pane is a little roomier than the file list.
        return QSize(sz.width(), max(sz.height(), int(theme.get().data.get("row_height", 20)) + 3))
TRASH = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                     "Trash", "files")


def drive_label(name, server, shown, route_kind=""):
    """"UltraTemp (\\\\10.0.0.5)", or with how it's reached: "UltraTemp (\\\\10.0.0.5 · VPN)".
    When the name already holds the address it isn't repeated: "10.0.0.5 share (VPN)"."""
    has = bool(server) and server.lower() in (name or "").lower()
    if route_kind and features.on("features/route_label"):
        return "%s (%s)" % (name, route_kind) if has else "%s (%s · %s)" % (name, shown, route_kind)
    return name if has else "%s (%s)" % (name, shown)


def offline_when(synced):
    """"Last synced 14:05" / "Last synced 3 Dec 14:05" / "Not synced yet"."""
    import time
    if not synced:
        return "Not synced yet"
    lt = time.localtime(synced)
    if time.strftime("%Y-%m-%d", lt) == time.strftime("%Y-%m-%d"):
        return "Last synced " + time.strftime("%H:%M", lt)
    return "Last synced " + time.strftime("%-d %b %H:%M", lt)


class NavPane(QTreeView):
    navigate = Signal(str)
    context = Signal(str, object)   # location, global pos

    def __init__(self, parent=None):
        super().__init__(parent)
        from caracal import compat
        if compat.WINDOWS:
            from caracal.win import look
            look.fix_tree(self)
        self.setObjectName("NavPane")
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setIconSize(QSize(16, 16))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setUniformRowHeights(True)
        self.setAnimated(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.model_ = QStandardItemModel(self)
        self.setModel(self.model_)
        self.expanded.connect(self._expand)
        self.clicked.connect(self._clicked)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self._ctx(self.indexAt(pos), self.viewport().mapToGlobal(pos)))
        self.pinned = []
        self.drives = []        # Caracal system drives (model.Drive)
        self.locations = []     # user_mounts.Location
        self.on_drop = None
        self.on_pins_reordered = None   # callback(new ordered list of pinned paths)
        self.on_pin = None              # callback(list of folders dropped on Quick access)
        self._press = None              # (pos, path) of a press on a pinned item
        self._pin_line = None           # y of the drop line while reordering pins
        self._expanded_keys = set()
        self.hidden = set()     # locations the user hid from the pane
        self.setUniformRowHeights(False)
        self.style = "win10"
        self.labels = dict(LABEL_DEFAULTS)
        self.setItemDelegate(PinDelegate(self))
        self.root_map = {}
        self.tags = []          # [(name, "#colour" or None)] tags in use, for the Tags section
        self.offline = []       # [(local, remote, last synced or None)] offline copies
        self.routes = {}        # server → netroute.route() (LAN / VPN / WAN)

    # -- building ----------------------------------------------------------------

    def _item(self, text, icon_slot, loc, lazy=None, icon=None):
        it = QStandardItem(icon or theme.get().icon(icon_slot), text)
        it.setData(loc, LOC)
        it.setToolTip(loc if pth.is_fs(loc) else text)
        if lazy:
            it.setData(lazy, LAZY)
            it.appendRow(QStandardItem("…"))   # placeholder until expanded
        return it

    def roots(self):
        """{mount point: (label, icon slot)} for drives and locations, so the address bar can
        say "This PC › Spazcat Drive › @Home" instead of the mount folder's name."""
        out = {}
        for v in places.mounted_volumes():
            if v.path and v.path != "/":
                out[pth.strip(v.path)] = (v.label, "drive-removable" if v.removable else "drive")
        for d in self.drives:
            if d.mount_point:
                out[pth.strip(d.mount_point)] = (d.name, "drive-network")
        for l_ in self.locations:
            if l_.mount_point:
                out[pth.strip(l_.mount_point)] = (l_.name, "drive-network")
        return out

    def label(self, key):
        return self.labels.get(key) or LABEL_DEFAULTS[key]

    def _folder_items(self):
        out = []
        for name, path, icon in places.user_dirs():
            slot = {"user-desktop": "desktop", "folder-download": "downloads",
                    "folder-documents": "documents", "folder-pictures": "pictures",
                    "folder-music": "music", "folder-videos": "videos"}.get(icon, "folder")
            out.append(self._item(name, slot, path, lazy=path))
        return out

    def _drive_items(self):
        out = []
        home_dir = os.path.expanduser("~")
        out.append(self._item(self.label("homefolder"), "home", home_dir, lazy=home_dir))
        for v in places.mounted_volumes():
            out.append(self._item(v.label, "drive-removable" if v.removable else "drive",
                                  v.path, lazy=v.path))
        for v in places.unmounted_devices() if getattr(self, "show_unmounted", True) else []:
            it = self._item(v.label, "drive-removable", "device:" + v.device)
            it.setForeground(self.palette().brush(QPalette.Disabled, QPalette.Text))
            it.setToolTip("%s (%s) isn't mounted. Click to open it; right-click to eject it."
                          % (v.label, v.device))
            out.append(it)
        return out

    def _network_items(self, mapped_style):
        out = []
        for d in self.drives:
            up = d.state in ("connected", "ready")
            server = d.spec.get("server", "")
            shown = ("\\\\%s" % server) if d.kind == "smb" else "%s:" % server
            r = self.routes.get(server) or {}
            label = drive_label(d.name, server, shown, r.get("kind", "")) if mapped_style \
                else d.name
            it = self._item(label, "drive-network" if up else "drive-network-offline",
                            "net:sys:" + d.id, lazy=d.mount_point if up else None)
            self._set_status(it, d.state, d.mount_point, d.id)
            if r.get("kind"):
                it.setToolTip(it.toolTip() + "\n" + netroute.describe(r))
            fast = getattr(self, "faster", {}).get(d.id)
            if fast and features.on("features/nfs_tip"):
                it.setToolTip(it.toolTip() + "\nFaster connection available: this folder is also "
                              "shared over NFS (%s). Right-click to map it." % fast)
            out.append(it)
        for loc in self.locations:
            up = loc.state == "connected"
            host = loc.spec.get("host") or ""
            r = self.routes.get(host) or {}
            label = drive_label(loc.name, host, host or loc.kind, r.get("kind", "")) \
                if mapped_style else loc.name
            it = self._item(label, "drive-network" if up else "drive-network-offline",
                            "net:user:" + loc.id, lazy=loc.mount_point if up else None)
            self._set_status(it, loc.state, loc.mount_point)
            if r.get("kind"):
                it.setToolTip(it.toolTip() + "\n" + netroute.describe(r))
            it.setData(it.toolTip(), Qt.UserRole + 20)          # base tooltip
            vt = getattr(self, "vfs_text", {}).get(loc.id)
            if vt:
                it.setToolTip(it.toolTip() + "\n" + vt)
            out.append(it)
        return out

    def _set_status(self, it, state, mount_point, drive_id=None):
        """Green dot when mounted, amber while connecting, red when not mounted (an
        automount that hasn't been opened yet counts as not mounted)."""
        mounted = fsinfo.is_mounted(mount_point) if mount_point else False
        if state == "connecting":
            dot = "busy"
        elif mounted and not fsinfo.is_unresponsive(mount_point):
            dot = "up"
        else:
            dot = "down"
        if features.on("features/status_dots"):
            it.setData(dot, STATUS)
        from caracal.model import STATE_LABELS
        text = {"up": "Connected", "busy": "Connecting…"}.get(dot) or \
            ("Not responding" if mounted else STATE_LABELS.get(state, "Not connected"))
        if state == "ready" and not mounted:
            text = "Not connected (connects when you open it)"
        watch = watchdog_state().get(drive_id or "", {})
        if dot != "up" and watch.get("state") in ("retrying", "unreachable"):
            import time
            nxt = watch.get("next_try") or 0
            mins = max(0, int(round((nxt - time.time()) / 60.0))) if nxt else None
            text = "Not connected — %s%s" % (
                watch.get("error") or "the last attempt failed",
                "" if mins is None else
                (", retrying in about %d min" % mins if mins else ", retrying now"))
        it.setToolTip("%s\n%s\n%s" % (it.text(), mount_point or "", text))

    def refresh_tooltips(self):
        """Update locations' cache/upload lines without rebuilding the pane."""
        vfs = getattr(self, "vfs_text", {})

        def walk(parent):
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                loc = idx.data(LOC) or ""
                if loc.startswith("net:user:"):
                    it = self.model_.itemFromIndex(idx)
                    base = it.data(Qt.UserRole + 20) or it.toolTip()
                    extra = vfs.get(loc[9:])
                    it.setToolTip(base + ("\n" + extra if extra else ""))
                walk(idx)
        walk(self.model_.index(-1, -1))

    def _spacer(self):
        it = QStandardItem("")
        it.setData(True, SPACER)
        it.setFlags(Qt.NoItemFlags)
        return it

    def entries(self):
        """Everything that can be shown or hidden: [(label, loc)] in pane order."""
        win10 = self.style == "win10"
        out = [(self.label("quick" if win10 else "home"), "caracal:home"),
               ("    Recent files", "caracal:recent"),
               ("Tags", "caracal:tags")]
        if self.offline:
            out.append(("Offline copies", "caracal:offline"))
        out.append((self.label("thispc"), "caracal:thispc"))
        for name, path, _icon in places.user_dirs():
            out.append(("    " + name, path))
        out.append(("    " + self.label("homefolder"), os.path.expanduser("~")))
        for v in places.mounted_volumes():
            out.append(("    " + v.label, v.path))
        for d in self.drives:
            out.append(("    " + d.name, "net:sys:" + d.id))
        for l_ in self.locations:
            out.append(("    " + l_.name, "net:user:" + l_.id))
        out.append((self.label("network"), "caracal:network"))
        out.append((self.label("trash"), "trash"))
        return out

    def _add(self, parent, item):
        """Append unless the user hid it."""
        loc = item.data(LOC) or ""
        key = "trash" if loc in (TRASH, "trash:") else loc
        if key not in self.hidden:
            parent.appendRow(item)
            return True
        return False

    def rebuild(self):
        self.root_map = self.roots()
        expanded = self._expanded_locations()
        self.model_.clear()
        root = self.model_.invisibleRootItem()
        win10 = self.style == "win10"
        sections = []
        top = self._item(self.label("quick" if win10 else "home"), "quick-access" if win10 else "home",
                         "caracal:home")
        for path in self.pinned:
            if fsinfo.isdir_or_assume(path):
                it = self._item(pth.name(path) or path, "folder", path,
                                lazy=path if features.on("features/pin_expand") else None,
                                icon=self._pin_icon(path))
                it.setData(True, PINNED)
                top.appendRow(it)
        if getattr(self, "show_recent", True) and features.on("features/show_recent") and \
                "caracal:recent" not in self.hidden:
            top.appendRow(self._item("Recent files", "recent", "caracal:recent"))
        for ss in getattr(self, "saved_searches", []) if features.on("features/saved_search_nav") \
                else []:
            it = self._item(ss.get("name") or ss["query"], "search", "search:" + ss["id"])
            it.setToolTip("Saved search: %s\nIn: %s" % (ss["query"], ss.get("folder") or
                                                       "everything indexed"))
            top.appendRow(it)
        if "caracal:home" not in self.hidden:
            sections.append([top])
        if self.tags and features.on("features/tags_nav") and "caracal:tags" not in self.hidden:
            tg = self._item("Tags", "tag", "caracal:tags")
            for name, color in self.tags:
                it = self._item(name.capitalize() if name.lower() in _COLOR_NAMES else name, "tag",
                                "caracal:tag:" + name, icon=dot_icon(color) if color else None)
                it.setToolTip("Everything tagged “%s”" % name)
                tg.appendRow(it)
            sections.append([tg])
        off_item = None
        if self.offline and features.on("features/offline_nav") and \
                "caracal:offline" not in self.hidden:
            off_item = self._item("Offline copies", "downloads", "caracal:offline")
            if theme.get().icon("downloads").isNull():
                off_item.setIcon(theme.get().icon("folder"))
            for local, remote, synced in self.offline:
                it = self._item(pth.name(local) or local, "folder", local,
                                lazy=local)
                it.setToolTip("%s\nCopy of %s\n%s" % (local, remote, offline_when(synced)))
                off_item.appendRow(it)
            sections.append([off_item])
        if not win10:
            sections.append([it for it in self._folder_items() if it.data(LOC) not in self.hidden])
        pc = self._item(self.label("thispc"), "this-pc", "caracal:thispc")
        if win10:
            for it in self._folder_items():
                self._add(pc, it)
        for it in self._drive_items():
            self._add(pc, it)
        if win10:
            for it in self._network_items(True):
                self._add(pc, it)
        if "caracal:thispc" not in self.hidden:
            sections.append([pc])
        net = self._item(self.label("network"), "network", "caracal:network")
        if not win10:
            for it in self._network_items(False):
                self._add(net, it)
        net.appendRow(self._item("Add network location…", "add-location", "net:add"))
        tail = []
        if "caracal:network" not in self.hidden:
            tail.append(net)
        trash = self._item(self.label("trash"), "trash", TRASH if os.path.isdir(TRASH) else "trash:")
        if "trash" not in self.hidden:
            tail.append(trash)
        if tail:
            sections.append(tail)
        first = True
        for group in sections:
            if not group:
                continue
            if not first:
                root.appendRow(self._spacer())
            first = False
            for it in group:
                root.appendRow(it)
        tg_item = next((root.child(r) for r in range(root.rowCount())
                        if root.child(r).data(LOC) == "caracal:tags"), None)
        for item, want in ((top, True), (pc, True), (net, not win10), (tg_item, True),
                           (off_item, True)):
            if item is None:
                continue
            idx = self.model_.indexFromItem(item)
            if idx.isValid() and want:
                self.expand(idx)
        self._restore_expanded(expanded)

    def _pin_icon(self, path):
        for _n, p, icon in places.user_dirs():
            if p == path:
                return theme.get().icon({"user-desktop": "desktop", "folder-download": "downloads",
                                         "folder-documents": "documents", "folder-pictures": "pictures",
                                         "folder-music": "music", "folder-videos": "videos"}.get(icon, "folder"))
        return theme.get().icon("folder")

    def _expanded_locations(self):
        out = set()

        def walk(parent):
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                if self.isExpanded(idx):
                    out.add(idx.data(LOC))
                    walk(idx)
        walk(self.model_.index(-1, -1))
        return out

    def _restore_expanded(self, locs):
        self._restore_locs = set(locs)      # deeper levels re-open as their parents load
        def walk(parent):
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                if idx.data(LOC) in locs and idx.data(LAZY):
                    self.expand(idx)
                    walk(idx)
        walk(self.model_.index(-1, -1))

    def _expand(self, index):
        """Load a folder's subfolders in the background: on a slow or dropped network share
        this used to freeze the whole window."""
        item = self.model_.itemFromIndex(index)
        path = item.data(LAZY)
        if path and item.rowCount() == 1 and item.child(0).text() == "Not responding":
            item.child(0).setText("…")          # try again
        if not path or item.rowCount() != 1 or item.child(0).text() != "…" or \
                item.child(0).data(LOADING):
            return
        item.child(0).setData(True, LOADING)
        item.child(0).setText("Loading…")
        target = QPersistentModelIndex(index)
        remote = fsinfo.is_remote(path)

        def work():
            names = fsinfo.listdirs(path, timeout=8.0)
            if names is None:
                return None
            out = []
            for name in names:
                sub = os.path.join(path, name)
                # Looking inside every subfolder costs a round trip each on a network
                # share, so there we just offer the arrow and find out on expand.
                if remote or len(names) >= 200 or fsinfo.is_remote(sub):
                    has_sub = True
                else:
                    try:
                        with os.scandir(sub) as it:
                            has_sub = any(not x.name.startswith(".") and x.is_dir() for x in it)
                    except OSError:
                        has_sub = False
                out.append((name, sub, has_sub))
            return out

        run_async(self, work, lambda res, _err: self._expand_done(target, path, res))

    def _expand_done(self, target, path, subs):
        if not target.isValid():
            return                      # the pane was rebuilt meanwhile
        item = self.model_.itemFromIndex(self.model_.index(target.row(), target.column(),
                                                           target.parent()))
        if item is None or item.data(LAZY) != path:
            return
        item.removeRows(0, item.rowCount())
        if subs is None:
            note = QStandardItem("Not responding")
            note.setFlags(Qt.NoItemFlags)
            note.setToolTip("The folder didn't answer in time. Collapse and expand to retry.")
            item.appendRow(note)
            return
        for name, sub, has_sub in subs:
            child = self._item(name, "folder", sub, icon=theme.get().icon("folder"))
            if has_sub:
                child.setData(sub, LAZY)
                child.appendRow(QStandardItem("…"))
            item.appendRow(child)
            if has_sub and sub in getattr(self, "_restore_locs", ()):
                self.expand(self.model_.indexFromItem(child))
        if not subs and self.isExpanded(self.model_.indexFromItem(item)):
            self.collapse(self.model_.indexFromItem(item))
        pending = getattr(self, "_pending_reveal", None)
        if pending and (pending == path or pth.under(pending, path)):
            self.reveal(pending)

    # -- never scrolling by itself ------------------------------------------------------
    # Qt scrolls a tree to the current item whenever it changes (sideways too, for deep
    # folders), reveal() used to centre the open folder, and folding the branches you've left
    # moved everything under the pointer. The pane now only scrolls when you scroll it, or
    # with the arrow keys; "Scroll to the open folder" (explorer/nav_scroll, off) brings
    # the old centring back.

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        if getattr(self, "_keys_scroll", False) or getattr(self, "_may_scroll", False):
            h = self.horizontalScrollBar().value()
            super().scrollTo(index, hint)
            self.horizontalScrollBar().setValue(h)

    def keyPressEvent(self, e):
        self._keys_scroll = True
        try:
            super().keyPressEvent(e)
        finally:
            self._keys_scroll = False

    def _anchor(self):
        """(persistent index of the top visible row, its y), to put back after the tree
        changes shape."""
        top = self.indexAt(QPoint(1, 1))
        if not top.isValid():
            return None
        return QPersistentModelIndex(top), self.visualRect(top).top(), \
            self.horizontalScrollBar().value()

    def _restore(self, anchor):
        if anchor is None:
            return
        pidx, y, h = anchor
        idx = QModelIndex(pidx)
        # folded away: the nearest folder above it that's still showing
        while idx.isValid() and idx.parent().isValid() and not self._shown(idx):
            idx = idx.parent()
        if idx.isValid():
            bar = self.verticalScrollBar()
            self.executeDelayedItemsLayout()
            bar.setValue(bar.value() + self.visualRect(idx).top() - y)
        self.horizontalScrollBar().setValue(h)

    def _shown(self, idx):
        p = idx.parent()
        while p.isValid():
            if not self.isExpanded(p):
                return False
            p = p.parent()
        return True

    @property
    def scroll_to_open(self):
        from PySide6.QtCore import QSettings
        v = QSettings("caracal", "caracal").value("explorer/nav_scroll", False)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")

    def _clicked(self, index):
        loc = index.data(LOC)
        if loc:
            self.navigate.emit(loc)

    def _ctx(self, index, pos):
        # Right-click works everywhere, including empty space (loc "").
        loc = index.data(LOC) if index.isValid() else ""
        self.context.emit(loc or "", pos)

    def reveal(self, loc):
        """Expand the tree down to loc and select it (Explorer's "expand to open folder").
        Only walks folders under a root item that contains loc."""
        if not pth.is_fs(loc):
            return False
        best = None

        def walk(parent):
            nonlocal best
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                lazy = idx.data(LAZY) or (idx.data(LOC) if pth.is_fs(idx.data(LOC) or "") else None)
                if lazy and (loc == lazy or pth.under(loc, lazy)):
                    # The pin itself when it's the open folder; otherwise the This PC tree
                    # (deepest entry, expandable first), not a walk down inside a pin.
                    pinned = bool(idx.data(PINNED))
                    rank = (pinned and loc == lazy, not pinned, len(lazy), bool(idx.data(LAZY)))
                    if best is None or rank > best[2]:
                        best = (idx, lazy, rank)
                if idx.data(LOC) in ("caracal:home", "caracal:thispc", "caracal:network"):
                    walk(idx)
        walk(self.model_.index(-1, -1))
        if best is None:
            return False
        idx, base, _rank = best
        anchor = self._anchor()
        if self.collapse_others:
            self._collapse_except(idx)
        rel = pth.relative(loc, base)
        self._pending_reveal = None
        for part in pth.parts(rel):
            self.expand(idx)
            item = self.model_.itemFromIndex(idx)
            nxt = None
            for r in range(item.rowCount()):
                if item.child(r).data(LOC) and item.child(r).text() == part:
                    nxt = item.child(r).index()
                    break
            if nxt is None:
                # Subfolders load in the background: carry on once they're in
                # (_expand_done), instead of stopping at the drive.
                if item.rowCount() == 1 and item.child(0).data(LOADING):
                    self._pending_reveal = loc
                break
            idx = nxt
        self.setCurrentIndex(idx)
        if self.scroll_to_open:
            self._may_scroll = True
            try:
                self.scrollTo(idx, QAbstractItemView.PositionAtCenter)
            finally:
                self._may_scroll = False
        else:
            self._restore(anchor)
        return True

    @property
    def collapse_others(self):
        """explorer/nav_collapse (on by default): fold branches you've left."""
        from PySide6.QtCore import QSettings
        v = QSettings("caracal", "caracal").value("explorer/nav_collapse", True)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")

    def _collapse_except(self, keep):
        """Fold every opened folder that isn't on the way to keep, so following you around a
        big share doesn't leave a long trail of open branches. Sections stay open."""
        chain = set()
        i = keep
        while i.isValid():
            chain.add(QPersistentModelIndex(i))
            i = i.parent()

        def walk(parent):
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                if not self.isExpanded(idx):
                    continue
                if idx.data(LAZY) and QPersistentModelIndex(idx) not in chain:
                    self.collapse(idx)
                else:
                    walk(idx)
        walk(self.model_.index(-1, -1))

    def select_location(self, loc):
        """Highlight the item for loc (best effort, top two levels)."""
        self._pending_reveal = None
        def walk(parent, depth):
            for r in range(self.model_.rowCount(parent)):
                idx = self.model_.index(r, 0, parent)
                if idx.data(LOC) == loc:
                    return idx
                if depth < 2 and self.isExpanded(idx):
                    found = walk(idx, depth + 1)
                    if found is not None:
                        return found
            return None
        idx = walk(self.model_.index(-1, -1), 0)
        self.selectionModel().clearSelection()
        if idx is not None:
            self.setCurrentIndex(idx)

    # -- dragging pinned folders to reorder them; dropping folders to pin them ---------

    def mousePressEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        self._press = None
        if e.button() == Qt.LeftButton and idx.isValid() and idx.data(PINNED) and \
                self.on_pins_reordered and features.on("features/pin_reorder"):
            self._press = (e.position().toPoint(), idx.data(LOC))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press and e.buttons() & Qt.LeftButton and \
                (e.position().toPoint() - self._press[0]).manhattanLength() >= \
                QApplication.startDragDistance():
            path = self._press[1]
            self._press = None
            mime = QMimeData()
            mime.setData(PIN_MIME, path.encode("utf-8"))   # no URLs: can't move files
            drag = QDrag(self)
            drag.setMimeData(mime)
            idx = self.currentIndex()
            icon = idx.data(Qt.DecorationRole) if idx.isValid() else None
            if icon is not None:
                drag.setPixmap(icon.pixmap(16, 16))
            drag.exec(Qt.MoveAction)
            self._set_pin_line(None)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)

    def _pin_target(self, pos):
        """Where a dragged pin would land: (target path or None for first, after, line y),
        or None when pos isn't on Quick access or a pinned folder."""
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None
        rect = self.visualRect(idx)
        if idx.data(PINNED):
            after = pos.y() >= rect.center().y()
            return idx.data(LOC), after, rect.bottom() + 1 if after else rect.top()
        if idx.data(LOC) == "caracal:home":
            return None, False, rect.bottom() + 1
        return None

    def _set_pin_line(self, y):
        if y != self._pin_line:
            self._pin_line = y
            self.viewport().update()

    @staticmethod
    def _pin_action(e):
        """Pinning leaves the files alone: never answer Move, or the source might delete."""
        return Qt.LinkAction if e.possibleActions() & Qt.LinkAction else Qt.CopyAction

    def _dropped_dirs(self, mime):
        paths = [pth.native(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
        return [pth.strip(p) for p in paths if fsinfo.isdir(p)]

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._pin_line is not None:
            p = QPainter(self.viewport())
            p.setPen(QPen(self.palette().highlight().color(), 2))
            p.drawLine(4, self._pin_line, self.viewport().width() - 4, self._pin_line)
            p.end()

    def dragLeaveEvent(self, e):
        self._set_pin_line(None)
        super().dragLeaveEvent(e)

    # -- drops onto folders in the pane -------------------------------------------------

    @staticmethod
    def _drop_loc(idx):
        """Folder a drop on this row goes into: its path, or a connected network drive's
        mount point (drives are "net:sys:…" / "net:user:…" rows)."""
        if not idx.isValid():
            return None
        loc = idx.data(LOC)
        if loc and pth.is_fs(loc):
            return loc
        if loc and loc.startswith(("net:sys:", "net:user:")):
            mp = idx.data(LAZY)
            if mp and pth.is_fs(mp):
                return mp
        return loc

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasFormat(PIN_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        pos = e.position().toPoint()
        idx = self.indexAt(pos)
        loc = self._drop_loc(idx)
        if e.mimeData().hasFormat(PIN_MIME):
            t = self._pin_target(pos)
            self._set_pin_line(t[2] if t else None)
            if t:
                e.setDropAction(Qt.MoveAction)
                e.accept()
            else:
                e.ignore()
            return
        self._set_pin_line(None)
        if loc == "caracal:home" and self.on_pin and features.on("features/pin_drop"):
            # Explorer: drop a folder on Quick access to pin it
            e.setDropAction(self._pin_action(e))
            e.accept()
        elif loc and pth.is_fs(loc):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        pos = e.position().toPoint()
        self._set_pin_line(None)
        if e.mimeData().hasFormat(PIN_MIME):
            t = self._pin_target(pos)
            path = bytes(e.mimeData().data(PIN_MIME)).decode("utf-8")
            if t and self.on_pins_reordered and (t[0] != path):
                from caracal.explorer import pins
                self.on_pins_reordered(pins.moved(self.pinned, path, t[0], t[1]))
            e.setDropAction(Qt.MoveAction)
            e.accept()
            return
        idx = self.indexAt(pos)
        loc = self._drop_loc(idx)
        if loc == "caracal:home" and self.on_pin and features.on("features/pin_drop"):
            dirs = self._dropped_dirs(e.mimeData())
            if dirs:
                self.on_pin(dirs)
            e.setDropAction(self._pin_action(e))
            e.accept()
            return
        if not (loc and pth.is_fs(loc) and self.on_drop):
            return
        sources = [pth.native(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        from caracal.explorer.fileops import same_device
        mods = e.modifiers()
        if mods & Qt.ControlModifier:
            kind = "copy"
        elif mods & Qt.ShiftModifier:
            kind = "move"
        else:
            kind = "move" if all(same_device(s, loc) for s in sources) else "copy"
        self.on_drop(kind, sources, loc)
        e.acceptProposedAction()
