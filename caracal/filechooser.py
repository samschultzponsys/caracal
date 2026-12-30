# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal's Open/Save dialog, shown for other apps through the file chooser portal
(see caracal/portal.py). Same navigation pane, address bar and folder view as Explorer, with
network drives and locations, type filters, choices, and search.

The request is described by `Request` (plain data, filled from the portal's options) and the
answer by `Request.result()`; the D-Bus side lives in portal.py.
"""

import fnmatch
import os
import time

from PySide6.QtCore import QItemSelectionModel, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QToolButton, QTreeView, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from caracal import fsinfo, user_mounts
from caracal import paths as pth
from caracal.background import run_async

OPEN, SAVE, SAVE_FILES = "open", "save", "save_files"
GLOB, MIME = 0, 1
SEARCH_LIMIT = 500


# -- plain data: portal options in, results out (unit-tested) ---------------------------


def write_problem(folder, target=None):
    """Why a file can't be saved in `folder`, or "" when it can. Actually tries, the way
    the app will: creates `target` itself (removed again straight away) when it doesn't
    exist yet, opens it for writing when it does. os.access() only reads the permission
    bits, which on SMB/NFS shares often say no while the server allows it, and a test file
    with a made-up hidden name can be refused by a share that hides dot files."""
    import errno

    def attempt(path):
        name = target or os.path.join(path, "caracal-write-test-%d.tmp" % os.getpid())
        try:
            if os.path.lexists(name):
                fd = os.open(name, os.O_WRONLY)        # no truncation: the file stays
                os.close(fd)
                return ""
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
                return exc.strerror or str(exc)
            return ""          # anything else (disk full, …): the app reports it itself
        os.close(fd)
        try:
            os.unlink(name)
        except OSError:
            pass
        return ""
    # a share that doesn't answer in time: let the app try (it reports its own error)
    return fsinfo.call(attempt, folder, timeout=4.0, default="", mark_dead=False) or ""


def why_read_only(folder):
    """For "Read-only file system": is the mount itself read-only, or did the server say
    so? (An SMB server refusing writes can come back as read-only too.)"""
    mp, fstype, opts, sopts = fsinfo.mount_options(folder)
    if not mp:
        return ""
    if "ro" in opts.split(",") or "ro" in sopts.split(","):
        return ("\n\n%s (%s) is mounted read-only on this computer. If it's one of your "
                "network drives, untick “Read-only” in its settings (Edit drive) and "
                "reconnect it." % (mp, fstype))
    if fstype.startswith("nfs"):
        return ("\n\n%s is an NFS share, mounted read-write here, but the server exports "
                "it read-only to this computer. NFS doesn't use your login: the server "
                "decides by this computer's address. Make the export read-write for it on "
                "the server (e.g. “rw” for its IP in the NFS share's settings). Windows PCs "
                "usually reach the same folders over SMB, which has its own permissions."
                % mp)
    who = smb_account(sopts) if fstype in ("cifs", "smb3") else ""
    if who:
        return ("\n\n%s is mounted read-write here, but the server says the share is "
                "read-only for the account this computer signs in as: %s. If your Windows "
                "PCs can write to it, they sign in as an account the server lets write: "
                "edit this network drive in Caracal and sign in with that same user name "
                "(and domain/workgroup)." % (mp, who))
    return ("\n\n%s (%s) is mounted read-write here, so the server refused the write: "
            "check the share's permissions for your account on the server (for Samba, "
            "“read only = no” / “writable = yes” and the folder's owner)." % (mp, fstype))


def smb_account(sopts):
    """Who an SMB mount signed in as, from its filesystem options: "guest (no account)",
    “user” or “DOMAIN\\user”; "" if it doesn't say."""
    opts = {}
    for part in sopts.split(","):
        k, _, v = part.partition("=")
        opts[k] = v
    if opts.get("sec") == "none" or "guest" in opts:
        return "a guest (no account)"
    user = opts.get("username") or opts.get("user")
    if not user:
        return ""
    dom = opts.get("domain")
    return "“%s”" % ("%s\\%s" % (dom, user) if dom else user)


def can_write(folder, target=None):
    return not write_problem(folder, target)

def mime_globs(mime):
    """Glob patterns for a MIME type ("image/*" style wildcards too)."""
    from PySide6.QtCore import QMimeDatabase
    db = QMimeDatabase()
    if mime.endswith("/*"):
        prefix = mime[:-1]
        out = []
        for m in db.allMimeTypes():
            if m.name().startswith(prefix):
                out.extend(m.globPatterns())
        return out
    m = db.mimeTypeForName(mime)
    return list(m.globPatterns()) if m.isValid() else []


def simplify_glob(pattern):
    """GTK apps (Firefox, Chrome) write case-insensitive globs as "*.[pP][nN][gG]";
    we match case-insensitively anyway, so show and use them as "*.png"."""
    import re
    return re.sub(r"\[([A-Za-z])([A-Za-z])\]",
                  lambda m: m.group(1).lower() if m.group(1).lower() == m.group(2).lower()
                  else m.group(0), pattern)


def filter_globs(rules, globs_for_mime=mime_globs):
    """[(type, pattern)] -> list of globs; None means 'everything' (a "*" rule or a MIME
    type we can't turn into globs, e.g. application/octet-stream)."""
    out = []
    for kind, pattern in rules:
        if kind == GLOB:
            if pattern in ("*", "*.*"):
                return None
            out.append(simplify_glob(pattern))
        else:
            if pattern in ("application/octet-stream", "*/*", "*"):
                return None
            out.extend(globs_for_mime(pattern))
    return out


def name_matches(name, globs):
    if globs is None:
        return True
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, g.lower()) for g in globs)


def filter_label(name, rules):
    """Name shown in the filter box: "Images (*.png, *.jpg)" when the app gave globs."""
    pats = []
    for k, p in rules:
        p = simplify_glob(p)
        if k == GLOB and p not in pats:
            pats.append(p)
    shown = ", ".join(pats[:6]) + (", …" if len(pats) > 6 else "")
    # the app's name may already be the pattern ("*.png") or list it ("PNG (*.png)")
    if not pats or shown.lower() in name.lower() or pats[0].lower() in name.lower():
        return name
    return "%s (%s)" % (name, shown)


def ensure_extension(name, globs):
    """Saving with a filter like "*.png" and no extension typed: add it (like Windows)."""
    if not globs or "." in os.path.basename(name):
        return name
    for g in globs:
        if g.startswith("*.") and not any(c in g[2:] for c in "*?["):
            return name + g[1:]
    return name


def decode_path(value):
    """Portal byte strings (ay) are NUL-terminated paths."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        raw = bytes(bytearray(value))
    return raw.rstrip(b"\0").decode("utf-8", "surrogateescape")


class Request:
    """One Open/Save request, from the portal's method and options."""

    def __init__(self, mode, title="", options=None, app_id="", parent_window=""):
        o = options or {}
        self.mode = mode
        self.title = title or {OPEN: "Open", SAVE: "Save as", SAVE_FILES: "Save files"}[mode]
        self.app_id = app_id or ""
        self.parent_window = parent_window or ""
        self.accept_label = (o.get("accept_label") or "").replace("_", "") or \
            {OPEN: "Open", SAVE: "Save", SAVE_FILES: "Save"}[mode]
        self.modal = bool(o.get("modal", True))
        self.multiple = bool(o.get("multiple", False)) and mode == OPEN
        self.directory = bool(o.get("directory", False)) and mode == OPEN
        self.filters = [(str(n), [(int(k), str(p)) for k, p in rules])
                        for n, rules in (o.get("filters") or [])]
        cf = o.get("current_filter")
        self.current_filter = (str(cf[0]), [(int(k), str(p)) for k, p in cf[1]]) if cf else None
        if self.current_filter and self.current_filter not in self.filters:
            # no list (a fixed filter) or one the app didn't list: offer it first
            self.filters.insert(0, self.current_filter)
        self.choices = []      # [(id, label, [(id, label)], default)]
        for c in o.get("choices") or []:
            cid, label, opts, default = c
            self.choices.append((str(cid), str(label), [(str(a), str(b)) for a, b in opts],
                                 str(default)))
        self.current_name = str(o.get("current_name") or "")
        self.current_folder = decode_path(o.get("current_folder"))
        self.current_file = decode_path(o.get("current_file"))
        self.files = [decode_path(f) for f in o.get("files") or []]
        # filled in by the dialog
        self.paths = []
        self.chosen = {}       # choice id -> value
        self.chosen_filter = None

    def result(self):
        out = {"uris": [QUrl.fromLocalFile(p).toString(QUrl.FullyEncoded) for p in self.paths]}
        if self.choices:
            out["choices"] = [(cid, self.chosen.get(cid, default))
                              for cid, _l, _o, default in self.choices]
        if self.chosen_filter is not None:
            out["current_filter"] = self.chosen_filter
        if self.mode == OPEN:
            out["writable"] = True
        return out


# -- the dialog -------------------------------------------------------------------------

class FileChooserDialog(QDialog):
    def __init__(self, req, parent=None):
        super().__init__(parent)
        self.req = req
        self.settings = QSettings("caracal", "caracal")
        self.setObjectName("ExplorerRoot")
        self.setWindowTitle(req.title)
        from caracal.icons import app_icon
        self.setWindowIcon(app_icon())
        self.history, self.hpos = [], -1
        self.folder = ""
        self.search_gen = 0
        self._glob_cache = None
        self._pending_select = None
        self._build()
        self._glob_cache = self._globs()
        self._apply_theme()
        self._load_places()
        self.resize(940, 600)
        geo = self.settings.value("filechooser/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.go(self._start_folder())
        if req.mode == SAVE:
            name = req.current_name or os.path.basename(req.current_file)
            self.name_edit.setText(name)
            QTimer.singleShot(0, self._select_stem)
        self._update_accept()

    # -- construction --------------------------------------------------------------------

    def _btn(self, slot, tip, fn):
        from caracal.explorer import theme
        b = QToolButton()
        b.setIcon(theme.get().icon(slot))
        b.setIconSize(QSize(18, 18))
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.clicked.connect(fn)
        return b

    def _build(self):
        from caracal.explorer.columns import COLUMNS, NAME
        from caracal.explorer.model import DirModel
        from caracal.explorer.navpane import NavPane
        from caracal.explorer.widgets import AddressBar
        from caracal.explorer import theme
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        top = QWidget()
        top.setObjectName("AddressRow")
        th = QHBoxLayout(top)
        th.setContentsMargins(6, 6, 6, 4)
        th.setSpacing(2)
        self.back_btn = self._btn("back", "Back (Alt+Left)", self.back)
        self.fwd_btn = self._btn("forward", "Forward (Alt+Right)", self.forward)
        self.up_btn = self._btn("up", "Up to parent folder (Alt+Up)", self.up)
        for b in (self.back_btn, self.fwd_btn, self.up_btn):
            th.addWidget(b)
        self.address = AddressBar()
        self.address.navigate.connect(self.go)
        th.addWidget(self.address, 1)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBox")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(160)
        self.search.setMaximumWidth(260)
        self.search.addAction(theme.get().icon("search"), QLineEdit.TrailingPosition)
        from caracal.explorer import savedsearch
        self.search.setToolTip(savedsearch.HELP)
        self.search.returnPressed.connect(self.run_search)
        self.search.textChanged.connect(lambda t: self.end_search() if not t else None)
        th.addWidget(self.search)
        v.addWidget(top)

        bar = QWidget()
        bar.setObjectName("CommandBar")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(6, 0, 6, 4)
        self.newdir_btn = QPushButton(theme.get().icon("new-folder"), "New folder")
        self.newdir_btn.setFlat(True)
        self.newdir_btn.clicked.connect(self.new_folder)
        bh.addWidget(self.newdir_btn)
        bh.addStretch(1)
        from PySide6.QtWidgets import QMenu
        self.view_menu = QMenu(self)
        self.view_menu.aboutToShow.connect(self._fill_view_menu)
        self.view_btn = QToolButton()
        self.view_btn.setIcon(theme.get().icon("view"))
        self.view_btn.setText("View")
        self.view_btn.setToolTip("Layout, sort and grouping (shared with Explorer)")
        self.view_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.view_btn.setAutoRaise(True)
        self.view_btn.setPopupMode(QToolButton.InstantPopup)
        self.view_btn.setMenu(self.view_menu)
        bh.addWidget(self.view_btn)
        self.hidden_box = QCheckBox("Hidden items")
        self.hidden_box.setToolTip("Show hidden files and folders (Ctrl+H)")
        self.hidden_box.setChecked(self._xbool("show_hidden", False))
        self.hidden_box.toggled.connect(self._toggle_hidden)
        bh.addWidget(self.hidden_box)
        self.preview_btn = QToolButton()
        self.preview_btn.setIcon(theme.get().icon("preview-pane"))
        self.preview_btn.setText("Preview pane")
        self.preview_btn.setToolTip("Show or hide the preview pane (Alt+P)")
        self.preview_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.preview_btn.setAutoRaise(True)
        self.preview_btn.setCheckable(True)
        self.preview_btn.toggled.connect(self._toggle_preview)
        bh.addWidget(self.preview_btn)
        v.addWidget(bar)

        self.split = QSplitter(Qt.Horizontal)
        self.nav = NavPane()
        from caracal import features as _f
        self.nav.show_recent = _f.on("features/dialog_recent")
        self.nav.navigate.connect(self._nav_clicked)
        self.address.nav = self.nav
        self.address.pc_crumb = False
        self.nav.context.connect(self._nav_menu)
        self.nav.on_pins_reordered = self._set_pins
        self.nav.on_pin = lambda paths: self._set_pins(self.nav.pinned + paths)
        self.split.addWidget(self.nav)

        self.model = DirModel(self.settings, self)
        self.model.show_hidden = self._xbool("show_hidden", False)
        self.model.hide_ext = not self._xbool("show_ext", True)
        self.model.entry_filter = self._entry_visible
        self.model.directoryLoaded.connect(self._loaded)
        self.model.modelReset.connect(lambda: QTimer.singleShot(0, self._after_reset))
        from caracal.explorer.ribbon import GroupDelegate
        self.view = QTreeView()
        self.view.setItemDelegate(GroupDelegate(self.view))
        self.view.setObjectName("FileView")
        self.view.setModel(self.model)
        self.view.setRootIsDecorated(False)
        self.view.setItemsExpandable(True)
        self.view.setExpandsOnDoubleClick(False)
        self.view.setIndentation(0)
        self.view.setSortingEnabled(True)
        self.view.header().setSortIndicator(NAME, Qt.AscendingOrder)
        self.view.setUniformRowHeights(False)
        self.view.setAllColumnsShowFocus(True)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection if self.req.multiple
                                   else QAbstractItemView.SingleSelection)
        # Files can be dragged out of the dialog (into the app, the desktop, Explorer) as a
        # copy or link, like Windows' dialogs; nothing can be dropped in.
        self.model.drag_actions = Qt.CopyAction | Qt.LinkAction
        from caracal import features as _features
        self.view.setDragEnabled(_features.on("features/dialog_drag_out"))
        self.view.setDragDropMode(QAbstractItemView.DragOnly)
        self.view.setDefaultDropAction(Qt.CopyAction)
        self.view.setAcceptDrops(False)
        hdr = self.view.header()
        hdr.setSectionResizeMode(QHeaderView.Interactive)
        hdr.setStretchLastSection(False)
        em = self.fontMetrics().averageCharWidth()
        for i, c in enumerate(COLUMNS):
            hdr.resizeSection(i, max(60, em * c.width))
            hdr.setSectionHidden(i, i >= 4)
        hdr.resizeSection(NAME, max(260, em * 42))
        state = self.settings.value("explorer/columns2")      # Explorer's columns
        if state is not None:
            hdr.restoreState(state)
        hdr.sortIndicatorChanged.connect(self._sort_changed)
        from caracal.explorer.headers import NameFitter
        self.name_fit = NameFitter(self.view, self.settings)
        self.view.doubleClicked.connect(self._activated)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(
            lambda pos: self._view_menu(self.view, pos))
        self.view.installEventFilter(self)
        self.view.selectionModel().selectionChanged.connect(self._selection_changed)

        from PySide6.QtWidgets import QListView

        class _DragOutList(QListView):
            """setViewMode turns dragging off and icon mode's own drag moves the icons
            around; this keeps a plain drag-out of the files."""
            def setViewMode(self, mode):
                from caracal import features
                super().setViewMode(mode)
                self.setDragEnabled(features.on("features/dialog_drag_out"))
                self.setDragDropMode(QAbstractItemView.DragOnly)
                self.setAcceptDrops(False)

            def startDrag(self, actions):
                QAbstractItemView.startDrag(self, actions)

        self.icons = _DragOutList()
        self.icons.setObjectName("FileView")
        self.icons.setModel(self.model)
        self.model.repaint.connect(lambda: [v.viewport().update() for v in (self.view, self.icons)])
        from caracal.explorer import scrolltop
        for v_ in (self.view, self.icons):
            scrolltop.install(v_)
        from caracal.explorer.ribbon import RenameDelegate
        self.icons.setItemDelegate(RenameDelegate(self.icons))
        self.icons.setSelectionModel(self.view.selectionModel())
        self.icons.setResizeMode(QListView.Adjust)
        self.icons.setMovement(QListView.Static)
        self.icons.setWordWrap(True)
        self.icons.setUniformItemSizes(True)
        self.icons.setSpacing(6)
        self.icons.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.icons.setSelectionMode(self.view.selectionMode())
        self.icons.setDragEnabled(_features.on("features/dialog_drag_out"))
        self.icons.setDragDropMode(QAbstractItemView.DragOnly)
        self.icons.doubleClicked.connect(self._activated)
        self.icons.setContextMenuPolicy(Qt.CustomContextMenu)
        self.icons.customContextMenuRequested.connect(
            lambda pos: self._view_menu(self.icons, pos))
        self.icons.installEventFilter(self)

        self.results = QTreeWidget()
        self.results.setObjectName("FileView")
        self.results.setHeaderLabels(["Name", "Folder"])
        self.results.setRootIsDecorated(False)
        self.results.header().resizeSection(0, 260)
        self.results.setSelectionMode(QAbstractItemView.ExtendedSelection if self.req.multiple
                                      else QAbstractItemView.SingleSelection)
        self.results.itemDoubleClicked.connect(self._result_activated)
        self.results.installEventFilter(self)
        self.results.itemSelectionChanged.connect(self._selection_changed)

        # the same results as icons / a list, when the folder is shown that way
        from caracal.explorer import iconfit, resultview
        self._searched = False          # the results are a search's (not Recent or a tag)
        self._picked = {}               # folder -> file selected when it was left
        self._icon_size = 0
        self._zoom_angle = 0
        self.result_thumbs = resultview.ThumbLoader(self.settings, self)
        self.result_thumbs.no_thumb = self._online_file
        self.result_icons = _DragOutList()
        self.result_icons.setObjectName("FileView")
        self.result_icons.setModel(self.results.model())
        self.result_thumbs.repaint.connect(lambda: self.result_icons.viewport().update())
        self.result_icons.setItemDelegate(
            resultview.ResultDelegate(self.result_icons, self.result_thumbs))
        self.result_icons.setSelectionModel(self.results.selectionModel())
        self.result_icons.setResizeMode(QListView.Adjust)
        self.result_icons.setWordWrap(True)
        self.result_icons.setUniformItemSizes(True)
        self.result_icons.setSpacing(6)
        self.result_icons.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_icons.setSelectionMode(self.results.selectionMode())
        self.result_icons.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.result_icons.doubleClicked.connect(
            lambda i: self._result_activated(self.results.itemFromIndex(i.siblingAtColumn(0)), 0))
        self.result_icons.installEventFilter(self)
        self.icon_fit = iconfit.IconFit(self.icons, self.settings, self.model.set_thumb_size)
        self.result_fit = iconfit.IconFit(self.result_icons, self.settings,
                                          self.result_thumbs.set_thumb_size)
        for v_ in (self.view, self.icons, self.results, self.result_icons):
            v_.viewport().installEventFilter(self)

        self.content = QStackedWidget()
        self.content.addWidget(self.view)
        self.content.addWidget(self.icons)
        self.content.addWidget(self.results)
        self.content.addWidget(self.result_icons)
        self.split.addWidget(self.content)
        from caracal.explorer.widgets import PreviewPane
        self.preview = PreviewPane()
        self.preview.video_modes = self.model.video_modes
        self.split.addWidget(self.preview)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([220, 700, 280])
        sizes = self.settings.value("filechooser/split")
        if sizes:
            try:
                sizes = [int(x) for x in sizes]
                if len(sizes) == 2:             # saved before the dialog had a preview pane
                    sizes.append(280)
                if any(sizes):
                    self.split.setSizes(sizes[:3])
            except (TypeError, ValueError):
                pass
        from caracal import features
        on = self._xbool_fc("preview", True) and features.on("features/dialog_preview_on")
        self.preview_btn.setVisible(features.on("features/dialog_preview_on"))
        self.preview.setVisible(on)
        self.preview_btn.blockSignals(True)
        self.preview_btn.setChecked(on)
        self.preview_btn.blockSignals(False)
        from caracal.explorer import pressfx
        for w, row in ((self.nav, True), (self.view, True), (self.results, True), (self.icons, False)):
            pressfx.install(w, full_row=row)
        from caracal.explorer import viewprefs
        self.set_view(viewprefs.default_view(self.settings),
                      save=False)
        v.addWidget(self.split, 1)

        bottom = QWidget()
        bottom.setObjectName("ChooserBottom")
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(10, 8, 10, 10)
        row = QHBoxLayout()
        label = {SAVE: "File name:", SAVE_FILES: "Folder:"}.get(
            self.req.mode, "Folder:" if self.req.directory else "File name:")
        row.addWidget(QLabel(label))
        self.name_edit = QLineEdit()
        self.name_edit.textChanged.connect(self._update_accept)
        self.name_edit.returnPressed.connect(self.try_accept)
        row.addWidget(self.name_edit, 1)
        self.filter_box = QComboBox()
        self.filter_box.setMinimumWidth(160)
        for name, rules in self.req.filters:
            self.filter_box.addItem(filter_label(name, rules))
        if not self.req.filters:
            self.filter_box.addItem("All files")
            self.filter_box.setEnabled(False)
        if self.req.current_filter in self.req.filters:
            self.filter_box.setCurrentIndex(self.req.filters.index(self.req.current_filter))
        self.filter_box.currentIndexChanged.connect(self._filter_changed)
        self.filter_box.setVisible(not self.req.directory and self.req.mode != SAVE_FILES)
        row.addWidget(self.filter_box)
        bv.addLayout(row)

        self.choice_widgets = {}
        if self.req.choices:
            crow = QHBoxLayout()
            for cid, label, opts, default in self.req.choices:
                if not opts:
                    w = QCheckBox(label)
                    w.setChecked(default == "true")
                    crow.addWidget(w)
                else:
                    crow.addWidget(QLabel(label))
                    w = QComboBox()
                    for oid, olabel in opts:
                        w.addItem(olabel, oid)
                    i = w.findData(default)
                    if i >= 0:
                        w.setCurrentIndex(i)
                    crow.addWidget(w)
                self.choice_widgets[cid] = w
            crow.addStretch(1)
            bv.addLayout(crow)

        brow = QHBoxLayout()
        self.status = QLabel()
        self.status.setStyleSheet("color: palette(placeholder-text);")
        brow.addWidget(self.status, 1)
        self.buttons = QDialogButtonBox()
        self.accept_btn = self.buttons.addButton(self.req.accept_label,
                                                 QDialogButtonBox.AcceptRole)
        self.buttons.addButton(QDialogButtonBox.Cancel)
        self.accept_btn.setDefault(True)
        self.buttons.accepted.connect(self.try_accept)
        self.buttons.rejected.connect(self.reject)
        brow.addWidget(self.buttons)
        bv.addLayout(brow)
        v.addWidget(bottom)

        from PySide6.QtGui import QKeySequence, QShortcut
        for seq, fn in (("Alt+Left", self.back), ("Alt+Right", self.forward),
                        ("Alt+Up", self.up), ("Backspace", self._backspace),
                        ("Ctrl+H", self.hidden_box.toggle), ("Ctrl+L", self.address.start_edit),
                        ("Ctrl+F", self.search.setFocus), ("F5", self.refresh),
                        ("Alt+P", self.preview_btn.toggle)):
            QShortcut(QKeySequence(seq), self, fn)

    def _apply_theme(self):
        from caracal.explorer import theme
        from caracal.dialogs import setting
        try:
            from caracal.theme import apply_theme
            apply_theme(setting(self.settings, "theme"))
        except Exception:
            pass
        t = theme.get()
        self.setPalette(t.palette())
        self.setStyleSheet(t.stylesheet())
        self.setFont(t.font(self.font()))

    def _load_places(self):
        from caracal.explorer.navpane import LABEL_DEFAULTS
        self.nav.style = str(self.settings.value("explorer/layout", "win10") or "win10")
        self.nav.labels = {k: str(self.settings.value("explorer/label_" + k, "") or "")
                           for k in LABEL_DEFAULTS}
        try:
            import json
            self.nav.hidden = set(json.loads(self.settings.value("explorer/nav_hidden", "[]")
                                             or "[]"))
        except ValueError:
            self.nav.hidden = set()
        self.nav.hidden.add("trash")
        from caracal.explorer import pins, savedsearch
        self.nav.pinned = pins.load(self.settings)
        self.nav.saved_searches = savedsearch.load(self.settings)
        try:
            from caracal.explorer import tags
            if self.settings.value("explorer/tags", True) not in (False, "false"):
                table = tags.colors(self.settings)
                self.nav.tags = [(n, table.get(n.lower())) for n in tags.in_use(self.settings)]
        except Exception:
            self.nav.tags = []
        try:
            from caracal.model import load_drives, refresh_states
            drives = load_drives()
            refresh_states(drives)
            self.nav.drives = drives
        except Exception:
            self.nav.drives = []
        try:
            locs = user_mounts.load_locations()
            user_mounts.refresh_states(locs)
            self.nav.locations = locs
        except Exception:
            self.nav.locations = []
        self.nav.rebuild()
        self._drop_add_item()
        self.address.refresh_names()

    def _drop_add_item(self):
        """No "Add network location…" in a file dialog."""
        m = self.nav.model_

        def walk(parent):
            for r in reversed(range(m.rowCount(parent))):
                idx = m.index(r, 0, parent)
                if idx.data(Qt.UserRole) == "net:add":
                    m.removeRow(r, parent)
                else:
                    walk(idx)
        walk(m.index(-1, -1))

    def _start_folder(self):
        r = self.req
        for cand in (os.path.dirname(r.current_file) if r.current_file else "", r.current_folder,
                     self.settings.value("filechooser/last/" + (r.app_id or "_"), ""),
                     self.settings.value("filechooser/last/_", "")):
            if cand and fsinfo.call(os.path.isdir, cand, default=False, timeout=1.0):
                return cand
        return os.path.expanduser("~")

    # -- navigation ----------------------------------------------------------------------

    def show_recent(self):
        """Recent files as a list (like search results), filtered by the dialog's types."""
        from caracal.explorer import recent, theme
        self.search_gen += 1
        self.results.clear()
        self._searched = False
        self.content.setCurrentWidget(self.results)
        if self.req.directory or self.req.mode == SAVE_FILES:
            self.status.setText("Recent files: this dialog picks folders.")
            return
        globs = getattr(self, "_glob_cache", None)
        n = 0
        for p, _ts in recent.files(self.settings, 200, fsinfo.isfile):
            if not name_matches(os.path.basename(p), globs):
                continue
            it = QTreeWidgetItem([os.path.basename(p), os.path.dirname(p)])
            it.setIcon(0, theme.file_info_icon(p))
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(0, p)
            self.results.addTopLevelItem(it)
            n += 1
        self.status.setText("%d recent file%s" % (n, "" if n == 1 else "s"))

    def show_tagged(self, name):
        """Items tagged name, as a list (like search results), filtered by the dialog's types."""
        from caracal.explorer import tags, theme
        self.search_gen += 1
        self.results.clear()
        self._searched = False
        self.content.setCurrentWidget(self.results)
        globs = getattr(self, "_glob_cache", None)
        want_dirs = self.req.directory or self.req.mode == SAVE_FILES
        n = 0
        for p in sorted(tags.tagged(self.settings, name), key=lambda p: os.path.basename(p).lower()):
            is_dir = fsinfo.isdir(p)
            if want_dirs and not is_dir or not is_dir and not name_matches(os.path.basename(p), globs):
                continue
            it = QTreeWidgetItem([os.path.basename(p), os.path.dirname(p)])
            it.setIcon(0, theme.get().icon("folder") if is_dir else theme.file_info_icon(p))
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(0, p)
            self.results.addTopLevelItem(it)
            n += 1
        self.status.setText("%d item%s tagged “%s”" % (n, "" if n == 1 else "s", name))

    def _nav_clicked(self, loc):
        if loc == "caracal:recent":
            self.show_recent()
            return
        if loc.startswith("caracal:tag:"):
            self.show_tagged(loc[len("caracal:tag:"):])
            return
        if loc == "caracal:tags":
            idx = self.nav.currentIndex()
            self.nav.setExpanded(idx, not self.nav.isExpanded(idx))
            return
        if loc.startswith("search:"):
            from caracal.explorer import savedsearch
            ss = savedsearch.find(self.settings, loc)
            if ss is not None:
                self.go(ss.get("folder") or os.path.expanduser("~"))
                self.search.setText(ss["query"])
                self.run_search()
            return
        if loc == "caracal:home":
            self.go(os.path.expanduser("~"))
        elif loc.startswith("net:sys:"):
            d = next((d for d in self.nav.drives if d.id == loc[8:]), None)
            if d is not None:
                self._open_drive(d)
        elif loc.startswith("net:user:"):
            l_ = next((x for x in self.nav.locations if x.id == loc[9:]), None)
            if l_ is not None:
                self._open_location(l_)
        elif loc.startswith("device:"):
            from caracal.explorer import places
            self.status.setText("Mounting %s…" % loc[7:])
            run_async(self, lambda: places.mount_device(loc[7:]),
                      lambda mp, err: self.go(mp) if mp and not err else
                      self.status.setText("Couldn't open the drive: %s" % (err or "unknown")))
        elif loc.startswith("/"):
            self.go(loc)

    def _open_drive(self, d):
        if d.state in ("connected", "ready") or fsinfo.is_mounted(d.mount_point):
            self.go(d.mount_point)
            return
        self.status.setText("Connecting %s…" % d.name)
        from caracal import cli
        run_async(self, lambda: cli._helper("connect", {"id": d.id}),
                  lambda res, err: self.go(d.mount_point) if res and res[0] else
                  self.status.setText("Couldn't connect %s. %s" % (
                      d.name, (res[1] if res else err) or "")))

    def _open_location(self, l_):
        if l_.state == "connected":
            self.go(l_.mount_point)
            return
        from caracal import user_mounts
        self.status.setText("Connecting %s…" % l_.name)

        def wait():
            user_mounts.connect(l_)
            for _ in range(60):
                if fsinfo.is_mounted(l_.mount_point):
                    return True
                time.sleep(0.5)
            return False
        run_async(self, wait, lambda ok, err: self.go(l_.mount_point) if ok else
                  self.status.setText("Couldn't connect %s. %s" % (l_.name, err or "")))

    def go(self, path, record=True):
        if not path:
            return
        path = os.path.abspath(os.path.expanduser(path))
        kind = fsinfo.call(lambda p: "file" if os.path.isfile(p) else
                           "dir" if os.path.isdir(p) else "missing", path, default="slow",
                           timeout=1.0, mark_dead=False)
        if kind == "missing":
            self.status.setText("Can't find “%s”." % path)
            return
        if kind == "file":
            self.go(os.path.dirname(path))
            if self.req.mode == SAVE:
                self.name_edit.setText(os.path.basename(path))
            else:
                self._pending_select = path
            return
        self.end_search(clear=True)
        if self.folder and self.model.root == self.folder:
            self._picked[self.folder] = next(iter(self._selected_paths()), "") or \
                self.model.filePath(self.view.selectionModel().currentIndex())
        if not record:                  # Back / Forward: return to what was selected there
            self._pending_select = self._picked.get(path) or None
        if record:
            del self.history[self.hpos + 1:]
            if not self.history or self.history[-1] != path:
                self.history.append(path)
            self.hpos = len(self.history) - 1
        self.folder = path
        self.address.set_location(path)
        from caracal.explorer import viewprefs
        want = viewprefs.view_for(self.settings, path)
        size = viewprefs.icon_size_for(self.settings, path)
        if (want, size) != (getattr(self, "view_mode", None), getattr(self, "_icon_size", 0)):
            self.set_view(want, save=False, regroup=False, icon_size=size)
        self._apply_folder_prefs(path)
        self.model.setRootPath(path)
        self.back_btn.setEnabled(self.hpos > 0)
        self.fwd_btn.setEnabled(self.hpos < len(self.history) - 1)
        self.up_btn.setEnabled(path != "/")
        self.search.setPlaceholderText("Search %s" % (os.path.basename(path) or path))
        if not self.nav.reveal(path):
            self.nav.select_location(path)
        self.status.setText("")
        self._update_accept()

    def back(self):
        if self.hpos > 0:
            self.hpos -= 1
            self.go(self.history[self.hpos], record=False)

    def forward(self):
        if self.hpos < len(self.history) - 1:
            self.hpos += 1
            self.go(self.history[self.hpos], record=False)

    def up(self):
        if self.folder and self.folder != "/":
            child = self.folder
            self.go(os.path.dirname(self.folder.rstrip("/")) or "/")
            self._pending_select = child

    def _backspace(self):
        if not (self.name_edit.hasFocus() or self.search.hasFocus() or
                self.address.edit.hasFocus()):
            self.up()

    def refresh(self):
        self.model.reload()

    def _loaded(self, _path):
        if self.model.error:
            self.status.setText(self.model.error)
        pending = getattr(self, "_pending_select", None)
        self._pending_select = None
        if pending:
            idx = self.model.index_for_path(pending)
            if idx.isValid():
                self.view.selectionModel().select(
                    idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
                self.view.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                self.current_view().scrollTo(idx)

    # -- filtering -----------------------------------------------------------------------

    def _globs(self):
        i = self.filter_box.currentIndex()
        if not self.req.filters or not (0 <= i < len(self.req.filters)):
            return None
        return filter_globs(self.req.filters[i][1])

    def _entry_visible(self, e):
        if e.is_dir:
            return True
        if self.req.directory or self.req.mode == SAVE_FILES:
            return False
        return name_matches(e.name, getattr(self, "_glob_cache", None))

    def _filter_changed(self, _i=None):
        self._glob_cache = self._globs()
        self.model._rebuild()
        if self.req.mode == SAVE:
            name = self.name_edit.text()
            globs = self._glob_cache
            stem, ext = os.path.splitext(name)
            if globs and ext and not name_matches(name, globs):
                new = ensure_extension(stem, globs)
                if new != stem:
                    self.name_edit.setText(new)

    def _toggle_hidden(self, on):
        self.settings.setValue("explorer/show_hidden", on)     # same switch as Explorer
        self.model.set_show_hidden(on)

    # -- view (shared with Explorer: layout, per-folder sort and grouping, columns) -------

    def _xbool(self, key, default):
        v = self.settings.value("explorer/" + key, default)
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")

    def current_view_for_mode(self):
        return self.view if getattr(self, "view_mode", "details") == "details" else self.icons

    def _match_results(self):
        from caracal.explorer import resultview
        return resultview.match_view(self.settings)

    def _online_file(self, path):
        """On a files-on-demand drive: a thumbnail would download the file."""
        return any(l_.mount_point and l_.kind in user_mounts.RCLONE_KINDS and
                   l_.spec.get("vfs_full", True) and pth.under(path, l_.mount_point)
                   for l_ in getattr(self.nav, "locations", []))

    def _in_results(self):
        return self.content.currentWidget() in (self.results, self.result_icons)

    def _results_widget(self):
        """Search results look like the folder (Preferences → Search)."""
        from caracal.explorer import resultview
        icons = getattr(self, "view_mode", "details") != "details" and \
            resultview.match_view(self.settings)
        return self.result_icons if icons else self.results

    def _zoom(self, step):
        from caracal.explorer import iconfit
        from caracal.explorer.window import VIEW_MODES, ExplorerWindow
        fitter = self.result_fit if self._in_results() else self.icon_fit
        steps = ExplorerWindow.ZOOM_STEPS
        cur = self.view_mode if self.view_mode in steps else "details"
        if fitter.active and VIEW_MODES[cur][1] > 24:
            size = fitter.zoom(step)
            if not size:
                self.set_view("small")
            elif size != fitter.nominal:
                self.set_view(iconfit.mode_for(size), icon_size=size)
            return
        i = max(0, min(len(steps) - 1, steps.index(cur) + step))
        if steps[i] != cur:
            self.set_view(steps[i])

    def current_view(self):
        if self._in_results():
            return self.content.currentWidget()
        return self.icons if self.content.currentWidget() is self.icons else self.view

    def set_view(self, mode, save=True, regroup=True, icon_size=0):
        from caracal.explorer import iconfit, viewprefs
        from caracal.explorer.window import VIEW_MODES
        if mode not in VIEW_MODES:
            mode = "details"
        icon_size = icon_size if VIEW_MODES[mode][1] > 24 else 0
        was_icons = VIEW_MODES[getattr(self, "view_mode", "details")][1] > 24
        self.view_mode, self._icon_size = mode, icon_size
        if save:
            viewprefs.save_view(self.settings, getattr(self, "folder", None), mode, icon_size)
        size = VIEW_MODES[mode][1]
        if size <= 24:
            self.model.thumb_size = self.result_thumbs.thumb_size = 0
        if not (was_icons and size > 24):        # zooming keeps the thumbnails on screen
            self.model.clear_thumbs()
            self.result_thumbs.clear_thumbs()
        if mode != "details":
            for view, fitter in ((self.icons, self.icon_fit),
                                 (self.result_icons, self.result_fit)):
                iconfit.list_mode(view, mode, size)
                fitter.set_size((icon_size or size) if size > 24 else 0)
        group = self._group_for(self.folder) if mode == "details" else "none"
        if not regroup:
            pass        # entering a folder: _apply_folder_prefs sets grouping for it
        elif group != self.model.group_by and self.model.root:
            self.model.set_group_by(group)
        else:
            self.model.group_by = group
        if self._in_results():
            if self._searched:
                self.content.setCurrentWidget(self._results_widget())
        else:
            self.content.setCurrentWidget(self.view if mode == "details" else self.icons)

    def _group_for(self, folder):
        from caracal.explorer import viewprefs
        return viewprefs.get(self.settings, folder, "group", "none") if folder else "none"

    def _apply_folder_prefs(self, folder):
        from caracal.explorer import viewprefs
        col, order = viewprefs.sort(self.settings, folder)
        hdr = self.view.header()
        hdr.blockSignals(True)
        hdr.setSortIndicator(col, order)
        hdr.blockSignals(False)
        self.model.sort_col, self.model.sort_order = col, order
        self.model.group_by = self._group_for(folder) if \
            getattr(self, "view_mode", "details") == "details" else "none"

    def _sort_changed(self, col, order):
        from caracal.explorer import viewprefs
        viewprefs.save(self.settings, self.folder, "sort", [col, int(order.value)])

    def set_group(self, key):
        from caracal.explorer import viewprefs
        viewprefs.save(self.settings, self.folder, "group", key)
        if self.view_mode != "details" and key != "none":
            self.set_view("details")
        self.model.set_group_by(key)

    def _after_reset(self):
        if self.model.grouped():
            for r in range(len(self.model.groups)):
                self.view.setFirstColumnSpanned(r, self.view.rootIndex(), True)
                self.view.setExpanded(self.model.index(r, 0), True)

    def _fill_view_menu(self):
        from caracal.explorer.columns import COLUMNS, index_of
        from caracal.explorer.window import VIEW_MODES
        m = self.view_menu
        m.clear()
        for key in ("xl", "large", "medium", "small", "list", "details"):
            a = m.addAction(VIEW_MODES[key][0], lambda k=key: self.set_view(k))
            a.setCheckable(True)
            a.setChecked(self.view_mode == key)
        m.addSeparator()
        hdr = self.view.header()
        sort = m.addMenu("Sort by")
        g = m.addMenu("Group by")
        shown = [i for i in range(len(COLUMNS)) if not hdr.isSectionHidden(i)]
        cur_group = index_of(self.model.group_by) if self.model.group_by != "none" else -1
        a = g.addAction("(None)", lambda: self.set_group("none"))
        a.setCheckable(True)
        a.setChecked(cur_group == -1)
        for c in shown:
            a = sort.addAction(COLUMNS[c].title, lambda c=c: hdr.setSortIndicator(
                c, hdr.sortIndicatorOrder()))
            a.setCheckable(True)
            a.setChecked(hdr.sortIndicatorSection() == c)
            a = g.addAction(COLUMNS[c].title, lambda c=c: self.set_group(COLUMNS[c].key))
            a.setCheckable(True)
            a.setChecked(cur_group == c)
        sort.addSeparator()
        for label, order in (("Ascending", Qt.AscendingOrder), ("Descending", Qt.DescendingOrder)):
            a = sort.addAction(label, lambda o=order: hdr.setSortIndicator(
                hdr.sortIndicatorSection(), o))
            a.setCheckable(True)
            a.setChecked(hdr.sortIndicatorOrder() == order)
        m.addSeparator()
        a = m.addAction("File name extensions", self._toggle_ext)
        a.setCheckable(True)
        a.setChecked(not self.model.hide_ext)
        a = m.addAction("Hidden items", self.hidden_box.toggle)
        a.setCheckable(True)
        a.setChecked(self.hidden_box.isChecked())

    def _toggle_ext(self):
        show = self.model.hide_ext
        self.settings.setValue("explorer/show_ext", show)
        self.model.hide_ext = not show
        self.model._rebuild()

    # -- Enter in the file list, right-click menus, pins ---------------------------------

    def eventFilter(self, obj, e):
        # Enter on a folder opens it, like Explorer and Windows' dialogs; it only picks the
        # folder from the name box or the button. Enter on files still accepts.
        from PySide6.QtCore import QEvent
        from caracal import features
        if e.type() == QEvent.Wheel and e.modifiers() & Qt.ControlModifier and \
                features.on("features/ctrl_wheel_zoom") and \
                obj is self.current_view().viewport():
            turn = e.angleDelta().y()
            if turn * self._zoom_angle < 0:
                self._zoom_angle = 0
            self._zoom_angle += turn
            if abs(self._zoom_angle) >= 120:
                step = 1 if self._zoom_angle > 0 else -1
                self._zoom_angle = 0
                if self.current_view() is not self.results or \
                        self._searched and self._match_results():
                    self._zoom(step)
            return True
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Space and not e.modifiers() and \
                obj in (self.view, self.icons, self.results, self.result_icons) and \
                features.on("features/dialog_quick_look"):
            if getattr(self, "_quick", None) is not None and self._quick.isVisible():
                self._quick.close()
                return True
            paths = self._selected_paths()
            if len(paths) == 1:
                from caracal.explorer.quicklook import QuickLook, step_view
                if getattr(self, "_quick", None) is None:
                    self._quick = QuickLook(self, lambda n, wrap=False: step_view(
                        self.current_view(), n, self._selected_paths, wrap=wrap),
                        self.model.video_modes)
                self._quick.show_path(paths[0])
                return True
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Return, Qt.Key_Enter) and \
                not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier) and \
                obj in (self.view, self.icons, self.results, self.result_icons) and \
                features.on("features/dialog_enter_opens"):
            paths = self._selected_paths()
            if len(paths) == 1 and fsinfo.isdir(paths[0]):
                self.go(paths[0])
                (self.icons if self.view_mode_is_icons() else self.view).setFocus()
                return True
        return super().eventFilter(obj, e)

    def _xbool_fc(self, key, default):
        v = self.settings.value("filechooser/" + key, default)
        return v in (True, "true", "1", 1) if not isinstance(v, bool) else v

    def _toggle_preview(self, on):
        self.preview.setVisible(on)
        self.settings.setValue("filechooser/preview", bool(on))
        if on:
            sizes = self.split.sizes()
            if len(sizes) == 3 and sizes[2] < 120:
                self.split.setSizes([sizes[0], max(200, sizes[1] - 280), 280])
        self._update_preview()

    def _update_preview(self):
        if self.preview.isVisible():
            self.preview.show_paths(self._selected_paths()[:50])

    def view_mode_is_icons(self):
        return self.content.currentWidget() is self.icons

    def _set_pins(self, order):
        from caracal.explorer import pins
        self.nav.pinned = pins.save(self.settings, order)
        self.nav.rebuild()
        self._drop_add_item()
        self.address.refresh_names()
        if self.folder and not self.nav.reveal(self.folder):
            self.nav.select_location(self.folder)

    def _pin_actions(self, m, path):
        from caracal.explorer import theme
        if path in self.nav.pinned:
            m.addAction(theme.get().icon("pin"), "Unpin from Quick access",
                        lambda: self._set_pins([p for p in self.nav.pinned if p != path]))
        else:
            m.addAction(theme.get().icon("pin"), "Pin to Quick access",
                        lambda: self._set_pins(self.nav.pinned + [path]))

    def _nav_menu(self, loc, pos):
        if not loc.startswith("/"):
            return
        from PySide6.QtWidgets import QMenu
        from caracal.explorer import theme
        m = QMenu(self)
        m.addAction(theme.get().icon("open"), "Open", lambda: self.go(loc))
        self._pin_actions(m, loc)
        m.exec(pos)

    def _view_menu(self, view, pos):
        from PySide6.QtWidgets import QMenu
        from caracal.explorer import theme
        idx = view.indexAt(pos)
        path = self.model.filePath(idx) if idx.isValid() and not self.model.is_group(idx) else ""
        m = QMenu(self)
        if path and fsinfo.isdir(path):
            m.addAction(theme.get().icon("open"), "Open", lambda: self.go(path))
            self._pin_actions(m, path)
        elif path:
            return
        elif self.folder:
            self._pin_actions(m, self.folder)
            m.addAction(theme.get().icon("new-folder"), "New folder", self.new_folder)
        m.exec(view.viewport().mapToGlobal(pos))

    # -- selection -----------------------------------------------------------------------

    def _selected_paths(self):
        if self._in_results():
            return [it.data(0, Qt.UserRole) for it in self.results.selectedItems()]
        rows = [i for i in self.view.selectionModel().selectedIndexes() if i.column() == 0]
        return [self.model.filePath(i) for i in rows if self.model.filePath(i)]

    def _selection_changed(self, *_a):
        paths = self._selected_paths()
        self._update_preview()
        if self.req.mode == OPEN:
            files = [p for p in paths if self.req.directory or not fsinfo.isdir(p)]
            if files:
                text = " ".join('"%s"' % os.path.basename(p) for p in files) \
                    if len(files) > 1 else os.path.basename(files[0])
                self.name_edit.blockSignals(True)
                self.name_edit.setText(text)
                self.name_edit.blockSignals(False)
        elif self.req.mode == SAVE and len(paths) == 1 and not fsinfo.isdir(paths[0]):
            self.name_edit.setText(os.path.basename(paths[0]))
        self._update_accept()

    def _select_stem(self):
        name = self.name_edit.text()
        stem = os.path.splitext(name)[0] if not name.startswith(".") else name
        self.name_edit.setFocus()
        self.name_edit.setSelection(0, len(stem))

    def _update_accept(self, *_a):
        if not hasattr(self, "accept_btn"):
            return
        if self.req.mode == OPEN and not self.req.directory:
            ok = bool(self.name_edit.text().strip() or self._selected_paths())
        elif self.req.mode == SAVE:
            ok = bool(self.name_edit.text().strip())
        else:
            ok = bool(self.folder)
        self.accept_btn.setEnabled(ok)
        if self.req.mode == SAVE_FILES or self.req.directory:
            self.name_edit.blockSignals(True)
            sel = [p for p in self._selected_paths() if fsinfo.isdir(p)]
            self.name_edit.setText(sel[0] if len(sel) == 1 and self.req.directory else self.folder)
            self.name_edit.blockSignals(False)

    def _activated(self, index):
        if self.model.is_group(index):
            g = index.siblingAtColumn(0)
            self.view.setExpanded(g, not self.view.isExpanded(g))
            return
        path = self.model.filePath(index)
        if not path:
            return
        if fsinfo.isdir(path):
            self.go(path)
        elif self.req.mode != SAVE_FILES:
            self.try_accept()

    def _result_activated(self, item, _col):
        path = item.data(0, Qt.UserRole)
        if fsinfo.isdir(path):
            self.go(path)
        elif self.req.mode == SAVE:
            self.go(os.path.dirname(path))
            self.name_edit.setText(os.path.basename(path))
        else:
            self.try_accept()

    # -- search --------------------------------------------------------------------------

    def run_search(self):
        text = self.search.text().strip()
        if not text or not self.folder:
            self.end_search()
            return
        self.search_gen += 1
        gen, root = self.search_gen, self.folder
        self.results.clear()
        self._searched = True
        self.content.setCurrentWidget(self._results_widget())
        self.status.setText("Searching…")
        dirs_only = self.req.directory or self.req.mode == SAVE_FILES
        globs = getattr(self, "_glob_cache", None)
        started = time.monotonic()

        def work():
            hits, source = _search_index(text, root)
            if hits is None:
                hits, source = _search_walk(text, root, lambda: gen != self.search_gen), "folder"
            return [(p, d) for p, d in hits
                    if (d or (not dirs_only and name_matches(os.path.basename(p), globs)))], source

        def done(res, err):
            if gen != self.search_gen:
                return
            if err or res is None:
                self.status.setText("Search failed: %s" % err)
                return
            hits, source = res
            from caracal.explorer import theme
            from caracal.explorer.resultview import INFO_ROLE
            for p, is_dir in hits[:SEARCH_LIMIT]:
                it = QTreeWidgetItem([os.path.basename(p), os.path.dirname(p)])
                it.setIcon(0, theme.get().icon("folder") if is_dir else
                           theme.file_info_icon(p))
                it.setData(0, Qt.UserRole, p)
                it.setData(0, INFO_ROLE, (bool(is_dir), 0, None))
                it.setToolTip(0, p)
                self.results.addTopLevelItem(it)
            secs = time.monotonic() - started
            self.status.setText("%d result%s%s · %s · %.1f s" % (
                min(len(hits), SEARCH_LIMIT), "" if len(hits) == 1 else "s",
                "+" if len(hits) > SEARCH_LIMIT else "",
                "from the search index" if source == "index" else "searched the folder", secs))
        run_async(self, work, done)

    def end_search(self, clear=False):
        self.search_gen += 1
        if clear:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        if self._in_results():
            self.content.setCurrentWidget(self.current_view_for_mode())
            self.status.setText("")

    # -- actions -------------------------------------------------------------------------

    def new_folder(self):
        if not self.folder:
            return
        name, ok = QInputDialog.getText(self, "New folder", "Name:", text="New folder")
        name = (name or "").strip()
        if not ok or not name:
            return
        path = os.path.join(self.folder, name)
        try:
            os.mkdir(path)
        except OSError as exc:
            QMessageBox.warning(self, "New folder", "Couldn't create the folder: %s" %
                                exc.strerror)
            return
        self._pending_select = path
        self.model.reload()

    def try_accept(self):
        r = self.req
        if r.mode == OPEN:
            paths = self._open_paths()
            if paths is None:
                return
        elif r.mode == SAVE:
            paths = self._save_path()
            if paths is None:
                return
        else:
            paths = self._save_files_paths()
            if paths is None:
                return
        r.paths = paths
        for cid, w in self.choice_widgets.items():
            r.chosen[cid] = ("true" if w.isChecked() else "false") if isinstance(w, QCheckBox) \
                else (w.currentData() or "")
        i = self.filter_box.currentIndex()
        if r.filters and 0 <= i < len(r.filters):
            r.chosen_filter = r.filters[i]
        self._remember()
        self.accept()

    def _open_paths(self):
        typed = self.name_edit.text().strip()
        sel = self._selected_paths()
        if self.req.directory:
            dirs = [p for p in sel if fsinfo.isdir(p)]
            if typed and typed not in (self.folder,) and not dirs:
                target = typed if os.path.isabs(typed) else os.path.join(self.folder, typed)
                if fsinfo.isdir(target):
                    return [target]
            return dirs[:None if self.req.multiple else 1] or [self.folder]
        files = [p for p in sel if not fsinfo.isdir(p)]
        shown = " ".join('"%s"' % os.path.basename(p) for p in files) if len(files) > 1 else \
            (os.path.basename(files[0]) if files else "")
        if files and typed == shown:
            return files
        if not typed:
            return None
        target = os.path.expanduser(typed)
        if not os.path.isabs(target):
            target = os.path.join(self.folder, target)
        if fsinfo.isdir(target):
            self.go(target)
            self.name_edit.clear()
            return None
        if fsinfo.call(os.path.isfile, target, default=False, timeout=2.0):
            return [target]
        if any(c in typed for c in "*?["):
            # typed a pattern: use it as a temporary filter, like Windows
            self._glob_cache = [typed]
            self.model._rebuild()
            return None
        QMessageBox.warning(self, self.req.title, "“%s” wasn't found." % typed)
        return None

    def _save_path(self):
        typed = os.path.expanduser(self.name_edit.text().strip())
        if not typed:
            return None
        target = typed if os.path.isabs(typed) else os.path.join(self.folder, typed)
        if fsinfo.isdir(target):
            self.go(target)
            self.name_edit.setText(self.req.current_name if not typed.endswith("/") else "")
            return None
        folder = os.path.dirname(target)
        if not fsinfo.isdir(folder):
            QMessageBox.warning(self, self.req.title, "The folder “%s” doesn't exist." % folder)
            return None
        target = os.path.join(folder, ensure_extension(os.path.basename(target),
                                                       getattr(self, "_glob_cache", None)))
        if fsinfo.call(os.path.lexists, target, default=False, timeout=2.0):
            ans = QMessageBox.question(
                self, "Confirm Save As",
                "%s already exists.\nDo you want to replace it?" % os.path.basename(target),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return None
        if not self._write_ok(folder, target):
            return None
        return [target]

    def _save_files_paths(self):
        sel = [p for p in self._selected_paths() if fsinfo.isdir(p)]
        folder = sel[0] if len(sel) == 1 else self.folder
        if not folder:
            return None
        names = [os.path.basename(f) or f for f in self.req.files]
        clash = [n for n in names if os.path.lexists(os.path.join(folder, n))]
        if clash:
            ans = QMessageBox.question(
                self, "Confirm Save", "%d file%s already exist%s in %s:\n%s\n\nReplace %s?" % (
                    len(clash), "" if len(clash) == 1 else "s", "s" if len(clash) == 1 else "",
                    folder, "\n".join(clash[:8]) + ("\n…" if len(clash) > 8 else ""),
                    "it" if len(clash) == 1 else "them"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return None
        if not self._write_ok(folder, os.path.join(folder, names[0]) if names else None):
            return None
        return [os.path.join(folder, n) for n in names] if names else [folder]

    def _write_ok(self, folder, target):
        """Check the file can be saved there; if not, say why and offer Save anyway (the
        check can be wrong on some shares: the app's own save then reports the error)."""
        problem = write_problem(folder, target)
        if not problem:
            return True
        box = QMessageBox(QMessageBox.Warning, self.req.title,
                          "Caracal couldn't create a file in “%s”.\n\nThe system said: %s.%s\n\n"
                          "Choose another folder, or save anyway." % (
                              folder, problem, why_read_only(folder) if "ead-only" in problem
                              else ""),
                          parent=self)
        anyway = box.addButton("Save anyway", QMessageBox.AcceptRole)
        box.addButton("Choose another folder", QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is anyway

    def _remember(self):
        folder = os.path.dirname(self.req.paths[0]) if self.req.paths and (
            self.req.mode != OPEN or not self.req.directory) else self.folder
        if folder:
            self.settings.setValue("filechooser/last/" + (self.req.app_id or "_"), folder)
            self.settings.setValue("filechooser/last/_", folder)

    def done(self, code):
        self.search_gen += 1
        self.settings.setValue("filechooser/geometry", self.saveGeometry())
        self.settings.setValue("filechooser/split", self.split.sizes())
        self.settings.setValue("explorer/columns2", self.view.header().saveState())
        super().done(code)

    def showEvent(self, e):
        super().showEvent(e)
        if self.req.mode == OPEN and not self.req.directory:
            self.current_view().setFocus()


def _search_index(text, root):
    """Names under root from Caracal's search index, or None if root isn't indexed."""
    try:
        from caracal import indexdb
        conn = indexdb.connect(readonly=True)
    except Exception:
        return None, ""
    if conn is None:
        return None, ""
    try:
        q = indexdb.parse_query(text)
        q.folder = root
        results, _total, _ms = indexdb.search(conn, q, limit=5000)
        if q.tags:
            from caracal.explorer import tags as ftags
            results = [r for r in results if ftags.has_all(r.path, q.tags)]
    except Exception:
        return None, ""
    prefix = root.rstrip("/") + "/"
    hits = [(r.path, bool(r.is_dir)) for r in results if r.path.startswith(prefix)]
    if not hits:
        # an empty answer only counts if the folder is covered by the index
        covered = False
        try:
            covered = any(root == mp or root.startswith(mp.rstrip("/") + "/")
                          for (mp,) in conn.execute("SELECT mount_point FROM drives"))
        except Exception:
            covered = False
        if not covered:
            return None, ""
    return hits, "index"


def _walk_match(q, entry, is_dir):
    """One os.scandir entry against a parsed query; stats only when a filter needs it."""
    from caracal import indexdb
    low = entry.name.lower()
    if any(w not in low for w in q.words):
        return False
    need_stat = q.size_min is not None or q.size_max is not None or \
        q.mtime_min is not None or q.mtime_max is not None
    size = mtime = 0
    if need_stat:
        try:
            st = entry.stat(follow_symlinks=False)
            size, mtime = st.st_size, st.st_mtime
        except OSError:
            return False
    if not indexdb.matches(q, entry.path, is_dir, size, mtime):
        return False
    if q.tags:
        from caracal.explorer import tags as ftags
        return ftags.has_all(entry.path, q.tags)
    return True


def _search_walk(text, root, cancelled, limit=SEARCH_LIMIT + 1, seconds=20.0):
    """Name search below root (words, * and ? wildcards, and the filters the index knows:
    ext:, kind:, size:, modified:, tag:, folder:)."""
    from caracal import indexdb
    q = indexdb.parse_query(text)
    hits, deadline = [], time.monotonic() + seconds
    stack = [root]
    while stack and len(hits) < limit and time.monotonic() < deadline and not cancelled():
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                for e in it:
                    name = e.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        is_dir = False
                    if _walk_match(q, e, is_dir):
                        hits.append((e.path, is_dir))
                    if is_dir:
                        stack.append(e.path)
        except OSError:
            continue
    return hits
