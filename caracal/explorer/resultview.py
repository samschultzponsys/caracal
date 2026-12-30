# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Search results shown as icons, small icons or a list, like the folder the search started
in (explorer/search_match_view, default on). The Name items hold the path (Qt.UserRole) and
INFO_ROLE; thumbnails come from a DirModel used only as a thumbnail loader."""

import os

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QStandardItemModel

from caracal.explorer.model import DirModel, Entry
from caracal.explorer.ribbon import RenameDelegate

KEY = "explorer/search_match_view"
INFO_ROLE = Qt.UserRole + 20        # (is_dir, size, mtime or None)


def match_view(settings):
    v = settings.value(KEY, True)
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


class ThumbLoader(DirModel):
    """Thumbnails and file icons for paths anywhere (no folder of its own)."""

    def __init__(self, settings, parent=None):
        super().__init__(settings, parent)
        self.no_thumb = None        # path -> True: don't read it (a file that's only online)

    def icon(self, path, info):
        is_dir, size, mtime = info
        e = Entry(os.path.basename(path), path, bool(is_dir), size or 0, mtime, False)
        skip = self.no_thumb is not None and self.thumb_size and self.no_thumb(path)
        return self.icon_for(e, thumbs_ok=not skip)

    def _flush_thumbs(self):
        self._thumbs_changed = set()
        self.repaint.emit()


class ResultDelegate(RenameDelegate):
    def __init__(self, view, loader):
        super().__init__(view)
        self.loader = loader

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        info = index.data(INFO_ROLE)
        path = index.data(Qt.UserRole)
        if info and path:
            option.icon = self.loader.icon(path, info)


class ResultsModel(QStandardItemModel):
    """Search results that can be dragged out as files."""

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        md = QMimeData()
        paths = dict.fromkeys(i.siblingAtColumn(0).data(Qt.UserRole) for i in indexes)
        md.setUrls([QUrl.fromLocalFile(p) for p in paths if p])
        return md

    def supportedDragActions(self):
        return Qt.CopyAction | Qt.MoveAction | Qt.LinkAction
