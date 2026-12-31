# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Explorer widgets: breadcrumb address bar, tile pages (Home / This PC / Network),
and the preview / details pane."""

import os
import stat
import threading
import time

from PySide6.QtCore import QMimeDatabase, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressBar,
    QScrollArea, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from caracal import paths as pth
from caracal import fsinfo
from caracal.explorer import theme, thumbs
from caracal.model import format_size

TAG_PREFIX = "caracal:tag:"


class _Pseudo(dict):
    """Built-in pages, plus one page per tag ("caracal:tag:<name>")."""

    def __contains__(self, loc):
        return dict.__contains__(self, loc) or (isinstance(loc, str) and loc.startswith(TAG_PREFIX))

    def __getitem__(self, loc):
        if isinstance(loc, str) and loc.startswith(TAG_PREFIX) and not dict.__contains__(self, loc):
            return ("Tag: " + loc[len(TAG_PREFIX):], "tag")
        return dict.__getitem__(self, loc)

    def get(self, loc, default=None):
        return self[loc] if loc in self else default


PSEUDO = _Pseudo({"caracal:home": ("Home", "home"), "caracal:thispc": ("This PC", "this-pc"),
                  "caracal:network": ("Network", "network"), "caracal:search": ("Search", "search"),
                  "caracal:recent": ("Recent files", "recent"), "caracal:tags": ("Tags", "tag"),
                  "caracal:offline": ("Offline copies", "downloads")})


LABEL_OVERRIDES = {}   # pseudo location -> user's name (e.g. "This PC" for home)


def location_label(loc):
    if loc in LABEL_OVERRIDES and LABEL_OVERRIDES[loc]:
        return LABEL_OVERRIDES[loc]
    if loc in PSEUDO:
        return PSEUDO[loc][0]
    if pth.is_root(loc):
        return pth.root_label(loc)
    if loc == os.path.expanduser("~"):
        return "Home"
    return pth.name(loc) or loc


USER_DIR_SLOTS = {"user-desktop": "desktop", "folder-download": "downloads",
                  "folder-documents": "documents", "folder-pictures": "pictures",
                  "folder-music": "music", "folder-videos": "videos"}


def location_icon(loc, root_map=None):
    """The icon of the folder `loc` itself, as Windows Explorer shows it in the taskbar and
    on tabs: This PC, Home, Downloads, Music, … and drives get their own icon; any other
    folder (also one inside Downloads) a plain folder. root_map is NavPane.root_map
    ({mount point: (label, icon slot)})."""
    t = theme.get()
    if loc in PSEUDO:
        return t.icon(PSEUDO[loc][1])
    try:
        for mp, (_label, slot) in (root_map or {}).items():
            if mp == loc or pth.same(mp, loc):
                return t.icon(slot)
        home = os.path.expanduser("~")
        if pth.same(loc, home):
            return t.icon("home")
        from caracal.explorer import places
        for _n, p, icon in places.user_dirs_cached():
            if pth.same(p, loc):
                slot = USER_DIR_SLOTS.get(icon, "folder")
                if pth.WINDOWS and not t._file(slot):
                    from caracal.win import look
                    own = look.known_folder_icon(loc)
                    if own is not None and not own.isNull():
                        return own
                return t.icon(slot)
        if pth.is_root(loc):
            return t.icon("drive")
    except Exception:
        pass
    return t.icon("folder")


# --------------------------------------------------------------------------
# breadcrumb address bar
# --------------------------------------------------------------------------

class AddressBar(QFrame):
    navigate = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AddressBar")
        self.location = ""
        self.nav = None         # NavPane whose root_map names the drives
        self.pc_crumb = True    # "This PC" at the start of a drive's trail (not in dialogs)
        self.stack = QStackedWidget(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.stack, 1)
        self._lay = lay
        self.crumbs = QWidget()
        self.crumb_lay = QHBoxLayout(self.crumbs)
        self.crumb_lay.setContentsMargins(0, 0, 0, 0)
        self.crumb_lay.setSpacing(0)
        self.edit = QLineEdit()
        self.edit.setFrame(False)
        self.edit.setToolTip("Type a folder path and press Enter (Esc cancels).")
        # Folder autocomplete while typing a path.
        from PySide6.QtCore import QDir
        from PySide6.QtWidgets import QCompleter, QFileSystemModel
        self._fs = QFileSystemModel(self)
        self._fs.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot)
        self._fs.setRootPath("" if os.name == "nt" else "/")   # Windows: the drives
        comp = QCompleter(self._fs, self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        self.edit.setCompleter(comp)
        self.edit.returnPressed.connect(self._typed)
        self.edit.installEventFilter(self)
        self.stack.addWidget(self.crumbs)
        self.stack.addWidget(self.edit)
        self.setCursor(Qt.IBeamCursor)

    def add_trailing(self, widget):
        """Buttons inside the box at the right end (history dropdown, refresh)."""
        self._lay.addWidget(widget)

    def set_location(self, loc):
        self.location = loc
        while self.crumb_lay.count():
            w = self.crumb_lay.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        icon_btn = QToolButton()
        icon_btn.setAutoRaise(True)
        icon_btn.setIcon(self._icon_for(loc))
        icon_btn.setIconSize(QSize(16, 16))
        icon_btn.clicked.connect(self.start_edit)
        icon_btn.setToolTip("Type or copy the path of this folder")
        self.crumb_lay.addWidget(icon_btn)
        for label, target in self._segments(loc):
            sep = QToolButton()
            sep.setAutoRaise(True)
            sep.setText("›")
            sep.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(sep)
            menu.aboutToShow.connect(lambda m=menu, t=target: self._fill_children(m, t))
            sep.setMenu(menu)
            sep.setStyleSheet("QToolButton::menu-indicator { image: none; }")
            sep.setToolTip("Folders in %s" % label)
            self.crumb_lay.addWidget(sep)
            b = QToolButton()
            b.setAutoRaise(True)
            b.setText(label)
            b.clicked.connect(lambda _c=False, t=target: self.navigate.emit(t))
            b.setToolTip(target)
            self.crumb_lay.addWidget(b)
        self.crumb_lay.addStretch(1)
        self.stack.setCurrentIndex(0)

    def _root_for(self, loc):
        """(mount point, label, icon slot) of the drive loc is on, or None."""
        best = None
        for mp, (label, icon) in (getattr(self.nav, "root_map", None) or {}).items():
            if pth.under(loc, mp):
                if best is None or len(mp) > len(best[0]):
                    best = (mp, label, icon)
        return best

    def _icon_for(self, loc):
        if loc in PSEUDO:
            return theme.get().icon(PSEUDO[loc][1])
        root = self._root_for(loc)
        if root:
            return theme.get().icon(root[2])
        home = os.path.expanduser("~")
        if loc == home:
            return theme.get().icon("home")
        if pth.under(loc, home):
            first = os.path.join(home, (pth.parts(pth.relative(loc, home)) or [""])[0])
            from caracal.explorer import places
            slots = {"user-desktop": "desktop", "folder-download": "downloads",
                     "folder-documents": "documents", "folder-pictures": "pictures",
                     "folder-music": "music", "folder-videos": "videos"}
            for _n, p, icon in places.user_dirs_cached():
                if p == first:
                    return theme.get().icon(slots.get(icon, "folder"))
        return theme.get().icon("folder")

    def _segments(self, loc):
        if loc in PSEUDO:
            return [(location_label(loc), loc)]
        home = os.path.expanduser("~")
        from caracal import features
        root = self._root_for(loc) if features.on("features/crumb_drive_names") else None
        if loc == home:
            return [(location_label(home), home)]
        if root:
            # A drive: "This PC › Spazcat Drive › @Home", like Explorer's "Z:" drives
            base = root[0]
            segs = ([("This PC", "caracal:thispc")] if self.pc_crumb else []) + [(root[1], base)]
            rel = pth.relative(loc, base)
        elif pth.under(loc, home):
            # Like Explorer: a folder in your home starts the trail ("Downloads › …").
            first = pth.parts(pth.relative(loc, home))[0]
            base = os.path.join(home, first)
            segs = [(first, base)]
            rel = pth.relative(loc, base)
        else:
            top = pth.root_of(loc)
            segs = ([("This PC", "caracal:thispc")] if self.pc_crumb else []) + \
                [(pth.root_label(loc), top)]
            rel = pth.relative(loc, top)
            base = top
        for part in pth.parts(rel):
            base = os.path.join(base, part)
            segs.append((part, base))
        if len(segs) > 7:   # keep it readable: collapse the middle (keep the drive's name)
            keep = 2 if root and self.pc_crumb else 1
            segs = segs[:keep] + [("…", segs[-6][1])] + segs[-5:]
        return segs

    def refresh_names(self):
        """Re-draw the trail after the drives' names changed (not while typing)."""
        if self.location and self.stack.currentIndex() == 0:
            self.set_location(self.location)

    def _fill_children(self, menu, target):
        menu.clear()
        if target in PSEUDO:
            return
        # a short wait at most: on a share that stopped answering the menu just stays empty
        names = fsinfo.listdirs(target, limit=60, timeout=1.0)
        if names is None:
            a = menu.addAction("(not responding)")
            a.setEnabled(False)
            return
        for name in names:
            menu.addAction(theme.get().icon("folder"), name,
                           lambda p=os.path.join(target, name): self.navigate.emit(p))

    def mousePressEvent(self, event):
        self.start_edit()

    def start_edit(self):
        self.edit.setText(self.location if self.location not in PSEUDO else location_label(self.location))
        self.stack.setCurrentIndex(1)
        self.edit.setFocus()
        self.edit.selectAll()

    def _typed(self):
        text = self.edit.text().strip()
        lowered = text.lower()
        aliases = {"this pc": "caracal:thispc", "home": "caracal:home",
                   "network": "caracal:network", "computer": "caracal:thispc"}
        if lowered in aliases:
            self.navigate.emit(aliases[lowered])
        elif text.startswith("~"):
            self.navigate.emit(os.path.expanduser(text))
        elif text.startswith("\\\\") or text.startswith("smb://") or text.startswith("sftp://") \
                or text.startswith("ftp://"):
            self.navigate.emit("connect:" + text)
        elif text:
            self.navigate.emit(text)
        self.stack.setCurrentIndex(0)

    def eventFilter(self, obj, event):
        if obj is self.edit:
            if event.type() == event.Type.FocusOut:
                # the folder suggestions popup takes focus for a moment as you type (after
                # Backspace or "\", "/"): that isn't leaving the field
                popup = self.edit.completer().popup() if self.edit.completer() else None
                if event.reason() == Qt.PopupFocusReason or (popup is not None and
                                                             popup.isVisible()):
                    return super().eventFilter(obj, event)
                self.stack.setCurrentIndex(0)
            elif event.type() == event.Type.KeyPress and event.key() == Qt.Key_Escape:
                self.stack.setCurrentIndex(0)
        return super().eventFilter(obj, event)


# --------------------------------------------------------------------------
# tile pages: Home, This PC, Network
# --------------------------------------------------------------------------

class Tile(QFrame):
    """Clickable tile: icon, title, optional usage bar and subtitle."""

    activated = Signal(object)
    context = Signal(object, object)

    def __init__(self, key, icon, title, subtitle="", used=None, total=None, wide=True):
        super().__init__()
        self.key = key
        self.setObjectName("Tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setFrameShape(QFrame.NoFrame)
        self.setMinimumWidth(250 if wide else 130)
        self.setMaximumWidth(330 if wide else 180)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        ic = QLabel()
        ic.setPixmap(icon.pixmap(QSize(40, 40)))
        lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(2)
        t = QLabel(title)
        t.setWordWrap(False)
        col.addWidget(t)
        if total:
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(int(1000 * (used or 0) / total))
            bar.setTextVisible(False)
            bar.setFixedHeight(12)
            if used / total > 0.9:
                bar.setStyleSheet("QProgressBar::chunk { background: #C42B1C; }")
            else:
                bar.setStyleSheet("QProgressBar::chunk { background: %s; }"
                                  % theme.get().data.get("accent", "#0067C0"))
            col.addWidget(bar)
        if subtitle:
            s = QLabel(subtitle)
            s.setStyleSheet("color: %s;" % theme.get().colors()["subtle"])
            col.addWidget(s)
        lay.addLayout(col, 1)

    def enterEvent(self, e):
        self.setStyleSheet("#Tile { background: %s; border-radius: 4px; }"
                           % theme.get().colors()["hover"])

    def leaveEvent(self, e):
        self.setStyleSheet("")

    def mousePressEvent(self, e):
        # pressed look: darker than hover, so the click visibly registered
        c = QColor(theme.get().colors()["selected"])
        c = c.lighter(125) if theme.get().is_dark() else c.darker(112)
        self.setStyleSheet("#Tile { background: %s; border-radius: 4px; }" % c.name())

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)
        self.activated.emit(self.key)

    def mouseReleaseEvent(self, e):
        QTimer.singleShot(120, lambda: self.enterEvent(None) if self.underMouse() else
                          self.leaveEvent(None))
        if e.button() == Qt.RightButton:
            self.context.emit(self.key, e.globalPosition().toPoint())
        elif e.button() == Qt.LeftButton and getattr(self, "single_click", False):
            self.activated.emit(self.key)


class TilePage(QScrollArea):
    activated = Signal(object)
    context = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ThisPC")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.body = None

    def set_sections(self, sections, single_click=False):
        """sections: [(heading, [Tile...])]"""
        body = QWidget()
        body.setObjectName("ThisPC")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 10, 16, 10)
        for heading, tiles in sections:
            if not tiles:
                continue
            h = QLabel(heading)
            f = QFont(h.font())
            f.setBold(True)
            h.setFont(f)
            lay.addWidget(h)
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            cols = max(1, (self.viewport().width() - 40) // 270)
            for i, tile in enumerate(tiles):
                tile.single_click = single_click
                tile.activated.connect(self.activated)
                tile.context.connect(self.context)
                grid.addWidget(tile, i // cols, i % cols)
            grid.setColumnStretch(cols, 1)
            lay.addLayout(grid)
            lay.addSpacing(10)
        lay.addStretch(1)
        self.setWidget(body)
        self.body = body


# --------------------------------------------------------------------------
# preview / details pane
# --------------------------------------------------------------------------

TEXT_EXTS = {"txt", "md", "log", "csv", "json", "xml", "yaml", "yml", "ini", "conf", "cfg",
             "py", "sh", "js", "ts", "c", "h", "cpp", "java", "go", "rs", "html", "css", "sql",
             "toml", "desktop", "service", "markdown", "rb", "php", "kt", "swift", "lua", "pl",
             "r", "tsx", "jsx", "vue", "scss", "less", "bat", "ps1", "cs", "hpp", "cc", "dart",
             "gradle", "cmake", "tf", "nix", "qml", "htm", "svg", "mk"}


class PreviewPane(QFrame):
    """Preview / details of the selection. Everything that reads the file (size, date,
    picture, text, video frame) happens in a worker thread, so selecting a file on a share
    that stopped answering can't freeze the window."""

    _result = Signal(int, object)
    STUCK_AFTER = 3.0        # a read this slow means the share isn't answering

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewPane")
        self.setMinimumWidth(220)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.image.setMinimumHeight(160)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.hide()
        self.title = QLabel()
        self.title.setWordWrap(True)
        f = QFont(self.title.font())
        f.setPointSizeF(f.pointSizeF() * 1.2)
        f.setBold(True)
        self.title.setFont(f)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.details.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(self.image, 3)
        lay.addWidget(self.text, 3)
        lay.addWidget(self.title)
        lay.addWidget(self.details, 1)
        self.mime = QMimeDatabase()
        self.video_modes = ("thumb", "thumb")   # (local, network) from Preferences
        self.current_path = ""       # the one file shown (hover to play uses it)
        self._gen = 0
        self._running = None         # (started, path) of the read in progress
        self._queued = None          # (gen, paths, edge) waiting for it
        self._result.connect(self._show_result)
        self.show_paths([])

    # -- UI thread ---------------------------------------------------------------------

    def _rows_html(self, rows):
        subtle = theme.get().colors()["subtle"]
        return "<br>".join("<span style='color:%s'>%s</span><br>%s"
                           % (subtle, k, str(v).replace("&", "&amp;").replace("<", "&lt;"))
                           for k, v in rows)

    def show_paths(self, paths):
        self._gen += 1
        self.current_path = paths[0] if len(paths) == 1 else ""
        self.text.hide()
        self.image.show()
        if not paths:
            # Explorer shows only a centered hint when nothing is selected.
            self.image.clear()
            self.title.setText("")
            self.details.setText("")
            self.image.setText("Select a file to preview.")
            self.title.hide()
            self.details.hide()
            return
        self.image.setText("")
        self.title.show()
        self.details.show()
        # right away, from the names alone: the click visibly did something
        if len(paths) > 1:
            self.image.setPixmap(theme.get().icon("file").pixmap(96, 96))
            self.title.setText("%d items selected" % len(paths))
        else:
            name = pth.name(paths[0]) or paths[0]
            self.title.setText(name)
            self.image.setPixmap(theme.get().name_icon(name, False).pixmap(96, 96))
        self.details.setText("<span style='color:%s'>Loading…</span>"
                             % theme.get().colors()["subtle"])
        edge = max(160, min(self.width() - 30, 600))
        self._start(self._gen, list(paths), edge)

    def _start(self, gen, paths, edge):
        if self._running is not None:
            started, path, _t = self._running
            if time.monotonic() - started < self.STUCK_AFTER:
                self._queued = (gen, paths, edge)    # runs when the current read ends
                return
            # the last read is stuck on its share: give up on it, and skip that share for now
            fsinfo.mark_unresponsive(path)
        self._queued = None
        token = object()
        self._running = (time.monotonic(), paths[0], token)
        mode = self.video_modes

        def work():
            try:
                res = _preview_info(paths, edge, mode)
            except Exception as exc:     # never leave the pane stuck on "Loading…"
                res = {"error": str(exc)}
            res["_token"] = token
            try:
                self._result.emit(gen, res)
            except RuntimeError:         # the window closed meanwhile
                pass
        threading.Thread(target=work, daemon=True, name="preview").start()

    def _show_result(self, gen, res):
        if self._running is not None and self._running[2] is res.get("_token"):
            self._running = None
        if self._queued is not None and self._running is None:
            q, self._queued = self._queued, None
            self._start(*q)
        if gen != self._gen:
            return                       # the selection moved on
        if res.get("error"):
            self.details.setText(self._rows_html([("Not available", res["error"])]))
            return
        if res.get("multi"):
            self.details.setText("Total size of files: %s" % format_size(res["total"]))
            return
        path = res["path"]
        mt = self.mime.mimeTypeForFile(path, QMimeDatabase.MatchExtension)
        kind = mt.comment() or mt.name()
        if pth.WINDOWS and not res["is_dir"]:
            from caracal.win import look
            kind = look.type_name(os.path.splitext(path)[1][1:]) or kind
        rows = [("Type", "File folder" if res["is_dir"] else kind)]
        if res.get("video"):
            v = res["video"]
            if v.get("length"):
                secs = int(v["length"])
                rows.append(("Length", "%d:%02d:%02d" % (secs // 3600, secs // 60 % 60, secs % 60)))
            if v.get("width"):
                rows.append(("Frame size", "%d × %d" % (v["width"], v["height"])))
        if not res["is_dir"]:
            rows.append(("Size", format_size(res["size"])))
        rows.append(("Date modified", time.strftime("%Y-%m-%d %H:%M", time.localtime(res["mtime"]))))
        rows.append(("Location", os.path.dirname(path)))
        self.details.setText(self._rows_html(rows))
        if res.get("image") is not None:
            self.image.setPixmap(QPixmap.fromImage(res["image"]))
        elif res.get("text") is not None:
            self.image.hide()
            self.text.setPlainText(res["text"])
            self.text.show()
        elif res["is_dir"]:
            self.image.setPixmap(theme.get().icon("folder").pixmap(96, 96))


def _pdf_previews():
    from PySide6.QtCore import QSettings
    v = QSettings("caracal", "caracal").value("explorer/pdf_thumbs", True)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def _more_thumbs():
    """features/thumbs_more, read with a QSettings of this thread's own (worker-safe)."""
    from PySide6.QtCore import QSettings
    from caracal import features as F
    return F.on("features/thumbs_more", QSettings("caracal", "caracal"))


def _still_there(path, wait=8.0):
    """Worker thread: a share marked as not answering (one read took over 1.5 s, which a
    NAS spinning up its disks or Windows' SMB can easily do) gets another, longer try
    before the preview gives up; if it answers, it's no longer marked."""
    box = {}
    done = threading.Event()

    def run():
        try:
            os.stat(path)
            box["ok"] = True
        except OSError:
            box["ok"] = True          # it answered (with an error): the share is there
        done.set()
    threading.Thread(target=run, daemon=True, name="preview-retry").start()
    if done.wait(wait) and box.get("ok"):
        fsinfo.mark_responsive(path)
        return True
    return False


def _preview_info(paths, edge, video_modes, upscale=True):
    """Worker thread: read what the preview pane shows. QImage only (no QPixmap here)."""
    first = paths[0]
    if fsinfo.is_unresponsive(first) and not _still_there(first):
        return {"error": "The server isn't responding right now."}
    if len(paths) > 1:
        total = 0
        for p in paths:
            try:
                st = os.stat(p)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
        return {"multi": True, "total": total}
    try:
        st = os.stat(first)
    except OSError as exc:
        return {"error": exc.strerror or str(exc)}
    is_dir = stat.S_ISDIR(st.st_mode)
    res = {"path": first, "is_dir": is_dir, "size": st.st_size, "mtime": st.st_mtime}
    if is_dir or not stat.S_ISREG(st.st_mode):
        return res
    name = os.path.basename(first)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if thumbs.is_video(name):
        if thumbs.mode_for(video_modes, first) != "off":
            img = thumbs.video_frame(first, edge, st.st_mtime)
            if img is not None:
                res["image"] = img
        from caracal.explorer import metadata
        res["video"] = metadata.media_info(first)
        return res
    from caracal.explorer.quicklook import AUDIO_EXTS
    if ext in AUDIO_EXTS:
        from caracal.explorer import metadata
        res["video"] = metadata.media_info(first)
        return res
    if thumbs.is_pdf(name) and _pdf_previews():
        img = thumbs.pdf_page(first, edge, st.st_mtime)
        if img is not None:
            res["image"] = img
            return res
    if st.st_size < 64 * 1024 * 1024 and QImageReader.imageFormat(first):
        reader = QImageReader(first)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and (upscale or sz.width() > edge or sz.height() > edge):
            reader.setScaledSize(sz.scaled(QSize(edge, edge), Qt.KeepAspectRatio))
        img = reader.read()
        if not img.isNull():
            res["image"] = img
            return res
    mt = QMimeDatabase().mimeTypeForFile(first, QMimeDatabase.MatchExtension)
    if ext in thumbs.OTHER_EXTS and _more_thumbs():
        img = thumbs.other_thumb(first, edge, st.st_mtime, mt.name())
        if img is not None:
            res["image"] = img
            return res
    if (ext in TEXT_EXTS or mt.inherits("text/plain")) and st.st_size < 4 * 1024 * 1024:
        try:
            with open(first, "rb") as fh:
                raw = fh.read(64 * 1024)
            if b"\x00" not in raw[:2048]:
                res["text"] = raw.decode("utf-8", "replace")
        except OSError:
            pass
    if "text" not in res and _more_thumbs() and thumbs.system_thumbnailer(mt.name()):
        # office documents, fonts, ebooks…: whatever the system has a thumbnailer for
        img = thumbs.other_thumb(first, edge, st.st_mtime, mt.name())
        if img is not None:
            res["image"] = img
    return res


def ago(ts):
    mins = int((time.time() - ts) / 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return "%d min ago" % mins
    if mins < 1440:
        return "%d h ago" % (mins // 60)
    return time.strftime("%Y-%m-%d", time.localtime(ts))
