# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Find duplicate files…: the options window and the results window. The check itself is in
caracal.dupcheck and runs as a background task (dupjobs.py)."""

import collections
import contextlib
import json
import os
import threading
import time

import shiboken6
from PySide6.QtCore import QDate, QDateTime, QObject, QSize, Qt, QTime, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QListWidget, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

from caracal import compat, dupcheck, fsinfo, mediaprint
from caracal import paths as pth
from caracal.explorer import dupjobs
from caracal.model import format_size

KIND_LABELS = (("pictures", "Pictures"), ("video", "Videos"), ("music", "Music"),
               ("other", "Everything else"))
EXACT_LABELS = (
    ("name", "Name", "Same name, also with “(1)”, “- Copy” and the like. Instant, but the "
                     "contents can be completely different."),
    ("namesize", "Name and size (or date)", "Same name and the same size, or the same date. "
     "Instant; usually right, but the contents aren't looked at."),
    ("quick", "Quick check (recommended)", "Same size, and the start, end and three places in "
     "between are the same. Finds renamed copies and reads at most 320 KB of a file, so it's "
     "fast on network drives too."),
    ("full", "Full contents", "Reads possible copies completely: certain, but on a network "
     "drive it takes as long as copying them."),
    ("", "Don't look for exact copies", "Only the lookalikes ticked below."))
PRESETS = (
    ("Pictures and videos", dict(kinds=["pictures", "video"], exact="quick",
                                 similar_pictures=True, similar_videos=False,
                                 same_song=False, same_sound=False)),
    ("Pictures and videos, thorough (slow)", dict(
        kinds=["pictures", "video"], exact="quick", similar_pictures=True, similar_videos=True,
        same_song=False, same_sound=False)),
    ("Music", dict(kinds=["music"], exact="quick", similar_pictures=False, similar_videos=False,
                   same_song=True, same_sound=False)),
    ("Exact copies of any file", dict(kinds=list(dupcheck.KINDS), exact="quick",
                                      similar_pictures=False, similar_videos=False,
                                      same_song=False, same_sound=False)))
RAM = ((256, "Little (256 MB)"), (1024, "1 GB"), (2048, "2 GB"), (4096, "4 GB"), (8192, "8 GB"))


def total_ram_mb():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") >> 20
    except (ValueError, OSError, AttributeError):
        return 0


def _tip(w, text):
    w.setToolTip(text)
    return w


class SetupDialog(QDialog):
    """Where to look, for what, and how hard. Remembers the choices, never the folders."""

    def __init__(self, win, roots):
        super().__init__(win)
        self.win = win
        if win is not None:
            self.setPalette(win.palette())
        self.setWindowTitle("Find duplicate files")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.job = None
        outer = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        area.setWidget(body)
        outer.addWidget(area, 1)

        # where
        box = QGroupBox("Look in")
        g = QVBoxLayout(box)
        row = QHBoxLayout()
        self.roots = _tip(QListWidget(), "The folders to check. They can be on different drives: "
                                         "copies are found across all of them.")
        self.roots.setMaximumHeight(76)
        self.roots.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for r in roots:
            self.roots.addItem(r)
        row.addWidget(self.roots, 1)
        row.addLayout(self._list_buttons(self.roots))
        g.addLayout(row)
        self.sub = _tip(QCheckBox("Include subfolders"), "Also look in every folder inside these.")
        self.hidden = _tip(QCheckBox("Include hidden files and folders"),
                           "Also check files and folders that are normally hidden.")
        line = QHBoxLayout()
        line.addWidget(self.sub)
        line.addWidget(self.hidden)
        line.addStretch(1)
        g.addLayout(line)
        g.addWidget(QLabel("Skip these folders:"))
        row = QHBoxLayout()
        self.skip = _tip(QListWidget(), "Folders inside the ones above that are left alone. "
                                        "Trash folders and snapshots are always skipped.")
        self.skip.setMaximumHeight(52)
        self.skip.setSelectionMode(QAbstractItemView.ExtendedSelection)
        row.addWidget(self.skip, 1)
        row.addLayout(self._list_buttons(self.skip))
        g.addLayout(row)
        lay.addWidget(box)

        # what
        box = QGroupBox("Look for")
        f = QFormLayout(box)
        self.preset = _tip(QComboBox(), "Sets everything in this box at once; change any of it "
                                        "afterwards.")
        for name, _v in PRESETS:
            self.preset.addItem(name)
        self.preset.addItem("My own choice")
        f.addRow("Clean up", self.preset)
        line = QHBoxLayout()
        self.kinds = {}
        for k, label in KIND_LABELS:
            self.kinds[k] = _tip(QCheckBox(label), "Check files of this kind (by file name ending).")
            line.addWidget(self.kinds[k])
        line.addStretch(1)
        f.addRow("File types", line)
        self.exact = QComboBox()
        for k, label, tip in EXACT_LABELS:
            self.exact.addItem(label, k)
            self.exact.setItemData(self.exact.count() - 1, tip, Qt.ToolTipRole)
        _tip(self.exact, "How sure it has to be that two files are copies. Each level is slower "
                         "and more certain than the one before.")
        f.addRow("Exact copies by", self.exact)
        self.exact_note = QLabel()
        self.exact_note.setWordWrap(True)
        f.addRow("", self.exact_note)
        self.similar_pictures = _tip(QCheckBox("Similar pictures"), "The same photo resized, "
                                     "compressed again or saved as another type.")
        self.similar_videos = _tip(QCheckBox("Similar videos"), "The same video in another size, "
                                   "quality or file type, if it's just as long. Compares six "
                                   "frames of each. The slowest check. Needs FFmpeg.")
        self.same_song = _tip(QCheckBox("Same song (by its tags)"), "Same artist, title and "
                              "length, for example an MP3 and a FLAC. Needs FFmpeg.")
        self.same_sound = _tip(QCheckBox("Same recording (by listening)"), "Compares the first two "
                               "minutes of sound, so it also works when tags are wrong or "
                               "missing. Slow: every song that's about as long as another is read. "
                               "Needs FFmpeg with Chromaprint.")
        two = QVBoxLayout()
        for a, b in ((self.similar_pictures, self.similar_videos), (self.same_song, self.same_sound)):
            line = QHBoxLayout()
            line.addWidget(a, 1)
            line.addWidget(b, 1)
            two.addLayout(line)
        f.addRow("Lookalikes", two)
        self.similarity = _tip(QSlider(Qt.Horizontal), "How alike pictures, videos and sound must "
                               "be. Lower finds more, including different shots of one scene.")
        self.similarity.setRange(82, 100)
        self.sim_label = QLabel()
        line = QHBoxLayout()
        line.addWidget(self.similarity, 1)
        line.addWidget(self.sim_label)
        f.addRow("How alike", line)
        self.tools = QLabel()
        self.tools.setWordWrap(True)
        self.tools.setStyleSheet("color: #c77700;")
        f.addRow("", self.tools)
        lay.addWidget(box)

        # limits
        box = QGroupBox("Limits")
        f = QFormLayout(box)
        self.min_kb = _tip(QSpinBox(), "Files smaller than this are skipped. Tiny files (icons, "
                                       "settings) are often identical on purpose.")
        self.min_kb.setRange(0, 1_000_000_000)
        self.min_kb.setSuffix(" KB")
        self.max_mb = _tip(QSpinBox(), "Files bigger than this are skipped. 0: no limit.")
        self.max_mb.setRange(0, 100_000_000)
        self.max_mb.setSuffix(" MB")
        self.max_mb.setSpecialValueText("No limit")
        line = QHBoxLayout()
        line.addWidget(QLabel("from"))
        line.addWidget(self.min_kb)
        line.addWidget(QLabel("to"))
        line.addWidget(self.max_mb)
        line.addStretch(1)
        f.addRow("File size", line)
        self.after_on = _tip(QCheckBox("from"), "Only files changed on or after this day.")
        self.before_on = _tip(QCheckBox("until"), "Only files changed on or before this day.")
        self.after = _tip(QDateEdit(QDate.currentDate().addYears(-1)), "First day")
        self.before = _tip(QDateEdit(QDate.currentDate()), "Last day")
        line = QHBoxLayout()
        for cb, d in ((self.after_on, self.after), (self.before_on, self.before)):
            d.setCalendarPopup(True)
            d.setEnabled(False)
            cb.toggled.connect(d.setEnabled)
            line.addWidget(cb)
            line.addWidget(d)
        line.addStretch(1)
        f.addRow("Changed", line)
        lay.addWidget(box)

        # speed
        box = QGroupBox("Speed")
        f = QFormLayout(box)
        self.speed = _tip(QComboBox(), "How many folders and files are read at the same time. Fast "
                                       "can slow down other use of the drive or the network.")
        for k, label in (("gentle", "Gentle (stay out of the way)"), ("normal", "Normal"),
                         ("fast", "Fast (everything this computer and the drive can do)")):
            self.speed.addItem(label, k)
        f.addRow("Effort", self.speed)
        self.ram = _tip(QComboBox(), "Memory for bigger reads and for keeping pictures between "
                                     "two steps, so they're read from the drive only once.")
        have = total_ram_mb()
        for mb, label in RAM:
            if not have or mb <= max(256, have // 2):
                self.ram.addItem(label, mb)
        f.addRow("Memory", self.ram)
        self.gpu = _tip(QCheckBox("Use the graphics card to decode videos"), "Only for Similar "
                        "videos. Helps with 4K HEVC and AV1; small videos can get slower. "
                        "Everything else is limited by the drive or network, not by computing.")
        self.previews = _tip(QCheckBox("Use the small preview inside photos first"), "Camera "
                             "photos carry a small preview in their first bytes. Comparing those "
                             "and only reading likely matches completely is much faster on a "
                             "network drive. A photo edited by a program that didn't update its "
                             "preview can be missed.")
        self.index = _tip(QCheckBox("Take the file list from the search index"), "For indexed "
                          "folders: skips listing the whole drive. Files added since the last "
                          "index update are missed.")
        self.raw = _tip(QCheckBox("Compare camera RAW files with pictures"), "Off, a RAW file and "
                        "the JPEG of the same shot aren't reported as duplicates.")
        for w in (self.gpu, self.previews, self.index, self.raw):
            f.addRow("", w)
        lay.addWidget(box)
        lay.addStretch(1)

        self.note = QLabel()
        self.note.setWordWrap(True)
        outer.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = bb.addButton("Start", QDialogButtonBox.AcceptRole)
        self.go.setDefault(True)
        bb.accepted.connect(self.start)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

        self._load()
        self.preset.activated.connect(self._use_preset)
        for w in [self.similar_pictures, self.similar_videos, self.same_song, self.same_sound,
                  *self.kinds.values()]:
            w.toggled.connect(self._changed)
        self.exact.currentIndexChanged.connect(self._changed)
        self.similarity.valueChanged.connect(self._changed)
        self.speed.currentIndexChanged.connect(self._changed)
        self._changed()
        self.resize(620, min(820, self.sizeHint().height() + 500))

    def _list_buttons(self, lst):
        col = QVBoxLayout()
        add = _tip(QPushButton("Add…"), "Add a folder")
        rem = _tip(QPushButton("Remove"), "Take the selected folders off this list")

        def pick():
            start = self.roots.item(0).text() if self.roots.count() else pth.home()
            d = pth.native(QFileDialog.getExistingDirectory(self, "Add folder", start))
            if d and d not in self._items(lst):
                lst.addItem(d)
                self._changed()

        def drop():
            for i in lst.selectedItems():
                lst.takeItem(lst.row(i))
            self._changed()
        add.clicked.connect(pick)
        rem.clicked.connect(drop)
        col.addWidget(add)
        col.addWidget(rem)
        col.addStretch(1)
        return col

    @staticmethod
    def _items(lst):
        return [lst.item(i).text() for i in range(lst.count())]

    # -- values ----------------------------------------------------------------------------

    def _load(self):
        o = dupcheck.Options(min_size=100 * 1024, **PRESETS[0][1])
        try:
            saved = json.loads(self.win.settings.value("dupes/options", "") or "{}")
            o = dupcheck.Options.from_json({**o.to_json(), **saved})
        except (ValueError, TypeError, AttributeError):
            pass
        self.show_options(o)

    def show_options(self, o):
        self.sub.setChecked(o.subfolders)
        self.hidden.setChecked(o.hidden)
        for k, cb in self.kinds.items():
            cb.setChecked(k in o.kinds)
        self.exact.setCurrentIndex(max(0, self.exact.findData(o.exact)))
        for k in ("similar_pictures", "similar_videos", "same_song", "same_sound", "gpu",
                  "previews", "raw"):
            getattr(self, k).setChecked(getattr(o, k))
        self.index.setChecked(o.use_index)
        self.similarity.setValue(o.similarity)
        self.min_kb.setValue(o.min_size // 1024)
        self.max_mb.setValue(o.max_size >> 20)
        self.speed.setCurrentIndex(max(0, self.speed.findData(o.speed)))
        i = self.ram.findData(o.ram_mb)
        self.ram.setCurrentIndex(i if i >= 0 else 0)

    def options(self):
        def stamp(d, days=0):
            return float(QDateTime(d.date().addDays(days), QTime(0, 0)).toSecsSinceEpoch())
        return dupcheck.Options(
            roots=self._items(self.roots), skip=self._items(self.skip),
            subfolders=self.sub.isChecked(), hidden=self.hidden.isChecked(),
            kinds=[k for k, cb in self.kinds.items() if cb.isChecked()],
            exact=self.exact.currentData(), similar_pictures=self.similar_pictures.isChecked(),
            similar_videos=self.similar_videos.isChecked(), same_song=self.same_song.isChecked(),
            same_sound=self.same_sound.isChecked(), similarity=self.similarity.value(),
            min_size=max(1, self.min_kb.value() * 1024), max_size=self.max_mb.value() << 20,
            after=stamp(self.after) if self.after_on.isChecked() else 0,
            before=stamp(self.before, 1) if self.before_on.isChecked() else 0,
            previews=self.previews.isChecked(), raw=self.raw.isChecked(),
            use_index=self.index.isChecked(), speed=self.speed.currentData(),
            ram_mb=self.ram.currentData() or 256, gpu=self.gpu.isChecked())

    def _use_preset(self, i):
        if i < len(PRESETS):
            self.show_options(dupcheck.Options(**{**self.options().to_json(), **PRESETS[i][1]}))
        self._changed()

    def _changed(self, *_a):
        o = self.options()
        match = next((i for i, (_n, v) in enumerate(PRESETS)
                      if all(getattr(o, k) == x for k, x in v.items())), len(PRESETS))
        self.preset.setCurrentIndex(match)
        self.exact_note.setText(next(t for k, _l, t in EXACT_LABELS if k == o.exact))
        looks = o.similar_pictures or o.similar_videos or o.same_sound
        self.similarity.setEnabled(looks)
        self.sim_label.setText("%d %%" % o.similarity)
        for cb, kind in ((self.similar_pictures, "pictures"), (self.similar_videos, "video"),
                         (self.same_song, "music"), (self.same_sound, "music")):
            cb.setEnabled(kind in o.kinds)
        self.gpu.setEnabled(o.similar_videos and "video" in o.kinds)
        for w in (self.previews, self.raw):
            w.setEnabled(o.similar_pictures and "pictures" in o.kinds)
        missing = mediaprint.missing_tools(
            video=o.similar_videos and "video" in o.kinds,
            song=o.same_song and "music" in o.kinds, sound=o.same_sound and "music" in o.kinds)
        self.tools.setText("Needs %s, which isn't installed.%s" % (
            " and ".join(missing), " Get it with: winget install Gyan.FFmpeg" if compat.WINDOWS
            else "") if missing else "")
        self.tools.setVisible(bool(missing))
        real = (o.exact or o.similar_pictures and "pictures" in o.kinds or
                o.similar_videos and "video" in o.kinds or
                (o.same_song or o.same_sound) and "music" in o.kinds)
        self.go.setEnabled(bool(o.roots and o.kinds and real and not missing))
        self.note.setText(self._advice(o))
        self.note.setVisible(bool(self.note.text()))

    def _advice(self, o):
        """What makes this check faster here, when something does."""
        net = [r for r in o.roots if fsinfo.is_remote(r)]
        if not net:
            return ""
        out = []
        if o.exact == "full":
            out.append("On a network drive, Quick check is much faster. Extra copies can still be "
                       "compared completely just before they're removed.")
        faster = getattr(self.win.ctl, "faster", None) if self.win is not None else None
        if isinstance(faster, dict):
            for d in getattr(self.win.ctl, "drives", None) or []:
                if d.id in faster and any(pth.under(r, d.mount_point) for r in net):
                    out.append("%s is connected over SMB, and its server also offers NFS (%s), "
                               "which is usually faster for reading many files. You can add it in "
                               "Manage drives." % (d.name, faster[d.id]))
                    break
        return "\n".join(out)

    def start(self):
        o = self.options()
        if not self.go.isEnabled():
            return
        keep = o.to_json()
        for k in ("roots", "skip", "after", "before"):
            keep.pop(k)
        self.win.settings.setValue("dupes/options", json.dumps(keep))
        self.job = dupjobs.start(self.win, o)
        status = getattr(self.win, "status", None)
        if status is not None:
            status.setText("Looking for duplicates in the background. Click the task at the "
                           "bottom right to follow it.")
        self.accept()


# -- results ------------------------------------------------------------------------------------

KIND_TEXT = {"identical": "identical", "quick": "identical by quick check",
             "name": "same name only, contents not compared",
             "namesize": "same name and size or date, contents not compared",
             "picture": "similar pictures", "song": "same song",
             "sound": "same recording", "video": "similar videos"}
MAX_GROUPS = 10_000
CARD = 230


class _Loader(QObject):
    """Previews for the chosen group, read in the background and kept in memory only."""
    ready = Signal(str, QImage, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._want, self._cond = [], threading.Condition()
        self._closed = False
        self.cache = collections.OrderedDict()
        for _ in range(3):
            threading.Thread(target=self._work, daemon=True, name="caracal-duppreview").start()

    def want(self, files):
        with self._cond:
            self._want = [f for f in files if f.path not in self.cache]
            self._cond.notify_all()

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def _work(self):
        while True:
            with self._cond:
                while not self._want and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                f = self._want.pop(0)
            img, info = QImage(), dict(f.info)
            try:
                if f.kind == "pictures":
                    got = mediaprint.decode(f.path, None, CARD * 2)
                    if got:
                        img = got[0]
                        if got[1]:
                            info.update(width=got[1], height=got[2])
                elif f.kind == "video":
                    from caracal.explorer import thumbs
                    img = thumbs._make(f.path, CARD * 2) or img       # not into the shared cache
                if f.kind in ("video", "music") and "length" not in info:
                    info.update(mediaprint.probe(f.path, lambda: self._closed))
            except Exception:  # noqa: BLE001 - no preview then
                pass
            with contextlib.suppress(RuntimeError):
                self.ready.emit(f.path, img, info)


class ResultsWindow(QWidget):
    def __init__(self, job):
        super().__init__(None, Qt.Window)
        self.job = job
        self.groups = job.groups
        win = job.win
        if win is not None and shiboken6.isValid(win):
            self.setPalette(win.palette())
        self.setWindowTitle("Duplicates in %s" % dupjobs.place(job.options))
        self.setWindowIcon(QIcon.fromTheme("com.spazcat.Caracal"))
        self.resize(1040, 720)
        self.setMinimumSize(460, 360)
        self.items = collections.defaultdict(list)       # path -> its rows
        self.removal = None
        self._forgotten = False
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File", "Folder", "Size", "Changed", "Details", "Match"])
        for i, w in enumerate((290, 240, 115, 125, 160, 190)):
            self.tree.setColumnWidth(i, w)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda i, _c: self._reveal(i))
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(lambda *_a: self._show_cards())
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setMinimumHeight(150)
        self.split = QSplitter(Qt.Vertical)
        self.split.addWidget(self.tree)
        self.split.addWidget(self.area)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        lay.addWidget(self.split, 1)

        row = QHBoxLayout()
        self.pick = _tip(QPushButton("Choose what to remove"), "Tick all extra copies by a rule")
        m = QMenu(self.pick)
        m.setToolTipsVisible(True)
        for label, rule in (("Keep the best quality", "quality"), ("Keep the newest", "newest"),
                            ("Keep the oldest", "oldest"), ("Keep the largest", "largest"),
                            ("Keep the one with the shortest path", "shortest")):
            m.addAction(label, lambda r=rule: self.tick(r))
        m.addAction("Keep the ones in a folder…", self._tick_folder)
        m.addSeparator()
        self.also = m.addAction("Also tick lookalikes and name matches")
        self.also.setCheckable(True)
        self.also.setToolTip("Off, the rules only tick files with identical contents. Lookalikes "
                             "and name matches can be different files: look at them first.")
        m.addSeparator()
        m.addAction("Untick everything", lambda: self.tick(None))
        self.pick.setMenu(m)
        row.addWidget(self.pick)
        self.count = QLabel()
        row.addWidget(self.count, 1)
        self.verify = _tip(QCheckBox("Compare fully first"), "Reads each extra copy and the one "
                           "that stays completely, just before removing it, unless the check "
                           "already did. Always on for permanent deleting.")
        self.how = _tip(QComboBox(), "Where removed files go. Files in the Trash can be put back.")
        self.how.addItem("Move to the %s" % ("Recycle Bin" if compat.WINDOWS else "Trash"), False)
        self.how.addItem("Delete permanently", True)
        self.how.currentIndexChanged.connect(self._how_changed)
        self.remove_btn = _tip(QPushButton("Remove ticked…"), "Asks first")
        self.remove_btn.clicked.connect(self.remove_ticked)
        self.done_btn = _tip(QPushButton("Done"), "Close and forget this result. Closing the "
                             "window with ✕ keeps it in the background tasks until Caracal exits.")
        self.done_btn.clicked.connect(self._done)
        for w in (self.verify, self.how, self.remove_btn, self.done_btn):
            row.addWidget(w)
        lay.addLayout(row)
        self.loader = _Loader(self)
        self.loader.ready.connect(self._preview_ready)
        self.cards = {}
        self._fill()
        self._how_changed()

    # -- list ---------------------------------------------------------------------------------

    def _fill(self):
        t = self.tree
        t.blockSignals(True)
        t.setUpdatesEnabled(False)
        t.clear()
        for g in self.groups[:MAX_GROUPS]:
            top = QTreeWidgetItem(["%d files · %s" % (len(g.files), KIND_TEXT[g.kind]), "",
                                   format_size(g.wasted) + " extra"])
            top.setData(0, Qt.UserRole, g)
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            t.addTopLevelItem(top)
            for x in g.files:
                c = QTreeWidgetItem([pth.name(x.path), pth.parent(x.path), format_size(x.size),
                                     time.strftime("%Y-%m-%d %H:%M", time.localtime(x.mtime)),
                                     mediaprint.describe(x.info), g.notes.get(x.path, "")])
                c.setData(0, Qt.UserRole, x)
                c.setToolTip(0, x.path)
                c.setToolTip(1, x.path)
                c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                c.setCheckState(0, Qt.Unchecked)
                top.addChild(c)
                self.items[x.path].append(c)
            top.setExpanded(True)
        t.setUpdatesEnabled(True)
        t.blockSignals(False)
        self._summary()
        self._update_count()
        if t.topLevelItemCount():
            t.setCurrentItem(t.topLevelItem(0))

    def _summary(self):
        c = self.job.check
        n = len(self.groups)
        bits = ["%s group%s, %s could be freed. %s files checked in %s." % (
            format(n, ","), "" if n == 1 else "s", format_size(sum(g.wasted for g in self.groups)),
            format(c.files_seen, ","), self.job.took) if n else
            "No duplicates found. %s files checked in %s." % (format(c.files_seen, ","), self.job.took)]
        if n > MAX_GROUPS:
            bits.append("The %s groups with the most to win are listed." % format(MAX_GROUPS, ","))
        if c.same_share:
            bits.append("%d folder%s turned out to be the same place as another and %s checked once."
                        % (len(c.same_share), *(("", "was") if len(c.same_share) == 1 else ("s", "were"))))
        if c.online_only:
            bits.append("%d online-only files were skipped (checking would download them)." % c.online_only)
        if c.undecoded:
            bits.append("%d media files couldn't be decoded." % c.undecoded)
        text = " ".join(bits)
        if c.error_count:
            text += " <a href='errors'>%d files or folders couldn't be read.</a>" % c.error_count
            with contextlib.suppress(RuntimeError, TypeError):
                self.head.linkActivated.disconnect()
            self.head.linkActivated.connect(lambda _l: self._show_errors())
        self.head.setText(text)

    def _show_errors(self):
        box = QMessageBox(QMessageBox.Information, "Find duplicate files",
                          "These couldn't be read, so they weren't compared:", QMessageBox.Close, self)
        box.setInformativeText("\n".join(self.job.check.errors[:8]))
        box.setDetailedText("\n".join(self.job.check.errors))
        box.exec()

    def _tops(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            yield top, top.data(0, Qt.UserRole), [top.child(j) for j in range(top.childCount())]

    def _item_changed(self, item, col):
        f = item.data(0, Qt.UserRole)
        if col == 0 and isinstance(f, dupcheck.File):
            self.set_ticked(f.path, item.checkState(0) == Qt.Checked)
            self._update_count()

    def set_ticked(self, path, on):
        """A file in two groups (by name, and as a lookalike) is ticked in both."""
        self.tree.blockSignals(True)
        for c in self.items.get(path, ()):
            c.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.tree.blockSignals(False)
        cb = self.cards.get(path, {}).get("cb")
        if cb is not None and cb.isChecked() != on:
            cb.setChecked(on)

    def ticked(self):
        return [p for p, cs in self.items.items() if cs and cs[0].checkState(0) == Qt.Checked]

    def _update_count(self):
        ps = self.ticked()
        size = sum(self.items[p][0].data(0, Qt.UserRole).size for p in ps)
        self.count.setText("%s ticked · %s" % (format(len(ps), ","), format_size(size)) if ps else "")
        self.remove_btn.setEnabled(bool(ps) and self.removal is None)

    # -- rules ------------------------------------------------------------------------------------

    def tick(self, rule, folder=None):
        """Tick all but the file(s) each group keeps. None: untick."""
        skipped = 0
        for p in self.ticked():
            self.set_ticked(p, False)
        if rule:
            for _top, g, kids in self._tops():
                if len(kids) < 2 or not g.exact and not self.also.isChecked():
                    skipped += len(kids) >= 2
                    continue
                files = [k.data(0, Qt.UserRole) for k in kids]
                keep = self._keep(rule, g, files, folder)
                if not keep:
                    skipped += 1
                    continue
                for f in files:
                    if f not in keep:
                        self.set_ticked(f.path, True)
        self._update_count()
        if skipped:
            self.count.setText((self.count.text() or "Nothing ticked") +
                               " · %s group%s left for you to decide" % (
                                   format(skipped, ","), "" if skipped == 1 else "s"))

    @staticmethod
    def _keep(rule, g, files, folder):
        if rule == "quality":
            if g.exact:                     # all the same: the oldest is likely the original
                return [min(files, key=lambda f: (f.mtime, len(f.path)))]
            left = dupcheck.Group(g.kind, files)
            best = left.best()
            return [best] if best else []
        if rule == "folder":
            return [f for f in files if pth.under(f.path, folder)]
        key = {"newest": lambda f: -f.mtime, "oldest": lambda f: f.mtime,
               "largest": lambda f: -f.size, "shortest": lambda f: (len(f.path), f.path)}[rule]
        return [min(files, key=key)]

    def _tick_folder(self):
        d = pth.native(QFileDialog.getExistingDirectory(
            self, "Keep the files in this folder", self.job.options.roots[0]))
        if d:
            self.tick("folder", d)

    # -- the chosen group, side by side --------------------------------------------------------------

    def _group_item(self):
        i = self.tree.currentItem()
        return i.parent() or i if i is not None else None

    def _show_cards(self):
        top = self._group_item()
        if top is getattr(self, "_shown", None) and top is not None:
            return
        self._shown = top
        self.cards = {}
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(6, 6, 6, 6)
        self.area.setWidget(holder)
        if top is None:
            return
        files = [top.child(j).data(0, Qt.UserRole) for j in range(top.childCount())]
        for f in files[:12]:
            row.addWidget(self._card(f))
        if len(files) > 12:
            row.addWidget(QLabel("and %d more" % (len(files) - 12)))
        row.addStretch(1)
        self.loader.want([f for f in files[:12] if f.kind != "other"])
        for f in files[:12]:
            if f.path in self.loader.cache:
                self._put_preview(f.path, *self.loader.cache[f.path])

    def _card(self, f):
        w = QFrame()
        w.setFrameShape(QFrame.StyledPanel)
        w.setFixedWidth(CARD + 16)
        v = QVBoxLayout(w)
        v.setContentsMargins(7, 7, 7, 7)
        pic = QLabel("Loading…" if f.kind in ("pictures", "video") else
                     "♪" if f.kind == "music" else "")
        pic.setAlignment(Qt.AlignCenter)
        pic.setMinimumHeight(60)
        v.addWidget(pic, 1)
        name = QLabel()
        name.setText(name.fontMetrics().elidedText(pth.name(f.path), Qt.ElideMiddle, CARD))
        folder = QLabel()
        folder.setText(folder.fontMetrics().elidedText(pth.parent(f.path), Qt.ElideMiddle, CARD))
        info = QLabel()
        info.setWordWrap(True)
        for x in (name, folder):
            x.setTextFormat(Qt.PlainText)
            x.setToolTip(f.path)
        cb = _tip(QCheckBox("Remove this one"), "Same as ticking it in the list")
        cb.setChecked(self.items[f.path][0].checkState(0) == Qt.Checked)

        def toggled(on):
            self.set_ticked(f.path, on)
            self._update_count()
        cb.toggled.connect(toggled)
        for x in (name, folder, info, cb):
            v.addWidget(x)
        self.cards[f.path] = {"pic": pic, "info": info, "cb": cb, "file": f}
        self._card_info(f, f.info)
        return w

    def _card_info(self, f, info):
        self.cards[f.path]["info"].setText("%s · %s" % (
            format_size(f.size), time.strftime("%Y-%m-%d %H:%M", time.localtime(f.mtime))) +
            ("\n" + mediaprint.describe(info) if info else ""))

    def _preview_ready(self, path, img, info):
        self.loader.cache[path] = (img, info)
        while len(self.loader.cache) > 150:
            self.loader.cache.popitem(last=False)
        for c in self.items.get(path, ()):
            self.tree.blockSignals(True)
            c.setText(4, mediaprint.describe(info))
            self.tree.blockSignals(False)
        if path in self.cards:
            self._put_preview(path, img, info)

    def _put_preview(self, path, img, info):
        c = self.cards[path]
        if not img.isNull():
            r = self.devicePixelRatioF()
            h = max(60, min(CARD, self.area.height() - 150))
            pm = QPixmap.fromImage(img.scaled(QSize(int(CARD * r), int(h * r)), Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation))
            pm.setDevicePixelRatio(r)
            c["pic"].setPixmap(pm)
        elif c["file"].kind != "music":
            c["pic"].setText("No preview")
        self._card_info(c["file"], info)

    def _reveal(self, item):
        f = item.data(0, Qt.UserRole)
        if not isinstance(f, dupcheck.File):
            return
        win = self.job.win
        folder = pth.parent(f.path)
        if not shiboken6.isValid(win) or not win.isVisible():
            win = self.job.win.ctl.open_explorer(folder) or win
            if not shiboken6.isValid(win):
                return
        win.go(folder)
        win.select_paths([f.path])
        win.raise_()
        win.activateWindow()

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        f = item.data(0, Qt.UserRole) if item is not None else None
        if not isinstance(f, dupcheck.File):
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        m = QMenu(self)
        m.addAction("Open", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(f.path)))
        m.addAction("Show in its folder", lambda: self._reveal(item))
        m.addSeparator()
        chosen = [i.data(0, Qt.UserRole) for i in self.tree.selectedItems()]
        chosen = [x for x in chosen if isinstance(x, dupcheck.File)]

        def mark(files, on):
            for x in files:
                self.set_ticked(x.path, on)
            self._update_count()
        m.addAction("Tick the selected files", lambda: mark(chosen, True))
        m.addAction("Untick the selected files", lambda: mark(chosen, False))
        folder = pth.parent(f.path)
        m.addAction("Keep the files in “%s”" % (pth.name(folder) or folder),
                    lambda: self.tick("folder", folder))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # -- removing ---------------------------------------------------------------------------------

    def _how_changed(self, *_a):
        permanent = bool(self.how.currentData())
        self.verify.setEnabled(not permanent)
        if permanent:
            self._verify_before = self.verify.isChecked()
            self.verify.setChecked(True)
        elif hasattr(self, "_verify_before"):
            self.verify.setChecked(self._verify_before)

    def plan(self):
        """[(file, the one that stays, exact, compare first)], or None after telling the user
        that a group would lose every copy."""
        out, done = [], set()
        for _top, g, kids in self._tops():
            gone = [k.data(0, Qt.UserRole) for k in kids if k.checkState(0) == Qt.Checked]
            stay = [k.data(0, Qt.UserRole) for k in kids if k.checkState(0) != Qt.Checked]
            if gone and not stay:
                self.tree.scrollToItem(_top)
                self.tree.setCurrentItem(_top)
                QMessageBox.warning(self, "Find duplicate files", "Every file is ticked in at least "
                                    "one group (now shown). Leave one of each group unticked.")
                return None
            for f in gone:
                if f.path not in done:
                    done.add(f.path)
                    proven = f.proven and stay[0].proven
                    out.append((f, stay[0], g.exact, g.exact and not proven and
                                self.verify.isChecked()))
        return out

    def remove_ticked(self):
        plan = self.plan()
        if not plan or self.removal is not None:
            return
        permanent = bool(self.how.currentData())
        n, size = len(plan), format_size(sum(f.size for f, *_ in plan))
        unsure = sum(not exact for _f, _k, exact, _c in plan)
        what = "%s file%s (%s)" % (format(n, ","), "" if n == 1 else "s", size)
        text = "Permanently delete %s?" % what if permanent else \
            "Move %s to the %s?" % (what, "Recycle Bin" if compat.WINDOWS else "Trash")
        info = "At least one file of each group stays."
        if permanent:
            info += " Deleted files can't be brought back."
        if unsure:
            info += "\n\n%s of them only look alike or have the same name: their contents are " \
                "different or weren't compared." % format(unsure, ",")
        if not self._sure(text, info, "Delete" if permanent else "Move"):
            return
        if permanent and unsure and not self._sure(
                "Really delete %s file%s that %s not proven to be identical?" % (
                    format(unsure, ","), *(("", "is") if unsure == 1 else ("s", "are"))),
                "Choose Cancel to have another look, or use the Trash instead.", "Delete them"):
            return
        self._remove(plan, permanent)

    def _sure(self, text, info, yes):
        box = QMessageBox(QMessageBox.Warning, "Find duplicate files", text,
                          QMessageBox.Cancel, self)
        box.setInformativeText(info)
        b = box.addButton(yes, QMessageBox.AcceptRole)
        box.setDefaultButton(QMessageBox.Cancel)
        box.exec()
        return box.clickedButton() is b

    def _remove(self, plan, permanent):
        self.removal = dupjobs.RemoveJob(plan, permanent)
        self.removal.removed.connect(self._removed)
        self.removal.finished.connect(self._removal_done)
        self._plan = {f.path: (f, k, e, c) for f, k, e, c in plan}
        self._update_count()
        self.removal.start()

    def _removed(self, path):
        self.tree.blockSignals(True)
        for c in self.items.pop(path, ()):
            top = c.parent()
            g = top.data(0, Qt.UserRole)
            top.removeChild(c)
            with contextlib.suppress(ValueError):
                g.files.remove(next(f for f in g.files if f.path == path))
            if top.childCount() < 2:
                for j in range(top.childCount()):
                    x = top.child(j)
                    p = x.data(0, Qt.UserRole).path
                    left = [i for i in self.items.get(p, ()) if i is not x]
                    if left:
                        self.items[p] = left
                    else:
                        self.items.pop(p, None)
                if top is getattr(self, "_shown", None):
                    self._shown = None
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(top))
                if g in self.groups:
                    self.groups.remove(g)
            else:
                top.setText(0, "%d files · %s" % (len(g.files), KIND_TEXT[g.kind]))
                top.setText(2, format_size(g.wasted) + " extra")
                if top is getattr(self, "_shown", None):
                    self._shown = None
        self.tree.blockSignals(False)

    def _removal_done(self, job):
        self.removal = None
        self._show_cards()
        self._summary()
        self._update_count()
        self.count.setText("%s file%s removed, %s freed." % (
            format(job.count, ","), "" if job.count == 1 else "s", format_size(job.freed)))
        win = self.job.win
        if shiboken6.isValid(win):
            if job.trashed:
                win.undo_stack.append({"kind": "trash", "items": list(job.trashed)})
            win.refresh()
        kept = [(p, w) for p, w in job.kept if w != "cancelled"]
        if job.no_trash and not self._forgotten:
            n = len(job.no_trash)
            if self._sure("%s file%s can't be moved to the %s. Delete %s permanently?" % (
                    format(n, ","), "" if n == 1 else "s", "Recycle Bin" if compat.WINDOWS
                    else "Trash", "it" if n == 1 else "them"),
                    "Many network drives don't have one. Identical files are compared completely "
                    "first. Deleted files can't be brought back.", "Delete permanently"):
                plan = []
                for p in job.no_trash:
                    f, k, e, _c = self._plan[p]
                    plan.append((f, k, e, e and not (f.proven and k.proven)))
                self._remove(plan, True)
        if kept and not self._forgotten:
            box = QMessageBox(QMessageBox.Warning, "Find duplicate files",
                              "%d file%s kept, to be safe:" % (
                                  len(kept), " was" if len(kept) == 1 else "s were"),
                              QMessageBox.Close, self)
            box.setInformativeText("\n".join("%s: %s" % (pth.name(p), w) for p, w in kept[:8]))
            box.setDetailedText("\n".join("%s: %s" % x for x in kept))
            box.exec()

    # -- closing ----------------------------------------------------------------------------------

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    def _done(self):
        if self.removal is None:
            self.job.discard()

    def closeEvent(self, e):
        if not self.groups and not self._forgotten and self.removal is None:
            self.job.discard()               # nothing in it to come back to
        super().closeEvent(e)

    def forget(self):
        """The job is over: go away for good."""
        if self._forgotten or not shiboken6.isValid(self):
            return
        self._forgotten = True
        self.loader.close()
        self.close()
        self.deleteLater()
