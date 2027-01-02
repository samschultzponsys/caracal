# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Explorer window (Windows 11 Explorer-style layout)."""

import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time

import shiboken6

from PySide6.QtCore import (QItemSelectionModel, QModelIndex, QMimeData, QMimeDatabase, QObject, QRect, QSize,
                            Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import QAction, QColor, QDesktopServices, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListView, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTabBar,
    QToolButton, QTreeView, QVBoxLayout, QWidget,
)

from caracal import paths as pth
from caracal import features, fsinfo, indexdb, user_mounts
from caracal.background import run_async
from caracal.explorer import (fileops, hoverplay, iconfit, openwith, places, resultview, theme,
                              thumbs)
from caracal.explorer.dialogs import (_flag, LocationDialog, OpenWithDialog, OperationDialog,
                                        PropertiesDialog)
from caracal.explorer.columns import CATEGORIES, COLUMNS, COMMON, NAME, index_of
from caracal.explorer.headers import ChooseColumnsDialog, FilterHeader, FilterPopup
from caracal.explorer.model import DirModel
from caracal.explorer.ribbon import GroupDelegate, RenameDelegate, Ribbon
from caracal.explorer.navpane import TRASH, NavPane
from caracal.explorer.widgets import (PSEUDO, AddressBar, PreviewPane, Tile, TilePage, ago,
                                        location_label)
from caracal.model import STATE_LABELS, format_size, format_usage

VIEW_MODES = {"xl": ("Extra large icons", 256), "large": ("Large icons", 96),
              "medium": ("Medium icons", 48), "small": ("Small icons", 24),
              "list": ("List", 16), "details": ("Details", 16)}
TERMINALS = (("konsole", "--workdir"), ("gnome-terminal", "--working-directory="),
             ("kgx", "--working-directory="), ("ptyxis", "--working-directory="),
             ("xfce4-terminal", "--working-directory="), ("mate-terminal", "--working-directory="),
             ("tilix", "--working-directory="), ("alacritty", "--working-directory"),
             ("kitty", "--directory"), ("foot", "--working-directory="), ("xterm", None))


def explorer_setting(settings, key, default):
    v = settings.value("explorer/" + key, default)
    if isinstance(default, bool):
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1")
    if isinstance(default, int):
        try:
            return int(v)
        except (TypeError, ValueError):
            return default
    return v


class _SearchRelay(QObject):
    batch = Signal(int, list)
    finished = Signal(int, bool)


_CONVERT_WARMED = []


def _warm_convert():
    """Ask the converters what they can do, once, in the background (Convert to menu)."""
    if _CONVERT_WARMED or not features.on("features/convert_menu"):
        return
    _CONVERT_WARMED.append(True)
    from caracal import convert
    threading.Thread(target=convert.warm, daemon=True).start()


class ExplorerWindow(QMainWindow):
    def __init__(self, ctl, location=None, embedded=False):
        super().__init__()
        self.ctl = ctl
        self.settings = ctl.settings
        self.embedded = embedded        # the right-hand side of another window's split view
        self.other = None               # that right-hand side, while split view is on
        self._other_active = False      # the left pane / shortcuts act on the right side
        self.setAttribute(Qt.WA_DeleteOnClose)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.setObjectName("ExplorerRoot")
        self.update_window_icon()
        self.tabs_state = []
        from caracal.explorer import history
        self.undo_stack = history.Stack(lambda: features.on("features/file_history"))
        self.search_gen = 0
        self.searching = False
        self._walk_running = False    # a disk/share search (not the index) is running
        self._net_sig = None
        self.resize(1180, 720)
        geo = self.settings.value("explorer/geometry")
        if geo is not None and not embedded:
            self.restoreGeometry(geo)
        self._build()
        self.apply_appearance()
        start = location or (None if embedded else self._last_location()) or \
            ("caracal:thispc" if explorer_setting(self.settings, "start", "home")
             == "thispc" else "caracal:home")
        self.new_tab(start)
        ctl.drive_listeners.append(self._drives_changed)
        self._drives_inflight = self._drives_again = False
        # first fill from the tray's last refresh (no waiting), then check for real
        self._apply_drives(list(getattr(ctl, "locations", [])))
        self._drives_changed()
        if not embedded:      # USB drives plugged in / removed / (un)mounted elsewhere
            self._devices_changed()
            self._dev_timer = QTimer(self)
            self._dev_timer.setInterval(2000)
            self._dev_timer.timeout.connect(self._devices_changed)
            self._dev_timer.start()
        if not embedded and explorer_setting(self.settings, "split_view", False):
            QTimer.singleShot(0, lambda: self.set_split(True, remember=False))

    # ======================================================================
    # construction
    # ======================================================================

    def _accessible_names(self):
        """Names screen readers (Orca) announce for the main parts of the window."""
        for w, name, desc in (
                (self.address, "Address bar", "The folder you're in; type a path to go there"),
                (self.search, "Search", "Search this folder"),
                (self.nav, "Navigation pane", "Quick access, drives and network locations"),
                (self.details, "Files", "Files and folders in this folder"),
                (self.icons, "Files", "Files and folders in this folder"),
                (self.results, "Search results", ""),
                (self.result_icons, "Search results", ""),
                (self.preview, "Preview pane", ""),
                (self.tabbar, "Tabs", "Drag a tab to another window or out to open it alone")):
            w.setAccessibleName(name)
            if desc:
                w.setAccessibleDescription(desc)

    def _tbtn(self, slot, tip, slot_fn=None, text=None, menu=None):
        b = QToolButton()
        b.setIcon(theme.get().command_icon(slot))
        b.setIconSize(QSize(20, 20))
        b.setToolTip(tip)
        b.setAccessibleName(text or tip.split(" (")[0])
        b.setAutoRaise(True)
        if text:
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        if slot_fn:
            b.clicked.connect(slot_fn)
        if menu is not None:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.InstantPopup)
        b._slot = slot
        if getattr(self, "_track_new", False):
            from caracal import seen
            seen.track_button(b)
        return b

    def _build(self):
        root = QWidget()
        root.setObjectName("ExplorerRoot")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # Tabs
        tabrow = QWidget()
        tabrow.setObjectName("TabRow")
        th = QHBoxLayout(tabrow)
        th.setContentsMargins(6, 4, 6, 0)
        from caracal.explorer.tabdrag import DragTabBar
        self.tabbar = DragTabBar(self)
        self.tabbar.setObjectName("Tabs")
        self.tabbar.setTabsClosable(True)
        self.tabbar.setMovable(True)
        self.tabbar.setExpanding(False)
        self.tabbar.setDocumentMode(True)
        self.tabbar.currentChanged.connect(self._tab_changed)
        self.tabbar.tabCloseRequested.connect(self.close_tab)
        self.tabbar.tabMoved.connect(self._tab_moved)
        th.addWidget(self.tabbar)
        th.addWidget(self._tbtn("new-tab", "New tab (Ctrl+T)", lambda: self.new_tab(None)))
        th.addStretch(1)
        v.addWidget(tabrow)
        self.tabrow = tabrow
        self.layout_style = explorer_setting(self.settings, "layout", "win10")
        self.ribbon = Ribbon(self)
        v.addWidget(self.ribbon)

        # Address row
        arow = QWidget()
        arow.setObjectName("AddressRow")
        ah = QHBoxLayout(arow)
        ah.setContentsMargins(6, 4, 6, 4)
        self.back_btn = self._tbtn("back", "Back (Alt+Left)", self.back)
        self.fwd_btn = self._tbtn("forward", "Forward (Alt+Right)", self.forward)
        self.up_btn = self._tbtn("up", "Up to parent folder (Alt+Up)", self.up)
        self.refresh_btn = self._tbtn("refresh", "Refresh (F5)", self.refresh)
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.recent_btn = QToolButton()
        self.recent_btn.setText("⌄")
        self.recent_btn.setAutoRaise(True)
        self.recent_btn.setToolTip("Recent locations")
        self.recent_btn.setPopupMode(QToolButton.InstantPopup)
        self.recent_btn.setMenu(self.recent_menu)
        self.recent_btn.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        for b in (self.back_btn, self.fwd_btn, self.recent_btn, self.up_btn):
            ah.addWidget(b)
        self.address = AddressBar()
        self.address.navigate.connect(self._address_go)
        ah.addWidget(self.address, 1)
        # Inside the address box, at the right: history dropdown and refresh (Explorer).
        self.addr_drop = QToolButton()
        self.addr_drop.setText("⌄")
        self.addr_drop.setAutoRaise(True)
        self.addr_drop.setToolTip("Previous locations")
        self.addr_drop.setPopupMode(QToolButton.InstantPopup)
        self.addr_drop.setMenu(self.recent_menu)
        self.addr_drop.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self.address.add_trailing(self.addr_drop)
        self.refresh_btn.setIconSize(QSize(14, 14))
        self.address.add_trailing(self.refresh_btn)
        self.swap_btn = self._tbtn("refresh", "Swap the two sides")
        self.swap_btn.setText("⇄")
        self.swap_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.swap_btn.clicked.connect(lambda: self.swap_sides())
        self.swap_btn.hide()                     # shown on the right side of a split view
        ah.setSpacing(2)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBox")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(320)
        self.search.addAction(theme.get().icon("search"),
                              QLineEdit.TrailingPosition).setToolTip("Search this folder")
        from caracal.explorer import savedsearch
        self.search.setToolTip(savedsearch.HELP)
        self.save_search_act = self.search.addAction(theme.get().icon("pin"),
                                                     QLineEdit.TrailingPosition)
        self.save_search_act.setToolTip("Save this search to Quick access")
        self.save_search_act.triggered.connect(self.save_search)
        self.save_search_act.setVisible(False)
        self.search.textChanged.connect(self._search_text_changed)
        self.search.returnPressed.connect(self._search_enter)
        ah.addWidget(self.search)
        ah.addWidget(self.swap_btn)
        v.addWidget(arow)

        # Command bar
        cbar = QWidget()
        cbar.setObjectName("CommandBar")
        ch = QHBoxLayout(cbar)
        ch.setContentsMargins(6, 2, 6, 4)
        self.new_menu = QMenu(self)
        self.new_menu.aboutToShow.connect(self._fill_new_menu)
        self._track_new = True          # command-bar buttons get a "new to you" dot
        self.cmd_new = self._tbtn("new", "Create a new item", text="New", menu=self.new_menu)
        self.cmd_cut = self._tbtn("cut", "Cut (Ctrl+X)", lambda: self.copy_selection(cut=True))
        self.cmd_copy = self._tbtn("copy", "Copy (Ctrl+C)", lambda: self.copy_selection())
        self.cmd_paste = self._tbtn("paste", "Paste (Ctrl+V)", self.paste)
        self.cmd_rename = self._tbtn("rename", "Rename (F2)", self.rename)
        self.cmd_delete = self._tbtn("delete", "Delete (Del)", lambda: self.delete())
        self.sort_menu = QMenu(self)
        self.sort_menu.aboutToShow.connect(self._fill_sort_menu)
        self.view_menu = QMenu(self)
        self.view_menu.aboutToShow.connect(self._fill_view_menu)
        self.more_menu = QMenu(self)
        self.more_menu.aboutToShow.connect(self._fill_more_menu)
        from caracal import seen
        for m_ in (self.sort_menu, self.view_menu, self.more_menu):
            seen.track_menu(m_)
        self.cmd_sort = self._tbtn("sort", "Sort", text="Sort", menu=self.sort_menu)
        self.cmd_view = self._tbtn("view", "Layout and view options", text="View", menu=self.view_menu)
        self.cmd_more = self._tbtn("more", "See more", menu=self.more_menu)
        self.cmd_dupes = self._tbtn("duplicates", "Find duplicate files in this folder or the "
                                    "selected folders", lambda: self.find_duplicates())
        self.cmd_dupes.setAccessibleName("Find duplicate files")
        for w in (self.cmd_new, _vsep(), self.cmd_cut, self.cmd_copy, self.cmd_paste,
                  self.cmd_rename, self.cmd_delete, _vsep(), self.cmd_sort, self.cmd_view,
                  _vsep(), self.cmd_dupes, self.cmd_more):
            ch.addWidget(w)
        self.cmd_dupes.setVisible(features.on("features/duplicate_finder"))
        ch.addStretch(1)
        self.cmd_details_pane = self._tbtn("preview-pane", "Preview pane (Alt+P)",
                                           self.toggle_preview, text="Preview")
        self.cmd_details_pane.setCheckable(True)
        ch.addWidget(self.cmd_details_pane)
        v.addWidget(cbar)
        self.cbar = cbar

        # Body
        self.split = QSplitter(Qt.Horizontal)
        self.nav = NavPane()
        self.nav.navigate.connect(self._nav_go)
        self.address.nav = self.nav
        self.nav.context.connect(self._nav_menu)
        self.nav.on_drop = self.run_op
        self.nav.on_pins_reordered = self._pins_reordered
        self.nav.on_pin = self._pins_dropped
        self.split.addWidget(self.nav)

        self.model = DirModel(self.settings, self)
        # Indexed network folders open instantly from the search index while the live
        # listing loads (local folders are fast anyway).
        self.model.cache_lookup = lambda p: (
            self.ctl.index.cached_listing(p)
            if fsinfo.is_remote(p) and getattr(self.ctl, "index", None) is not None
            and features.on("features/index_listing") else None)
        self.model.on_drop = self.run_op
        self.model.on_rename = lambda old, new: self.undo_stack.append(
            {"kind": "rename", "old": old, "new": new})
        self.model.directoryLoaded.connect(self._dir_loaded)
        self.model.progress.connect(self._update_status)
        self._vfs_stats = {}
        self._vfs_timer = QTimer(self)
        self._vfs_timer.timeout.connect(self._poll_vfs)
        self._vfs_timer.start(15000)
        QTimer.singleShot(3000, self._poll_vfs)
        QTimer.singleShot(4000, self, _warm_convert)
        self._free = {}               # folder -> (time, "12.3 GB free")
        self._busy_timer = QTimer(self)   # keeps "waiting for the server" text current
        self._busy_timer.setInterval(1000)
        self._busy_timer.timeout.connect(self._update_status)
        self.model.modelAboutToBeReset.connect(self._save_view_state)
        self.model.modelReset.connect(self._model_reset)
        self._saved_view = None
        self._places = {}             # folder -> selection and scroll position when left
        self._return_to = None        # the one to go back to once the folder is listed
        self._collapsed = {}          # folder -> set(group labels the user collapsed)

        self.details = _TypeAheadTree(self)
        self.details.setObjectName("FileView")
        self.details.setHeader(FilterHeader(self.details))
        self.details.setModel(self.model)
        self.details.setRootIsDecorated(False)
        self.details.setIndentation(0)
        self.details.setItemsExpandable(True)
        self.details.setExpandsOnDoubleClick(False)
        self.details.setSortingEnabled(True)
        self.details.header().setSortIndicator(NAME, Qt.AscendingOrder)
        self.details.setUniformRowHeights(True)
        # every row is the same height unless grouped (group headers are taller): then the
        # view doesn't have to measure each row of a big folder after every change
        self.model.modelReset.connect(
            lambda: shiboken6.isValid(self.details) and
            self.details.setUniformRowHeights(not self.model.grouped()))
        self.details.setAllColumnsShowFocus(True)
        self.details.setItemDelegate(GroupDelegate(self.details))
        hdr = self.details.header()
        hdr.setSectionResizeMode(QHeaderView.Interactive)
        em = self.fontMetrics().averageCharWidth()
        for i, c in enumerate(COLUMNS):
            hdr.resizeSection(i, max(40 if c.width < 8 else 60, em * c.width))
        hdr.resizeSection(NAME, max(280, em * 50))
        hdr.setStretchLastSection(False)
        hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hdr.sortIndicatorChanged.connect(self._sort_changed)
        hdr.setContextMenuPolicy(Qt.CustomContextMenu)
        hdr.customContextMenuRequested.connect(self._header_menu)
        state = self.settings.value("explorer/columns2")
        if state is None or not hdr.restoreState(state):
            for i in range(4, len(COLUMNS)):     # defaults: Name, Date modified, Type, Size
                hdr.setSectionHidden(i, True)
            old = self.settings.value("explorer/columns")     # before 1.2: 4 columns only
            if old is not None:
                self._restore_old_widths(old)
        hdr.filterRequested.connect(self._filter_popup)
        hdr.sectionResized.connect(lambda *_a: self._columns_changed())
        from caracal.explorer.headers import NameFitter
        self.name_fit = NameFitter(self.details, self.settings)
        self.model.modelReset.connect(self._sync_filter_marks)
        self._columns_changed()

        self.icons = _TypeAheadList(self)
        self.icons.setObjectName("FileView")
        self.icons.setModel(self.model)
        self.model.repaint.connect(lambda: [shiboken6.isValid(v) and v.viewport().update()
                                            for v in (self.details, self.icons)])
        self.icons.setItemDelegate(RenameDelegate(self.icons))
        self.icons.setSelectionModel(self.details.selectionModel())
        self.icons.setResizeMode(QListView.Adjust)
        self.icons.setMovement(QListView.Static)
        self.icons.setWordWrap(True)
        self.icons.setUniformItemSizes(True)
        self.icons.setSpacing(6)
        self.icons.setViewportMargins(6, 6, 6, 6)
        self._icon_size = 0
        self._zoom_angle = 0
        self.icon_fit = iconfit.IconFit(self.icons, self.settings, self.model.set_thumb_size)

        for view in (self.details, self.icons):
            view.setSelectionMode(QAbstractItemView.ExtendedSelection)
            view.setSelectionBehavior(QAbstractItemView.SelectRows)
            view.setEditTriggers(QAbstractItemView.EditKeyPressed)
            view.setDragEnabled(True)
            view.setAcceptDrops(True)
            view.setDropIndicatorShown(True)
            view.setDragDropMode(QAbstractItemView.DragDrop)
            view.setDefaultDropAction(Qt.MoveAction)
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda pos, w=view: self._view_menu_at(w, pos))
            view.doubleClicked.connect(self.activate)
            view.clicked.connect(lambda idx: self.activate(idx) if explorer_setting(
                self.settings, "single_click", False) else None)
            view.installEventFilter(self)
        self.details.selectionModel().selectionChanged.connect(self._selection_changed)
        self.details.expanded.connect(lambda i: self._group_toggled(i, True))
        self.details.collapsed.connect(lambda i: self._group_toggled(i, False))
        self.empty_labels = []
        for view in (self.details, self.icons):
            lab = QLabel(view.viewport())
            lab.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            lab.setWordWrap(True)
            lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            lab.setStyleSheet("color: palette(placeholder-text); padding: 20px;")
            lab.hide()
            self.empty_labels.append(lab)
            view.viewport().installEventFilter(self)

        self.results_model = resultview.ResultsModel(self)
        self.results_model.setHorizontalHeaderLabels(["Name", "Folder", "Date modified", "Size"])
        # sort by real values (bytes, time), not the text ("1.1 GB" < "10.4 MB" as text)
        self.results_model.setSortRole(SORT_ROLE)
        self.results = _ResultsTree(self)
        self.results.setObjectName("FileView")
        self.results.setModel(self.results_model)
        self.results.setRootIsDecorated(False)
        self.results.header().setSortIndicator(0, Qt.AscendingOrder)
        self.results.setSortingEnabled(True)
        self.results.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.results.header().resizeSection(0, 320)
        self.results.header().resizeSection(1, 380)
        self.results.doubleClicked.connect(self._open_result)
        self.results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.results.customContextMenuRequested.connect(self._results_menu)
        self.results.setDragEnabled(True)
        self.results.selectionModel().selectionChanged.connect(self._selection_changed)

        # the same results as icons / a list, when the folder is shown that way
        self.result_thumbs = resultview.ThumbLoader(self.settings, self)
        self.result_thumbs.no_thumb = lambda p: self._on_demand_location(p) is not None
        self.result_icons = _ResultsList(self)
        self.result_icons.setObjectName("FileView")
        self.result_icons.setModel(self.results_model)
        self.result_thumbs.repaint.connect(
            lambda: shiboken6.isValid(self.result_icons) and self.result_icons.viewport().update())
        self.result_icons.setItemDelegate(
            resultview.ResultDelegate(self.result_icons, self.result_thumbs))
        self.result_icons.setSelectionModel(self.results.selectionModel())
        self.result_icons.setResizeMode(QListView.Adjust)
        self.result_icons.setWordWrap(True)
        self.result_icons.setUniformItemSizes(True)
        self.result_icons.setSpacing(6)
        self.result_icons.setViewportMargins(6, 6, 6, 6)
        self.result_icons.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_icons.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.result_icons.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.result_icons.doubleClicked.connect(self._open_result)
        self.result_icons.setContextMenuPolicy(Qt.CustomContextMenu)
        self.result_icons.customContextMenuRequested.connect(self._results_menu)
        self.result_fit = iconfit.IconFit(self.result_icons, self.settings,
                                          self.result_thumbs.set_thumb_size)
        for view in (self.results, self.result_icons):
            view.installEventFilter(self)
            view.viewport().installEventFilter(self)
        self.tiles = TilePage()
        self.tiles.activated.connect(self._tile_activated)
        self.tiles.context.connect(self._tile_menu)

        self.tiles.viewport().installEventFilter(self)
        self.content = QStackedWidget()
        for w in (self.details, self.icons, self.results, self.result_icons, self.tiles):
            self.content.addWidget(w)
        self.split.addWidget(self.content)
        self.preview = PreviewPane()
        self.split.addWidget(self.preview)
        self.split.setStretchFactor(1, 1)
        nav_w = int(theme.get().data.get("nav_width", 250))
        self.split.setSizes([nav_w, 900, 240])
        sizes = self.settings.value("explorer/split")
        if sizes:
            try:
                self.split.setSizes([int(x) for x in sizes])
            except (TypeError, ValueError):
                pass
        self._build_archive_bar()
        v.addWidget(self.arch_bar)
        v.addWidget(self.split, 1)
        self.setCentralWidget(root)

        # Status bar
        sb = self.statusBar()
        sb.setObjectName("StatusBar")
        self.version_label = QLabel()
        self.version_label.setTextFormat(Qt.RichText)
        self.version_label.linkActivated.connect(
            lambda _l: getattr(self.ctl, "version_clicked", self.ctl.show_changelog)())
        sb.addWidget(self.version_label)
        # 🔔 every notification Caracal showed, with its suggested step (works without a tray)
        center = getattr(self.ctl, "notices", None)
        self.bell = None
        if center is not None and not self.embedded and hasattr(center, "changed"):
            from caracal.notices_ui import BellButton
            self.bell = BellButton(center, lambda _b: self.ctl.show_notices(self), self)
            sb.addWidget(self.bell)
        # Busy bar, like the green one Explorer runs in its address bar while a folder loads.
        self.busy = QProgressBar()
        self.busy.setObjectName("BusyBar")
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedSize(90, 8)
        self.busy.hide()
        sb.addWidget(self.busy)
        # ✕: stop reading the share / searching, keep what's already shown (index copy)
        self.stop_btn = QToolButton()
        self.stop_btn.setObjectName("StopLoading")
        self.stop_btn.setText("✕")
        self.stop_btn.setAutoRaise(True)
        self.stop_btn.setToolTip("Stop (Esc in the file list)\nStops reading this folder from "
                                 "the share, a search that's running, and file details. What's "
                                 "already shown stays (the search index's copy, if the folder "
                                 "is indexed). F5 reads the share again.")
        self.stop_btn.clicked.connect(self.stop_loading)
        self.stop_btn.hide()
        sb.addWidget(self.stop_btn)
        self.status = QLabel()
        sb.addWidget(self.status, 1)
        self.stuck_btn = QToolButton()
        self.stuck_btn.setAutoRaise(True)
        self.stuck_btn.setStyleSheet("color: #d93025; font-weight: bold; padding: 0px 4px;")
        self.stuck_btn.clicked.connect(self.ctl.show_mount_check)
        self.stuck_btn.hide()
        sb.addPermanentWidget(self.stuck_btn)
        self.dup_btn = QToolButton()
        self.dup_btn.setAutoRaise(True)
        self.dup_btn.setStyleSheet("color: #c77700; font-weight: bold; padding: 0px 4px;")
        self.dup_btn.clicked.connect(self._merge_clicked)
        self.dup_btn.hide()
        sb.addPermanentWidget(self.dup_btn)
        # copies, duplicate checks, merges…: what's running; click for the list
        from caracal.explorer.jobbar import JobBar
        from caracal.explorer.taskui import TaskButton
        self.job_bar = JobBar(self)          # video turning etc.
        self.task_btn = None
        if not self.embedded:
            self.task_btn = TaskButton(self)
            sb.addPermanentWidget(self.task_btn)
            self.task_btn.refresh()
        self.tidy_btn = QToolButton()
        self.tidy_btn.setAutoRaise(True)
        self.tidy_btn.setStyleSheet("color: #c77700; font-weight: bold; padding: 0px 4px;")
        self.tidy_btn.clicked.connect(self._tidy_clicked)
        self.tidy_btn.hide()
        sb.addPermanentWidget(self.tidy_btn)
        self.index_btn = QToolButton()
        self.index_btn.setAutoRaise(True)
        self.index_btn.clicked.connect(self._index_clicked)
        self.index_btn.hide()
        sb.addPermanentWidget(self.index_btn)
        self._index_timer = QTimer(self)           # progress fires often: refresh at most 1/s
        self._index_timer.setSingleShot(True)
        self._index_timer.setInterval(800)
        self._index_timer.timeout.connect(self._update_index_status)
        if getattr(self.ctl, "index", None) is not None:
            self.ctl.index.changed.connect(self._index_timer.start)
        self.set_stuck_warning(getattr(self.ctl, "stuck_mounts", []))
        self.set_duplicate_warning(getattr(self.ctl, "duplicates", []) if not self.embedded else [])
        self.set_tidy_items(getattr(self.ctl, "tidy_items", []) if not self.embedded else [])
        self.refresh_version()
        self.sb_details = self._tbtn("details-view", "Details (Ctrl+Shift+6)",
                                     lambda: self.set_view("details"))
        self.sb_icons = self._tbtn("icons-view", "Large icons (Ctrl+Shift+2)",
                                   lambda: self.set_view("large"))
        self.sb_preview = self._tbtn("preview-pane", "Preview pane (Alt+P)", self.toggle_preview)
        for b in (self.sb_preview, self.sb_details, self.sb_icons):
            b.setCheckable(True)
            b.setIconSize(QSize(16, 16))
            sb.addPermanentWidget(b)

        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.timeout.connect(self.run_search)
        self.search_relay = _SearchRelay()
        self.search_relay.batch.connect(self._search_batch)
        self.search_relay.finished.connect(self._search_done)

        self._shortcuts()
        if not self.embedded:
            from caracal.explorer import dupjobs       # a check that was interrupted
            QTimer.singleShot(4000, self, lambda: dupjobs.offer_leftovers(self))
        self._accessible_names()
        # hover to play videos (Preferences → Explorer → Videos on …: play when hovered)
        self.hover = hoverplay.HoverPlayer(self)
        for view in (self.details, self.icons, self.results, self.result_icons):
            self.hover.watch(view.viewport(), lambda pos, v=view: self._hover_hit(v, pos))
            view.verticalScrollBar().valueChanged.connect(self.hover.stop)
        self.hover.watch(self.preview.image, self._preview_hover_hit)
        # pressed look on items, so every click visibly registers
        from caracal.explorer import pressfx
        pressfx.install(self.nav, full_row=True)
        from caracal.explorer import scrolltop
        for v_ in (self.nav, self.details, self.icons, self.results, self.result_icons):
            scrolltop.install(v_)
        pressfx.install(self.details, full_row=True)
        pressfx.install(self.results, full_row=True)
        pressfx.install(self.icons)
        pressfx.install(self.result_icons)
        self.nav.setVisible(explorer_setting(self.settings, "nav", True))
        show_prev = explorer_setting(self.settings, "preview", True)
        self.preview.setVisible(show_prev)
        self.cmd_details_pane.setChecked(show_prev)
        self.sb_preview.setChecked(show_prev)
        self.model.hide_ext = not explorer_setting(self.settings, "show_ext", True)
        self._apply_hidden()
        from caracal.explorer import viewprefs
        self.set_view(viewprefs.default_view(self.settings), save=False)
        self.apply_layout()

    def _shortcuts(self):
        from caracal import shortcuts
        fns = {
            "back": self.back, "forward": self.forward, "up": self.up, "refresh": self.refresh,
            "address": self.address.start_edit, "search": self._focus_search,
            "new_tab": lambda: self.new_tab(None), "close_tab": self.close_current_tab,
            "next_tab": lambda: self._cycle_tab(1), "prev_tab": lambda: self._cycle_tab(-1),
            "new_window": lambda: self.ctl.open_explorer(self.current_location()),
            "new_folder": self.new_folder, "rename": self.rename, "delete": lambda: self.delete(),
            "delete_now": lambda: self.delete(permanent=True), "select_all": self.select_all,
            "copy": lambda: self.copy_selection(), "cut": lambda: self.copy_selection(cut=True),
            "paste": self.paste, "undo": self.undo, "properties": self.properties,
            "preview": self.toggle_preview, "hidden": self.toggle_hidden, "copy_path": self.copy_path,
            "view_xl": lambda: self.set_view("xl"), "view_large": lambda: self.set_view("large"),
            "view_medium": lambda: self.set_view("medium"), "view_small": lambda: self.set_view("small"),
            "view_list": lambda: self.set_view("list"), "view_details": lambda: self.set_view("details"),
            "split": lambda: self.set_split(self.other is None), "other_side": self.focus_other_side,
            "command_search": self.command_search,
        }
        custom = features.on("features/custom_shortcuts")
        for a in getattr(self, "_key_actions", []):
            self.removeAction(a)
            a.deleteLater()
        self._key_actions = []
        self.key_map = {}
        for cid, _label, _d in shortcuts.CATALOG:
            if cid == "split" and self.embedded:
                continue
            if cid == "command_search" and not features.on("features/command_search"):
                continue
            seqs = [QKeySequence(k) for k in shortcuts.keys(self.settings, cid, custom)]
            seqs = [q for q in seqs if not q.isEmpty()]
            self.key_map[cid] = [q.toString() for q in seqs]
            if not seqs:
                continue
            a = QAction(self)
            a.setShortcuts(seqs)
            # The split view's right side lives inside this window: its keys only apply
            # while it has focus, and this window's stand aside then (see _focus_changed).
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut if self.embedded
                                 else Qt.WindowShortcut)
            a.triggered.connect(fns[cid])
            self.addAction(a)
            self._key_actions.append(a)
        if getattr(self, "_esc_done", False):
            return
        self._esc_done = True
        # Esc in the file list stops loading (only there: Esc keeps its usual job in the
        # address bar, search box, rename editor and menus)
        for view in (self.details, self.icons, self.results, self.result_icons):
            a = QAction(view)
            a.setShortcut(QKeySequence("Esc"))
            a.setShortcutContext(Qt.WidgetShortcut)
            a.triggered.connect(self.stop_loading)
            view.addAction(a)

    # -- layout style ------------------------------------------------------------------

    def apply_layout(self):
        self.layout_style = explorer_setting(self.settings, "layout", "win10")
        win10 = self.layout_style == "win10"
        self.ribbon.setVisible(win10 and not self.embedded)
        self.cbar.setVisible(not win10 and not self.embedded)
        self._update_tabrow()
        self.nav.style = self.layout_style
        from caracal.explorer.navpane import LABEL_DEFAULTS
        from caracal.explorer import widgets as _w
        self.nav.labels = {k: str(self.settings.value("explorer/label_" + k, "") or "")
                           for k in LABEL_DEFAULTS}
        _w.LABEL_OVERRIDES.update({
            "caracal:home": self.nav.label("quick") if win10 else self.nav.label("home"),
            "caracal:thispc": self.nav.label("thispc"),
            "caracal:network": self.nav.label("network")})
        if self.current_location():
            self._show(self.current_location())
        self._rebuild_nav()

    def _update_tabrow(self):
        default = self.layout_style != "win10"
        if self.embedded:
            # the right side of a split view shows its tab strip once it has tabs
            self.tabrow.setVisible(self.tabbar.count() > 1 and
                                   explorer_setting(self.settings, "split_tabs", True))
            return
        self.tabrow.setVisible(explorer_setting(self.settings, "tabs", default)
                               or self.tabbar.count() > 1)

    def _fill_recent_menu(self):
        m = self.recent_menu
        m.clear()
        t = self._tab()
        if not t:
            return
        seen = []
        for i in range(len(t["history"]) - 1, -1, -1):
            loc = t["history"][i]
            if loc in seen:
                continue
            seen.append(loc)
            a = m.addAction(location_label(loc), lambda i=i: self._jump(i))
            a.setCheckable(True)
            a.setChecked(i == t["index"])
            if len(seen) >= 12:
                break

    def _jump(self, i):
        t = self._tab()
        t["index"] = i
        self._show(t["history"][i], restore=True)

    # -- per-folder view settings (like Explorer remembering each folder) ----------------

    def _folder_pref(self, key, default):
        from caracal.explorer import viewprefs
        return viewprefs.get(self.settings, self.current_location() or "", key, default)

    def _save_folder_pref(self, key, value):
        from caracal.explorer import viewprefs
        loc = self.current_location()
        if not loc or loc in PSEUDO:
            return
        viewprefs.save(self.settings, loc, key, value)

    def _apply_folder_prefs(self, loc):
        sort = self._folder_pref("sort", [NAME, int(Qt.AscendingOrder.value)])
        hdr = self.details.header()
        hdr.blockSignals(True)
        hdr.setSortIndicator(int(sort[0]), Qt.SortOrder(int(sort[1])))
        hdr.blockSignals(False)
        self.model.sort_col, self.model.sort_order = int(sort[0]), Qt.SortOrder(int(sort[1]))
        group = self._folder_pref("group", "none")
        self.model.group_by = group if self.view_mode == "details" else "none"

    def _sort_changed(self, col, order):
        self._save_folder_pref("sort", [col, int(order.value)])

    def set_group(self, mode):
        self._save_folder_pref("group", mode)
        if self.view_mode != "details" and mode != "none":
            self.set_view("details")
        self.model.set_group_by(mode)

    def _model_reset(self):
        QTimer.singleShot(0, self._after_reset)   # let the views reset first

    def _save_view_state(self):
        """Remember selection, current item and scroll position so a reload (the folder
        changed on disk, a rename, a new file) doesn't throw them away."""
        if not self.model.root:
            return
        cur = self.details.selectionModel().currentIndex()
        self._saved_view = {
            "root": self.model.root,
            "selected": self.selected_paths() if self.content.currentWidget() in
            (self.details, self.icons) else [],
            "current": self.model.filePath(cur) if cur.isValid() else "",
            "scroll": (self.details.verticalScrollBar().value(),
                       self.icons.verticalScrollBar().value()),
        }

    def _after_reset(self):
        import shiboken6
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.status):
            return          # queued from a model reset just before the window closed
        root = self.model.root
        if self.model.grouped():
            collapsed = self._collapsed.get(root, set())
            self._restoring_groups = True
            for r, (label, _items) in enumerate(self.model.groups):
                self.details.setFirstColumnSpanned(r, QModelIndex(), True)
                self.details.setExpanded(self.model.index(r, 0), label not in collapsed)
            self._restoring_groups = False
        saved, self._saved_view = self._saved_view, None
        if saved and saved["root"] == root and self.model.entries:
            sm = self.details.selectionModel()
            sm.blockSignals(True)
            for p in saved["selected"]:
                idx = self.model.index_for_path(p)
                if idx.isValid():
                    sm.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
            cur = self.model.index_for_path(saved["current"]) if saved["current"] else QModelIndex()
            if cur.isValid():
                sm.setCurrentIndex(cur, QItemSelectionModel.NoUpdate)
            sm.blockSignals(False)
            self.details.verticalScrollBar().setValue(saved["scroll"][0])
            self.icons.verticalScrollBar().setValue(saved["scroll"][1])
        self._return_to_place()
        self._update_empty_message()
        self._update_status()

    def _group_toggled(self, index, expanded):
        if getattr(self, "_restoring_groups", False) or not self.model.is_group(index):
            return
        label = self.model.groups[index.row()][0]
        s = self._collapsed.setdefault(self.model.root, set())
        (s.discard if expanded else s.add)(label)

    def _update_empty_message(self):
        import shiboken6
        if not hasattr(self, "empty_labels") or not shiboken6.isValid(self) or \
                not all(shiboken6.isValid(lab) for lab in self.empty_labels):
            return          # a model reset that arrived after the window closed
        msg = ""
        if not self.model.loading and not self.searching:
            if self.model.error:
                msg = self.model.error
            elif self.model.root and not self.model.entries:
                msg = "This folder is empty."
        for lab in self.empty_labels:
            lab.setText(msg)
            lab.setVisible(bool(msg))
            lab.setGeometry(lab.parentWidget().rect().adjusted(0, 30, 0, 0))

    def _dir_loaded(self, _path):
        self._update_sync()
        self._record_timing()
        self._update_empty_message()
        pending = getattr(self, "_pending_select", None)
        if pending:
            self._pending_select = None
            self._return_to = None
            self.select_paths(pending)
        elif self._return_to:
            QTimer.singleShot(0, self, lambda: shiboken6.isValid(self) and
                              self._return_to_place(final=True))    # after the views' reset
        self._update_status()
        self._selection_changed()

    def refresh_version(self):
        html, tip = self.ctl.version_html()
        self.version_label.setText(html + "&nbsp;&nbsp;|")
        self.version_label.setToolTip(tip)

    def _tags_for_nav(self):
        from caracal.explorer import tags
        if not self.model.tags_on():
            return []
        table = tags.colors(self.settings)
        return [(n, table.get(n.lower())) for n in tags.in_use(self.settings)]

    def _rebuild_nav(self):
        """Rebuild the navigation tree and re-highlight the folder we're in."""
        self.nav.hidden = self._load_nav_hidden()
        self.nav.show_unmounted = explorer_setting(self.settings, "show_unmounted", True)
        self.nav.tags = self._tags_for_nav()
        self.nav.rebuild()
        self.address.refresh_names()
        loc = self.current_location() if hasattr(self, "tabs_state") else None
        if loc and not (explorer_setting(self.settings, "nav_follow", True) and self.nav.reveal(loc)):
            self.nav.select_location(loc)

    # -- how fast folders open (index vs share) ---------------------------------------

    def _fmt_secs(self, s):
        return "%d ms" % max(1, round(s * 1000)) if s < 1 else "%.1f s" % s

    def _record_timing(self):
        t = dict(self.model.timing or {})
        if t.get("root") != self.model.root or t.get("share_s") is None or \
                not fsinfo.is_remote(t["root"]):
            self._timing_text = ""
            return
        key = t.get("index_root") or self._covering_root(t["root"]) or "_unindexed"
        stats = getattr(self.ctl, "load_stats", None)
        if stats is None:
            stats = self.ctl.load_stats = {}
        stats.setdefault(key, []).append((t.get("index_s"), t["share_s"]))
        del stats[key][:-20]
        share = "share didn't answer after %s" % self._fmt_secs(t["share_s"]) \
            if t.get("share_failed") else "share listing %s" % self._fmt_secs(t["share_s"])
        if t.get("index_s") is not None:
            self._timing_text = "⚡ opened from index in %s · %s" % (
                self._fmt_secs(t["index_s"]), share)
        else:
            self._timing_text = "%s%s" % (share[0].upper(), share[1:]) + \
                ("" if self._covering_root(t["root"]) else " (not indexed)")
        if hasattr(self, "_index_timer"):
            self._index_timer.start()

    def _covering_root(self, path):
        idx = getattr(self.ctl, "index", None)
        ids = idx.covering(path) if idx is not None and pth.is_fs(path) else []
        return ids[0] if ids else None

    def _speed_summary(self, root_id):
        rows = getattr(self.ctl, "load_stats", {}).get(root_id) or []
        idx_times = [i for i, _s in rows if i is not None]
        shares = [s for _i, s in rows]
        if not shares:
            return ""
        avg = "" if len(shares) == 1 else " on average"
        text = "\nLast folder opened here: " if len(shares) == 1 else \
            "\nLast %d folders opened here: " % len(shares)
        if idx_times:
            text += "from the index in %s%s, " % (self._fmt_secs(sum(idx_times) / len(idx_times)), avg)
        return text + "reading the share took %s%s." % (self._fmt_secs(sum(shares) / len(shares)), avg)

    def _index_clicked(self):
        loc = self.current_location() or ""
        if pth.is_fs(loc) and fsinfo.is_remote(loc) and not self._covering_root(loc):
            name = pth.name(loc) or loc
            if QMessageBox.question(
                    self, "Explorer",
                    "Index “%s” for fast search?\n\nFolders inside it will then open "
                    "instantly from the index (the share is still checked in the "
                    "background), and searches there answer in milliseconds." % name) \
                    == QMessageBox.Yes:
                self._start_index(loc)
            return
        self.ctl.show_index_status()

    def _update_index_status(self):
        """Status-bar index indicator: running jobs anywhere, else this folder's index."""
        idx = getattr(self.ctl, "index", None)
        if idx is None or not shiboken6.isValid(self):
            return
        status = idx.status()
        running = [(i, st) for i, st in status.items()
                   if st.get("state", "").startswith(("Indexing", "Reading"))]
        queued = [i for i, st in status.items() if st.get("state") == "Queued"]
        loc = self.current_location() or ""
        here = idx.root_status(loc) if pth.is_fs(loc) else None
        if running:
            i, st = running[0]
            name = idx.drives[i].name if i in idx.drives else i
            self.index_btn.setText("🔍 %s" % st["state"].replace(" entries", ""))
            tip = "Indexing %s%s" % (name, (" (+%d more queued)" % len(queued)) if queued else "")
        elif queued:
            self.index_btn.setText("🔍 Index queued")
            tip = "%d indexing job%s waiting" % (len(queued), "" if len(queued) == 1 else "s")
        elif here:
            done = here.get("state") == "Up to date"
            self.index_btn.setText("🔍 Indexed" if done else "🔍 Index: %s" % here.get("state"))
            tip = "%s is in the fast search index.\n%s files, %s folders%s\nLast updated: %s" % (
                here.get("root"), format(here.get("files") or 0, ","),
                format(here.get("dirs") or 0, ","),
                (", contents of %s" % format(here.get("content_files") or 0, ","))
                if here.get("content") else "",
                ago(here["last_scan"]) if here.get("last_scan") else "not yet")
            if fsinfo.is_remote(loc):
                tip += "\nFolders here open instantly from the index, then refresh from the share."
                tip += self._speed_summary(here.get("id"))
        elif pth.is_fs(loc) and fsinfo.is_remote(loc):
            self.index_btn.setText("🔍 Not indexed")
            tip = ("This network folder isn't in the fast search index, so it's read from the "
                   "share every time and searches here scan the share.%s\n\nClick to index it."
                   % self._speed_summary("_unindexed"))
            self.index_btn.setToolTip(tip)
            self.index_btn.show()
            return
        else:
            self.index_btn.hide()
            return
        self.index_btn.setToolTip(tip + "\n\nClick for index status.")
        self.index_btn.show()

    def set_stuck_warning(self, stuck):
        if stuck:
            self.stuck_btn.setText("⚠ %d stuck network mount%s" % (len(stuck), "" if len(stuck) == 1 else "s"))
            self.stuck_btn.setToolTip("These stopped answering and can stop apps (including "
                                      "Flatpak apps) from opening:\n%s\n\nClick to check and "
                                      "fix." % "\n".join(m["path"] for m in stuck))
        self.stuck_btn.setVisible(bool(stuck))

    def set_duplicate_warning(self, dups):
        self._dups = list(dups) if isinstance(dups, (list, tuple)) else []
        if self._dups:
            names = sorted({d["loc"].name for d in self._dups})
            self.dup_btn.setText("⧉ %s mounted twice" % (names[0] if len(names) == 1
                                                         else "%d drives" % len(names)))
            self.dup_btn.setToolTip("\n".join("%s: %s and %s" % (d["loc"].name, d["loc"].mount_point,
                                                                 d["mount_point"]) for d in self._dups)
                                    + "\n\nClick to keep just one.")
        self.dup_btn.setVisible(bool(self._dups))

    def _label(self, loc):
        """Tab/window name: a drive's own name at its top folder ("Spazcat Drive", not the
        folder it's mounted on, "SpazcatDrive2"), else the folder's name."""
        if loc in (TRASH, "trash:"):
            return self.nav.label("trash") if hasattr(self, "nav") else "Trash"
        if features.on("features/crumb_drive_names") and loc not in PSEUDO:
            try:
                root = self.address._root_for(loc)
            except Exception:
                root = None
            if root and root[0] == loc and root[1]:
                return root[1]
        return location_label(loc)

    def set_tidy_items(self, items):
        self._tidy = list(items) if isinstance(items, (list, tuple)) else []
        if self._tidy:
            first = os.path.basename(self._tidy[0]["path"])
            self.tidy_btn.setText("⚑ Tidy up %s" % (first if len(self._tidy) == 1
                                                   else "%d folders" % len(self._tidy)))
            self.tidy_btn.setToolTip("\n".join(self.ctl._tidy_text(i) for i in self._tidy)
                                     + "\n\nClick to sort it out.")
        self.tidy_btn.setVisible(bool(self._tidy))

    def _tidy_clicked(self):
        items = getattr(self, "_tidy", [])
        if items:
            self.ctl.tidy_up(items[0], self)

    def _merge_clicked(self):
        dups = getattr(self, "_dups", [])
        if dups:
            self.ctl.merge_duplicate(dups[0], self)

    def location_moved(self, old, new):
        """A location now mounts somewhere else: follow it if we were inside."""
        loc = self.current_location()
        if pth.under(loc, old):
            self.go(new + loc[len(old):])
        self.nav.pinned = [new + p[len(old):] if pth.under(p, old) else p
                           for p in self.nav.pinned]
        self._drives_changed()

    def set_title(self, title):
        """The window's title (taskbar name): just the folder, like File Explorer, unless
        Settings → Explorer → "Add “Caracal” to Explorer window titles" is on."""
        from caracal import icons
        if self.embedded:
            self.setWindowTitle(title)
        else:
            icons.set_plain_title(self, title, self.settings)

    def setVisible(self, visible):
        # Qt formats the title again when it first makes the native window (on show).
        if visible and not self.embedded:
            from caracal import icons
            with icons.plain_titles(not icons.title_app_name_on(self.settings)):
                super().setVisible(visible)
        else:
            super().setVisible(visible)

    def refresh_location_icons(self):
        """Redo the navigation pane, tab and window icons (after Folder icons changed)."""
        from caracal.explorer.widgets import location_icon
        self._rebuild_nav()
        for i, t in enumerate(self.tabs_state):
            if t.get("loc"):
                self.tabbar.setTabIcon(i, location_icon(t["loc"], self.nav.root_map))
        self.update_window_icon()
        if self.other is not None:
            self.other.refresh_location_icons()

    def _last_location(self):
        """The folder the last Explorer window showed, when Settings → Explorer → "Reopen the
        last folder" is on and that folder is still there (a share that doesn't answer
        quickly is skipped: the window opens at the usual start page instead)."""
        if not explorer_setting(self.settings, "reopen_last", False):
            return None
        loc = self.settings.value("explorer/last_location", "") or ""
        if not isinstance(loc, str) or not loc:
            return None
        if loc in PSEUDO:
            return loc if loc != "trash:" else None
        if not pth.is_fs(loc):
            return None
        ok = fsinfo.call(lambda p: os.path.isdir(p), loc, default=False, timeout=0.3,
                         mark_dead=False)
        return loc if ok is True else None

    def update_window_icon(self):
        """Explorer windows show the open folder's icon like Windows does (Downloads, This
        PC, a drive, …; the taskbar shows it too), unless an app icon was chosen
        (Preferences → Appearance → App icon); then they use that."""
        from caracal import icons
        if self.embedded:
            return
        if icons.app_icon_choice(self.settings) == "caracal":
            from caracal.explorer.widgets import location_icon
            loc = (self.current_location() if hasattr(self, "tabbar") and
                   hasattr(self, "tabs_state") else None) or "caracal:home"
            self.setWindowIcon(location_icon(loc, getattr(getattr(self, "nav", None), "root_map", None)))
        else:
            self.setWindowIcon(icons.app_icon(self.settings))

    def apply_appearance(self):
        t = theme.get()
        self.setPalette(t.palette())
        self.setStyleSheet(t.stylesheet())
        self.setFont(t.font(QApplication.font()))
        for b in self.findChildren(QToolButton):
            slot = getattr(b, "_slot", None)
            if slot:
                b.setIcon(t.command_icon(slot))
        for side in (self, self.other):
            if side is not None:
                side.icon_fit.refresh()
                side.result_fit.refresh()
        self.model.clear_thumbs()
        self.result_thumbs.clear_thumbs()
        self.preview.video_modes = self.model.video_modes
        self.current_view().viewport().update()
        self._rebuild_nav()
        self.address.set_location(self.current_location() or "caracal:home")

    # ======================================================================
    # tabs and history
    # ======================================================================

    def new_tab(self, loc):
        loc = loc or ("caracal:thispc" if explorer_setting(self.settings, "start", "home")
                      == "thispc" else "caracal:home")
        self.tabs_state.append({"history": [], "index": -1, "loc": None})
        i = self.tabbar.addTab(location_label(loc))
        self.tabbar.setCurrentIndex(i)
        self.go(loc)
        if hasattr(self, "tabrow"):
            self._update_tabrow()

    def adopt_tab(self, state, at):
        """A tab dragged in from another window (keeps its back/forward history)."""
        loc = state.get("loc") or "caracal:home"
        old, idx = list(state.get("history") or []), int(state.get("index", -1))
        before = old[:idx] if 0 <= idx < len(old) else []
        self.tabs_state.insert(at, {"history": before, "index": len(before) - 1, "loc": None})
        i = self.tabbar.insertTab(at, location_label(loc))
        self.tabbar.setCurrentIndex(i)
        self.go(loc)
        if hasattr(self, "tabrow"):
            self._update_tabrow()
        self.raise_()
        self.activateWindow()

    def close_tab(self, i):
        if self.tabbar.count() <= 1:
            self.close()
            return
        self.tabs_state.pop(i)
        self.tabbar.removeTab(i)
        self._update_tabrow()

    def close_current_tab(self):
        self.close_tab(self.tabbar.currentIndex())

    def _cycle_tab(self, step):
        n = self.tabbar.count()
        self.tabbar.setCurrentIndex((self.tabbar.currentIndex() + step) % n)

    def _tab_moved(self, frm, to):
        self.tabs_state.insert(to, self.tabs_state.pop(frm))

    def _tab_changed(self, i):
        if 0 <= i < len(self.tabs_state) and self.tabs_state[i]["loc"]:
            self._show(self.tabs_state[i]["loc"], restore=True)

    def _tab(self):
        i = self.tabbar.currentIndex()
        return self.tabs_state[i] if 0 <= i < len(self.tabs_state) else None

    def current_location(self):
        t = self._tab()
        return t["loc"] if t else None

    def back(self):
        t = self._tab()
        if t and t["index"] > 0:
            t["index"] -= 1
            self._show(t["history"][t["index"]], restore=True)

    def forward(self):
        t = self._tab()
        if t and t["index"] < len(t["history"]) - 1:
            t["index"] += 1
            self._show(t["history"][t["index"]], restore=True)

    def up(self):
        loc = self.current_location()
        if not loc or loc in PSEUDO:
            return
        if pth.is_root(loc):
            self.go("caracal:thispc")
            return
        self._go_out_to(pth.parent(loc), loc)

    def _go_out_to(self, folder, loc):
        """Open a folder further up from loc, with the folder you came out of selected, like
        Windows does."""
        child = loc
        while not pth.same(pth.parent(child), folder) and not pth.is_root(child):
            child = pth.parent(child)
        self.go(folder)
        if self.current_location() == folder:
            self._return_to = {"root": self.model.root, "current": child, "selected": [child]}

    def _address_go(self, target):
        """A folder clicked (or typed) in the address bar."""
        loc = self.current_location() or ""
        if pth.is_fs(target) and pth.is_fs(loc) and pth.inside(loc, target):
            self._go_out_to(pth.strip(target), loc)
        else:
            self.go(target)

    def refresh(self):
        loc = self.current_location()
        if loc and pth.is_fs(loc):
            from caracal.explorer import foldersize
            foldersize.forget(loc)
        self.ctl.refresh()
        if loc:
            self._show(loc)

    # ======================================================================
    # navigation
    # ======================================================================

    def go(self, loc):
        """Navigate the current tab (handles special locations)."""
        if not loc:
            return
        if loc.startswith("search:"):
            self.open_saved_search(loc)
            return
        if loc == "net:add":
            self.add_network_location()
            return
        if loc.startswith("connect:"):
            self.add_network_location(loc[len("connect:"):])
            return
        if loc.startswith("net:sys:"):
            d = next((d for d in self.ctl.drives if d.id == loc[8:]), None)
            if d is None:
                return
            if d.state in ("connected", "ready"):
                self.go(d.mount_point)
            else:
                self._connect_then(d, d.mount_point)
            return
        if loc.startswith("net:user:"):
            lid = loc[9:]
            l_ = next((l for l in self.nav.locations if l.id == lid), None)
            if l_ is None:
                return
            if l_.state == "connected":
                self.go(l_.mount_point)
            else:
                self._connect_user(l_, then_open=True)
            return
        if loc.startswith("device:"):
            dev = loc[7:]
            self.status.setText("Mounting %s…" % dev)
            run_async(self, lambda: places.mount_device(dev), self._device_mounted)
            return
        if loc == "trash:" and pth.WINDOWS:
            # Windows' Recycle Bin isn't a folder Caracal can list: Windows shows it
            from caracal.win import shell
            shell.open_recycle_bin()
            return
        if loc == "trash:":
            os.makedirs(TRASH, exist_ok=True)
            loc = TRASH
        if loc not in PSEUDO:
            loc = os.path.abspath(os.path.expanduser(pth.native(loc)))
            kind = fsinfo.call(lambda p: "file" if os.path.isfile(p) else
                               "dir" if os.path.exists(p) else "missing", loc, default="slow",
                               timeout=0.3, mark_dead=False)
            if kind == "missing":
                QMessageBox.warning(self, "Explorer", "Can't find “%s”. Check the spelling and "
                                    "try again." % loc)
                return
            if kind == "file":
                self.go(os.path.dirname(loc))
                self.select_paths([loc])
                return
        t = self._tab()
        if t is None:
            return
        if t["loc"] == loc and not self.searching:
            return
        del t["history"][t["index"] + 1:]
        t["history"].append(loc)
        t["index"] = len(t["history"]) - 1
        self._show(loc)

    # -- what was selected in each folder (Back / Forward / Up return to it) -------------

    def _remember_place(self):
        """Keep the selection and scroll position of the folder being left."""
        root = self.model.root
        if not root or not self.model.entries or \
                (self._return_to or {}).get("root") == root:       # not back in place yet
            return
        sm = self.details.selectionModel()
        cur = sm.currentIndex()
        self._places.pop(root, None)
        self._places[root] = {
            "root": root, "current": self.model.filePath(cur) if cur.isValid() else "",
            "selected": [p for p in map(self.model.filePath, sm.selectedRows(0)) if p],
            "scroll": (self.details.verticalScrollBar().value(),
                       self.icons.verticalScrollBar().value())}
        while len(self._places) > 300:
            del self._places[next(iter(self._places))]

    def _return_to_place(self, final=False):
        """Select what was selected here before and scroll back to it, as soon as it's listed
        (final: the listing is complete, so do what's possible)."""
        want = self._return_to
        if not want or want["root"] != self.model.root or not self.model.entries:
            if final:
                self._return_to = None
            return
        sm = self.details.selectionModel()
        if sm.hasSelection():
            self._return_to = None          # the user already picked something
            return
        cur = self.model.index_for_path(want["current"]) if want["current"] else QModelIndex()
        if not cur.isValid() and not final:
            return
        self._return_to = None
        for p in want["selected"]:
            idx = self.model.index_for_path(p)
            if idx.isValid():
                sm.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
        if cur.isValid():
            sm.setCurrentIndex(cur, QItemSelectionModel.NoUpdate)
        view = self.icons if self.view_mode != "details" else self.details
        view.executeDelayedItemsLayout()
        if want.get("scroll"):
            view.verticalScrollBar().setValue(want["scroll"][view is self.icons])
        if cur.isValid():
            view.scrollTo(cur)
        self._selection_changed()

    def _show(self, loc, restore=False):
        """restore: select what was selected in `loc` when it was last left."""
        if hasattr(self, "hover"):
            self.hover.stop()
        self._remember_place()
        self._return_to = self._places.get(loc) if restore else None
        t = self._tab()
        t["loc"] = loc
        self._timing_text = ""
        if hasattr(self, "_index_timer"):
            self._index_timer.start()
        self._end_search(clear_box=True)
        i = self.tabbar.currentIndex()
        label = self._label(loc)
        self.tabbar.setTabText(i, label)
        self.tabbar.setTabToolTip(i, loc)
        from caracal.explorer.widgets import location_icon
        self.tabbar.setTabIcon(i, location_icon(loc, getattr(self.nav, "root_map", None)))
        self.set_title(label)
        self.update_window_icon()
        if not self.embedded and loc:
            self.settings.setValue("explorer/last_location", loc)
        self.address.set_location(loc)
        self.back_btn.setEnabled(t["index"] > 0)
        self.fwd_btn.setEnabled(t["index"] < len(t["history"]) - 1)
        self.up_btn.setEnabled(loc not in PSEUDO)
        self.search.setPlaceholderText("Search %s%s" % (
            label, "" if explorer_setting(self.settings, "search_as_you_type", False)
            else " (Enter)"))
        if not (explorer_setting(self.settings, "nav_follow", True) and self.nav.reveal(loc)):
            self.nav.select_location(loc)
        if hasattr(self, "arch_bar"):
            self._update_archive_bar(loc)
        if loc in PSEUDO:
            self._show_page(loc)
        else:
            self._record_visit(loc)
            self._show_folder_view(loc)
            self._apply_folder_prefs(loc)
            self.model.setRootPath(loc)
            self.content.setCurrentWidget(self.icons if self.view_mode != "details" else self.details)
        for w in (self.cmd_cut, self.cmd_copy, self.cmd_paste, self.cmd_rename, self.cmd_delete,
                  self.cmd_sort, self.cmd_new):
            w.setEnabled(loc not in PSEUDO)
        self._update_status()
        self._selection_changed()

    def select_paths(self, paths):
        if self.model.loading:
            self._pending_select = list(paths)
            return

        def do():
            sm = self.details.selectionModel()
            sm.clearSelection()
            for p in paths:
                idx = self.model.index(p)
                if idx.isValid():
                    sm.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
                    self.current_view().scrollTo(idx)
                    sm.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
        QTimer.singleShot(0, self, do)       # dropped if the window closes first

    def _device_mounted(self, mp, error):
        if error or not mp:
            QMessageBox.warning(self, "Explorer", "Couldn't open the drive: %s" % (error or "unknown"))
            return
        self._rebuild_nav()
        self.go(mp)

    # ======================================================================
    # views
    # ======================================================================

    @property
    def view_mode(self):
        return getattr(self, "_view_mode", "details")

    def _results_widget(self):
        """Where search results go: the view of the folder the search started in, or always
        the Details list (Preferences → Search)."""
        icons = self.view_mode != "details" and resultview.match_view(self.settings)
        return self.result_icons if icons else self.results

    def _show_folder_view(self, loc, regroup=False):
        """Put the folder's own view back (a search may have been switched to another)."""
        from caracal.explorer import viewprefs
        want = viewprefs.view_for(self.settings, loc)
        size = viewprefs.icon_size_for(self.settings, loc)
        if (want, size) != (self.view_mode, self._icon_size):
            self.set_view(want, save=False, regroup=regroup, icon_size=size)

    def _in_results(self):
        return self.content.currentWidget() in (self.results, self.result_icons)

    def _zoom(self, view, step):
        """Ctrl+wheel: the next bigger or smaller icons."""
        fitter = self.result_fit if view is self.result_icons else self.icon_fit
        steps = self.ZOOM_STEPS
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
        w = self.content.currentWidget()
        return w if isinstance(w, (QTreeView, QListView)) else self.details

    def set_view(self, mode, save=True, regroup=True, icon_size=0):
        """icon_size: the size Ctrl+scroll zoomed to (0: the view's own)."""
        if mode not in VIEW_MODES:
            mode = "details"
        size = VIEW_MODES[mode][1]
        icon_size = icon_size if size > 24 else 0
        was_icons = VIEW_MODES[self.view_mode][1] > 24
        self._view_mode, self._icon_size = mode, icon_size
        if save:
            from caracal.explorer import viewprefs
            loc = self.current_location()
            folder = None if self.searching or loc in PSEUDO else loc
            viewprefs.save_view(self.settings, folder, mode, icon_size)
            if folder and viewprefs.per_folder_view(self.settings):
                # the view belongs to the folder: other windows showing it follow along
                for w in list(getattr(self.ctl, "explorers", []) or []):
                    if w is not self and shiboken6.isValid(w) and not w.searching and \
                            w.current_location() == folder and \
                            (w.view_mode, w._icon_size) != (mode, icon_size):
                        w.set_view(mode, save=False, icon_size=icon_size)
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
        want_group = self._folder_pref("group", "none") if mode == "details" else "none"
        if not regroup:
            pass        # entering a folder: _apply_folder_prefs sets grouping for it
        elif want_group != self.model.group_by and self.model.root:
            self.model.set_group_by(want_group)
        else:
            self.model.group_by = want_group
        if self.current_location() and self.current_location() not in PSEUDO and not self.searching:
            self.content.setCurrentWidget(self.details if mode == "details" else self.icons)
        elif self.searching:
            self.content.setCurrentWidget(self._results_widget())
        self.sb_details.setChecked(mode == "details")
        self.sb_icons.setChecked(mode in ("large", "xl", "medium"))

    def fill_theme_menu(self, m):
        current = theme.get().data.get("mode", "system")
        for key, label in (("system", "Follow system"), ("light", "Light"), ("dark", "Dark"),
                           ("contrast", "High contrast")):
            a = m.addAction(label, lambda k=key: self.set_theme_mode(k))
            a.setCheckable(True)
            a.setChecked(current == key)

    def set_theme_mode(self, mode):
        """Light/dark for Explorer windows only (the desktop and other apps are untouched)."""
        d = theme.ensure_theme_dir()
        path = os.path.join(d, "theme.json")
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        data["mode"] = mode
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        self.ctl.apply_explorer_settings()

    # -- columns, sorting, grouping, filters ----------------------------------------

    def _restore_old_widths(self, state):
        """Carry the Name/Date/Type/Size widths over from the pre-1.2 header."""
        from PySide6.QtWidgets import QHeaderView as _HV
        tmp_model = QStandardItemModel(0, 4)
        tmp = _HV(Qt.Horizontal)
        tmp.setModel(tmp_model)
        if tmp.restoreState(state):
            hdr = self.details.header()
            for i in range(4):
                if tmp.sectionSize(i) > 10:
                    hdr.resizeSection(i, tmp.sectionSize(i))
                hdr.setSectionHidden(i, tmp.isSectionHidden(i) and i != NAME)

    def visible_columns(self):
        hdr = self.details.header()
        return [hdr.logicalIndex(v) for v in range(hdr.count())
                if not hdr.isSectionHidden(hdr.logicalIndex(v))]

    def _columns_changed(self):
        self.model.set_visible_columns(self.visible_columns())

    def toggle_column(self, col, show=None):
        hdr = self.details.header()
        if col == NAME:
            return
        show = hdr.isSectionHidden(col) if show is None else show
        if show and hdr.isSectionHidden(col):
            hdr.moveSection(hdr.visualIndex(col), hdr.count() - 1)   # new columns go on the right
        hdr.setSectionHidden(col, not show)
        if show and hdr.sectionSize(col) < 30:
            hdr.resizeSection(col, self.fontMetrics().averageCharWidth() * COLUMNS[col].width)
        self._columns_changed()

    def choose_columns(self):
        d = ChooseColumnsDialog(set(self.visible_columns()), self)
        if d.exec():
            chosen = d.chosen()
            for i in range(len(COLUMNS)):
                self.toggle_column(i, i in chosen)

    def size_columns_to_fit(self):
        for c in self.visible_columns():
            self.details.resizeColumnToContents(c)

    def fill_columns_menu(self, m, around=None):
        hdr = self.details.header()
        shown = set(self.visible_columns())
        for key in COMMON:
            col = index_of(key)
            a = m.addAction(COLUMNS[col].title, lambda c=col: self.toggle_column(c))
            a.setCheckable(True)
            a.setChecked(col in shown)
            a.setEnabled(col != NAME)
        extra = [c for c in shown if COLUMNS[c].key not in COMMON]
        for col in extra:      # other columns already showing, so they can be unticked here
            a = m.addAction(COLUMNS[col].title, lambda c=col: self.toggle_column(c))
            a.setCheckable(True)
            a.setChecked(True)
        m.addSeparator()
        if around is not None and around >= 0:
            m.addAction("Size column to fit", lambda: self.details.resizeColumnToContents(around))
        m.addAction("Size all columns to fit", self.size_columns_to_fit)
        if self.model.filters:
            m.addAction("Clear all filters", self.clear_filters)
        m.addSeparator()
        m.addAction("More…", self.choose_columns)
        del hdr

    def _header_menu(self, pos):
        hdr = self.details.header()
        m = QMenu(self)
        self.fill_columns_menu(m, hdr.logicalIndexAt(pos))
        m.exec(hdr.mapToGlobal(pos))

    def _filter_popup(self, col, pos):
        values = self.model.filter_values(col)
        selected = self.model.filters.get(col, set())
        pop = FilterPopup(COLUMNS[col].title, values, selected,
                          lambda labels, c=col: self._set_filter(c, labels), self)
        pop.move(pos)
        pop.show()
        self._filter_pop = pop

    def _set_filter(self, col, labels):
        self.model.set_filter(col, labels)
        self._update_status()

    def clear_filters(self):
        self.model.clear_filters()
        self._update_status()

    def _sync_filter_marks(self):
        hdr = self.details.header()
        hdr.filtered = set(self.model.filters)
        hdr.viewport().update()

    # -- trash and archives --------------------------------------------------------

    def in_trash(self):
        loc = self.current_location() or ""
        return pth.is_fs(loc) and (fsinfo.realpath(loc) == fsinfo.realpath(TRASH) or
                                        os.path.basename(os.path.dirname(loc)).startswith(".Trash"))

    def restore(self, paths):
        errors = []
        for p in paths:
            try:
                fileops.restore_from_trash(p)
            except OSError as exc:
                errors.append("%s: %s" % (os.path.basename(p), exc.strerror or exc))
        if errors:
            QMessageBox.warning(self, "Restore", "\n".join(errors[:15]))
        self.status.setText("Restored %d item%s" % (len(paths) - len(errors),
                                                    "" if len(paths) - len(errors) == 1 else "s"))

    def extract(self, path):
        self.status.setText("Extracting %s…" % os.path.basename(path))
        run_async(self, lambda: fileops.extract_archive(path), lambda dest, err: (
            QMessageBox.warning(self, "Extract", "Couldn't extract: %s" % err) if err
            else (self.status.setText("Extracted to %s" % os.path.basename(dest)),
                  self.select_paths([dest]))))

    def compress(self, paths):
        if not paths:
            return
        folder = os.path.dirname(paths[0])
        base = os.path.splitext(os.path.basename(paths[0]))[0] if len(paths) == 1 else \
            os.path.basename(folder) or "Archive"
        name = base + ".zip"
        if fsinfo.exists(os.path.join(folder, name)):
            name = fileops.unique_name(folder, name, "n")
        target = os.path.join(folder, name)
        self.status.setText("Compressing…")
        run_async(self, lambda: fileops.make_zip(paths, target), lambda r, err: (
            QMessageBox.warning(self, "Compress", "Couldn't create the ZIP file: %s" % err) if err
            else (self.undo_stack.append({"kind": "create", "path": target}),
                  self.select_paths([target]))))

    def toggle_preview(self):
        on = not self.preview.isVisible()
        self.preview.setVisible(on)
        self.cmd_details_pane.setChecked(on)
        self.sb_preview.setChecked(on)
        self.settings.setValue("explorer/preview", on)
        self._selection_changed()

    def toggle_nav(self):
        on = not self.nav.isVisible()
        self.nav.setVisible(on)
        self.settings.setValue("explorer/nav", on)

    def toggle_hidden(self):
        self.settings.setValue("explorer/show_hidden",
                               not explorer_setting(self.settings, "show_hidden", False))
        self._apply_hidden()

    def toggle_ext(self):
        show = not explorer_setting(self.settings, "show_ext", True)
        self.settings.setValue("explorer/show_ext", show)
        self.model.hide_ext = not show
        self.model.layoutChanged.emit()

    def _apply_hidden(self):
        self.model.set_show_hidden(explorer_setting(self.settings, "show_hidden", False))

    def _add_view_all_action(self, menu):
        from caracal.explorer import viewprefs
        if viewprefs.per_folder_view(self.settings):
            menu.addSeparator()
            menu.addAction("Use this view for all folders", self.apply_view_to_all)

    def apply_view_to_all(self):
        """Like Explorer's "Apply to folders": the current view everywhere, and folders
        forget the views they remembered."""
        from caracal.explorer import viewprefs
        viewprefs.apply_view_to_all(self.settings, self.view_mode, self._icon_size)
        self.status.setText("All folders now open in this view.")

    def _fill_view_menu(self):
        m = self.view_menu
        m.clear()
        for key, (label, _s) in VIEW_MODES.items():
            a = m.addAction(label, lambda k=key: self.set_view(k))
            a.setCheckable(True)
            a.setChecked(self.view_mode == key)
        self._add_view_all_action(m)
        m.addSeparator()
        g = m.addMenu("Group by")
        self.fill_group_menu(g)
        th = m.addMenu("Theme")
        self.fill_theme_menu(th)
        show = m.addMenu("Show")
        for label, on, fn in (("Navigation pane", self.nav.isVisible(), self.toggle_nav),
                              ("Preview pane", self.preview.isVisible(), self.toggle_preview),
                              ("Split view (Ctrl+Shift+S)", self.other is not None,
                               lambda: self.set_split(self.other is None)),
                              ("File name extensions", not self.model.hide_ext, self.toggle_ext),
                              ("Hidden items", explorer_setting(self.settings, "show_hidden", False),
                               self.toggle_hidden)):
            if label.startswith("Split view") and not features.on("features/split_view"):
                continue
            a = show.addAction(label, fn)
            a.setCheckable(True)
            a.setChecked(on)
        if self.other_side() is not None:
            show.addAction("Swap sides", self.swap_sides)
            if features.on("features/compare"):
                show.addAction("Compare the two sides", self.compare_sides)

    def _fill_sort_menu(self):
        m = self.sort_menu
        m.clear()
        self.fill_sort_menu(m)

    def _column_choices(self, m, current, pick, with_none=False):
        """Visible columns first, then every other column under More (by category)."""
        if with_none:
            a = m.addAction("(None)", lambda: pick(-1))
            a.setCheckable(True)
            a.setChecked(current == -1)
        shown = self.visible_columns()
        for c in shown:
            a = m.addAction(COLUMNS[c].title, lambda c=c: pick(c))
            a.setCheckable(True)
            a.setChecked(current == c)
        more = m.addMenu("More")
        for cat in CATEGORIES:
            rest = [i for i, col in enumerate(COLUMNS) if col.category == cat and i not in shown]
            if not rest:
                continue
            sub = more.addMenu(cat) if cat != "General" else more
            for c in rest:
                a = sub.addAction(COLUMNS[c].title, lambda c=c: pick(c))
                a.setCheckable(True)
                a.setChecked(current == c)
        more.addSeparator()
        more.addAction("Choose columns…", self.choose_columns)

    def fill_sort_menu(self, m, with_group=True):
        col = self.details.header().sortIndicatorSection()
        order = self.details.header().sortIndicatorOrder()
        self._column_choices(m, col, lambda c: self.details.sortByColumn(c, order))
        m.addSeparator()
        for o, label in ((Qt.AscendingOrder, "Ascending"), (Qt.DescendingOrder, "Descending")):
            a = m.addAction(label, lambda o=o: self.details.sortByColumn(col, o))
            a.setCheckable(True)
            a.setChecked(order == o)
        if with_group:
            m.addSeparator()
            g = m.addMenu("Group by")
            self.fill_group_menu(g)

    def fill_group_menu(self, m):
        current = index_of(self._folder_pref("group", "none"))
        self._column_choices(m, current, lambda c: self.set_group(
            "none" if c < 0 else COLUMNS[c].key), with_none=True)

    def _fill_more_menu(self):
        m = self.more_menu
        m.clear()
        a = m.addAction("Undo", self.undo)
        a.setEnabled(bool(self.undo_stack))
        if features.on("features/file_history"):
            m.addAction("File history…", self.file_history)
        m.addSeparator()
        m.addAction("Select all", self.select_all)
        m.addAction("Select none", lambda: self.current_view().clearSelection())
        m.addAction("Invert selection", self.invert_selection)
        m.addSeparator()
        loc = self.current_location()
        if loc and loc not in PSEUDO:
            m.addAction(theme.get().icon("pin"), "Pin to Quick access", lambda: self.pin(loc))
            m.addAction(theme.get().icon("terminal"), "Open in terminal", lambda: self.open_terminal(loc))
            m.addAction("Copy path", lambda: QApplication.clipboard().setText(loc))
            m.addAction(theme.get().icon("properties"), "Properties", self.properties)
            m.addSeparator()
        m.addAction(theme.get().icon("add-location"), "Add network location…",
                    lambda: self.add_network_location())
        m.addAction(theme.get().icon("network"), "Manage network drives…", self.ctl.show_window)
        m.addAction(theme.get().icon("refresh"), "Check network mounts…", self.ctl.show_mount_check)
        m.addAction(theme.get().icon("search"), "Instant search (all indexed drives)…",
                    lambda: self.ctl.open_search())
        if loc and fsinfo.realpath(loc) == fsinfo.realpath(TRASH):
            m.addAction(theme.get().icon("trash"), "Empty Trash", self.empty_trash)
        m.addSeparator()
        m.addAction(theme.get().icon("settings"), "Options", self.ctl.preferences)
        m.addAction("Check for updates…", self.ctl.check_updates)
        m.addAction("What's new (changelog)", self.ctl.show_changelog)
        m.addSeparator()
        m.addAction("Exit Caracal (stop background tasks)", self.ctl.request_exit)

    # ======================================================================
    # tile pages
    # ======================================================================

    def _record_visit(self, loc):
        if not features.on("features/frequent"):
            return
        try:
            visits = json.loads(self.settings.value("explorer/visits", "{}") or "{}")
        except ValueError:
            visits = {}
        visits[loc] = visits.get(loc, 0) + 1
        if len(visits) > 300:   # keep the most used
            visits = dict(sorted(visits.items(), key=lambda kv: -kv[1])[:200])
        self.settings.setValue("explorer/visits", json.dumps(visits))

    def frequent_folders(self, limit=8):
        if not features.on("features/frequent"):
            return []
        try:
            visits = json.loads(self.settings.value("explorer/visits", "{}") or "{}")
        except ValueError:
            return []
        skip = set(self.nav.pinned) | {p for _n, p, _i in places.user_dirs()} | \
            {os.path.expanduser("~"), "/"}
        out = [p for p, _n in sorted(visits.items(), key=lambda kv: -kv[1])
               if p not in skip and fsinfo.isdir_or_assume(p)]
        return out[:limit]

    def _show_page(self, loc):
        sections = []
        if loc == "caracal:home":
            pinned = [Tile(p, theme.get().icon("folder"), pth.name(p) or p,
                           p.replace(os.path.expanduser("~"), "~"))
                      for p in self.nav.pinned if fsinfo.isdir_or_assume(p)]
            folders = [Tile(path, theme.get().icon({"user-desktop": "desktop",
                                                     "folder-download": "downloads",
                                                     "folder-documents": "documents",
                                                     "folder-pictures": "pictures",
                                                     "folder-music": "music",
                                                     "folder-videos": "videos"}.get(icon, "folder")),
                            name, "Stored locally")
                       for name, path, icon in places.user_dirs()]
            recent = [Tile(p, theme.file_info_icon(p), os.path.basename(p),
                           "%s · %s" % (os.path.dirname(p).replace(os.path.expanduser("~"), "~"),
                                        ago(ts)))
                      for p, ts in (recent_files(16, self.settings)
                                    if features.on("features/show_recent") else [])]
            frequent = [Tile(p, theme.get().icon("folder"), pth.name(p) or p,
                             p.replace(os.path.expanduser("~"), "~"))
                        for p in self.frequent_folders()]
            sections = [("Quick access", pinned + [t_ for t_ in folders
                                                   if t_.key not in self.nav.pinned]),
                        ("Frequent folders", frequent), ("Recent files", recent)]
        elif loc == "caracal:offline":
            from caracal import offline
            from caracal.explorer.navpane import offline_when
            items = [Tile(d["local"], theme.get().icon("folder"),
                          pth.name(d["local"]) or d["local"],
                          "%s · from %s" % (offline_when(offline.last_synced(d)), d["remote"]))
                     for d in offline.load(self.settings)]
            sections = [("Offline copies", items)] if items else [(
                "No offline copies yet — right-click a folder on a network drive → Keep a copy "
                "on this computer", [])]
        elif loc == "caracal:recent":
            items = [Tile(p, theme.file_info_icon(p), os.path.basename(p),
                          "%s · %s" % (os.path.dirname(p).replace(os.path.expanduser("~"), "~"),
                                       ago(ts)))
                     for p, ts in recent_files(150, self.settings)]
            sections = [("Recent files", items)]
        elif loc == "caracal:tags":
            from caracal.explorer import tags
            table = tags.colors(self.settings)
            items = [Tile("caracal:tag:" + n, _dot_icon(table.get(n.lower())) if table.get(n.lower())
                          else theme.get().icon("tag"), n.capitalize() if n.lower() in
                          tags.DEFAULT_COLORS else n, "%d items" % len(tags.tagged(self.settings, n,
                                                                                    check=False)))
                     for n in tags.in_use(self.settings)]
            sections = [("Tags", items)] if items else [("Nothing is tagged yet — right-click a "
                                                         "file → Tags", [])]
        elif loc.startswith("caracal:tag:"):
            from caracal.explorer import tags
            name = loc[len("caracal:tag:"):]
            self.tiles.set_sections([("Tagged “%s” — checking…" % name, [])])
            self.content.setCurrentWidget(self.tiles)

            def done(res, _err, loc=loc, name=name):
                paths, changed = res or ([], None)
                if changed is not None:
                    tags.save_items(self.settings, changed)
                if self.current_location() != loc:
                    return
                items = [Tile(p, theme.get().icon("folder") if fsinfo.isdir_or_assume(p)
                              else theme.file_info_icon(p), pth.name(p) or p,
                              os.path.dirname(p).replace(os.path.expanduser("~"), "~"))
                         for p in sorted(paths or [], key=lambda p: os.path.basename(p).lower())]
                self.tiles.set_sections(
                    [("Tagged “%s”" % name, items)] if items else
                    [("Nothing tagged “%s” (only items tagged in Caracal are listed)" % name, [])],
                    single_click=explorer_setting(self.settings, "single_click", False))
            items = tags._items(self.settings)
            run_async(self, lambda: tags.check_items(items, name), done)
            return
        elif loc == "caracal:thispc":
            folders = [Tile(path, theme.get().icon("folder"), name, "") for name, path, _i in
                       places.user_dirs()]
            drives = []
            for v in places.mounted_volumes():
                drives.append(Tile(v.path, theme.get().icon("drive-removable" if v.removable else "drive"),
                                   v.label, format_usage(v.used, v.size), v.used, v.size))
            for v in (places.unmounted_devices()
                      if explorer_setting(self.settings, "show_unmounted", True) else []):
                drives.append(Tile("device:" + v.device, theme.get().icon("drive-removable"),
                                   v.label, "%s · not mounted · double-click to open" %
                                   format_size(v.size)))
            sections = [("Folders", folders), ("Devices and drives", drives),
                        ("Network locations", self._net_tiles())]
        elif loc == "caracal:network":
            add = [Tile("net:add", theme.get().icon("add-location"), "Add network location",
                        "SMB, NFS, SFTP/SCP, FTP, WebDAV"),
                   Tile("net:browse", theme.get().icon("search"), "Browse the network",
                        "Find SMB/NFS servers and shares")]
            sections = [("Network locations", self._net_tiles()), ("", add)]
        self.tiles.set_sections(sections, single_click=explorer_setting(self.settings, "single_click", False))
        self.content.setCurrentWidget(self.tiles)

    def _net_tiles(self):
        tiles = []
        for d in self.ctl.drives:
            up = d.state in ("connected", "ready")
            usage = self.ctl._usage.get(d.id) if d.state == "connected" else None
            sub = format_usage(*usage) if usage else "%s · %s" % (d.remote, STATE_LABELS.get(d.state, d.state))
            kind = (self.nav.routes.get(d.spec.get("server", "")) or {}).get("kind")
            if kind and up and features.on("features/route_label"):
                sub += " · " + kind
            tiles.append(Tile("net:sys:" + d.id, theme.get().icon("drive-network" if up else "drive-network-offline"),
                              d.name, sub, *(usage or (None, None))))
        for l_ in self.nav.locations:
            up = l_.state == "connected"
            kind = (self.nav.routes.get(l_.spec.get("host", "")) or {}).get("kind")
            sub = "%s · %s" % (l_.remote, STATE_LABELS.get(l_.state, l_.state))
            if kind and up and features.on("features/route_label"):
                sub += " · " + kind
            tiles.append(Tile("net:user:" + l_.id, theme.get().icon("drive-network" if up else "drive-network-offline"),
                              l_.name, sub))
        return tiles

    def _tile_activated(self, key):
        if key == "net:browse":
            self.ctl.browse_and_add()
        else:
            self.go(key)

    def _tile_menu(self, key, pos):
        m = QMenu(self)
        m.addAction(theme.get().icon("open"), "Open", lambda: self._tile_activated(key))
        if pth.is_fs(key):
            m.addAction("Open in new tab", lambda: self.new_tab(key))
            m.addAction(theme.get().icon("pin"), "Pin to Quick access", lambda: self.pin(key))
            if key in self.nav.pinned:
                m.addAction("Unpin from Quick access", lambda: self.unpin(key))
            for v in places.mounted_volumes():
                if v.path == key and v.removable:
                    m.addAction(theme.get().icon("eject"), "Eject (safely remove)",
                                lambda p=key: self.eject(p))
            self._space_tools_menu(m, key)
            m.addAction(theme.get().icon("properties"), "Properties",
                        lambda: PropertiesDialog([key], self).exec())
        elif key.startswith("net:"):
            self._net_actions(m, key)
            self._net_space_tools(m, key)
        elif key.startswith("device:"):
            m.clear()
            self._device_menu(m, key)
        cur = self.current_location()
        if pth.is_fs(key) and cur.startswith("caracal:tag:"):
            name = cur[len("caracal:tag:"):]
            m.addSeparator()
            m.addAction("Open file location", lambda: (self.go(os.path.dirname(key)),
                                                       QTimer.singleShot(300, lambda: self.select_paths([key]))))
            m.addAction("Remove tag “%s”" % name, lambda: self.set_tag([key], name, False))
        if pth.is_fs(key) and self.current_location() in ("caracal:recent", "caracal:home") \
                and not fsinfo.isdir(key):
            from caracal.explorer import recent
            m.addSeparator()
            m.addAction("Open file location", lambda: (self.go(os.path.dirname(key)),
                                                       QTimer.singleShot(300, lambda: self.select_paths([key]))))
            m.addAction("Remove from Recent files", lambda: (recent.hide(self.settings, key),
                                                             self._show_page(self.current_location())))
            m.addAction("Clear recent files", lambda: (recent.clear(self.settings),
                                                       self._show_page(self.current_location())))
        m.exec(pos)

    # ======================================================================
    # network
    # ======================================================================

    def _drives_changed(self):
        """Re-read the network locations and their states. systemctl runs in a worker so
        a slow system (e.g. while the network changes) can't freeze the window."""
        if self._drives_inflight:
            self._drives_again = True
            return
        self._drives_inflight = True
        want_routes = features.on("features/route_label")
        servers = [d.spec.get("server", "") for d in self.ctl.drives]

        def work():
            fsinfo.invalidate()
            locs = user_mounts.load_locations()
            user_mounts.refresh_states(locs)
            routes = {}
            if want_routes:
                from caracal import netroute
                try:
                    routes = netroute.routes(servers + [l_.spec.get("host", "") for l_ in locs])
                except Exception:
                    routes = {}
            return locs, routes

        def done(res, _err):
            self._drives_inflight = False
            if res is not None:
                locs, routes = res
                self.nav.routes_next = routes
                self._apply_drives(locs)
            if self._drives_again:
                self._drives_again = False
                self._drives_changed()
        run_async(self, work, done, busy=False)

    def _apply_drives(self, locs):
        faster = dict(getattr(self.ctl, "faster", {}))
        routes = getattr(self.nav, "routes_next", None)
        if routes is None:
            routes = self.nav.routes
        self.nav.routes = routes
        sig = ([(d.id, d.name, d.state, fsinfo.is_mounted(d.mount_point)) for d in self.ctl.drives],
               [(l.id, l.name, l.state) for l in locs], sorted(faster.items()),
               sorted((h, r.get("kind"), r.get("dev")) for h, r in routes.items()))
        self.nav.faster = faster
        self.nav.locations = locs
        self.nav.drives = list(self.ctl.drives)
        pinned = self._load_pins()
        from caracal.explorer import savedsearch
        searches = savedsearch.load(self.settings)
        off = self._offline_nav_items()
        if sig != self._net_sig or pinned != self.nav.pinned or off != self.nav.offline or \
                searches != getattr(self.nav, "saved_searches", None):
            self._net_sig = sig
            self.nav.pinned = pinned
            self.nav.offline = off
            self.nav.saved_searches = searches
            self._rebuild_nav()
            loc = self.current_location()
            self.update_window_icon()   # a drive's own icon, now that the drives are known
            if loc in ("caracal:thispc", "caracal:network") and not self.searching:
                self._show_page(loc)

    def _offline_nav_items(self):
        from caracal import offline
        if not features.on("features/offline_copies") or not features.on("features/offline_nav"):
            return []
        return [(d["local"], d["remote"], offline.last_synced(d))
                for d in offline.load(self.settings)]

    def refresh_offline_nav(self):
        off = self._offline_nav_items()
        if off != self.nav.offline:
            self.nav.offline = off
            self._rebuild_nav()
        if self.current_location() == "caracal:offline" and not self.searching:
            self._show_page("caracal:offline")

    def _nav_menu(self, loc, pos):
        t = theme.get()
        m = QMenu(self)
        if pth.is_fs(loc):
            m.addAction(t.icon("open"), "Open", lambda: self.go(loc))
            m.addAction("Open in new tab", lambda: self.new_tab(loc))
            m.addAction("Open in new window", lambda: self.ctl.open_explorer(loc))
            m.addSeparator()
            if loc in self.nav.pinned:
                m.addAction(t.icon("pin"), "Unpin from Quick access", lambda: self.unpin(loc))
            else:
                m.addAction(t.icon("pin"), "Pin to Quick access", lambda: self.pin(loc))
            self._index_menu(m, loc)
            if fsinfo.realpath(loc) != fsinfo.realpath(TRASH):
                self._space_tools_menu(m, loc, sure=True)
            m.addAction(t.icon("terminal"), "Open in terminal", lambda: self.open_terminal(loc))
            if features.on("features/offline_copies"):
                from caracal import offline
                pair = offline.find(self.settings, loc)
                if pair is not None and pair["local"] == loc:
                    m.addSeparator()
                    self._offline_menu(m, loc)
            for v in places.mounted_volumes():
                if v.path == loc and v.removable:
                    m.addSeparator()
                    m.addAction(t.icon("eject"), "Eject (safely remove)",
                                lambda p=loc: self.eject(p))
            if fsinfo.realpath(loc) == fsinfo.realpath(TRASH):
                m.addAction(t.icon("trash"), "Empty Trash", self.empty_trash)
            m.addAction(t.icon("properties"), "Properties", lambda: PropertiesDialog([loc], self).exec())
        elif loc.startswith("device:"):
            self._device_menu(m, loc)
        elif loc.startswith("search:"):
            self._saved_search_menu(m, loc)
        elif loc.startswith("net:sys:") or loc.startswith("net:user:"):
            self._net_actions(m, loc)
            mp = self._net_mount_point(loc)
            if mp and fsinfo.is_mounted(mp):
                self._index_menu(m, mp)
            self._net_space_tools(m, loc)
        elif loc in ("caracal:home", "caracal:thispc", "caracal:network", "caracal:tags",
                     "caracal:offline") or loc.startswith("caracal:tag:"):
            m.addAction(t.icon("open"), "Open", lambda: self.go(loc))
            m.addAction("Open in new tab", lambda: self.new_tab(loc))
            if loc == "caracal:offline":
                m.addAction(t.icon("refresh"), "Sync all offline copies now",
                            lambda: self.ctl.sync_offline(
                                force=True, done_cb=lambda *_a: self.refresh_offline_nav()))
        # Hide this item
        hide_key = "trash" if loc in (TRASH, "trash:") else loc
        hideable = {e[1] for e in self.nav.entries()}
        if hide_key in hideable:
            m.addAction("Hide from navigation pane", lambda: self._set_nav_hidden(hide_key, True))
        # Network: map / add locations (always available)
        if not m.isEmpty():
            m.addSeparator()
        m.addAction(t.icon("drive-network"), "Map network drive (SMB / NFS)…",
                    lambda: self.ctl.add_drive())
        m.addAction(t.icon("add-location"), "Add network location (SFTP, FTP, WebDAV)…",
                    lambda: self.add_network_location())
        m.addAction(t.icon("search"), "Browse the network…", self.ctl.browse_and_add)
        m.addAction(t.icon("network"), "Manage network drives…", self.ctl.show_window)
        m.addAction(t.icon("refresh"), "Check network mounts…", self.ctl.show_mount_check)
        if not pth.WINDOWS:
            m.addAction("NFS access rule generator…", lambda: self.ctl.nfs_rule(None, self))
        m.addAction("Import rclone mounts…", self.import_rclone_mounts)
        m.addSeparator()
        show = m.addMenu("Show in navigation pane")
        for label, key in self.nav.entries():
            a = show.addAction(label, lambda k=key: self._set_nav_hidden(k, k not in self.nav.hidden))
            a.setCheckable(True)
            a.setChecked(key not in self.nav.hidden)
        show.addSeparator()
        show.addAction("Show everything", self._show_all_nav)
        a = m.addAction("Expand to open folder", lambda: self.settings.setValue(
            "explorer/nav_follow", not explorer_setting(self.settings, "nav_follow", True)))
        a.setCheckable(True)
        a.setChecked(explorer_setting(self.settings, "nav_follow", True))
        a = m.addAction("Collapse folders you've left", lambda: self.settings.setValue(
            "explorer/nav_collapse", not explorer_setting(self.settings, "nav_collapse", True)))
        a.setCheckable(True)
        a.setChecked(explorer_setting(self.settings, "nav_collapse", True))
        a = m.addAction("Scroll to the open folder", lambda: self.settings.setValue(
            "explorer/nav_scroll", not explorer_setting(self.settings, "nav_scroll", False)))
        a.setCheckable(True)
        a.setChecked(explorer_setting(self.settings, "nav_scroll", False))
        a.setToolTip("Off: the navigation pane only scrolls when you scroll it.")
        m.exec(pos)

    def _net_space_tools(self, m, key):
        """Find duplicates and Space map for a connected network drive."""
        mp = self._net_mount_point(key)
        if mp and fsinfo.is_mounted(mp):
            m.addSeparator()
            self._space_tools_menu(m, mp, sure=True)

    def _net_mount_point(self, key):
        if key.startswith("net:sys:"):
            d = next((d for d in self.ctl.drives if d.id == key[8:]), None)
            return d.mount_point if d else None
        l_ = next((l for l in self.nav.locations if l.id == key[9:]), None)
        return l_.mount_point if l_ else None

    def _load_nav_hidden(self):
        try:
            return set(json.loads(self.settings.value("explorer/nav_hidden", "[]") or "[]"))
        except ValueError:
            return set()

    def _set_nav_hidden(self, key, hidden):
        h = self._load_nav_hidden()
        (h.add if hidden else h.discard)(key)
        self.settings.setValue("explorer/nav_hidden", json.dumps(sorted(h)))
        self.nav.hidden = h
        self._rebuild_nav()

    def _show_all_nav(self):
        self.settings.setValue("explorer/nav_hidden", "[]")
        self.nav.hidden = set()
        self._rebuild_nav()

    def _net_actions(self, m, key):
        if key.startswith("net:sys:"):
            d = next((d for d in self.ctl.drives if d.id == key[8:]), None)
            if not d:
                return
            m.addAction("Open in new tab", lambda: self._open_net_in_tab(key))
            if d.state not in ("connected",):
                m.addAction(theme.get().icon("connect"), "Connect", lambda: self.ctl._run_on(d, "connect"))
            if d.state != "disconnected":
                m.addAction(theme.get().icon("disconnect"), "Disconnect",
                            lambda: self.ctl._run_on(d, "disconnect"))
            fast = getattr(self.ctl, "faster", {}).get(d.id)
            if fast:
                m.addAction(theme.get().icon("drive-network"),
                            "Faster connection available: switch to NFS (%s)…" % fast,
                            lambda: self.ctl.switch_to_faster(d, fast))
            elif d.kind in ("smb", "nfs") and callable(getattr(self.ctl, "switch_protocol", None)) \
                    and not pth.WINDOWS:
                other = "nfs" if d.kind == "smb" else "smb"
                m.addAction(theme.get().icon("drive-network"),
                            "Switch to NFS (faster)…" if other == "nfs"
                            else "Switch to SMB (user name and password)…",
                            lambda: self.ctl.switch_protocol(d, other))
            if d.kind == "nfs" and not pth.WINDOWS:
                m.addAction("NFS access rule (lock to my computers)…",
                            lambda: self.ctl.nfs_rule(d, self))
            if d.spec.get("wol_mac") and features.on("features/wake_on_lan"):
                m.addAction("Wake the server", lambda: self.ctl.wake_server(d))
            m.addSeparator()
            if features.on("features/drive_health"):
                m.addAction("Drive health…", lambda: self.ctl.show_health(d, self))
            m.addAction(theme.get().icon("properties"), "Edit…", lambda: self.ctl.edit_drive_obj(d))
            m.addAction(theme.get().icon("delete"), "Remove…", lambda: self.ctl.remove_drive_obj(d))
        else:
            l_ = next((l for l in self.nav.locations if l.id == key[9:]), None)
            if not l_:
                return
            m.addAction("Open in new tab", lambda: self._open_net_in_tab(key))
            if l_.state != "connected":
                m.addAction(theme.get().icon("connect"), "Connect", lambda: self._connect_user(l_))
            else:
                m.addAction(theme.get().icon("disconnect"), "Disconnect",
                            lambda: self._disconnect_user(l_))
            if l_.kind in user_mounts.RCLONE_KINDS and l_.spec.get("vfs_full", True):
                m.addSeparator()
                st = self._vfs_stats.get(l_.id)
                if st:
                    info = m.addAction(self._vfs_text(l_, st))
                    info.setEnabled(False)
                m.addAction("Free up space", lambda: self._free_up_space(l_))
                if l_.state == "connected":
                    m.addAction("Always keep on this device",
                                lambda: self.keep_on_device(l_.mount_point))
                if features.on("features/uploads_list"):
                    m.addAction("Uploads…", lambda: self.show_uploads([l_]))
            from caracal import private
            if features.on("features/private_folder") and private.can_add(l_):
                m.addAction("Add a private (encrypted) folder…", lambda: self.add_private_folder(l_))
            from caracal import cloudapi
            if cloudapi.supported(l_) and l_.state == "connected" and \
                    features.on("features/server_versions"):
                m.addAction("Recycle bin on the server…", lambda: self.server_trash(l_))
            if l_.spec.get("imported_from"):
                m.addAction("Hand back to the original rclone setup…", lambda: self._hand_back(l_))
            m.addSeparator()
            dup = next((d for d in getattr(self, "_dups", []) if d["loc"].id == l_.id), None)
            if dup:
                m.addAction("Mounted twice: keep just one…",
                            lambda: self.ctl.merge_duplicate(dup, self))
            m.addAction("Move to another folder…", lambda: self.ctl.move_location(l_, self))
            if features.on("features/drive_health"):
                m.addAction("Drive health…", lambda: self.ctl.show_health(l_, self))
            m.addAction(theme.get().icon("properties"), "Edit…", lambda: self.add_network_location(edit=l_))
            m.addAction(theme.get().icon("delete"), "Remove…", lambda: self._remove_user(l_))

    def _open_net_in_tab(self, key):
        self.new_tab("caracal:network")
        self.go(key)

    def _connect_then(self, d, path):
        self.status.setText("Connecting %s…" % d.name)
        self.ctl._run_on(d, "connect")

        def check(tries=40):
            dd = next((x for x in self.ctl.drives if x.id == d.id), None)
            if dd and dd.state in ("connected", "ready"):
                self.go(path)
            elif tries > 0 and self.ctl.helper.busy or (dd and dd.state == "connecting"):
                QTimer.singleShot(500, lambda: check(tries - 1))
        QTimer.singleShot(800, check)

    def _connect_user(self, l_, then_open=False):
        from caracal import netaware
        mac = l_.spec.get("wol_mac") if features.on("features/wake_on_lan") else ""

        def connect():
            if mac:
                host, port = netaware.server_of(l_.spec)
                if host:
                    netaware.wake_and_wait(mac, host, port)
            return user_mounts.connect(l_)

        def done(_r, err):
            self._drives_changed()
            if err:
                detail = user_mounts.last_error(l_)
                QMessageBox.warning(self, "Explorer", "Couldn't connect %s.\n\n%s"
                                    % (l_.name, detail or err))
            elif then_open:
                self._wait_mounted(l_.mount_point, 30)
        self.status.setText(("Waking and connecting %s…" if mac else "Connecting %s…") % l_.name)
        run_async(self, connect, done)

    def _wait_mounted(self, mp, tries):
        if fsinfo.is_mounted(mp):
            self._drives_changed()
            self.go(mp)
        elif tries > 0:
            QTimer.singleShot(500, lambda: self._wait_mounted(mp, tries - 1))
        else:
            self.status.setText("The location didn't connect. Check its log with Edit… or try again.")

    def _user_op(self, fn, l_, label):
        self.status.setText(label + "…")
        run_async(self, lambda: fn(l_), lambda _r, err: (
            QMessageBox.warning(self, "Explorer", str(err)) if err else None,
            self._drives_changed()))

    # -- files on demand (rclone locations) -------------------------------------------------

    def _vfs_text(self, l_, st):
        pending = st["uploading"] + st["queued"]
        used = max(st["used"], st.get("disk", 0))
        text = "On this device: %s of %d GB" % (format_size(used), l_.spec.get("cache_gb", 20))
        if pending:
            text += " · ⇡ %d uploading" % pending
        if st.get("errored"):
            text += " · ⚠ %d failed" % st["errored"]
        return text

    def _poll_vfs(self):
        """Cache use / pending uploads of connected files-on-demand locations (every 15 s)."""
        locs = [l for l in self.nav.locations if l.state == "connected"
                and l.kind in user_mounts.RCLONE_KINDS and l.spec.get("vfs_full", True)]
        if not locs or getattr(self, "_vfs_polling", False):
            return
        self._vfs_polling = True

        def work():
            out = {}
            for l_ in locs:
                st = user_mounts.cache_stats(l_.id)
                if st is not None:
                    st["disk"] = user_mounts.cache_size_on_disk(l_.id)
                    out[l_.id] = st
            return out

        def done(res, _err):
            self._vfs_polling = False
            if not shiboken6.isValid(self):
                return
            self._vfs_stats = res or {}
            self._update_sync()
            self.nav.vfs_text = {i: self._vfs_text(next(l for l in locs if l.id == i), st)
                                 for i, st in self._vfs_stats.items()}
            self.nav.refresh_tooltips()
        run_async(self, work, done)

    def _disconnect_user(self, l_):
        pending = user_mounts.pending_uploads(l_.id) if l_.kind in user_mounts.RCLONE_KINDS else 0
        if pending and QMessageBox.question(
                self, "Explorer", "%d file%s on %s %s finished uploading.\n\nDisconnect "
                "anyway? Caracal waits up to 2 minutes for them; anything left uploads the "
                "next time you connect." % (pending, "" if pending == 1 else "s", l_.name,
                                            "hasn't" if pending == 1 else "haven't")) \
                != QMessageBox.Yes:
            return
        self._user_op(user_mounts.disconnect, l_, "Disconnecting %s" % l_.name)

    def _free_up_space(self, l_):
        if QMessageBox.question(
                self, "Explorer", "Remove the downloaded copies of %s's files from this computer?"
                "\n\nEverything stays listed and downloads again when you open it. Files that "
                "haven't finished uploading are never removed." % l_.name) != QMessageBox.Yes:
            return

        def done(_r, err):
            if err:
                QMessageBox.warning(self, "Explorer", str(err))
            else:
                self.status.setText("Freed up space on %s." % l_.name)
            self._drives_changed()
        self.status.setText("Freeing up space on %s…" % l_.name)
        run_async(self, lambda: user_mounts.free_up_space(l_), done)

    def _update_sync(self):
        """Sync status marks for the files of a files-on-demand folder."""
        root = self.model.root
        l_ = self._on_demand_location(root) if root else None
        self.model.sync_marks = features.on("features/sync_status")
        if l_ is None or l_.state != "connected" or not (
                self.model.sync_marks or self._server_thumbs(l_) is not None):
            self.model.server_thumb = None
            if getattr(self.model, "sync", None):
                self.model.set_sync({})
            return
        self.model.server_thumb = self._server_thumbs(l_)
        if getattr(self, "_syncstat_busy", False):
            return
        self._syncstat_busy = True
        names = [e.name for e in self.model.all_entries if not e.is_dir]
        from caracal import cloudfiles

        def done(res, _err):
            self._syncstat_busy = False
            if shiboken6.isValid(self) and self.model.root == root:
                self.model.set_sync(res or {})
        run_async(self, lambda: cloudfiles.statuses(l_, root, names), done, busy=False)

    def _server_thumbs(self, l_):
        """fetch(path, edge) -> image bytes from a Nextcloud/FileRun server, or None."""
        from caracal import cloudapi
        if not cloudapi.supported(l_) or not features.on("features/server_thumbs"):
            return None
        cache = self.__dict__.setdefault("_cloud_accounts", {})
        lock = self.__dict__.setdefault("_cloud_lock", threading.Lock())

        def fetch(path, edge):
            with lock:
                acc = cache.get(l_.id)
                if acc is None:
                    try:
                        acc = cache[l_.id] = cloudapi.Account(l_)
                    except cloudapi.ApiError:
                        cache[l_.id] = False
                        return None
            if acc is False:
                return None
            try:
                return acc.thumbnail(path, edge)
            except cloudapi.ApiError:
                return None
        return fetch

    def _share_menu(self, m, paths):
        from caracal.explorer import sharelink
        if not self.in_trash() and sharelink.available(paths, self.nav.locations):
            m.addAction("Share link…", lambda: self.share_link(paths))

    def _cloud_menu(self, m, l_, one):
        from caracal import cloudapi
        if not cloudapi.supported(l_):
            return
        if features.on("features/server_versions") and not fsinfo.isdir(one):
            m.addAction("Previous versions…", lambda: self.previous_versions(l_, one))

    def add_private_folder(self, base):
        from caracal.explorer.cloudui import PrivateFolderDialog
        dlg = PrivateFolderDialog(self, base)
        if dlg.exec() and dlg.created is not None:
            self._drives_changed()
            self.status.setText("Created %s. Anything you put in it is encrypted before it "
                                "uploads." % dlg.created.name)
            QTimer.singleShot(1500, lambda: self._wait_mounted(dlg.created.mount_point, 30))

    def _print_menu(self, m, paths):
        """Right-click → Print (Windows: the app's own print command; Linux: CUPS)."""
        if not features.on("features/print") or self.in_trash():
            return
        from caracal.explorer import printing
        files = [p for p in paths[:50] if not fsinfo.is_unresponsive(p) and printing.can_print(p)]
        if files:
            m.addAction(theme.get().icon("print"), "Print",
                        lambda: printing.print_files(self, files, getattr(self.ctl, "notify", None)))

    def _picture_menu(self, m, paths):
        from caracal.explorer import pictures
        pics = [p for p in paths if pictures.editable(p)]
        if not pics or not features.on("features/picture_actions"):
            return
        sub = m.addMenu("Picture")
        sub.addAction("Rotate right", lambda: self.picture_action("rotate", pics, 90))
        sub.addAction("Rotate left", lambda: self.picture_action("rotate", pics, -90))
        rs = sub.addMenu("Make a smaller copy")
        for edge in pictures.SIZES:
            rs.addAction("%d px" % edge, lambda e=edge: self.picture_action("resize", pics, e))
        if not features.on("features/convert_menu"):   # Convert to ▸ does this and more
            cv = sub.addMenu("Save a copy as")
            for key, label in (("jpg", "JPEG"), ("png", "PNG"), ("webp", "WebP")):
                cv.addAction(label, lambda k=key: self.picture_action("convert", pics, k))

    def _video_menu(self, m, paths):
        """Right-click videos → Video → Rotate (lossless, ffmpeg)."""
        from caracal.explorer import videorotate
        vids = [p for p in paths if videorotate.is_rotatable(p) and not fsinfo.is_unresponsive(p)]
        if not vids or not features.on("features/video_rotate") or self.in_trash():
            return
        sub = m.addMenu("Video")
        sub.addAction("Rotate right", lambda: self.rotate_videos(vids, 90))
        sub.addAction("Rotate left", lambda: self.rotate_videos(vids, -90))
        sub.addAction("Rotate 180°", lambda: self.rotate_videos(vids, 180))

    def rotate_videos(self, paths, clockwise):
        from caracal.explorer import videorotate
        if not videorotate.ffmpeg():
            from caracal.explorer import convertui
            if os.name == "nt" or os.path.exists(convertui._helper_path()):
                convertui.install_then(self, ["ffmpeg"],
                                       lambda: self.rotate_videos(paths, clockwise))
            else:
                QMessageBox.information(self, "Rotate video", "Turning videos needs ffmpeg. "
                                        "Install it with your package manager and try again.")
            return
        slow = [p for p in paths if not videorotate.lossless(p)]
        if slow:
            names = ", ".join(os.path.basename(p) for p in slow[:3]) + (" …" if len(slow) > 3 else "")
            if QMessageBox.question(
                    self, "Rotate video",
                    "%s can't be turned without re-encoding: AVI, WMV and similar files have "
                    "no rotation setting.\n\nCaracal can make a turned copy as MP4 (high "
                    "quality H.264) next to the original, which stays as it is. That takes a "
                    "while for long videos.\n\nMake the turned cop%s?"
                    % (names, "y" if len(slow) == 1 else "ies"),
                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes) != QMessageBox.Yes:
                paths = [p for p in paths if videorotate.lossless(p)]
                if not paths:
                    return
        n = len(paths)
        if self.job_bar.active:
            QMessageBox.information(self, "Rotate video", "Videos are being turned already: "
                                    "wait for that to finish, or click it at the bottom right to "
                                    "stop it.")
            return
        bar = self.job_bar
        bar.start("Turning %d video%s" % (n, "" if n == 1 else "s"))

        def done(res, err):
            if not shiboken6.isValid(self):
                return
            bar.finish()
            made, errors, copies = res if res else ([], [str(err)], [])
            for c in copies:
                self.undo_stack.append({"kind": "create", "path": c})
            if copies:
                QTimer.singleShot(400, self, lambda: self.select_paths(copies))
            self.status.setText("Turned %d video%s.%s" % (
                len(made), "" if len(made) == 1 else "s",
                (" %d couldn't be done." % len(errors)) if errors else "")
                + (" Stopped." if bar.cancelled else ""))
            if errors:
                QMessageBox.warning(self, "Rotate video", "\n".join(errors[:10]))
            for p in made:
                self.model._thumbs.pop(p, None)
            self.refresh()
        run_async(self, lambda: videorotate.run_many(paths, clockwise, bar.report,
                                                     lambda: bar.cancelled), done, busy=False)

    def picture_action(self, action, paths, arg):
        from caracal.explorer import pictures
        fn = {"rotate": pictures.rotate, "resize": pictures.resize, "convert": pictures.convert}[action]
        self.status.setText("Working on %d picture%s…" % (len(paths), "" if len(paths) == 1 else "s"))

        def done(res, err):
            if not shiboken6.isValid(self):
                return
            made, errors = res if res else ([], [str(err)])
            if action != "rotate" and made:
                for p in made:
                    self.undo_stack.append({"kind": "create", "path": p})
            self.status.setText("%s %d picture%s.%s" % (
                {"rotate": "Turned", "resize": "Made smaller copies of",
                 "convert": "Saved copies of"}[action], len(made), "" if len(made) == 1 else "s",
                (" %d couldn't be done." % len(errors)) if errors else ""))
            if errors:
                QMessageBox.warning(self, "Picture", "\n".join(errors[:10]))
            self.model._thumbs.clear()
            self.refresh()
            if made and action != "rotate":
                QTimer.singleShot(400, self, lambda: self.select_paths(made))
        run_async(self, lambda: pictures.run_many(fn, paths, arg), done)

    def give_access(self, folder):
        from caracal.explorer.sharing import ShareDialog
        dlg = ShareDialog(self, folder)
        if dlg.exec() and dlg.result_text:
            self.status.setText(dlg.result_text)

    def share_link(self, paths):
        from caracal.explorer.sharelink import ShareLinkDialog
        dlg = ShareLinkDialog(self, paths, self.nav.locations, getattr(self.ctl, "notify", None),
                              self.settings)
        dlg.exec()
        dlg.deleteLater()

    def previous_versions(self, l_, path):
        from caracal.explorer.cloudui import VersionsDialog
        VersionsDialog(self, l_, path).exec()

    def server_trash(self, l_):
        from caracal.explorer.cloudui import TrashDialog
        TrashDialog(self, l_).exec()
        self.refresh()

    def show_uploads(self, locs=None):
        from caracal.explorer.cloudui import UploadsDialog
        locs = locs or [l for l in self.nav.locations if l.kind in user_mounts.RCLONE_KINDS]
        ctl = self.ctl
        UploadsDialog(self, locs, paused_fn=lambda: getattr(ctl, "uploads_paused", False),
                      resume_fn=getattr(ctl, "resume_uploads", None)).exec()

    def free_up(self, l_, path):
        """Remove this device's copy of one file or folder (it stays on the server)."""
        from caracal import cloudfiles
        name = pth.name(path) or l_.name
        if QMessageBox.question(
                self, "Explorer", "Remove this device's copy of “%s”?\n\nIt stays on %s and "
                "downloads again when you open it. %s briefly reconnects to do this."
                % (name, l_.name, l_.name)) != QMessageBox.Yes:
            return

        def done(freed, err):
            if not shiboken6.isValid(self):
                return
            if err:
                QMessageBox.warning(self, "Explorer", str(err))
            else:
                self.status.setText("Freed up %s from %s." % (format_size(freed or 0), name))
            self._update_sync()
        self.status.setText("Freeing up space…")
        run_async(self, lambda: cloudfiles.free_up_folder(l_, path), done)

    def _on_demand_location(self, path):
        """The files-on-demand location a path is inside, if any."""
        for l_ in getattr(self.nav, "locations", []):
            mp = l_.mount_point or ""
            if mp and l_.kind in user_mounts.RCLONE_KINDS and l_.spec.get("vfs_full", True) \
                    and pth.under(path, mp):
                return l_
        return None

    def keep_on_device(self, folder):
        """Download everything in a folder of a files-on-demand location into its cache."""
        name = pth.name(folder) or folder
        self._keep_cancel = False
        progress = {"n": 0, "b": 0}

        def work():
            return user_mounts.keep_on_device(
                folder, should_stop=lambda: self._keep_cancel,
                progress=lambda n, b: progress.update(n=n, b=b))
        timer = QTimer(self)
        timer.timeout.connect(lambda: self.status.setText(
            "Downloading %s to this device… %d files, %s" % (name, progress["n"],
                                                            format_size(progress["b"]))))
        timer.start(1000)

        def done(res, err):
            timer.stop()
            if not shiboken6.isValid(self):
                return
            if err:
                self.status.setText("Couldn't download %s: %s" % (name, err))
            else:
                self.status.setText("%s is on this device (%d files, %s). Files can be removed "
                                    "again if the cache fills up." % (name, res[0], format_size(res[1])))
        run_async(self, work, done)

    def _hand_back(self, l_):
        if QMessageBox.question(
                self, "Explorer", "Remove %s from Caracal and start your original rclone service "
                "(%s) again?" % (l_.name, l_.spec.get("imported_from"))) != QMessageBox.Yes:
            return
        self._user_op(user_mounts.hand_back, l_, "Handing %s back" % l_.name)

    def import_rclone_mounts(self):
        from caracal.explorer.dialogs import ImportRcloneDialog
        self.status.setText("Looking for rclone mounts…")

        def found(mounts, err):
            self.status.setText("")
            if err or not mounts:
                QMessageBox.information(
                    self, "Explorer", "No rclone mounts were found in your systemd user "
                    "services (~/.config/systemd/user).%s" % ("\n\n%s" % err if err else ""))
                return
            dlg = ImportRcloneDialog(mounts, self)
            if not dlg.exec():
                return
            chosen = dlg.chosen()

            def work():
                errors = []
                for m, name in chosen:
                    try:
                        user_mounts.take_over(m, name)
                    except user_mounts.LocationError as exc:
                        errors.append("%s: %s" % (m["mount_point"], exc))
                return errors

            def done(errors, err):
                self._drives_changed()
                if err or errors:
                    QMessageBox.warning(self, "Explorer", "\n".join(errors) or str(err))
                else:
                    self.status.setText("Now managed by Caracal: %s" % ", ".join(n for _m, n in chosen))
            self.status.setText("Taking over %d mount%s…" % (len(chosen), "" if len(chosen) == 1 else "s"))
            run_async(self, work, done)
        run_async(self, user_mounts.find_rclone_mounts, found)

    def _remove_user(self, l_):
        if QMessageBox.question(self, "Explorer", "Remove “%s”? Files on the server aren't "
                                "touched." % l_.name) == QMessageBox.Yes:
            self._user_op(user_mounts.remove, l_, "Removing %s" % l_.name)

    def add_network_location(self, address="", edit=None):
        """SMB/NFS go to Caracal's drive dialog; SFTP/FTP/WebDAV are user mounts."""
        if pth.WINDOWS:            # every kind is a mapped drive on Windows
            self.ctl.add_drive(address)
            return
        if edit is None:
            low = address.lower()
            if low.startswith(("sftp://", "ssh://", "scp://", "ftp://", "ftps://", "http://", "https://", "dav")):
                kind = "sftp" if low.startswith(("sftp", "ssh", "scp")) else (
                    "ftps" if low.startswith("ftps") else "ftp" if low.startswith("ftp") else "webdav")
            elif address:
                self.ctl.add_drive(address)
                return
            else:
                m = QMenu(self)
                choice = {}
                for k, label in (("cloud", "Cloud drive (Nextcloud, ownCloud, OpenCloud, FileRun)"),
                                 ("smb", "Windows share / Samba (SMB)"), ("nfs", "NFS export"),
                                 ("sftp", "SFTP / SCP (SSH server)"), ("ftp", "FTP"),
                                 ("ftps", "FTPS (FTP over TLS)"), ("webdav", "WebDAV (Nextcloud, …)")):
                    m.addAction(label, lambda k=k: choice.setdefault("k", k))
                m.addSeparator()
                m.addAction("Import rclone mounts…", lambda: choice.setdefault("k", "import"))
                m.exec(self.cursor().pos())
                kind = choice.get("k")
                if kind == "import":
                    self.import_rclone_mounts()
                    return
                if not kind:
                    return
                if kind in ("smb", "nfs"):
                    self.ctl.add_drive("", kind)
                    return
            dlg = LocationDialog(kind=kind, parent=self)
            if address:
                _prefill_location(dlg, address)
        else:
            dlg = LocationDialog(edit, parent=self)
        if not dlg.exec():
            return
        spec, pw = dlg.spec(), dlg.password_value()
        self.status.setText("Connecting %s…" % spec["name"])
        mp = spec.get("mount_point", "")
        if mp.startswith(("/mnt/", "/media/")) and not (os.path.isdir(mp) and os.access(mp, os.W_OK)):
            # /mnt is root's: ask the helper (one password prompt) to create the folder for us
            if self.ctl.helper.busy:
                QMessageBox.information(self, "Explorer", "Caracal is busy; try again in a moment.")
                return
            self.ctl._after_helper = lambda _r: self._save_location(spec, pw)
            self.ctl._run("user-folder", {"path": mp}, "Creating %s" % mp)
            return
        self._save_location(spec, pw)

    def import_locations(self, path):
        """Restore SFTP/FTP/WebDAV/cloud locations from a backup: each one opens in the
        location dialog (for its password) unless one with the same address exists."""
        import uuid
        try:
            with open(path, encoding="utf-8") as fh:
                specs = [s for s in json.load(fh).get("locations", []) if isinstance(s, dict)]
        except (OSError, ValueError, AttributeError):
            return
        have = {(l_.spec.get("type"), l_.spec.get("host"), l_.spec.get("url"),
                 l_.spec.get("path")) for l_ in user_mounts.load_locations()}
        for spec in specs:
            if (spec.get("type"), spec.get("host"), spec.get("url"),
                    spec.get("path")) in have:
                continue
            spec = dict(spec, id=str(uuid.uuid4()))
            self.add_network_location(edit=user_mounts.Location(spec))

    def _save_location(self, spec, pw):

        def saved(loc, err):
            self._drives_changed()
            if err:
                QMessageBox.warning(self, "Explorer", str(err))
                return
            self._wait_mounted(loc.mount_point, 40)
        run_async(self, lambda: user_mounts.save(spec, pw), saved)

    def eject(self, path):
        """Safely remove a USB drive (right-click → Eject). Windows showing the drive move
        to This PC first, so Caracal itself doesn't keep it busy."""
        root = "" if path.startswith(("device:", "/dev/")) else path
        if root:
            for w in list(getattr(self.ctl, "explorers", [])) or [self]:
                for side in (w, getattr(w, "other", None)):
                    cur = side.current_location() if side is not None else ""
                    if cur and pth.is_fs(cur) and pth.under(cur, root):
                        side.go("caracal:thispc")
        name = location_label(root) if root else path.replace("device:", "")
        self.status.setText("Ejecting %s…" % name)
        run_async(self, lambda: places.eject(path),
                  lambda msg, err: self._ejected(name, msg, err))

    def _device_menu(self, m, loc):
        """A USB drive that's plugged in but not mounted (e.g. unmounted from the desktop's
        tray): open it, or power it off so it can be pulled out."""
        t = theme.get()
        m.addAction(t.icon("open"), "Open (mount)", lambda: self.go(loc))
        m.addAction(t.icon("eject"), "Eject (safely remove)", lambda: self.eject(loc))
        m.addSeparator()
        m.addAction("Hide drives that aren't mounted", lambda: (
            self.settings.setValue("explorer/show_unmounted", False),
            self._devices_changed(force=True)))

    def _ejected(self, name, msg, err):
        self._devices_changed(force=True)
        if err:
            self.status.setText("Couldn't eject %s" % name)
            QMessageBox.warning(self, "Eject", "Couldn't eject %s.\n\n%s" % (
                name, getattr(err, "strerror", None) or err))
            return
        self.status.setText("%s: %s" % (name, msg or "Safe to remove the drive."))
        notify = getattr(self.ctl, "notify", None)
        if callable(notify):
            try:
                notify("%s: %s" % (name, msg or "Safe to remove the drive."))
            except Exception:
                pass

    def _devices_changed(self, force=False):
        """A drive was plugged in, removed, mounted or unmounted: refresh the navigation
        pane and This PC (checked every 2 s, cheaply)."""
        sig = places.device_signature() if not force else object()
        if sig == getattr(self, "_dev_sig", None):
            return
        first = getattr(self, "_dev_sig", None) is None and not force
        self._dev_sig = places.device_signature() if force else sig
        if first:
            return
        self._rebuild_nav()
        for side in (self, getattr(self, "other", None)):
            cur = side.current_location() if side is not None else ""
            if cur and pth.is_fs(cur) and places.gone(cur):   # its drive was pulled out
                side.go("caracal:thispc")
        if self.current_location() == "caracal:thispc" and not self.searching:
            self._show_page("caracal:thispc")

    # ======================================================================
    # selection, status, preview
    # ======================================================================

    def selected_paths(self):
        if self._in_results():
            rows = {i.row() for i in self.results.selectionModel().selectedRows()}
            return [self.results_model.item(r, 0).data(Qt.UserRole) for r in sorted(rows)]
        if self.content.currentWidget() is self.tiles:
            return []
        rows = self.details.selectionModel().selectedRows(0)
        return [p for p in (self.model.filePath(i) for i in rows) if p]

    def _selection_changed(self, *_):
        if not hasattr(self, "status"):
            return
        self._update_status()
        if self.preview.isVisible():
            self.preview.show_paths(self.selected_paths()[:50])

    def _hover_hit(self, view, pos):
        """(path, rect to play in) if the pointer is on a video set to play on hover, or a
        picture to show larger."""
        idx = view.indexAt(pos)
        if not idx.isValid():
            return None
        if view in (self.results, self.result_icons):
            item = self.results_model.item(idx.row(), 0)
            path = item.data(Qt.UserRole) if item is not None else ""
        else:
            path = self.model.filePath(idx)
        if not path or fsinfo.is_unresponsive(path):
            return None
        if thumbs.is_video(path):
            if self.model.video_mode_for(path) != "play" or not hoverplay.AVAILABLE:
                return None
        elif not thumbs.is_picture(path) or not thumbs.picture_hover(self.model.settings, path):
            return None
        rect = None
        s = view.iconSize().width()
        if view in (self.icons, self.result_icons) and \
                view.viewMode() == QListView.IconMode and s >= iconfit.MIN_ICON:
            r = view.visualRect(idx)          # play right over the thumbnail
            rect = QRect(r.x() + (r.width() - s) // 2, r.y() + 5, s, s)
        return path, rect

    def _preview_hover_hit(self, pos):
        path = self.preview.current_path
        if not path or not thumbs.is_video(path) or self.model.video_mode_for(path) != "play" \
                or self.preview.image.pixmap().isNull() or fsinfo.is_unresponsive(path):
            return None
        return path, self.preview.image.rect()

    def stop_loading(self):
        """The status bar's ✕: stop the share listing / search / details for this window."""
        stopped = False
        if self._walk_running:
            self.search_gen += 1           # the walk thread checks this and stops
            self._walk_running = False
            n = self.results_model.rowCount()
            self._search_summary = "%d result%s (search stopped)" % (n, "" if n == 1 else "s")
            stopped = True
        elif not self.searching:
            stopped = self.model.stop_loading()
        if stopped:
            self._update_status()
        return stopped

    def background_jobs_changed(self):
        """Called by run_async when a job this window started begins or ends."""
        self._update_status()

    def _sync_busy(self):
        """Busy cursor (arrow + spinner: the window still works) while a folder loads or
        something just clicked runs in the background; the status-bar bar runs too."""
        from caracal import background
        jobs = background.jobs_active(self)
        loading = bool(self.model.loading and self.current_location() not in PSEUDO and
                       time.monotonic() - getattr(self.model, "load_started", 0) <
                       background.STALE_AFTER)
        background.sync_cursor(self, jobs or loading or self._walk_running)
        return jobs

    def _update_status(self):
        if not hasattr(self, "status"):
            return
        jobs = self._sync_busy()
        self._set_busy(jobs or self._walk_running)
        stoppable = self._walk_running or (self.current_location() not in PSEUDO and not
                                           self.searching and (self.model.loading or
                                                               self.model.details_left() > 0))
        if stoppable != self.stop_btn.isVisible():
            self.stop_btn.setVisible(stoppable)
        if getattr(self, "ribbon", None) is not None and hasattr(self.ribbon, "update_qat_state"):
            self.ribbon.update_qat_state()
        loc = self.current_location()
        if self.searching:
            n = self.results_model.rowCount()
            sel = len(self.selected_paths())
            base = getattr(self, "_search_summary", "") or "%d result%s" % (n, "" if n == 1 else "s")
            self.status.setText(base + (("   |   %d selected" % sel) if sel else ""))
            return
        if not loc or loc in PSEUDO:
            self.status.setText("")
            return
        busy = self.model.loading or self.model.details_left() > 0 or jobs
        self._set_busy(busy)
        if self.model.loading and self.model.from_index:
            waited = time.monotonic() - getattr(self.model, "load_started", time.monotonic())
            n = self.model.item_count()
            self.status.setText("%s item%s   |   from the search index — checking the share for "
                                "changes…%s" % (format(n, ","), "" if n == 1 else "s",
                                                (" %d s" % waited) if waited > 3 else ""))
            return
        if self.model.stale_error and self.model.from_index:
            n = self.model.item_count()
            self.status.setText("%s item%s   |   ⚠ the share didn't answer — showing the search "
                                "index's copy (%s)" % (format(n, ","), "" if n == 1 else "s",
                                                      self.model.stale_error))
            return
        if self.model.loading:
            waited = time.monotonic() - getattr(self.model, "load_started", time.monotonic())
            got = self.model.loaded_count
            if got:
                text = "Loading… %s items so far" % format(got, ",")
            elif waited > 5 and fsinfo.is_remote(loc):
                mp = fsinfo.mount_for(loc)[0]
                text = "Waiting for the server (%s) to respond… %d s" % (
                    os.path.basename(mp) or mp, waited)
            else:
                text = "Working on it…"
            if not self.model.item_count() or got:
                self.status.setText(text)
                return
        n = self.model.item_count()
        sel = self.selected_paths()
        text = "%s item%s" % (format(n, ","), "" if n == 1 else "s")
        if self.model.filters:
            text = "%s of %s items (filtered)" % (format(n, ","), format(self.model.total_count(), ","))
        if sel:
            # sizes come from the folder listing: no extra trips to a network share
            by_path = self.model._by_path
            size = sum(by_path[p].size for p in sel if p in by_path and not by_path[p].is_dir)
            text += "   |   %d item%s selected%s" % (len(sel), "" if len(sel) == 1 else "s",
                                                      ("  " + format_size(size)) if size else "")
        left = self.model.details_left()
        if left:
            text += "   |   Reading details… %s left" % format(left, ",")
        free = self._free_space(loc)
        if free:
            text += "   |   " + free
        if getattr(self, "_timing_text", "") and explorer_setting(self.settings, "show_load_times", True):
            text += "   |   " + self._timing_text
        if self.model.stopped == "index":
            text += "   |   ⏹ Stopped: showing the search index's copy (F5 checks the share)"
        elif self.model.stopped == "partial":
            text += "   |   ⏹ Stopped: showing what loaded so far (F5 to reload)"
        self.status.setText(text)

    def _set_busy(self, on):
        if on != self.busy.isVisible():
            self.busy.setVisible(on)
        if on and not self._busy_timer.isActive():
            self._busy_timer.start()
        elif not on and self._busy_timer.isActive():
            self._busy_timer.stop()

    def _free_space(self, loc):
        """Free space for the status bar, read in the background and cached for 15 s."""
        cached = self._free.get(loc)
        if cached and time.monotonic() - cached[0] < 15:
            return cached[1]
        if cached is None or cached[0] >= 0:
            self._free[loc] = (-1, cached[1] if cached else "")      # in flight

            def got(st, _err, loc=loc):
                from caracal.model import space
                sp = space(st)
                if sp is None and st is not None:
                    self._cloud_free(loc)      # placeholder numbers: ask the service instead
                text = ("%s free" % format_size(sp[1])) if sp else ""
                self._free[loc] = (time.monotonic(), text)
                if text and self.current_location() == loc:
                    self._update_status()
            run_async(self, lambda: fsinfo.statvfs(loc, timeout=5), got, busy=False)
        return cached[1] if cached else ""

    def _cloud_free(self, loc):
        """rclone-backed locations report a fake 1 PiB disk when the service has no quota
        through the mount; ask rclone for the service's own numbers (cached 5 min)."""
        l_ = next((l for l in getattr(self.nav, "locations", [])
                   if l.mount_point and pth.under(loc, l.mount_point)
                   and l.kind in user_mounts.RCLONE_KINDS), None)
        if l_ is None:
            return
        cache = self.__dict__.setdefault("_quota", {})
        hit = cache.get(l_.id)
        if hit and time.monotonic() - hit[0] < 300:
            if hit[1]:
                self._free[loc] = (time.monotonic(), hit[1])
            return
        cache[l_.id] = (time.monotonic(), "")

        def got(q, _err):
            text = ("%s free of %s" % (format_size(q[1]), format_size(q[0])) if q and q[0]
                    else "%s free" % format_size(q[1]) if q else "")
            cache[l_.id] = (time.monotonic(), text)
            if text:
                self._free[loc] = (time.monotonic(), text)
                if self.current_location() == loc:
                    self._update_status()
        run_async(self, lambda: user_mounts.quota(l_), got, busy=False)

    def _type_ahead(self, view, buf):
        model = self.model
        if model.grouped():
            order = [e for _label, items in model.groups for e in items]
        else:
            order = list(model.entries)
        if not order:
            return
        cur_path = model.filePath(view.currentIndex())
        start = next((i for i, e in enumerate(order) if e.path == cur_path), -1)
        # Same letter repeated ("ccc"): cycle among items starting with that letter.
        cycling = len(buf) > 1 and buf == buf[0] * len(buf)
        needle = buf[0] if cycling else buf
        n = len(order)
        first = start + 1 if (cycling or len(buf) == 1) else max(start, 0)
        for k in range(n):
            e = order[(first + k) % n]
            if e.name.lower().startswith(needle):
                idx = model.index_for_path(e.path)
                if model.grouped() and idx.parent().isValid():
                    self.details.expand(idx.parent())
                view.selectionModel().setCurrentIndex(
                    idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
                view.scrollTo(idx)
                return

    def select_all(self):
        sm = self.details.selectionModel()
        sm.clearSelection()
        for e in self.model.entries:
            sm.select(self.model.index_for_path(e.path),
                      QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def invert_selection(self):
        sm = self.details.selectionModel()
        for e in self.model.entries:
            sm.select(self.model.index_for_path(e.path),
                      QItemSelectionModel.Toggle | QItemSelectionModel.Rows)

    # ======================================================================
    # opening
    # ======================================================================

    def activate(self, index):
        if self.model.is_group(index):
            g = index.siblingAtColumn(0)
            self.details.setExpanded(g, not self.details.isExpanded(g))
            return
        path = self.model.filePath(index)
        if not path:
            return
        if fsinfo.isdir(path):
            self.go(path)
        elif self._archive_as_folder(path):
            self.open_archive(path)
        else:
            self.open_file(path)

    # -- archives as folders -------------------------------------------------------------

    def _archive_as_folder(self, path):
        return features.on("features/archive_folders") and fileops.is_archive(path)

    def _build_archive_bar(self):
        self.arch_bar = QFrame()
        self.arch_bar.setObjectName("ArchiveBar")
        self.arch_bar.setStyleSheet("#ArchiveBar { background: palette(alternate-base); "
                                    "border-bottom: 1px solid palette(mid); }")
        h = QHBoxLayout(self.arch_bar)
        h.setContentsMargins(10, 4, 10, 4)
        self.arch_label = QLabel()
        h.addWidget(self.arch_label, 1)
        ex = QPushButton("Extract all…")
        ex.clicked.connect(lambda: self._arch_src and self.extract(self._arch_src))
        h.addWidget(ex)
        close = QPushButton("Close archive")
        close.clicked.connect(self._close_archive)
        h.addWidget(close)
        self._arch_src = None
        self.arch_bar.hide()

    def _update_archive_bar(self, loc):
        from caracal.explorer import archview
        hit = archview.source_of(loc) if loc and loc not in PSEUDO else None
        self._arch_src = hit[0] if hit else None
        if hit:
            inner = os.path.relpath(loc, hit[1])
            self.arch_label.setText("📦  Inside <b>%s</b>%s — a read-only copy; copy files out to "
                                    "change them." % (os.path.basename(hit[0]),
                                                      "" if inner == "." else " › " + inner))
        self.arch_bar.setVisible(bool(hit))

    def _close_archive(self):
        src = self._arch_src
        if src:
            self.go(os.path.dirname(src))
            QTimer.singleShot(300, self, lambda: self.select_paths([src]))

    def open_archive(self, path):
        from caracal.explorer import archview
        limit = int(self.settings.value("explorer/archive_max_mb", 2048) or 0) * 1024 * 1024
        self.status.setText("Opening %s…" % os.path.basename(path))

        def done(folder, err):
            if isinstance(err, archview.TooBig):
                if QMessageBox.question(
                        self, "Open archive", "%s holds %s. Unpacking a copy to look inside "
                        "takes that much space in your cache folder.\n\nOpen it anyway?"
                        % (os.path.basename(path), format_size(err.size))) == QMessageBox.Yes:
                    run_async(self, lambda: archview.open_view(path, 0), done)
                else:
                    self.status.setText("")
                return
            if err is not None:
                QMessageBox.warning(self, "Open archive", "Couldn't open %s: %s"
                                    % (os.path.basename(path), err))
                self.status.setText("")
                return
            self.status.setText("")
            self.go(folder)
        run_async(self, lambda: archview.open_view(path, limit), done)

    def open_file(self, path, app=None):
        from caracal.explorer import recent
        recent.record(self.settings, path)
        if app is not None:
            app.launch([path])
            return
        if features.on("editor/open_text") and self._is_text(path):
            self.edit_file(path)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _is_text(self, path):
        from caracal.editor import window as notepad
        try:
            mt = QMimeDatabase().mimeTypeForFile(path, QMimeDatabase.MatchExtension
                                                 if fsinfo.is_remote(path) else
                                                 QMimeDatabase.MatchDefault)
            return notepad.is_text_file(path, mt.name(), mt.allAncestors())
        except Exception:
            return False

    def edit_file(self, path):
        """Open a file in Caracal Notepad (same process, so it opens instantly)."""
        from caracal.editor import window as notepad
        notepad.controller = self.ctl
        notepad.open_paths([path])

    def open_with(self, path):
        if pth.WINDOWS:            # Windows' own "How do you want to open this file?"
            from caracal.win import shell
            shell.open_with_dialog(path, int(self.winId()))
            return
        dlg = OpenWithDialog(path, self)
        if dlg.exec() and dlg.chosen():
            app = dlg.chosen()
            if dlg.always.isChecked():
                openwith.set_default(dlg.mimetype, app.desktop_id)
            app.launch([path])

    def _windows_open_with(self, menu, path):
        """The apps Windows lists for this file type (its own Open with list), default first."""
        from PySide6.QtCore import QFileInfo
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QFileIconProvider
        from caracal.win import assoc
        try:
            found = assoc.handlers(path)[:14]
        except OSError:
            found = []
        prov = QFileIconProvider()
        for h in found:
            icon = prov.icon(QFileInfo(h.exe)) if h.exe and os.path.isfile(h.exe) else QIcon()
            label = h.name + ("  (default)" if h.default else "")
            menu.addAction(icon, label, lambda c=h: self._launch_with(c, path))

    def _launch_with(self, handler, path):
        from caracal.explorer import recent
        recent.record(self.settings, path)
        try:
            handler.launch([path])
        except OSError as e:
            QMessageBox.warning(self, "Open with", "%s couldn't open %s.\n\n%s" % (
                handler.name, os.path.basename(path), e))

    def open_terminal(self, path):
        custom = self.settings.value("explorer/terminal", "")
        if pth.WINDOWS:
            from caracal.win import shell
            shell.open_terminal(path, custom)
            return
        if custom:
            subprocess.Popen([custom], cwd=path, start_new_session=True)
            return
        for exe, flag in TERMINALS:
            if shutil.which(exe):
                if flag is None:
                    argv = [exe]
                elif flag.endswith("="):
                    argv = [exe, flag + path]
                else:
                    argv = [exe, flag, path]
                subprocess.Popen(argv, cwd=path, start_new_session=True)
                return
        QMessageBox.warning(self, "Explorer", "No terminal app was found.")

    ZOOM_STEPS = ("details", "small", "medium", "large", "xl")

    def eventFilter(self, obj, event):
        et = event.type()
        viewports = (self.details.viewport(), self.icons.viewport())
        if obj in viewports and et == event.Type.Resize:
            for lab in self.empty_labels:
                if lab.parentWidget() is obj:
                    lab.setGeometry(obj.rect().adjusted(0, 30, 0, 0))
        result_ports = (self.results.viewport(), self.result_icons.viewport())
        if et == event.Type.MouseButtonPress and \
                obj in viewports + result_ports + (self.tiles.viewport(),):
            btn = event.button()
            nav_buttons = features.on("features/mouse_back_forward")
            if btn == Qt.BackButton and nav_buttons:
                self.back()
                return True
            if btn == Qt.ForwardButton and nav_buttons:
                self.forward()
                return True
            if btn == Qt.MiddleButton and obj in viewports and \
                    features.on("features/tabs_middle_click"):
                view = self.details if obj is viewports[0] else self.icons
                path = self.model.filePath(view.indexAt(event.position().toPoint()))
                if path and fsinfo.isdir(path):
                    here = self.tabbar.currentIndex()
                    self.new_tab(path)               # opens in the background, like Explorer
                    self.tabbar.setCurrentIndex(here)
                    return True
        if et == event.Type.Wheel and event.modifiers() & Qt.ControlModifier and \
                (obj in viewports or obj in result_ports and
                 resultview.match_view(self.settings)) and \
                features.on("features/ctrl_wheel_zoom"):
            # touchpads send many small turns: one step per wheel notch's worth
            turn = event.angleDelta().y()
            if turn * self._zoom_angle < 0:
                self._zoom_angle = 0
            self._zoom_angle += turn
            if abs(self._zoom_angle) >= 120:
                step = 1 if self._zoom_angle > 0 else -1
                self._zoom_angle = 0
                self._zoom(obj.parent(), step)
            return True
        if obj in (self.details, self.icons, self.results, self.result_icons) and et == event.Type.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.current_view().state() != \
                    QAbstractItemView.EditingState:
                paths = self.selected_paths()
                if len(paths) == 1 and fsinfo.isdir(paths[0]):
                    self.go(paths[0])
                else:
                    for p in paths[:20]:
                        if fsinfo.isfile(p):
                            self.open_file(p)
                return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if not features.on("features/mouse_back_forward"):
            super().mousePressEvent(event)
        elif event.button() == Qt.BackButton:
            self.back()
        elif event.button() == Qt.ForwardButton:
            self.forward()
        else:
            super().mousePressEvent(event)

    # ======================================================================
    # file operations
    # ======================================================================

    def run_op(self, kind, sources, dest=None, on_conflict=None):
        """on_conflict: answer every "already exists" question the same way (fileops.REPLACE,
        SKIP or KEEP_BOTH) instead of asking."""
        if not sources:
            return
        op = FileOpRunner(self, kind, sources, dest)
        if on_conflict:
            op.op._apply_all = on_conflict
        self._ops = [o for o in getattr(self, "_ops", []) if not o.finished] + [op]
        op.start()

    def active_ops(self):
        return [o for o in getattr(self, "_ops", []) if not o.finished]

    def restore_state(self):
        """What a restart needs to reopen this window the same way."""
        other = self.other.current_location() if self.other is not None else ""
        return {"tabs": [t["loc"] for t in self.tabs_state if t.get("loc")],
                "current": self.current_location() or "",
                "split": other or "",
                "geometry": bytes(self.saveGeometry().toBase64()).decode()}

    def copy_selection(self, cut=False):
        paths = self.selected_paths()
        if not paths:
            return
        md = QMimeData()
        urls = [QUrl.fromLocalFile(p) for p in paths]
        md.setUrls(urls)
        verb = "cut" if cut else "copy"
        md.setData("x-special/gnome-copied-files",
                   ("%s\n%s" % (verb, "\n".join(u.toString() for u in urls))).encode())
        md.setData("application/x-kde-cutselection", b"1" if cut else b"0")
        md.setText("\n".join(paths))
        QApplication.clipboard().setMimeData(md)
        self.status.setText("%d item%s %s" % (len(paths), "" if len(paths) == 1 else "s",
                                             "cut" if cut else "copied"))

    def paste(self):
        loc = self.current_location()
        if not loc or loc in PSEUDO:
            return
        md = QApplication.clipboard().mimeData()
        if md is None:
            return
        paths = [pth.native(u.toLocalFile()) for u in md.urls() if u.isLocalFile()]
        cut = False
        if md.hasFormat("x-special/gnome-copied-files"):
            raw = bytes(md.data("x-special/gnome-copied-files")).decode(errors="replace")
            cut = raw.startswith("cut")
            if not paths:
                paths = [pth.native(QUrl(u).toLocalFile()) for u in raw.splitlines()[1:] if u]
        elif md.hasFormat("application/x-kde-cutselection"):
            cut = bytes(md.data("application/x-kde-cutselection")).strip() == b"1"
        if not paths and md.hasImage():
            img = md.imageData()
            name = fileops.unique_name(loc, "Pasted image.png", "n") \
                if fsinfo.exists(os.path.join(loc, "Pasted image.png")) else "Pasted image.png"
            img.save(os.path.join(loc, name))
            return
        if not paths:
            return
        self.run_op("move" if cut else "copy", paths, loc)
        if cut:
            QApplication.clipboard().clear()

    def delete(self, permanent=False):
        paths = self.selected_paths()
        if not paths:
            return
        n = len(paths)
        what = "“%s”" % os.path.basename(paths[0]) if n == 1 else "these %d items" % n
        in_trash = all(fsinfo.realpath(p).startswith(fsinfo.realpath(TRASH)) for p in paths)
        if permanent or in_trash:
            if QMessageBox.question(self, "Delete", "Permanently delete %s?\n\nThis can't be "
                                    "undone." % what) != QMessageBox.Yes:
                return
            self.run_op("delete", paths)
            return
        if explorer_setting(self.settings, "confirm_delete", False) and \
                QMessageBox.question(self, "Delete", "Move %s to the Trash?" % what) != QMessageBox.Yes:
            return
        self.run_op("trash", paths)

    def rename(self):
        paths = self.selected_paths()
        if len(paths) > 1 and features.on("features/batch_rename"):
            self.batch_rename(paths)
            return
        view = self.current_view()
        idx = view.currentIndex()
        if paths and idx.isValid():
            view.edit(idx.siblingAtColumn(0))

    # -- split view: a second folder side by side ---------------------------------------

    def set_split(self, on, remember=True):
        """Split view: a second, slimmer Explorer (address bar, files, status bar) to the
        right of this one. Drag between the sides, or right-click → Copy/Move to the other
        side. The navigation pane and the keyboard act on the side you used last."""
        if on and not features.on("features/split_view"):
            on = False
        if self.embedded:
            return
        if remember:
            self.settings.setValue("explorer/split_view", bool(on))
        if on and self.other is None:
            loc = self.current_location() or "caracal:home"
            other = ExplorerWindow(self.ctl, loc, embedded=True)
            other.owner = self
            other.nav.hide()
            other.preview.hide()
            other.version_label.hide()
            other.swap_btn.show()
            self.other = other
            i = self.split.indexOf(self.content) + 1
            self.split.insertWidget(i, other)
            sizes = self.split.sizes()
            half = (sizes[i - 1] + sizes[i]) // 2 if len(sizes) > i else 400
            sizes[i - 1] = sizes[i] = max(half, 200)
            self.split.setSizes(sizes)
            QApplication.instance().focusChanged.connect(self._focus_changed)
            other.destroyed.connect(lambda *_: self._split_gone())
            other.show()
        elif not on and self.other is not None:
            other, self.other = self.other, None
            self._other_active = False
            self._set_keys_enabled(True)
            try:
                QApplication.instance().focusChanged.disconnect(self._focus_changed)
            except (RuntimeError, TypeError):
                pass
            other.close()
            self.current_view().setFocus()
        self.status.setText("Split view on: Ctrl+Shift+S turns it off." if on and remember else "")

    def _split_gone(self):
        self.other = None
        self._other_active = False
        self._set_keys_enabled(True)

    def _in_other(self, w):
        while w is not None:
            if w is self.other:
                return True
            if w is self:
                return False
            w = w.parentWidget()
        return False

    def _focus_changed(self, _old, new):
        if self.other is None or new is None:
            return
        if self._in_other(new):
            self._other_active = True
        elif new.window() is self and not self.nav.isAncestorOf(new) and new is not self.nav:
            self._other_active = False
        self._set_keys_enabled(not self._in_other(new))

    def _set_keys_enabled(self, on):
        for a in getattr(self, "_key_actions", []):
            a.setEnabled(on)

    def _nav_go(self, loc):
        """The navigation pane opens folders on the side you used last (split view)."""
        if self.other is not None and self._other_active:
            self.other.go(loc)
            self.other.current_view().setFocus()
        else:
            self.go(loc)

    def other_side(self):
        """The other side of a split view (from either side), or None."""
        if self.embedded:
            return getattr(self, "owner", None)
        return self.other

    def compare_sides(self):
        """Mark what differs between the two sides: green = only on this side, blue = newer
        here, orange = older here, red = same date but a different size. Then offer to copy
        the missing and newer files across."""
        if not features.on("features/compare"):
            return
        from caracal.explorer import compare
        main = self.owner if self.embedded else self
        other = main.other
        if other is None:
            return
        left, right = main.current_location(), other.current_location()
        if not (left and right and pth.is_fs(left) and pth.is_fs(right)):
            main.status.setText("Both sides need to show a folder to compare them.")
            return
        hidden = explorer_setting(self.settings, "show_hidden", False)

        def done(res, err):
            if err or res is None:
                main.status.setText("Couldn't compare: %s" % err)
                return
            main.model.marks = compare.marks(res, "left")
            other.model.marks = compare.marks(res, "right")
            for w in (main, other):
                w.model._emit_all_changed()
            n = {k: len(v) for k, v in res.items()}
            summary = ("%d only on the left, %d only on the right, %d newer on the left, "
                       "%d newer on the right, %d differ in size, %d the same." % (
                           n["only_left"], n["only_right"], n["newer_left"], n["newer_right"],
                           n["differ"], n["same"]))
            main.status.setText("Compared: " + summary)
            to_right = res["only_left"] + res["newer_left"]
            to_left = res["only_right"] + res["newer_right"]
            if not (to_right or to_left):
                QMessageBox.information(main, "Compare", "Both sides match.\n\n" + summary)
                return
            box = QMessageBox(QMessageBox.Question, "Compare", summary, parent=main)
            box.setInformativeText("Copy the missing and newer files across? Newer files "
                                   "replace the older copies.")
            b_right = box.addButton("Left → right (%d)" % len(to_right), QMessageBox.AcceptRole) \
                if to_right else None
            b_left = box.addButton("Right → left (%d)" % len(to_left), QMessageBox.AcceptRole) \
                if to_left else None
            b_both = box.addButton("Both ways", QMessageBox.AcceptRole) \
                if to_right and to_left else None
            box.addButton("Just show me", QMessageBox.RejectRole)
            box.exec()
            hit = box.clickedButton()
            if hit is not None and hit in (b_right, b_both):
                main.run_op("copy", [os.path.join(left, n_) for n_ in to_right], right,
                            on_conflict=fileops.REPLACE)
            if hit is not None and hit in (b_left, b_both):
                other.run_op("copy", [os.path.join(right, n_) for n_ in to_left], left,
                             on_conflict=fileops.REPLACE)
        run_async(main, lambda: compare.compare(left, right, hidden), done)

    def focus_other_side(self):
        """F6: jump to the other side of a split view."""
        side = self.other_side()
        if side is not None:
            side.current_view().setFocus()

    def swap_sides(self):
        """Swap the folders shown on the two sides of a split view."""
        main = self.owner if self.embedded else self
        other = main.other
        if other is None:
            return
        a, b = main.current_location(), other.current_location()
        if a and b:
            main.go(b)
            other.go(a)

    def to_other_side(self, kind):
        """Copy or move the selection into the folder shown on the other side."""
        side = self.other_side()
        dest = side.current_location() if side is not None else None
        paths = self.selected_paths()
        if not paths or not dest or not pth.is_fs(dest):
            self.status.setText("The other side isn't showing a folder.")
            return
        self.run_op(kind, paths, dest)

    def quick_look(self):
        """Space: a big preview of the selected file. True when it opened."""
        ql = getattr(self, "_quick", None)
        if ql is not None and ql.isVisible():
            cur = self.selected_paths()
            if len(cur) != 1 or cur[0] == ql.path:
                ql.space()            # Space again: close (or pause; focus stayed here)
                return True
            # quick look is its own window behind this one: show the new pick in it
            ql.show_path(cur[0])
            ql.show_as_wanted(cur[0])
            ql.raise_()
            ql.activateWindow()
            return True
        # Space while a hover preview plays: if it's the selected file, carry on from the
        # preview's spot. Space always opens the selected file, never just the hovered one.
        handoff = self.hover.take_handoff() if getattr(self, "hover", None) else None
        paths = self.selected_paths()
        if len(paths) != 1 or not features.on("features/quick_look"):
            return False
        from caracal.explorer.quicklook import QuickLook
        if ql is None:
            ql = self._quick = QuickLook(self, self._quick_step, self.model.video_modes,
                                         independent=True)
        ql.video_modes = self.model.video_modes
        ql.is_dir = self._shown_is_dir
        ql.on_delete = self._quick_delete
        # ...unless quick look itself stopped this video last (Space closed it): the hover
        # preview that started again since then began at 10 %, not where you were.
        if handoff and handoff[0] == paths[0] and not (ql._resume and
                                                       ql._resume[0] == paths[0]):
            ql.start_at(handoff[0], handoff[1])
        ql.show_path(paths[0])
        return True

    def _quick_delete(self, path, permanent):
        """Delete in quick look (it already asked about a permanent delete)."""
        self.run_op("delete" if permanent else "trash", [path])

    def _shown_is_dir(self, path):
        """Is this item of the current listing a folder? (From the listing: no disk access.)"""
        if self._in_results():
            return path in self._result_dirs
        e = self.model.entry(self.model.index_for_path(path))
        return bool(e and e.is_dir)

    def _quick_step(self, n, wrap=False):
        """Move the selection n items on (in the order shown) and return the new file;
        wrap: go round to the first/last item."""
        from caracal.explorer.quicklook import step_view
        return step_view(self.current_view(), n, lambda: self.selected_paths(), wrap=wrap)

    def batch_rename(self, paths):
        """Several items selected: find/replace, numbered or case change, with a preview."""
        from caracal.explorer.batchrename import BatchRenameDialog, apply
        dlg = BatchRenameDialog(paths, self, self.settings)
        if not dlg.exec():
            return
        rows = dlg.rows
        self.status.setText("Renaming…")

        def done(res, err):
            if err or res is None:
                QMessageBox.warning(self, "Rename", "Couldn't rename: %s" % err)
                return
            pairs, errors = res
            if pairs:
                self.undo_stack.append({"kind": "rename_many", "pairs": pairs})
            self.status.setText("Renamed %d item%s." % (len(pairs), "" if len(pairs) == 1 else "s"))
            if errors:
                QMessageBox.warning(self, "Rename", "Some items couldn't be renamed:\n\n" +
                                    "\n".join(errors[:15]))
            self.model.reload()
            QTimer.singleShot(300, lambda: self.select_paths([n for _o, n in pairs]))
        run_async(self, lambda: apply(rows), done, busy=True)

    def new_folder(self):
        loc = self.current_location()
        if not loc or loc in PSEUDO:
            return
        name = "New folder"
        if fsinfo.exists(os.path.join(loc, name)):
            name = fileops.unique_name(loc, name, "n")
        path = os.path.join(loc, name)
        try:
            os.mkdir(path)
        except OSError as exc:
            QMessageBox.warning(self, "Explorer", "Couldn't create the folder: %s" % exc.strerror)
            return
        self.undo_stack.append({"kind": "mkdir", "path": path})
        self._edit_when_ready(path)

    def new_file(self, template=None, name="New text document.txt"):
        loc = self.current_location()
        if not loc or loc in PSEUDO:
            return
        if template:
            name = os.path.basename(template)
        if fsinfo.exists(os.path.join(loc, name)):
            name = fileops.unique_name(loc, name, "n")
        path = os.path.join(loc, name)
        try:
            if template:
                shutil.copy2(template, path)
            else:
                open(path, "x").close()
        except OSError as exc:
            QMessageBox.warning(self, "Explorer", "Couldn't create the file: %s" % exc.strerror)
            return
        self.undo_stack.append({"kind": "create", "path": path})
        self._edit_when_ready(path)

    def _edit_when_ready(self, path, tries=20):
        idx = self.model.index(path)
        if idx.isValid():
            view = self.current_view()
            view.setCurrentIndex(idx)
            view.scrollTo(idx)
            view.edit(idx)
        elif tries:
            QTimer.singleShot(100, lambda: self._edit_when_ready(path, tries - 1))

    def _fill_new_menu(self):
        m = self.new_menu
        m.clear()
        m.addAction(theme.get().icon("new-folder"), "Folder", self.new_folder)
        m.addAction(theme.file_info_icon("x.txt"), "Text document", lambda: self.new_file())
        tdir = places.templates_dir()
        if fsinfo.isdir(tdir):
            tpls = sorted(f for f in os.listdir(tdir) if not f.startswith("."))
            if tpls:
                m.addSeparator()
                for f in tpls[:30]:
                    p = os.path.join(tdir, f)
                    m.addAction(theme.file_info_icon(p), os.path.splitext(f)[0],
                                lambda p=p: self.new_file(template=p))

    def file_history(self):
        from caracal.explorer.historyui import HistoryDialog
        HistoryDialog(self).exec()

    def undo(self):
        if not self.undo_stack or not features.on("features/undo"):
            return
        rec = self.undo_stack.pop()
        errors = fileops.undo(rec)
        if not errors and isinstance(rec, dict) and rec.get("_hid"):
            from caracal.explorer import history
            history.mark_undone(rec["_hid"])
        if errors:
            QMessageBox.warning(self, "Undo", "Some changes couldn't be undone:\n\n" + "\n".join(errors[:10]))
        else:
            self.status.setText("Undone.")

    def empty_trash(self):
        if QMessageBox.question(self, "Empty Trash", "Permanently delete everything in the "
                                "Trash?") != QMessageBox.Yes:
            return
        base = os.path.dirname(TRASH)
        items = [os.path.join(TRASH, f) for f in os.listdir(TRASH)] if fsinfo.isdir(TRASH) else []
        info = os.path.join(base, "info")
        self.run_op("delete", items)
        if fsinfo.isdir(info):
            for f in os.listdir(info):
                try:
                    os.unlink(os.path.join(info, f))
                except OSError:
                    pass

    def offer_admin_trash_delete(self, paths, errors=()):
        """Items in the Trash that hold files of another user (usually root, e.g. a copied
        system folder): Caracal's helper can delete them with your administrator password."""
        names = "\n".join("• " + os.path.basename(p) for p in paths[:10])
        others = [e for e in errors if not any(e.startswith(os.path.basename(p) + ":")
                                               for p in paths)]
        text = ("%s in the Trash contain%s files that belong to another user (usually the "
                "system, “root”), so your account can't delete %s:\n\n%s\n\nDelete %s "
                "permanently with administrator rights?" % (
                    "These items" if len(paths) > 1 else "This item",
                    "" if len(paths) > 1 else "s", "them" if len(paths) > 1 else "it",
                    names, "them" if len(paths) > 1 else "it"))
        if others:
            text += "\n\nAlso couldn't delete:\n" + "\n".join(others[:10])
        if QMessageBox.question(self, "Empty Trash", text) != QMessageBox.Yes:
            return
        if self.ctl.helper.busy:
            QMessageBox.information(self, "Explorer", "Caracal is busy; try again in a moment.")
            return

        def after(reply):
            failed = (reply or {}).get("failed") or {}
            if failed:
                QMessageBox.warning(self, "Empty Trash", "Couldn't delete:\n\n" + "\n".join(
                    "%s: %s" % (os.path.basename(p), why) for p, why in list(failed.items())[:15]))
            if self.current_location() in (TRASH, "trash:") or \
                    pth.under(self.current_location() or "", TRASH):
                self.refresh()
        self.ctl._after_helper = after
        self.ctl._run("trash-delete", {"paths": list(paths)}, "Deleting from the Trash")

    def properties(self):
        paths = self.selected_paths()
        loc = self.current_location()
        if not paths and loc and loc not in PSEUDO:
            paths = [loc]
        if paths:
            PropertiesDialog(paths, self).exec()

    def copy_path(self):
        paths = self.selected_paths() or [self.current_location() or ""]
        QApplication.clipboard().setText("\n".join(paths))

    # -- pins ----------------------------------------------------------------------------

    def _load_pins(self):
        from caracal.explorer import pins
        return pins.load(self.settings)

    def pin(self, path):
        from caracal.explorer import pins
        pins.add(self.settings, [path])
        self._drives_changed()

    def unpin(self, path):
        from caracal.explorer import pins
        pins.remove(self.settings, path)
        self._drives_changed()

    def _pins_reordered(self, order):
        from caracal.explorer import pins
        self.nav.pinned = pins.save(self.settings, order)
        self._rebuild_nav()             # right away; other windows catch up on their refresh

    def _pins_dropped(self, paths):
        from caracal.explorer import pins
        pins.add(self.settings, paths)
        self._drives_changed()

    # ======================================================================
    # context menus
    # ======================================================================

    def _view_menu_at(self, view, pos):
        idx = view.indexAt(pos)
        if idx.isValid() and not view.selectionModel().isSelected(idx):
            view.selectionModel().select(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        paths = self.selected_paths() if idx.isValid() else []
        m = QMenu(self)
        if paths:
            self._item_menu(m, paths)
        else:
            self._background_menu(m)
        from caracal import seen
        seen.track_menu(m, "top")
        m.exec(view.viewport().mapToGlobal(pos))

    def _item_menu(self, m, paths):
        t = theme.get()
        one = paths[0] if len(paths) == 1 else None
        open_a = m.addAction(t.icon("open"), "Open", lambda: [self.activate(self.model.index(p)) for p in paths[:20]])
        f = open_a.font()
        f.setBold(True)
        open_a.setFont(f)
        if one and self._is_folder(one):
            m.addAction("Open in new tab", lambda: self.new_tab(one))
            m.addAction("Open in new window", lambda: self.ctl.open_explorer(one))
        if one and fsinfo.isfile(one):
            if features.on("features/notepad_edit") and self._is_text(one):
                m.addAction(_edit_icon(), "Edit in Notepad", lambda: self.edit_file(one))
            ow = m.addMenu("Open with")
            ow.addAction(_edit_icon(), "Caracal Notepad",
                         lambda: self.edit_file(one))
            ow.addSeparator()
            if pth.WINDOWS:
                self._windows_open_with(ow, one)
            else:
                mt = QMimeDatabase().mimeTypeForFile(one, QMimeDatabase.MatchExtension if fsinfo.is_remote(one)
                                                     else QMimeDatabase.MatchDefault)
                for app in openwith.apps_for([mt.name()] + mt.allAncestors())[:12]:
                    ow.addAction(_app_icon(app.icon), app.name, lambda a=app: a.launch([one]))
            ow.addSeparator()
            ow.addAction("Choose another app…", lambda: self.open_with(one))
        if self.in_trash():
            m.addSeparator()
            m.addAction(t.icon("undo") if not t.icon("undo").isNull() else t.icon("back"),
                        "Restore", lambda: self.restore(paths))
        if features.on("features/archive_menu"):
            if one and fileops.is_archive(one):
                if self._archive_as_folder(one):
                    m.addAction(t.icon("folder"), "Open as folder", lambda: self.open_archive(one))
                    m.addAction(t.icon("open"), "Open with the default app", lambda: self.open_file(one))
                m.addAction(t.icon("open"), "Extract all…", lambda: self.extract(one))
            m.addAction(t.icon("new"), "Compress to ZIP file", lambda: self.compress(paths))
        self._sevenzip_menu(m, paths)
        m.addSeparator()
        m.addAction(t.icon("cut"), "Cut", lambda: self.copy_selection(cut=True))
        m.addAction(t.icon("copy"), "Copy", lambda: self.copy_selection())
        if one and self._is_folder(one):
            m.addAction(t.icon("paste"), "Paste into folder", lambda: self._paste_into(one))
        od = self._on_demand_location(one) if one else None
        if od is not None:
            m.addAction(t.icon("downloads") if not t.icon("downloads").isNull() else t.icon("open"),
                        "Always keep on this device", lambda: self.keep_on_device(one)
                        if self._is_folder(one) else self.keep_on_device(os.path.dirname(one)))
            if features.on("features/free_up_folder"):
                m.addAction("Free up space", lambda: self.free_up(od, one))
            self._cloud_menu(m, od, one)
        self._share_menu(m, paths)
        m.addSeparator()
        if self.other_side() is not None:
            m.addAction(t.icon("copy"), "Copy to other side", lambda: self.to_other_side("copy"))
            m.addAction(t.icon("cut"), "Move to other side", lambda: self.to_other_side("move"))
        m.addAction("Copy as path", self.copy_path)
        self._picture_menu(m, paths)
        self._video_menu(m, paths)
        if features.on("features/convert_menu") and not self.in_trash():
            from caracal.explorer import convertui
            convertui.fill(self, m, paths)
        if one and features.on("features/smb_share") and not fsinfo.is_remote(one):
            from caracal.explorer import sharing
            if sharing.can_share(one):
                shared = sharing.share_of(one)
                m.addAction(("Shared as “%s” — change…" % shared) if shared else "Give access to…",
                            lambda: self.give_access(one))
        if one and self._is_folder(one) and features.on("features/backups") and \
                hasattr(self.ctl, "show_backups"):
            m.addAction("Back up this folder…", lambda: self.ctl.show_backups(self, one))
        if one and self._is_folder(one) and features.on("features/offline_copies"):
            self._offline_menu(m, one)
        if one and self._is_folder(one):
            if one in self.nav.pinned:
                m.addAction(t.icon("pin"), "Unpin from Quick access", lambda: self.unpin(one))
            else:
                m.addAction(t.icon("pin"), "Pin to Quick access", lambda: self.pin(one))
            m.addAction(t.icon("terminal"), "Open in terminal", lambda: self.open_terminal(one))
            m.addAction(t.icon("search"), "Search in this folder (instant)",
                        lambda: self.ctl.open_search("", one))
            self._index_menu(m, one)
        if not self.in_trash():
            self._space_tools_menu(m, paths)
        if self.model.tags_on() and not self.in_trash():
            self._tags_menu(m.addMenu("Tags"), paths)
        self._print_menu(m, paths)
        if one:
            m.addAction(t.icon("rename"), "Rename", self.rename)
        m.addAction(t.icon("delete"), "Delete", lambda: self.delete())
        m.addSeparator()
        m.addAction(t.icon("properties"), "Properties", self.properties)

    # -- tags ---------------------------------------------------------------------------------

    def _tags_menu(self, m, paths):
        """Tick a tag to put it on every selected item, untick to take it off."""
        from caracal.explorer import tags
        current = {p: tags.get(p) for p in paths[:500]}
        table = tags.colors(self.settings)
        for name in tags.known(self.settings):
            on = all(name.lower() in {x.lower() for x in v} for v in current.values())
            a = m.addAction(_dot_icon(table.get(name.lower())), name.capitalize()
                            if name.lower() in tags.DEFAULT_COLORS else name)
            a.setCheckable(True)
            a.setChecked(on)
            a.triggered.connect(lambda checked, n=name: self.set_tag(paths, n, checked))
        m.addSeparator()
        m.addAction("New tag…", lambda: self.new_tag(paths))
        if any(current.values()):
            m.addAction("Remove all tags", lambda: self.clear_tags(paths))
        m.addAction("Tag colours…", self.edit_tag_colors)

    def _apply_tags(self, paths, change):
        from caracal.explorer import tags
        failed = []
        for p in paths:
            try:
                new = tags.set_tags(p, change(tags.get(p)))
            except OSError as exc:
                failed.append("%s: %s" % (os.path.basename(p), exc.strerror or exc))
                continue
            tags.record(self.settings, p, new)
            for w in (self, self.other_side()):
                if w is not None:
                    w.model.set_entry_tags(p, new)
        if [n for n, _c in self._tags_for_nav()] != [n for n, _c in self.nav.tags]:
            self._rebuild_nav()
        if self.current_location().startswith("caracal:tag"):
            self._show_page(self.current_location())
        if failed:
            QMessageBox.warning(self, "Tags", "This drive can't store tags on some items (it "
                                "doesn't support extended attributes):\n\n" + "\n".join(failed[:10]))

    def set_tag(self, paths, name, on=True):
        from caracal.explorer import tags
        tags.remember(self.settings, name)
        if on:
            self._apply_tags(paths, lambda cur: cur + [name])
        else:
            self._apply_tags(paths, lambda cur: [x for x in cur if x.lower() != name.lower()])

    def clear_tags(self, paths):
        self._apply_tags(paths, lambda cur: [])

    def new_tag(self, paths):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "New tag", "Tag name:")
        name = name.strip().replace(",", " ")
        if ok and name:
            self.set_tag(paths, name, True)

    def edit_tag_colors(self):
        from PySide6.QtWidgets import QColorDialog, QInputDialog
        from caracal.explorer import tags
        names = tags.known(self.settings)
        name, ok = QInputDialog.getItem(self, "Tag colours", "Tag:", names, 0, True)
        name = name.strip().lower()
        if not ok or not name:
            return
        table = tags.colors(self.settings)
        start = QColor(table.get(name, "#888888"))
        c = QColorDialog.getColor(start, self, "Colour for “%s”" % name)
        if not c.isValid():
            return
        import json
        try:
            custom = json.loads(self.settings.value("explorer/tag_colors", "") or "{}")
        except ValueError:
            custom = {}
        custom[name] = c.name()
        tags.save_colors(self.settings, custom)
        tags.remember(self.settings, name)
        for w in (self, self.other_side()):
            if w is not None:
                w.model.reload_tag_colors()

    # -- offline copies ---------------------------------------------------------------------

    def _offline_menu(self, m, folder):
        from caracal import offline
        pair = offline.find(self.settings, folder)
        if pair is not None:
            m.addAction(theme.get().icon("refresh"), "Sync offline copy now",
                        lambda: self.ctl.sync_offline(only=pair["id"], force=True,
                                                      done_cb=lambda *_a: self._offline_synced(pair)))
            other = pair["local"] if folder.startswith(pair["remote"]) else pair["remote"]
            m.addAction("Go to the %s" % ("offline copy" if other == pair["local"] else
                                         "network folder"), lambda: self.go(other))
            m.addAction("Move offline copy…", lambda: self.move_offline(pair))
            m.addAction("Stop keeping a copy on this computer…",
                        lambda: self.stop_offline(pair))
        elif fsinfo.is_remote(folder):
            m.addAction(theme.get().icon("downloads") if not theme.get().icon("downloads").isNull()
                        else theme.get().icon("folder"), "Keep a copy on this computer",
                        lambda: self.keep_offline(folder))

    def keep_offline(self, folder, checked=False, root=None):
        from caracal import offline
        if root is None:
            root = offline.root(self.settings)
            if str(self.settings.value("offline/ask_where", "false")).lower() in ("true", "1"):
                chosen = QFileDialog.getExistingDirectory(
                    self, "Where should the offline copy of %s go?"
                    % pth.name(folder),
                    root if os.path.isdir(root) else os.path.expanduser("~"))
                if not chosen:
                    return
                root = chosen
        limit = offline.limit_bytes(self.settings)
        if not checked and (features.on("features/offline_size_check") or limit):
            name = pth.name(folder)
            self.status.setText("Checking how big %s is…" % name)
            pairs = offline.load(self.settings) if limit else []

            def work():
                size, free = offline.room_for(folder, root)
                used = sum(offline.folder_size(d["local"]) for d in pairs
                           if os.path.isdir(d["local"]))
                return size, free, used

            def done(res, err):
                if not shiboken6.isValid(self):
                    return
                if err or not res:
                    return self.keep_offline(folder, checked=True, root=root)
                size, free, used = res
                if features.on("features/offline_size_check"):
                    verdict = offline.room_verdict(size, free)
                    if verdict == "no":
                        self.status.setText("")
                        QMessageBox.warning(
                            self, "Offline copy",
                            "%s holds %s, but there's only %s free on this computer. Free up "
                            "space or choose another place for offline copies (Preferences → "
                            "Explorer)." % (name, format_size(size), format_size(free)))
                        return
                    if verdict == "ask" and QMessageBox.question(
                            self, "Offline copy", "%s holds %s, more than half of the %s free "
                            "on this computer. Keep a copy anyway?" % (
                                name, format_size(size), format_size(free))) != QMessageBox.Yes:
                        self.status.setText("")
                        return
                if offline.over_limit(used, size, limit) and QMessageBox.question(
                        self, "Offline copy", "%s holds %s. With it, offline copies would take "
                        "%s — over your limit of %s (Preferences → Network drives). Keep a copy "
                        "anyway?" % (name, format_size(size), format_size(used + size),
                                     format_size(limit))) != QMessageBox.Yes:
                    self.status.setText("")
                    return
                self.keep_offline(folder, checked=True, root=root)
            run_async(self, work, done)
            return
        if not self._offline_root_ready(root, lambda: self._keep_offline_in(folder, root)):
            return
        self._keep_offline_in(folder, root)

    def _offline_root_ready(self, root, then):
        """True if root can be written now; otherwise asks the helper to make /mnt/<name>
        (one password prompt) and calls `then` afterwards, or explains, and returns False."""
        root = root.rstrip("/")
        if not root.startswith(("/mnt/", "/media/")) or \
                (os.path.isdir(root) and os.access(root, os.W_OK)):
            return True
        if not os.path.isdir(os.path.dirname(root)) or root.count("/") != 2:
            QMessageBox.warning(self, "Offline copy", "Caracal can't write to %s. Choose "
                                "another place for offline copies (Preferences → Network drives)."
                                % root)
            return False
        self.ctl._with_folder(root, then, parent=self)
        return False

    def _keep_offline_in(self, folder, root):
        from caracal import offline
        if not shiboken6.isValid(self):
            return
        pair = offline.add(self.settings, folder, root=root)
        self.status.setText("Copying %s to %s…" % (os.path.basename(folder), pair["local"]))
        if not features.on("features/offline_nav") and pair["local"] not in self.nav.pinned:
            self.pin(pair["local"])
        self.refresh_offline_nav()
        self.ctl.sync_offline(only=pair["id"], force=True,
                              done_cb=lambda *_a: self._offline_synced(pair))

    def move_offline(self, pair):
        from caracal import offline
        where = QFileDialog.getExistingDirectory(
            self, "Move the offline copy of %s to…" % os.path.basename(pair["remote"]),
            os.path.dirname(pair["local"]))
        if not where or pth.same(where, os.path.dirname(pair["local"])):
            return
        if not self._offline_root_ready(where, lambda: self._move_offline_to(pair, where)):
            return
        self._move_offline_to(pair, where)

    def _move_offline_to(self, pair, where):
        from caracal import offline
        if self.ctl._offline_running:
            QMessageBox.information(self, "Offline copy", "An offline copy is syncing; try "
                                    "again in a moment.")
            return
        try:
            old, new = offline.plan_move(self.settings, pair["id"], where)
        except OSError as exc:
            QMessageBox.warning(self, "Offline copy", str(exc))
            return
        self.status.setText("Moving %s to %s…" % (old, where))

        def done(_r, err):
            if not shiboken6.isValid(self):
                return
            if err:
                self.status.setText("")
                QMessageBox.warning(self, "Offline copy", "Couldn't move %s:\n%s" % (old, err))
                if not os.path.isdir(old) and os.path.isdir(new):
                    offline.set_local(self.settings, pair["id"], new)   # moved after all
                return
            offline.set_local(self.settings, pair["id"], new)
            if old in self.nav.pinned:
                self.unpin(old)
                self.pin(new)
            here = self.current_location()
            if pth.under(here, old):
                self.go(new + here[len(old):])
            self.status.setText("Offline copy moved to %s" % new)
            self.refresh_offline_nav()
        run_async(self, lambda: offline.move_files(old, new), done)

    def _offline_synced(self, pair):
        from caracal import offline
        when = offline.last_synced(pair)
        self.status.setText("Offline copy of %s %s" % (
            os.path.basename(pair["remote"]),
            ("synced at " + time.strftime("%H:%M", time.localtime(when))) if when else
            "couldn't sync (is the drive connected?)"))
        if self.current_location() in (pair["local"], pair["remote"]):
            self.refresh()
        self.refresh_offline_nav()

    def stop_offline(self, pair):
        from caracal import offline
        if QMessageBox.question(
                self, "Offline copy", "Stop syncing %s?\n\nThe files already in %s stay there "
                "(delete them yourself if you don't need them); nothing on the network drive "
                "changes." % (pair["remote"], pair["local"])) != QMessageBox.Yes:
            return
        offline.remove(self.settings, pair["id"])
        if pair["local"] in self.nav.pinned:
            self.unpin(pair["local"])
        self.refresh_offline_nav()

    def _sevenzip_menu(self, m, paths):
        where = self.settings.value("explorer/sevenzip_menu", "submenu") or "submenu"
        if where == "off" or not paths or self.in_trash():
            return
        from caracal.explorer import sevenzip
        if not hasattr(self, "sevenzip"):
            self.sevenzip = sevenzip.SevenZip(self)
        if where == "flat":
            m.addSeparator()
            self.sevenzip.fill(m, paths)
            m.addSeparator()
        else:
            self.sevenzip.fill(m.addMenu(sevenzip.menu_icon(), "7-Zip"), paths)

    # -- search index from the right-click menu ---------------------------------------

    def _index_menu(self, m, path):
        """Add 'Index for fast search' (or its management) for a folder or mount."""
        if not path or not fsinfo.isdir(path):
            return
        idx = getattr(self.ctl, "index", None)
        if idx is None:
            return
        t = theme.get()
        root = idx.indexed_root(path)
        covering = idx.covering(path)
        if root:
            sub = m.addMenu(t.icon("search"), "Fast search index")
            st = idx.status().get(root, {})
            line = st.get("state", "")
            if line == "Up to date":
                line = "Up to date — %s files, updated %s" % (
                    format(st.get("files") or 0, ","),
                    ago(st["last_scan"]) if st.get("last_scan") else "never")
            info = sub.addAction(line or "Status unknown")
            info.setEnabled(False)
            sub.addAction("Index status…", self.ctl.show_index_status)
            sub.addSeparator()
            sub.addAction("Re-index now", lambda: idx.rescan(root, full=True))
            content = idx.content_enabled(root)
            a = sub.addAction("Include file contents",
                              lambda: idx.set_drive(root, True, not content))
            a.setCheckable(True)
            a.setChecked(content)
            sub.addSeparator()
            if root.startswith("folder-"):
                sub.addAction("Stop indexing this folder", lambda: idx.remove_folder(path))
            else:
                sub.addAction("Stop indexing this drive", lambda: idx.set_drive(root, False, False))
        elif covering:
            a = m.addAction(t.icon("search"), "Indexed for fast search (part of %s)"
                            % idx.drives[covering[0]].name)
            a.setEnabled(False)
        else:
            drive = next((d for d in self.ctl.drives if pth.same(d.mount_point, path)), None)
            if drive is not None:
                m.addAction(t.icon("search"), "Index this drive for fast search",
                            lambda: idx.set_drive(drive.id, True, False))
            else:
                m.addAction(t.icon("search"), "Index this folder for fast search",
                            lambda: self._start_index(path))

    def _start_index(self, path):
        self.ctl.index.add_folder(path)
        self.status.setText("Indexing %s in the background. Searches here get faster once "
                            "it's done." % (pth.name(path) or path))

    def _paste_into(self, folder):
        md = QApplication.clipboard().mimeData()
        paths = [pth.native(u.toLocalFile()) for u in md.urls() if u.isLocalFile()] if md else []
        cut = md is not None and (
            bytes(md.data("x-special/gnome-copied-files")).startswith(b"cut")
            or bytes(md.data("application/x-kde-cutselection")).strip() == b"1")
        if paths:
            self.run_op("move" if cut else "copy", paths, folder)

    def _background_menu(self, m):
        t = theme.get()
        v = m.addMenu(t.icon("view"), "View")
        for key, (label, _s) in VIEW_MODES.items():
            a = v.addAction(label, lambda k=key: self.set_view(k))
            a.setCheckable(True)
            a.setChecked(self.view_mode == key)
        self._add_view_all_action(v)
        s = m.addMenu(t.icon("sort"), "Sort by")
        self.fill_sort_menu(s, with_group=False)
        g = m.addMenu("Group by")
        self.fill_group_menu(g)
        m.addAction(t.icon("refresh"), "Refresh", self.refresh)
        m.addSeparator()
        md = QApplication.clipboard().mimeData()
        a = m.addAction(t.icon("paste"), "Paste", self.paste)
        a.setEnabled(bool(md and (md.hasUrls() or md.hasImage())))
        a = m.addAction("Undo", self.undo)
        a.setEnabled(bool(self.undo_stack))
        if features.on("features/file_history"):
            m.addAction("File history…", self.file_history)
        m.addSeparator()
        new = m.addMenu(t.icon("new"), "New")
        self.new_menu.aboutToShow.emit()
        for act in self.new_menu.actions():
            new.addAction(act)
        loc = self.current_location()
        if self.in_trash():
            m.addSeparator()
            m.addAction("Restore all items", lambda: self.restore(
                [e.path for e in self.model.entries]))
            m.addAction(t.icon("trash"), "Empty Trash", self.empty_trash)
        m.addSeparator()
        m.addAction(t.icon("terminal"), "Open in terminal", lambda: self.open_terminal(loc))
        m.addAction(t.icon("pin"), "Pin to Quick access", lambda: self.pin(loc))
        self._index_menu(m, loc)
        if not self.in_trash():
            self._space_tools_menu(m, loc)
        m.addAction(t.icon("properties"), "Properties", self.properties)

    def command_search(self):
        from caracal.explorer.palette import CommandPalette
        CommandPalette(self.commands(), self).show()

    def commands(self):
        """Everything the command search (Ctrl+Shift+P) offers."""
        from caracal.commands import Command as C
        from caracal.explorer import savedsearch, tags
        loc = self.current_location()
        real = bool(loc) and loc not in PSEUDO
        sel = self.selected_paths() if real else []
        ctl = self.ctl
        km = getattr(self, "key_map", {})

        def k(cid):
            return ", ".join(km.get(cid, []))
        out = [
            C("Back", self.back, "Go", k("back")), C("Forward", self.forward, "Go", k("forward")),
            C("Up one level", self.up, "Go", k("up")), C("Refresh", self.refresh, "View", k("refresh")),
            C("Edit the address", self.address.start_edit, "Go", k("address"), "path type location"),
            C("Search this folder", self._focus_search, "Search", k("search"), "find"),
            C("New tab", lambda: self.new_tab(None), "Window", k("new_tab")),
            C("Close tab", self.close_current_tab, "Window", k("close_tab")),
            C("New window", lambda: ctl.open_explorer(loc), "Window", k("new_window")),
            C("Show or hide the preview pane", self.toggle_preview, "View", k("preview"), "details pane"),
            C("Show or hide the navigation pane", self.toggle_nav, "View", "", "sidebar left"),
            C("Show or hide hidden files", self.toggle_hidden, "View", k("hidden"), "dotfiles"),
            C("Show or hide file name extensions", self.toggle_ext, "View"),
            C("Choose columns…", self.choose_columns, "View", "", "details"),
        ]
        for key, (label, _s) in VIEW_MODES.items():
            out.append(C("%s view" % label, lambda k=key: self.set_view(k), "View", "", "icons layout"))
        if not self.embedded and features.on("features/split_view"):
            out.append(C("Split view on or off", lambda: self.set_split(self.other is None), "View",
                         k("split"), "two panes dual side by side"))
        if self.other_side() is not None and features.on("features/compare"):
            out.append(C("Compare the two sides", self.compare_sides, "Tools", "", "diff"))
        if real:
            out += [C("New folder", self.new_folder, "File", k("new_folder"), "create directory"),
                    C("Paste", self.paste, "File", k("paste")),
                    C("Select all", self.select_all, "File", k("select_all")),
                    C("Open in terminal", lambda: self.open_terminal(loc), "Tools", "", "shell console"),
                    C("Pin this folder to Quick access", lambda: self.pin(loc), "File", "", "favourite"),
                    C("Properties of this folder", lambda: PropertiesDialog([loc], self).exec(),
                      "File")]
            if features.on("features/duplicate_finder"):
                out.append(C("Find duplicate files…", lambda: self.find_duplicates(loc), "Tools",
                             "", "same identical copies similar photos pictures videos music clean"))
            if features.on("features/space_map"):
                out.append(C("Space map…", lambda: self.space_map(loc), "Tools", "",
                             "disk usage size treemap what takes room"))
        if sel:
            out += [C("Rename", self.rename, "File", k("rename")), C("Delete", lambda: self.delete(), "File", k("delete"),
                                                               "trash remove"),
                    C("Copy", lambda: self.copy_selection(), "File", k("copy")),
                    C("Cut", lambda: self.copy_selection(cut=True), "File", k("cut")),
                    C("Copy as path", self.copy_path, "File", k("copy_path")),
                    C("Properties", self.properties, "File", k("properties"))]
            from caracal.explorer import sharelink
            if not self.in_trash() and sharelink.available(sel, self.nav.locations):
                out.append(C("Share link…", lambda: self.share_link(self.selected_paths()), "File",
                             "", "web link send download filerun nextcloud curl"))
            if len(sel) > 1:
                out.append(C("Rename all selected…", lambda: self.batch_rename(sel), "File", "",
                             "batch bulk"))
            if self.model.tags_on():
                for n in tags.known(self.settings):
                    out.append(C("Tag selection “%s”" % n, lambda n=n: self.set_tag(sel, n, True),
                                 "Tags", "", "label colour"))
        if self.undo_stack:
            out.append(C("Undo", self.undo, "File", k("undo")))
        if features.on("features/backups") and hasattr(self.ctl, "show_backups"):
            out.append(C("Backups…", lambda: self.ctl.show_backups(self), "Tools", "",
                         "backup schedule copy snapshot"))
        if features.on("features/file_history"):
            out.append(C("File history…", self.file_history, "File", "",
                         "undo changes log recent operations"))
        if self.in_trash():
            out.append(C("Empty Trash", self.empty_trash, "File"))
        # places
        for p in self.nav.pinned:
            out.append(C(pth.name(p) or p, lambda p=p: self.go(p), "Go to", "",
                         p))
        for name, path, _i in places.user_dirs():
            out.append(C(name, lambda p=path: self.go(p), "Go to", "", path))
        for d in getattr(ctl, "drives", []) or []:
            out.append(C(d.name, lambda d=d: self.go("net:sys:" + d.id), "Go to", "",
                         "network drive " + (d.remote or "")))
        for l_ in self.nav.locations:
            out.append(C(l_.name, lambda l_=l_: self.go("net:user:" + l_.id), "Go to", "",
                         "network location " + (l_.remote or "")))
        out += [C("This PC", lambda: self.go("caracal:thispc"), "Go to", "", "computer drives"),
                C("Network", lambda: self.go("caracal:network"), "Go to"),
                C("Recent files", lambda: self.go("caracal:recent"), "Go to"),
                C("Trash", lambda: self.go("trash:"), "Go to", "", "recycle bin")]
        for ss in savedsearch.load(self.settings):
            out.append(C(ss.get("name") or ss["query"], lambda i=ss["id"]: self.go("search:" + i),
                         "Saved search", "", ss["query"]))
        if self.model.tags_on():
            for n in tags.in_use(self.settings):
                out.append(C(n, lambda n=n: self.go("caracal:tag:" + n), "Tag", "", "tagged"))
        # app
        if hasattr(ctl, "preferences"):
            out.append(C("Preferences…", ctl.preferences, "Caracal", "", "settings options"))
            for page in ("General", "Explorer", "Views and previews", "Copying", "Search",
                         "Network drives", "System tray", "Appearance", "Features",
                         "Keyboard shortcuts", "Backup and sync"):
                out.append(C(page, lambda p=page: ctl.preferences(page=p), "Settings", "",
                             "preferences options"))
            from caracal import features as F
            for f in F.FEATURES:
                out.append(C(f.title, lambda f=f: ctl.preferences(page="Features", search=f.title),
                             "Feature", "", "turn on off enable disable switch " + f.section))
        for name, attr, words in (("Add network location…", "add_network_location", "map drive smb nfs sftp"),
                                  ("Browse the network…", "browse_and_add", "find servers shares"),
                                  ("Fast search index status", "show_index_status", "indexing"),
                                  ("What's new", "show_changelog", "changelog version"),
                                  ("Check for updates", "check_updates", "upgrade"),
                                  ("About Caracal", "show_about", "")):
            target = self if hasattr(self, attr) and attr == "add_network_location" else ctl
            fn = getattr(target, attr, None)
            if callable(fn):
                out.append(C(name, fn, "Caracal", "", words))
        return out

    def _is_folder(self, path):
        """From the listing when it's in there: asking a busy share again can time out, and
        the folder's menu entries would be missing."""
        e = self.model.entry(self.model.index_for_path(path))
        return e.is_dir if e is not None else fsinfo.isdir(path)

    def _space_tools_menu(self, m, paths, sure=False):
        """For a folder or several (sure: known to be folders, don't ask the drive)."""
        paths = [paths] if isinstance(paths, str) else list(paths or ())
        if not paths or not all(pth.is_fs(p) and (sure or self._is_folder(p)) for p in paths):
            return
        t = theme.get()
        path = paths[0]
        if features.on("features/duplicate_finder"):
            m.addAction(t.icon("duplicates"), "Find duplicate files…", lambda: self.find_duplicates(paths))
        if features.on("features/space_map") and len(paths) == 1:
            m.addAction(t.icon("view"), "Space map…", lambda: self.space_map(path))

    def find_duplicates(self, path=None):
        """path: a folder or several; without it, the selected folders or the open one."""
        from caracal.explorer.dupesui import SetupDialog
        roots = [path] if isinstance(path, str) else list(path or ())
        if not roots:
            roots = [p for p in self.selected_paths() if fsinfo.isdir(p)]
        loc = self.current_location() or ""
        if not roots and pth.is_fs(loc) and not self.searching:
            roots = [loc]
        SetupDialog(self, roots).show()

    def space_map(self, path=None):
        from caracal.explorer.spacetools import SpaceMapDialog
        SpaceMapDialog(self, path or self.current_location()).show()

    # ======================================================================
    # search
    # ======================================================================

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _search_text_changed(self, text):
        """Search as you type (Preferences → Explorer), or wait for Enter (the default).
        Clearing the box always goes back to the folder."""
        if not text.strip():
            self.search_timer.stop()
            self._end_search()
            return
        if explorer_setting(self.settings, "search_as_you_type", False):
            self.search_timer.start(250)

    def _search_enter(self):
        self.search_timer.stop()
        self.run_search()

    def save_search(self):
        """Keep the current search (words, filters and folder) in Quick access."""
        from PySide6.QtWidgets import QInputDialog
        from caracal.explorer import savedsearch
        text = self.search.text().strip()
        if not text:
            return
        loc = self.current_location()
        scope = loc if loc and loc not in PSEUDO else ""
        name, ok = QInputDialog.getText(self, "Save search", "Name in Quick access:",
                                        text=text if not scope else "%s in %s" % (
                                            text, location_label(scope)))
        if not ok:
            return
        savedsearch.add(self.settings, name.strip(), text, scope)
        self.nav.saved_searches = savedsearch.load(self.settings)
        self._rebuild_nav()
        self.status.setText("Saved to Quick access.")

    def open_saved_search(self, loc):
        from caracal.explorer import savedsearch
        ss = savedsearch.find(self.settings, loc)
        if ss is None:
            return
        folder = ss.get("folder") or "caracal:thispc"
        if self.current_location() != folder:
            self.go(folder)
        self.search.blockSignals(True)
        self.search.setText(ss["query"])
        self.search.blockSignals(False)
        self.run_search()

    def _saved_search_menu(self, m, loc):
        from PySide6.QtWidgets import QInputDialog
        from caracal.explorer import savedsearch
        ss = savedsearch.find(self.settings, loc)
        if ss is None:
            return

        def rename():
            name, ok = QInputDialog.getText(self, "Rename saved search", "Name:",
                                            text=ss.get("name") or ss["query"])
            if ok:
                savedsearch.rename(self.settings, ss["id"], name.strip())
                self._drives_changed()

        def remove():
            savedsearch.remove(self.settings, ss["id"])
            self._drives_changed()
        m.addAction(theme.get().icon("search"), "Run search", lambda: self.go(loc))
        m.addAction(theme.get().icon("rename"), "Rename…", rename)
        m.addAction(theme.get().icon("delete"), "Remove from Quick access", remove)

    def run_search(self):
        text = self.search.text().strip()
        if not text:
            self._end_search()
            return
        self.save_search_act.setVisible(features.on("features/saved_searches"))
        loc = self.current_location()
        scope = loc if loc and loc not in PSEUDO else ""
        self.search_gen += 1
        gen = self.search_gen
        if not self.searching:
            # results look like the folder the search starts in (Home / This PC: the default)
            self._show_folder_view(loc if scope else "")
        self.searching = True
        self.results_model.removeRows(0, self.results_model.rowCount())
        self._result_dirs = set()
        self.content.setCurrentWidget(self._results_widget())
        indexed = self._indexed_scope(scope)
        conn = indexdb.connect(readonly=True) if indexed is not None else None
        if conn is not None:
            q = indexdb.parse_query(text)
            q.folder = scope
            try:
                rows, total, ms = indexdb.search(conn, q, limit=2000, drives=indexed or None)
            except Exception:       # index busy or being rebuilt: search the folders instead
                rows = None
            finally:
                conn.close()
        if conn is not None and rows is not None:
            if q.tags:
                from caracal.explorer import tags as ftags
                rows = [r for r in rows if ftags.has_all(r.path, q.tags)]
                total = len(rows)
            self._search_batch(gen, [(r.path, r.is_dir, r.mtime, r.size) for r in rows])
            self._search_summary = "%s results in %s (⚡ from the index)%s" % (
                format(total, ",") if total is not None else "20,000+",
                self._fmt_secs(ms / 1000.0),
                "" if total is None or total <= len(rows) else " · showing %d" % len(rows))
            self.status.setText(self._search_summary)
            return
        self._search_started = time.monotonic()
        self._search_summary = ""
        self.status.setText("Searching %s…" % location_label(scope))
        self._walk_running = True
        self._sync_busy()
        q = indexdb.parse_query(text)
        if q.content:
            self.status.setText("Searching %s… (content: needs an indexed folder; matching "
                                "names only)" % location_label(scope))
        root = scope or os.path.expanduser("~")
        od = self._on_demand_location(root) if root else None
        from caracal import cloudapi
        if od is not None and q.words and cloudapi.supported(od) and \
                features.on("features/server_search"):
            self.status.setText("Searching %s on the server…" % od.name)
            threading.Thread(target=self._server_search, args=(gen, od, root, q),
                             daemon=True).start()
            return
        threading.Thread(target=self._walk_search, args=(gen, root, q), daemon=True).start()

    def _server_search(self, gen, loc, root, q):
        """Ask a Nextcloud/FileRun server instead of listing every folder of the drive
        (which would download each folder's listing). Falls back to walking on error."""
        from caracal import cloudapi
        try:
            hits = cloudapi.Account(loc).search(max(q.words, key=len), limit=2000)
        except cloudapi.ApiError:
            return self._walk_search(gen, root, q)
        prefix = pth.trail(root)
        rows = []
        for path, size, mtime, is_dir in hits:
            low = os.path.basename(path).lower()
            if not path.startswith(prefix) or not all(w in low for w in q.words):
                continue
            if indexdb.matches(q, path, is_dir, size, mtime):
                rows.append((path, is_dir, mtime, size))
        if gen != self.search_gen:
            return
        if rows:
            self.search_relay.batch.emit(gen, rows)
        self.search_relay.finished.emit(gen, False)

    def _indexed_scope(self, scope):
        """Index roots to search if scope is inside an indexed drive or folder (or global)."""
        idx = getattr(self.ctl, "index", None)
        if idx is None:
            return None
        if not scope:
            enabled = [i for i in idx.drives if idx.is_enabled(i)]
            return enabled or None
        return idx.covering(scope) or None

    def _walk_search(self, gen, root, q):
        """Search a disk or share that isn't indexed: names, wildcards and the same filters
        as the index (ext:, kind:, size:, modified:, tag:, folder:)."""
        batch, count, last = [], 0, time.monotonic()
        if q.tags:
            from caracal.explorer import tags as ftags
        for dirpath, dirs, files in os.walk(root):
            if gen != self.search_gen:
                return
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in dirs + files:
                low = name.lower()
                if all(w in low for w in q.words):
                    p = os.path.join(dirpath, name)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    is_dir = stat.S_ISDIR(st.st_mode)
                    if not indexdb.matches(q, p, is_dir, st.st_size, st.st_mtime):
                        continue
                    if q.tags and not ftags.has_all(p, q.tags):
                        continue
                    batch.append((p, is_dir, st.st_mtime, st.st_size))
                    count += 1
            if batch and (time.monotonic() - last > 0.3 or len(batch) > 200):
                self.search_relay.batch.emit(gen, batch)
                batch, last = [], time.monotonic()
            if count >= 5000:
                break
        if batch:
            self.search_relay.batch.emit(gen, batch)
        self.search_relay.finished.emit(gen, count >= 5000)

    def _search_batch(self, gen, rows):
        if gen != self.search_gen:
            return
        t = theme.get()
        for path, is_dir, mtime, size in rows:
            name = QStandardItem(t.icon("folder") if is_dir else theme.file_info_icon(path),
                                 os.path.basename(path))
            name.setData(path, Qt.UserRole)
            name.setData((bool(is_dir), int(size or 0), mtime), resultview.INFO_ROLE)
            name.setToolTip(path)
            if is_dir:
                self._result_dirs.add(path)
            name.setData(("0" if is_dir else "1") + os.path.basename(path).lower(), SORT_ROLE)
            folder = QStandardItem(os.path.dirname(path))
            folder.setData(os.path.dirname(path).lower(), SORT_ROLE)
            date = QStandardItem(time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)))
            date.setData(float(mtime or 0), SORT_ROLE)
            sz = QStandardItem("" if is_dir else format_size(size))
            sz.setData(-1 if is_dir else int(size or 0), SORT_ROLE)
            sz.setData(int(Qt.AlignRight | Qt.AlignVCenter), Qt.TextAlignmentRole)
            self.results_model.appendRow([name, folder, date, sz])
        hdr = self.results.header()
        if hdr.isSortIndicatorShown() and rows:
            # results still arriving: keep them in the order the user chose
            self.results_model.sort(hdr.sortIndicatorSection(), hdr.sortIndicatorOrder())
        self._update_status()

    def _search_done(self, gen, capped):
        if gen == self.search_gen:
            n = self.results_model.rowCount()
            took = time.monotonic() - getattr(self, "_search_started", time.monotonic())
            loc = self.current_location() or ""
            hint = " — index this folder for instant results" if (
                fsinfo.is_remote(loc) and not self._covering_root(loc)) else ""
            self._search_summary = "%d result%s in %s (searched %s%s)%s" % (
                n, "" if n == 1 else "s", self._fmt_secs(took),
                "the share" if fsinfo.is_remote(loc) else "the disk",
                ", stopped at 5,000" if capped else "", hint)
            self.status.setText(self._search_summary)
            self._walk_running = False
            self._sync_busy()

    def _end_search(self, clear_box=False):
        if hasattr(self, "save_search_act"):
            self.save_search_act.setVisible(False)
        if not self.searching and not clear_box:
            return
        self.search_gen += 1
        was_searching, self.searching = self.searching, False
        self._walk_running = False
        if clear_box and self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        loc = self.current_location()
        if loc and loc not in PSEUDO:
            if was_searching and self.model.root == loc:
                # a view picked for the results isn't the folder's
                self._show_folder_view(loc, regroup=True)
            self.content.setCurrentWidget(self.details if self.view_mode == "details" else self.icons)
        elif loc:
            self.content.setCurrentWidget(self.tiles)
        self._update_empty_message()
        self._update_status()

    def _open_result(self, idx):
        path = self.results_model.item(idx.row(), 0).data(Qt.UserRole)
        if fsinfo.isdir(path):
            self.go(path)
        else:
            self.open_file(path)

    def _results_menu(self, pos):
        paths = self.selected_paths()
        if not paths:
            return
        m = QMenu(self)
        m.addAction(theme.get().icon("open"), "Open", lambda: [
            self.go(p) if fsinfo.isdir(p) else self.open_file(p) for p in paths[:20]])
        m.addAction(theme.get().icon("folder"), "Open file location", lambda: (
            self.go(os.path.dirname(paths[0])), self.select_paths([paths[0]])))
        m.addSeparator()
        m.addAction(theme.get().icon("copy"), "Copy", lambda: self.copy_selection())
        m.addAction("Copy as path", self.copy_path)
        self._share_menu(m, paths)
        self._space_tools_menu(m, paths)
        m.addAction(theme.get().icon("delete"), "Delete", lambda: self.delete())
        m.addAction(theme.get().icon("properties"), "Properties", self.properties)
        from caracal import seen
        seen.track_menu(m, "top")
        m.exec(self.current_view().viewport().mapToGlobal(pos))

    # ======================================================================

    def closeEvent(self, event):
        ql = getattr(self, "_quick", None)
        if ql is not None and shiboken6.isValid(ql):
            ql.close()                # its own window now: it goes with its Explorer
        if not self.embedded:
            closing = getattr(self.ctl, "explorer_closing", None)
            if callable(closing) and not getattr(self.ctl, "_quitting", False) and \
                    not getattr(self.ctl, "_logging_out", False):
                closing(self)
            if self.other is not None:
                self.set_split(False, remember=False)
            self.settings.setValue("explorer/geometry", self.saveGeometry())
            self.settings.setValue("explorer/columns2", self.details.header().saveState())
            self.settings.setValue("explorer/split", self.split.sizes())
        if self._drives_changed in self.ctl.drive_listeners:
            self.ctl.drive_listeners.remove(self._drives_changed)
        super().closeEvent(event)


def _edit_icon():
    from PySide6.QtGui import QIcon
    for name in ("accessories-text-editor", "text-editor", "document-edit"):
        icon = QIcon.fromTheme(name)
        if not icon.isNull():
            return icon
    return theme.get().icon("file")


SORT_ROLE = Qt.UserRole + 1   # search results: value to sort by


class _TypeAhead:
    """Explorer-style type-to-select: matches the start of item names (never group
    headers); typing the same letter again cycles through items starting with it."""

    def __init__(self, win):
        self._win = win
        self._buf = ""
        self._last = 0.0

    def keyPressEvent(self, e):
        # Space = quick look, unless it's part of a name being typed ("my file")
        if e.key() == Qt.Key_Space and not e.modifiers() and \
                time.monotonic() - self._last > QApplication.keyboardInputInterval() / 1000.0:
            if self._win.quick_look():
                return
        super().keyPressEvent(e)

    def keyboardSearch(self, text):
        if not features.on("features/type_ahead"):
            return
        if not text or not text.isprintable():
            return
        now = time.monotonic()
        interval = QApplication.keyboardInputInterval() / 1000.0
        if now - self._last > interval:
            self._buf = ""
        self._last = now
        self._buf += text.lower()
        self._win._type_ahead(self, self._buf)

    def startDrag(self, actions):
        if pth.WINDOWS and self._shell_drag(actions):
            return
        QAbstractItemView.startDrag(self, actions)

    def _shell_drag(self, actions):
        """Windows: drag the files with the shell's own drag data, like File Explorer."""
        try:
            paths = [p for p in self._win.selected_paths() if pth.is_fs(p)]
        except Exception:
            return False
        if not paths:
            return False
        from caracal.win import dragdrop
        result = dragdrop.drag(paths, int(self.window().winId()),
                               allow_move=bool(actions & Qt.MoveAction))
        if result is None:
            return False
        if result == "move":
            QTimer.singleShot(300, self._win.refresh) if hasattr(self._win, "refresh") else None
        return True


class _TypeAheadTree(_TypeAhead, QTreeView):
    def __init__(self, win):
        QTreeView.__init__(self)
        _TypeAhead.__init__(self, win)

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        """Up and down only: clicking a file with a long name (or a column off to the
        right) doesn't shift the list sideways."""
        h = self.horizontalScrollBar().value()
        QTreeView.scrollTo(self, index, hint)
        self.horizontalScrollBar().setValue(h)


class _TypeAheadList(_TypeAhead, QListView):
    """The icon/list view. Items never move around inside it (Movement Static), but files
    are still dragged out of it and dropped onto it, like Explorer."""

    def __init__(self, win):
        QListView.__init__(self)
        _TypeAhead.__init__(self, win)

    def setViewMode(self, mode):
        # Qt turns dragging and dropping off whenever the mode or movement changes and
        # movement is Static: click-and-drag then rubber-band selects instead of dragging
        # files, and nothing can be dropped on the view. Turn them back on.
        QListView.setViewMode(self, mode)
        self.setMovement(QListView.Static)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    # QListView's own icon-mode drag code moves the icons themselves around (ghost icons
    # follow the pointer, dropped icons land where they were dropped) and reorders rows on
    # a drop between items. Use the plain item-view behavior: drag files, drop into folders.
    def startDrag(self, actions):
        _TypeAhead.startDrag(self, actions)

    def dragMoveEvent(self, e):
        QAbstractItemView.dragMoveEvent(self, e)

    def dropEvent(self, e):
        QAbstractItemView.dropEvent(self, e)


class _ResultKeys:
    """Search results: Space is quick look, like in a folder; typing selects by name (Qt's
    own way: the results aren't the folder's items)."""

    def keyboardSearch(self, text):
        self._last = time.monotonic()       # a Space right after belongs to the name
        QAbstractItemView.keyboardSearch(self, text)


class _ResultsTree(_ResultKeys, _TypeAheadTree):
    pass


class _ResultsList(_ResultKeys, _TypeAheadList):
    def setViewMode(self, mode):
        _TypeAheadList.setViewMode(self, mode)
        self.setDragDropMode(QAbstractItemView.DragOnly)     # nothing can be dropped on results
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)


class FileOpRunner:
    """Runs a FileOperation with a delayed progress dialog, error reporting and undo."""

    def __init__(self, win, kind, sources, dest):
        self.win = win
        self.op = fileops.FileOperation(kind, sources, dest, win)
        label = location_label(dest) if dest else ""
        self.queue = _flag("explorer/transfer_queue")
        if self.queue:
            from caracal.explorer.dialogs import TransferWindow
            self.dialog = TransferWindow.get(win)
            self.panel = self.dialog.add(self.op, label)
        else:
            self.dialog = OperationDialog(self.op, label, win)
        self.op.done.connect(self._done)
        self.finished = False
        from caracal import tasks
        from caracal.explorer.dialogs import VERBS
        n = len(sources)
        self.task = tasks.Task("%s %d item%s%s" % (
            VERBS.get(kind, "Working on"), n, "" if n == 1 else "s", " to " + label if label else ""),
            pause=self._pause if kind in ("copy", "move") else None, cancel=self.op.cancel,
            panelled=self.queue)
        self.op.progress.connect(self._task_progress)

    def _pause(self, on):
        if self.op.paused != on:
            self.dialog.panel.toggle_pause()

    def _task_progress(self, p):
        from caracal import tasks
        frac = p["bytes"] / p["total_bytes"] if p["total_bytes"] else \
            p["files"] / p["total_files"] if p["total_files"] else -1.0
        tasks.hub().update(self.task, fraction=frac, detail=p["current"],
                           state=p["state"] if p["state"] in (tasks.PAUSED, tasks.WAITING)
                           else tasks.RUNNING)

    def start(self):
        self.op.start()
        QTimer.singleShot(500, self._show)

    def _show(self):
        if self.finished:
            return
        from caracal import tasks
        tasks.hub().add(self.task)
        if self.queue:
            if not self.dialog.isVisible():
                self.dialog.show()
            self.dialog.raise_()
        else:
            self.dialog.show()

    def _done(self, result):
        self.finished = True
        from caracal import tasks
        tasks.hub().remove(self.task)
        if not self.queue:
            self.dialog.close()
        win = self.win
        if result.get("undo"):
            win.undo_stack.append(result["undo"])
        errors = [e for e in result["errors"] if not e.startswith("NOTRASH:")]
        notrash = [e[8:] for e in result["errors"] if e.startswith("NOTRASH:")]
        if notrash:
            n = len(notrash)
            if QMessageBox.question(win, "Delete", "%s can't be moved to the Trash (network drives "
                                    "and some disks don't have one).\n\nDelete %s permanently?"
                                    % ("This item" if n == 1 else "%d items" % n,
                                       "it" if n == 1 else "them")) == QMessageBox.Yes:
                win.run_op("delete", notrash)
        denied = [p for p in result.get("denied") or [] if fileops.is_trash_item(p)]
        if denied and not result.get("cancelled") and not pth.WINDOWS and \
                callable(getattr(win.ctl, "_run", None)):
            win.offer_admin_trash_delete(denied, errors)
        elif errors and not result.get("cancelled"):
            QMessageBox.warning(win, "Explorer", "Some items couldn't be processed:\n\n"
                                + "\n".join(errors[:15]))
        if self.op.kind in ("copy", "move") and result.get("created"):
            if self.op.dest == win.current_location():
                win.select_paths(result["created"])
        win.ctl.refresh_soon()


def recent_files(limit=20, settings=None):
    from caracal.explorer import recent
    from PySide6.QtCore import QSettings
    return recent.files(settings or QSettings("caracal", "caracal"), limit, fsinfo.isfile)


def _prefill_location(dlg, address):
    m = re.match(r"^(\w+)://(?:([^@/]+)@)?([^/:]+)(?::(\d+))?(/.*)?$", address)
    if not m:
        return
    if m.group(1).lower().startswith("http"):
        dlg.url.setText(address)
        return
    if m.group(2):
        dlg.user.setText(m.group(2))
    dlg.host.setText(m.group(3))
    if m.group(4):
        dlg.port.setValue(int(m.group(4)))
    if m.group(5):
        dlg.path.setText(m.group(5))


def _app_icon(name):
    from PySide6.QtGui import QIcon
    if name and os.path.isabs(name):
        return QIcon(name)
    return QIcon.fromTheme(name or "application-x-executable")


def _dot_icon(color):
    from PySide6.QtGui import QIcon, QPainter, QPixmap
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


def _vsep():
    f = QFrame()
    f.setFrameShape(QFrame.VLine)
    f.setFixedHeight(22)
    f.setStyleSheet("color: palette(mid);")
    return f
