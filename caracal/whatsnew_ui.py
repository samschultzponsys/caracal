# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The What's new window."""

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from caracal import APP_NAME, __version__, features, whatsnew


class WhatsNewDialog(QDialog):
    def __init__(self, ctl, seen, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.seen = seen
        self.setWindowTitle("What's new in %s %s" % (APP_NAME, __version__))
        lay = QVBoxLayout(self)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(self._link)
        lay.addWidget(self.text)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.resize(680, 620)
        self.render()

    def render(self):
        self.text.setHtml(whatsnew.page_html(self.seen, self.ctl.settings))

    def _link(self, url):
        target = url.toString()
        kind, _, rest = target.partition(":")
        if kind == "feature":
            f = features.BY_KEY.get(rest)
            self.ctl.preferences(page="Features", search=f.title if f else "")
            self.render()                       # on/off may have changed
        elif kind == "action":
            if rest == "backups" and hasattr(self.ctl, "show_backups"):
                self.ctl.show_backups(self)
            elif rest == "changelog":
                self.ctl.show_changelog()
            elif rest.startswith("prefs:"):
                _p, page, search = (rest.split(":", 2) + ["", ""])[:3]
                self.ctl.preferences(page=page, search=search)
                self.render()
