# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The What's new window."""

import shiboken6
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QTextBrowser, QVBoxLayout)

from caracal import APP_NAME, __version__, features, whatsnew


class WhatsNewDialog(QDialog):
    def __init__(self, ctl, seen, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.seen = seen
        self.setWindowTitle("What's new in %s %s" % (APP_NAME, __version__))
        lay = QVBoxLayout(self)
        # update banner (shown when opened from the version number in a status bar)
        self.banner = QFrame()
        self.banner.setFrameShape(QFrame.StyledPanel)
        bl = QHBoxLayout(self.banner)
        self.update_label = QLabel()
        self.update_label.setWordWrap(True)
        self.update_label.linkActivated.connect(lambda _l: self._open_changelog())
        self.update_btn = QPushButton()
        self.update_btn.clicked.connect(self._update_now)
        bl.addWidget(self.update_label, 1)
        bl.addWidget(self.update_btn)
        self.banner.setVisible(False)
        lay.addWidget(self.banner)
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

    def set_update_state(self, state):
        """checking | available | latest | error"""
        if not shiboken6.isValid(self):
            return
        upd = getattr(getattr(self.ctl, "updates", None), "update", None)
        self.banner.setVisible(True)
        self.update_btn.setVisible(False)
        if state == "checking":
            self.update_label.setText("Checking for updates…")
        elif state == "available" and upd:
            self.update_label.setText(
                "<b>Caracal %s is available.</b> <a href=\"changelog\">What's in it</a>"
                % upd["version"])
            can = getattr(self.ctl, "can_install_update", lambda: False)()
            self.update_btn.setText("Update now" if can else "Open the download page")
            self.update_btn.setVisible(True)
            self.update_btn.setDefault(True)
        elif state == "error":
            err = getattr(getattr(self.ctl, "updates", None), "last_error", "") or ""
            self.update_label.setText(("Couldn't check for updates. %s" % err).strip())
        else:
            self.update_label.setText("You have the latest version (%s)." % __version__)

    def _update_now(self):
        if getattr(self.ctl, "can_install_update", lambda: False)():
            self.accept()
            self.ctl.install_update()
        else:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            from caracal import updater
            upd = self.ctl.updates.update or {}
            QDesktopServices.openUrl(QUrl(upd.get("url") or updater.RELEASES_URL))

    def _open_changelog(self):
        self.ctl.show_changelog()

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
