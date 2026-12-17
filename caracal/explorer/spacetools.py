"""Find duplicate files… and Space map… windows (the work itself is in caracal.dupfiles)."""

import os
import threading
import time

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QLabel, QListWidget, QMenu, QMessageBox, QPushButton,
                               QSpinBox, QSplitter, QToolTip, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from caracal import paths as pth
from caracal import dupfiles
from caracal.model import format_size


class _Relay(QObject):
    progress = Signal(dict)
    done = Signal(object, object)


_LIVE = set()


def _start(fn, on_progress, on_done):
    """Run fn(should_stop, progress) in a thread; on_progress(dict) and on_done(result, error)
    run on the UI thread. Pass bound methods of a QObject: Qt drops the connection if that
    object is deleted first, so a closed window is never called back. Returns the stop event."""
    relay = _Relay()
    _LIVE.add(relay)
    relay.progress.connect(on_progress)
    relay.done.connect(on_done)
    relay.done.connect(lambda *_: _LIVE.discard(relay))
    stop = threading.Event()

    def work():
        try:
            res, err = fn(stop.is_set, lambda **kw: relay.progress.emit(kw)), None
        except dupfiles.Stopped:
            res, err = None, "stopped"
        except Exception as exc:   # report, don't crash the window
            res, err = None, exc
        relay.done.emit(res, err)

    threading.Thread(target=work, daemon=True, name="caracal-spacetools").start()
    return stop


# -- duplicates -----------------------------------------------------------------------

class DuplicatesDialog(QDialog):
    def __init__(self, win, roots, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.setWindowTitle("Find duplicate files")
        self.resize(820, 560)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._stop = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Look in these folders (they can be on different drives):"))
        self.roots = QListWidget()
        self.roots.setMaximumHeight(90)
        for r in roots:
            self.roots.addItem(r)
        row = QHBoxLayout()
        row.addWidget(self.roots, 1)
        col = QVBoxLayout()
        add = QPushButton("Add folder…")
        add.clicked.connect(self._add_root)
        rem = QPushButton("Remove")
        rem.clicked.connect(lambda: [self.roots.takeItem(self.roots.row(i))
                                     for i in self.roots.selectedItems()])
        col.addWidget(add)
        col.addWidget(rem)
        col.addStretch(1)
        row.addLayout(col)
        lay.addLayout(row)
        opts = QHBoxLayout()
        opts.addWidget(QLabel("Ignore files smaller than"))
        self.min_kb = QSpinBox()
        self.min_kb.setToolTip("Files smaller than this are skipped. Tiny files (icons, "
                               "settings) are often identical on purpose.")
        self.min_kb.setRange(0, 10_000_000)
        self.min_kb.setSuffix(" KB")
        self.min_kb.setValue(int(win.settings.value("dupes/min_kb", 100)))
        opts.addWidget(self.min_kb)
        opts.addStretch(1)
        self.go_btn = QPushButton("Search")
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self.start)
        opts.addWidget(self.go_btn)
        lay.addLayout(opts)
        self.status = QLabel("Files with the same size are compared by content, so renamed "
                             "copies are found too. Indexed folders are listed from the "
                             "fast-search index.")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File", "Size", "Modified"])
        self.tree.setColumnWidth(0, 520)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemDoubleClicked.connect(self._reveal)
        self.tree.itemChanged.connect(lambda *_: self._update_count())
        lay.addWidget(self.tree, 1)
        bottom = QHBoxLayout()
        pick = QPushButton("Tick…")
        m = QMenu(pick)
        m.addAction("All but the newest in each group", lambda: self._tick("newest"))
        m.addAction("All but the oldest in each group", lambda: self._tick("oldest"))
        m.addAction("All but the first in each group", lambda: self._tick("first"))
        m.addAction("None", lambda: self._tick(None))
        pick.setMenu(m)
        bottom.addWidget(pick)
        self.count = QLabel("")
        bottom.addWidget(self.count, 1)
        self.trash_btn = QPushButton("Move ticked to Trash")
        self.trash_btn.setEnabled(False)
        self.trash_btn.clicked.connect(self.trash_ticked)
        bottom.addWidget(self.trash_btn)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        lay.addLayout(bottom)

    def _add_root(self):
        d = pth.native(QFileDialog.getExistingDirectory(self, "Add folder", self.win.current_location()))
        if d and d not in [self.roots.item(i).text() for i in range(self.roots.count())]:
            self.roots.addItem(d)

    def start(self):
        if self._stop is not None:
            self._stop.set()
            return
        roots = [self.roots.item(i).text() for i in range(self.roots.count())]
        if not roots:
            return
        self.win.settings.setValue("dupes/min_kb", self.min_kb.value())
        min_size = max(1, self.min_kb.value() * 1024)
        index = dupfiles.index_sources(getattr(self.win.ctl, "index", None), roots)
        self.tree.clear()
        self.go_btn.setText("Stop")
        self.status.setText("Listing files…")
        self._started = time.monotonic()
        self._stop = _start(lambda stop, prog: dupfiles.find(roots, min_size, stop, index, prog),
                            self._progress, self._finished)

    def _progress(self, info):
        if info.get("phase") == "list":
            self.status.setText("Listing files… %s so far" % format(info.get("files", 0), ","))
        else:
            self.status.setText("Comparing contents… %d%% · %d groups found"
                                % (int(info.get("fraction", 0) * 100), info.get("groups", 0)))

    def _finished(self, res, err):
        self._done(res, err, time.monotonic() - self._started)

    def _done(self, groups, err, secs):
        self._stop = None
        self.go_btn.setText("Search")
        if err == "stopped":
            self.status.setText("Stopped.")
            return
        if err is not None:
            self.status.setText("Couldn't finish: %s" % err)
            return
        wasted = sum(g["wasted"] for g in groups)
        self.status.setText("%d groups of identical files · %s could be freed · took %ds"
                            % (len(groups), format_size(wasted), int(secs)) if groups
                            else "No duplicates found (took %ds)." % int(secs))
        self.tree.blockSignals(True)
        for g in groups[:5000]:
            top = QTreeWidgetItem(["%d copies · %s each" % (len(g["paths"]), format_size(g["size"])),
                                   format_size(g["wasted"]) + " extra", ""])
            top.setFirstColumnSpanned(False)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            top.setFlags(Qt.ItemIsEnabled)
            for p in g["paths"]:
                try:
                    mt = os.stat(p).st_mtime
                except OSError:
                    mt = 0
                c = QTreeWidgetItem([p, format_size(g["size"]),
                                     time.strftime("%Y-%m-%d %H:%M", time.localtime(mt)) if mt else ""])
                c.setData(0, Qt.UserRole, p)
                c.setData(2, Qt.UserRole, mt)
                c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                c.setCheckState(0, Qt.Unchecked)
                top.addChild(c)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self._update_count()

    def _groups(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            yield [top.child(j) for j in range(top.childCount())]

    def _tick(self, keep):
        self.tree.blockSignals(True)
        for kids in self._groups():
            if not kids:
                continue
            if keep == "newest":
                keeper = max(kids, key=lambda c: c.data(2, Qt.UserRole) or 0)
            elif keep == "oldest":
                keeper = min(kids, key=lambda c: c.data(2, Qt.UserRole) or 0)
            else:
                keeper = kids[0]
            for c in kids:
                c.setCheckState(0, Qt.Checked if keep and c is not keeper else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_count()

    def ticked(self):
        return [c for kids in self._groups() for c in kids if c.checkState(0) == Qt.Checked]

    def _update_count(self):
        t = self.ticked()
        size = 0
        for c in t:
            size += self._size_of(c)
        self.count.setText("%d ticked · %s" % (len(t), format_size(size)) if t else "")
        self.trash_btn.setEnabled(bool(t))

    def _size_of(self, item):
        try:
            return os.stat(item.data(0, Qt.UserRole)).st_size
        except OSError:
            return 0

    def trash_ticked(self):
        from caracal.explorer import fileops
        for kids in self._groups():
            if kids and all(c.checkState(0) == Qt.Checked for c in kids):
                QMessageBox.warning(self, "Find duplicate files",
                                    "Every copy is ticked in at least one group. Leave one copy "
                                    "of each file unticked.")
                return
        items = self.ticked()
        if QMessageBox.question(self, "Find duplicate files", "Move %d files to the Trash?"
                                % len(items)) != QMessageBox.Yes:
            return
        failed = []
        for c in items:
            p = c.data(0, Qt.UserRole)
            try:
                fileops.trash_item(p)
            except OSError as exc:
                failed.append("%s: %s" % (p, exc.strerror or exc))
                continue
            parent = c.parent()
            parent.removeChild(c)
            if parent.childCount() < 2:
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(parent))
        self._update_count()
        if failed:
            QMessageBox.warning(self, "Find duplicate files", "Some files couldn't be moved to "
                                "the Trash:\n\n" + "\n".join(failed[:10]))

    def _reveal(self, item, _col):
        p = item.data(0, Qt.UserRole)
        if p:
            self.win.go(os.path.dirname(p))
            self.win.select_paths([p])
            self.win.raise_()
            self.win.activateWindow()

    def closeEvent(self, ev):
        if self._stop is not None:
            self._stop.set()
        super().closeEvent(ev)


# -- space map ------------------------------------------------------------------------

PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948",
           "#b07aa1", "#ff9da7", "#9c755f", "#86bcb6"]


class TreeMap(QWidget):
    """Draws one folder's children as rectangles sized by space used. Folders show their
    own children inside (two levels). Click a folder to go into it."""
    entered = Signal(dict)
    activated = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.node = None
        self.rects = []      # (QRectF, node, depth)
        self.setMouseTracking(True)
        self.setMinimumSize(300, 200)

    def set_node(self, node):
        self.node = node
        self._layout()
        self.update()

    def resizeEvent(self, ev):
        self._layout()
        super().resizeEvent(ev)

    def _layout(self):
        self.rects = []
        if not self.node or not self.node.get("children"):
            return

        def place(node, x, y, w, h, depth):
            kids = [c for c in node.get("children") or [] if c["size"] > 0][:400]
            for c, (rx, ry, rw, rh) in zip(kids, dupfiles.squarify([c["size"] for c in kids],
                                                                    x, y, w, h)):
                if rw < 2 or rh < 2:
                    continue
                self.rects.append((QRectF(rx, ry, rw, rh), c, depth))
                if depth == 0 and c.get("children") and rw > 60 and rh > 40:
                    place(c, rx + 3, ry + 18, rw - 6, rh - 21, 1)

        place(self.node, 0, 0, self.width(), self.height(), 0)

    def _color(self, i, node, depth):
        c = QColor(PALETTE[i % len(PALETTE)])
        if node.get("children") is None:
            c = c.lighter(125)
        return c.lighter(115) if depth else c

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().base())
        if not self.rects:
            p.drawText(self.rect(), Qt.AlignCenter, "Nothing here takes up space."
                       if self.node else "")
            return
        top = 0
        for r, node, depth in self.rects:
            if depth == 0:
                top += 1
            p.fillRect(r, self._color(top - 1, node, depth))
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.drawRect(r)
            if r.width() > 50 and r.height() > 16:
                p.setPen(Qt.black)
                text = "%s  %s" % (node["name"], format_size(node["size"]))
                p.drawText(r.adjusted(4, 2, -4, 0), Qt.AlignLeft | Qt.AlignTop,
                           p.fontMetrics().elidedText(text, Qt.ElideRight, int(r.width() - 8)))

    def node_at(self, pos):
        hit = None
        for r, node, depth in self.rects:
            if r.contains(pos):
                hit = node        # deepest wins (children come later in the list)
        return hit

    def mouseMoveEvent(self, ev):
        n = self.node_at(ev.position())
        if n:
            QToolTip.showText(ev.globalPosition().toPoint(), "%s\n%s%s" % (
                n["path"], format_size(n["size"]),
                "" if n.get("children") is None else " · %s files" % format(n["files"], ",")), self)

    def mousePressEvent(self, ev):
        if ev.button() in (Qt.BackButton, Qt.RightButton):
            self.entered.emit({})          # back up a level
            return
        if ev.button() != Qt.LeftButton:
            return
        for r, node, depth in self.rects:  # one level at a time: the top-level box clicked
            if depth == 0 and r.contains(ev.position()):
                if node.get("children"):
                    self.entered.emit(node)
                return

    def mouseDoubleClickEvent(self, ev):
        n = self.node_at(ev.position())
        if n is not None and n.get("children") is None:
            self.activated.emit(n)


class SpaceMapDialog(QDialog):
    def __init__(self, win, root, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.root_path = root
        self.setWindowTitle("Space map — %s" % (pth.name(root) or root))
        self.resize(900, 620)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.stack = []
        self._stop = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.up_btn = QPushButton("↑ Up")
        self.up_btn.clicked.connect(self.up)
        self.up_btn.setEnabled(False)
        top.addWidget(self.up_btn)
        self.where = QLabel(root)
        self.where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.where, 1)
        self.open_btn = QPushButton("Open in Explorer")
        self.open_btn.clicked.connect(lambda: self._show(self.stack[-1]["path"] if self.stack
                                                         else self.root_path))
        top.addWidget(self.open_btn)
        lay.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        self.map = TreeMap()
        self.map.entered.connect(self._enter)
        self.map.activated.connect(lambda n: self._show(n["path"]))
        split.addWidget(self.map)
        self.biggest = QTreeWidget()
        self.biggest.setHeaderLabels(["Biggest items", "Size"])
        self.biggest.setColumnWidth(0, 180)
        self.biggest.setRootIsDecorated(False)
        self.biggest.itemActivated.connect(self._list_activated)
        split.addWidget(self.biggest)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)
        self.status = QLabel("Measuring…")
        lay.addWidget(self.status)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.rescan = bb.addButton("Measure again", QDialogButtonBox.ActionRole)
        self.rescan.clicked.connect(self.start)
        bb.rejected.connect(self.close)
        lay.addWidget(bb)
        self.start()

    def start(self):
        if self._stop is not None:
            return
        self.status.setText("Measuring…")
        self.rescan.setEnabled(False)
        self._started = time.monotonic()
        self._stop = _start(lambda stop, prog: dupfiles.tree(self.root_path, stop, progress=prog),
                            self._progress, self._finished)

    def _progress(self, info):
        self.status.setText("Measuring… %s files so far" % format(info.get("files", 0), ","))

    def _finished(self, res, err):
        self._done(res, err, time.monotonic() - self._started)

    def _done(self, node, err, secs):
        self._stop = None
        self.rescan.setEnabled(True)
        if err is not None:
            self.status.setText("Stopped." if err == "stopped" else "Couldn't finish: %s" % err)
            return
        self.stack = [node]
        self._refresh()
        self.status.setText("%s in %s files · measured in %ds · click a box to go into it, "
                            "right-click empty space or ↑ Up to go back"
                            % (format_size(node["size"]), format(node["files"], ","), int(secs)))

    def _refresh(self):
        node = self.stack[-1]
        self.map.set_node(node)
        self.where.setText("%s — %s" % (node["path"], format_size(node["size"])))
        self.up_btn.setEnabled(len(self.stack) > 1)
        self.biggest.clear()
        for c in (node.get("children") or [])[:50]:
            it = QTreeWidgetItem([("📁 " if c.get("children") is not None else "") + c["name"],
                                  format_size(c["size"])])
            it.setData(0, Qt.UserRole, c)
            it.setTextAlignment(1, Qt.AlignRight)
            self.biggest.addTopLevelItem(it)

    def _enter(self, node):
        if not node:
            self.up()
            return
        if not node.get("children"):
            self._show(node["path"])
            return
        self.stack.append(node)
        self._refresh()

    def up(self):
        if len(self.stack) > 1:
            self.stack.pop()
            self._refresh()

    def _list_activated(self, item, _col):
        n = item.data(0, Qt.UserRole)
        if n.get("children"):
            self._enter(n)
        else:
            self._show(n["path"])

    def _show(self, path):
        if os.path.isdir(path):
            self.win.go(path)
        else:
            self.win.go(os.path.dirname(path))
            self.win.select_paths([path])
        self.win.raise_()
        self.win.activateWindow()

    def closeEvent(self, ev):
        if self._stop is not None:
            self._stop.set()
        super().closeEvent(ev)
