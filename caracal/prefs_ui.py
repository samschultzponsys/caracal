# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""The Preferences window's frame: a category list on the left, one scrolling page per
category on the right, and a search box that filters every option on every page (rows
that don't match hide, categories show how many matches they hold). Also builds the
Features page (a switch for every feature in caracal.features) and Backup & sync."""

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)


def form():
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    f.setVerticalSpacing(8)
    return f


def group(title, rows, note=""):
    """A titled box of rows: (label, widget), (None, widget) for a full-width row."""
    box = QGroupBox(title)
    f = form()
    if note:
        n = QLabel(note)
        n.setWordWrap(True)
        n.setProperty("subtle", True)
        f.addRow(n)
    for label, w in rows:
        if w is None:
            continue
        if label:
            f.addRow(label, w)
        else:
            f.addRow(w)
    box.setLayout(f)
    return box


def _texts(w):
    """Everything a search should match for a widget and its children."""
    out = []
    for x in [w] + w.findChildren(QWidget):
        if isinstance(x, (QAbstractButton, QLabel)):
            out.append(x.text())
        elif isinstance(x, QGroupBox):
            out.append(x.title())
        elif isinstance(x, QComboBox):
            out += [x.itemText(i) for i in range(x.count())]
        elif isinstance(x, QLineEdit):
            out.append(x.placeholderText())
        if x.toolTip():
            out.append(x.toolTip())
    return " ".join(out).replace("&", "").lower()


class SettingsPages(QWidget):
    """Sidebar + pages + search. add_page(title, icon, widgets) builds one page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings  (e.g. thumbnails, tray, copy, tags)")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(QIcon.fromTheme("edit-find"), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.filter)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        self.seen_btn = QPushButton("Mark all as seen")
        self.seen_btn.setToolTip("Settings you haven't looked at yet are highlighted until "
                                 "they've been on screen for a moment, and commands you've "
                                 "never hovered or used have a dot. This clears them all at "
                                 "once; anything added in later versions is highlighted again.")
        self.seen_btn.clicked.connect(self.mark_all_seen)
        top.addWidget(self.seen_btn)
        outer.addLayout(top)
        body = QHBoxLayout()
        self.side = QListWidget()
        self.side.setFixedWidth(200)
        self.side.setIconSize(self.side.iconSize() * 1.2)
        self.side.setSpacing(1)
        self.side.setStyleSheet("QListWidget::item { padding: 6px 8px; }")
        self.stack = QStackedWidget()
        self.side.currentRowChanged.connect(self.stack.setCurrentIndex)
        body.addWidget(self.side)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.none_label = QLabel("No settings match your search.")
        self.none_label.setAlignment(Qt.AlignCenter)
        self.none_label.hide()
        outer.addWidget(self.none_label)
        self.pages = []      # [(title, item, rows)] rows: [(form, row, text, groupbox, widgets)]
        self._marked = {}    # widget -> (font, palette) before it was highlighted
        self._new = {}       # page index -> [(key, widget)] rows new to the user
        self._seen_timer = QTimer(self)
        self._seen_timer.setSingleShot(True)
        self._seen_timer.timeout.connect(self._mark_visible_seen)
        self.side.currentRowChanged.connect(lambda _r: self._seen_timer.start(1200))
        self.seen_btn.hide()

    def add_page(self, title, icon, parts, blurb=""):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 8, 16, 16)
        lay.setSpacing(12)
        head = QLabel(title)
        f = head.font()
        f.setPointSizeF(f.pointSizeF() * 1.5)
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        if blurb:
            b = QLabel(blurb)
            b.setWordWrap(True)
            lay.addWidget(b)
        for p in parts:
            lay.addWidget(p)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        self.stack.addWidget(scroll)
        item = QListWidgetItem(QIcon.fromTheme(icon), title)
        self.side.addItem(item)
        if self.side.count() == 1:
            self.side.setCurrentRow(0)
        rows = []
        for f_ in page.findChildren(QFormLayout):
            box = f_.parentWidget() if isinstance(f_.parentWidget(), QGroupBox) else None
            for r in range(f_.rowCount()):
                ws = []
                for role in (QFormLayout.LabelRole, QFormLayout.FieldRole, QFormLayout.SpanningRole):
                    it = f_.itemAt(r, role)
                    if it is None:
                        continue
                    if it.widget() is not None:
                        ws.append(it.widget())
                    elif it.layout() is not None:
                        lo = it.layout()
                        for i in range(lo.count()):
                            if lo.itemAt(i).widget() is not None:
                                ws.append(lo.itemAt(i).widget())
                # a nested group box's rows are searched on their own
                ws = [w for w in ws if not isinstance(w, QGroupBox)]
                if not ws:
                    continue
                rows.append((f_, r, " ".join(_texts(w) for w in ws), box, ws))
        self.pages.append((title, item, rows))
        self._highlight_new(len(self.pages) - 1, title, rows, scroll)
        return page

    # -- new to you ---------------------------------------------------------------------

    def _highlight_new(self, i, title, rows, scroll):
        """Tint the rows of settings the user hasn't looked at yet (caracal.seen)."""
        from caracal import seen
        if not seen.enabled():
            return
        new = []
        for _f, _r, _txt, box, ws in rows:
            key_w = _key_widget(ws)
            if key_w is None:
                continue
            key = "%s|%s|%s" % (title, box.title() if box is not None else "", _text_of(key_w))
            if seen.is_new("settings", key):
                key_w.setStyleSheet("background: rgba(%d,%d,%d,60); border-radius: 3px;"
                                    % _accent(key_w))
                key_w.setProperty("newToYou", True)
                new.append((key, key_w))
        self._new[i] = new
        scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._seen_timer.start(800))
        self._label_page(i)
        self.seen_btn.setVisible(True)
        if i == self.side.currentRow():
            self._seen_timer.start(1200)

    def _label_page(self, i, search_count=None):
        title, item, _rows = self.pages[i]
        n_new = len(self._new.get(i, ()))
        text = title if search_count is None else "%s  (%d)" % (title, search_count)
        if n_new and search_count is None:
            text += "  · %d new" % n_new
        item.setText(text)
        f = item.font()
        f.setBold(bool(n_new))
        item.setFont(f)

    def _mark_visible_seen(self):
        """Rows on screen for a moment count as looked at (highlight stays until reopened)."""
        from caracal import seen
        i = self.side.currentRow()
        scroll = self.stack.widget(i)
        if scroll is None or not self.isVisible():
            return
        vp = scroll.viewport()
        area = vp.rect()
        for key, w in self._new.get(i, ()):
            if not w.isVisible():
                continue
            top_left = w.mapTo(vp, w.rect().topLeft())
            if area.intersects(w.rect().translated(top_left)):
                seen.mark("settings", key)

    def mark_all_seen(self):
        from caracal import seen
        seen.mark_all("settings", [k for rows in self._new.values() for k, _w in rows])
        seen.mark_all_commands()
        for i, rows in self._new.items():
            for _k, w in rows:
                w.setStyleSheet("")
                w.setProperty("newToYou", False)
            rows.clear()
            self._label_page(i)
        self.seen_btn.hide()

    def filter(self, text):
        words = text.lower().split()
        first = None
        total = 0
        for i, (title, item, rows) in enumerate(self.pages):
            n = 0
            boxes = {}
            title_hit = bool(words) and all(w in title.lower() for w in words)
            # A group whose explanation matches, or that only makes sense as a whole (its
            # buttons act on its fields), is shown whole
            whole = {box for _f, _r, txt, box, ws in rows if box is not None and words
                     and all(w in txt or w in box.title().lower() for w in words)
                     and (box.property("whole") or any(w.property("subtle") for w in ws))}
            for f_, r, txt, box, ws in rows:
                box_title = box.title().lower() if box is not None else ""
                hit = not words or title_hit or box in whole or all(w in txt or w in box_title for w in words)
                f_.setRowVisible(r, hit)
                direct = bool(words) and all(w in txt for w in words)
                for w in ws:
                    self._mark(w, direct and hit and not w.property("subtle"))
                if box is not None:
                    boxes[box] = boxes.get(box, False) or hit
                n += hit
            for box, any_hit in boxes.items():
                box.setVisible(any_hit)
            item.setHidden(bool(words) and n == 0)
            self._label_page(i, n if words else None)
            if n and first is None:
                first = i
            total += n
        self.none_label.setVisible(bool(words) and not total)
        if words and first is not None and self.side.item(self.side.currentRow()).isHidden():
            self.side.setCurrentRow(first)

    def _mark(self, w, on):
        """Bold, accent-coloured text on the settings a search found (labels and switches)."""
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QAbstractButton
        if not isinstance(w, (QLabel, QAbstractButton)):
            return
        if on and w not in self._marked:
            self._marked[w] = (w.font(), w.palette())
            f = w.font()
            f.setBold(True)
            w.setFont(f)
            pal = w.palette()
            accent = pal.color(QPalette.Highlight)
            for role in (QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
                pal.setColor(role, accent)
            w.setPalette(pal)
        elif not on and w in self._marked:
            font, pal = self._marked.pop(w)
            w.setFont(font)
            w.setPalette(pal)

    def show_page(self, title):
        for i, (t, _item, _rows) in enumerate(self.pages):
            if t == title:
                self.side.setCurrentRow(i)


def _text_of(w):
    return w.title() if isinstance(w, QGroupBox) else w.text()


def _key_widget(ws):
    """The widget that names a settings row: its label, or its first switch/label."""
    for w in ws:
        for x in [w] + w.findChildren(QWidget):
            if isinstance(x, (QLabel, QAbstractButton)) and not isinstance(x, QPushButton) \
                    and x.text().strip() and not x.property("subtle"):
                return x
    return None


def _accent(w):
    from PySide6.QtGui import QPalette
    c = w.palette().color(QPalette.Highlight)
    return c.red(), c.green(), c.blue()


# -- Features -----------------------------------------------------------------------------

def features_page(settings):
    """Group boxes of switches, one per section of caracal.features. Returns (parts, boxes)
    where boxes maps key -> QCheckBox."""
    from caracal import features
    boxes = {}
    parts = []
    top = QWidget()
    tl = QHBoxLayout(top)
    tl.setContentsMargins(0, 0, 0, 0)
    all_on = QPushButton("Turn everything on")
    all_off = QPushButton("Turn everything off")
    tl.addWidget(all_on)
    tl.addWidget(all_off)
    tl.addStretch(1)
    parts.append(top)
    for section in features.SECTIONS:
        rows = []
        for f in features.FEATURES:
            if f.section != section:
                continue
            cb = QCheckBox(f.title)
            cb.setChecked(features.on(f.key, settings))
            if f.help:
                cb.setToolTip(f.help)
            boxes[f.key] = cb
            if f.help:
                holder = QWidget()
                hl = QVBoxLayout(holder)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.setSpacing(0)
                hl.addWidget(cb)
                h = QLabel(f.help)
                h.setWordWrap(True)
                h.setIndent(24)
                h.setProperty("subtle", True)
                h.setStyleSheet("color: palette(placeholder-text);")
                hl.addWidget(h)
                rows.append((None, holder))
            else:
                rows.append((None, cb))
        if rows:
            parts.append(group(section, rows))
    all_on.clicked.connect(lambda: [cb.setChecked(True) for cb in boxes.values() if cb.isVisible()])
    all_off.clicked.connect(lambda: [cb.setChecked(False) for cb in boxes.values() if cb.isVisible()])
    return parts, boxes


def save_features(settings, boxes):
    from caracal import features
    for key, cb in boxes.items():
        features.set_on(key, cb.isChecked(), settings)


# -- Backup & sync ------------------------------------------------------------------------

class SharingPage:
    """Preferences → Sharing: the address of your own Caracal Share container. Connect and
    Disconnect work right away, not with Save."""

    def __init__(self, dialog):
        from PySide6.QtWidgets import QLineEdit
        from caracal import shareserver
        self.dialog = dialog
        self._waiting = None        # {"stop", "number"} while Connect runs
        conf = shareserver.load() or {}
        self.address = QLineEdit(conf.get("url", "").replace("https://", ""))
        self.address.setPlaceholderText("share.example.com")
        self.address.setToolTip("The web address of your Caracal Share container. While it's "
                                "connected, right-click → Share link… offers it.")
        row = QWidget()         # two lines of buttons: one is too wide for the window
        both = QVBoxLayout(row)
        both.setContentsMargins(0, 0, 0, 0)
        lines = QHBoxLayout(), QHBoxLayout()
        self.buttons = {}
        for name, text, fn, tip in (
                ("connect", "Connect", self._connect, "Check the server and remember it."),
                ("second", "Use a code…", self._second,
                 "If another computer is connected to this server already: the code from the "
                 "container's log (after a restart), or from Copy code on that computer."),
                ("allow", "Allow another computer…", self._allow,
                 "For the next 10 minutes another computer can ask to be connected by clicking "
                 "Connect. You allow it here; there's no code to type."),
                ("copy", "Copy code", self._copy,
                 "Another computer can use it at any time instead of being allowed here. Whoever "
                 "has it can upload to your server, so keep it to yourself."),
                ("space", "Storage limit…", self._space,
                 "How much of the server's disk all shared files together may use. New uploads "
                 "are refused above it."),
                ("off", "Disconnect", self._disconnect, "Forget the server on this computer. "
                                                        "Links on it keep working."),
                ("help", "Set up the container…", self._help, "Opens the instructions and the "
                                                              "compose file.")):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, f=fn: f())
            lines[name in ("second", "allow", "copy", "space")].addWidget(b)
            self.buttons[name] = b
        for line in lines:
            line.addStretch(1)
            both.addLayout(line)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.parts = [group("Links that work from anywhere", [
            ("Share server:", self.address), (None, row), (None, self.status)],
            "Run the small Caracal Share container on your server and enter its domain here. "
            "Right-click → Share link… can then make one-time links that open from anywhere, "
            "even when this computer is off. Everything is encrypted by itself, in transit and on "
            "the server: there's no key or password to type.")]
        self.parts[0].setProperty("whole", True)
        self._account_group()
        self._refresh()

    # -- FileRun / Nextcloud sign-in for web links ----------------------------------------

    def _account_group(self):
        from PySide6.QtWidgets import QLineEdit
        from caracal import compat
        self.cloud_address = QLineEdit()
        self.cloud_address.setPlaceholderText("drive.example.com")
        self.cloud_address.setToolTip("The web address of your FileRun or Nextcloud.")
        self.cloud_in = QPushButton("Sign in with browser")
        self.cloud_in.setToolTip("Opens your server's sign-in page, where you approve Caracal. "
                                 "Caracal gets its own password, which you can take back there.")
        self.cloud_out = QPushButton("Sign out")
        self.cloud_out.setToolTip("Forget the sign-in on this computer. Links keep working.")
        for b, fn in ((self.cloud_in, self._sign_in), (self.cloud_out, self._sign_out)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, f=fn: f())
        self.cloud_more = QPushButton("Sign in to a different server…")
        self.cloud_more.setToolTip("For a FileRun or Nextcloud that isn't one of your cloud "
                                   "drives.")
        self.cloud_more.setAutoDefault(False)
        self.cloud_form = QWidget()
        f = QHBoxLayout(self.cloud_form)
        f.setContentsMargins(0, 0, 0, 0)
        f.addWidget(self.cloud_address, 1)
        f.addWidget(self.cloud_in)
        # always one row for the search; what's inside depends on what's signed in
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        for w in (self.cloud_form, self.cloud_out, self.cloud_more):
            h.addWidget(w, 1 if w is self.cloud_form else 0)
        h.addStretch(0)
        self.cloud_status = QLabel()
        self.cloud_status.setWordWrap(True)
        self._asked = False
        self.cloud_more.clicked.connect(self._ask_server)
        self._cancelled = [False]
        self.dialog.finished.connect(lambda _r, c=self._cancelled: c.__setitem__(0, True))
        box = group("FileRun and Nextcloud web links", [
            (None, self.cloud_status), (None, row)],
            "Right-click → Share link… makes a normal web link on your FileRun or Nextcloud."
            + (" Windows doesn't let Caracal use a mapped drive's sign-in, so it needs its own "
               "here, once." if compat.WINDOWS else ""))
        box.setProperty("whole", True)
        self.parts.append(box)
        self._show_account()

    def _ask_server(self):
        self._asked = True
        self._show_account()
        self.cloud_address.setFocus()

    def _show_account(self, text=None):
        from caracal import cloudapi, user_mounts, webaccount
        try:
            drives = [l.name for l in user_mounts.load_locations() if cloudapi.supported(l)]
        except OSError:
            drives = []
        acc = webaccount.location()
        lines = ["✓ %s: you're signed in through the cloud drive. Links work, nothing to do here."
                 % n for n in drives]
        if acc is not None:
            lines.append("✓ %s: signed in%s." % (
                acc.name, ", drive %s" % acc.mount_point[:2] if acc.mount_point else ""))
        if text:
            lines.append(text)
        self.cloud_status.setText("\n".join(lines) or "Not signed in.")
        form = acc is None and (not drives or self._asked)
        self.cloud_form.setVisible(form)
        self.cloud_out.setVisible(acc is not None)
        self.cloud_more.setVisible(acc is None and not form)

    def _sign_in(self):
        import shiboken6
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from caracal import cloud, webaccount
        from caracal.background import run_async
        server = cloud.normalize_server(self.cloud_address.text())
        if not server.startswith("https://"):
            self._show_account("Enter your server's https address first.")
            return
        self.cloud_in.setEnabled(False)
        self._show_account("Opening the sign-in page…")
        stop = self._cancelled

        def start():
            product, _status = cloud.detect(server)
            if product not in ("filerun", "nextcloud"):
                raise cloud.CloudError("That isn't a FileRun or Nextcloud server.")
            return product, cloud.login_flow_start(server)

        def started(res, err):
            if not shiboken6.isValid(self.cloud_status):
                return
            if err:
                self.cloud_in.setEnabled(True)
                self._show_account(str(err))
                return
            product, flow = res
            QDesktopServices.openUrl(QUrl(flow["login"]))
            self._show_account("Approve Caracal in your browser, then come back here. "
                                      "Waiting…")

            def wait():
                got = cloud.login_flow_poll(flow, should_stop=lambda: stop[0])
                webaccount.save(product, server, got["user"], got["password"])
            run_async(self.dialog, wait, finished)

        def finished(_res, err):
            if shiboken6.isValid(self.cloud_status):
                self.cloud_in.setEnabled(True)
                self._show_account(str(err) if err else None)
        run_async(self.dialog, start, started)

    def _sign_out(self):
        from caracal import webaccount
        webaccount.forget()
        self._show_account()

    def _refresh(self, text=None):
        from caracal import shareserver
        conf = shareserver.load()
        self.buttons["copy"].setVisible(conf is not None)
        self.buttons["off"].setVisible(conf is not None)
        self.buttons["allow"].setVisible(conf is not None)
        self.buttons["second"].setVisible(conf is None)
        self.buttons["space"].setVisible(conf is not None)
        self.status.setText(text or ("Connected to %s." % conf["url"] if conf else
                                     "Not connected. Connect within 15 minutes of starting the "
                                     "container."))

    def _second(self):
        from PySide6.QtWidgets import QInputDialog
        code, ok = QInputDialog.getText(
            self.dialog, "Sharing", "Restart the caracal-share container and enter the code from "
            "its log (it works for 15 minutes),\nor paste the one from Copy code on a computer "
            "that's connected already:")
        if ok and code.strip():
            self._connect(code)

    def _connect(self, key=""):
        import shiboken6
        from caracal import shareserver
        from caracal.background import run_async
        if self._waiting is not None:       # the button says Stop waiting
            self._waiting["stop"] = True
            return
        address = self.address.text()
        state = self._waiting = {"stop": False, "number": ""}
        button = self.buttons["connect"]
        button.setEnabled(False)
        self.status.setText("Connecting…")
        timer = QTimer(self.status)

        def look():
            if state["number"] and not button.isEnabled():
                button.setText("Stop waiting")
                button.setEnabled(True)
                self.status.setText(
                    "Waiting for your other computer: choose Allow there. It shows this one "
                    "with the number %s." % state["number"])
        timer.timeout.connect(look)
        timer.start(200)

        def done(info, err):
            if not shiboken6.isValid(self.status):
                return
            timer.stop()
            self._waiting = None
            button.setText("Connect")
            button.setEnabled(True)
            if err:
                self._refresh(str(err))
                return
            self._refresh(self._describe(info))
        run_async(self.dialog, lambda: shareserver.connect(
            address, key, lambda number: state.update(number=number),
            lambda: state["stop"] or self._cancelled[0]), done)

    def _allow(self):
        AllowDialog(self.dialog).exec()

    @staticmethod
    def _describe(info):
        from caracal.model import format_size
        return ("Connected. Shared files use %s of the %s they may use there%s; links last up to "
                "%g days." % (format_size(info["used"]),
                              "%g GB" % info["max_gb"] if "max_gb" in info
                              else format_size(info["max_bytes"]),
                              " (%s is free on the disk)" % format_size(info["free"])
                              if "free" in info else "", info["max_days"]))

    def _space(self):
        """Ask the server for its limit, then let the user change it."""
        import shiboken6
        from PySide6.QtWidgets import QInputDialog
        from caracal import shareserver
        from caracal.background import run_async

        def saved(info, err):
            if shiboken6.isValid(self.status):
                self.status.setText(str(err) if err else self._describe(info))

        def got(info, err):
            if not shiboken6.isValid(self.status):
                return
            if err:
                self.status.setText(str(err))
            elif "max_gb" not in info:
                self.status.setText("Update the caracal-share container to change this here. "
                                    "It's 50 GB unless MAX_GB is set in its compose file.")
            elif info["max_gb_locked"]:
                self.status.setText("🔒 %g GB, set by MAX_GB in the container's compose file. "
                                    "Remove it there to change it here." % info["max_gb"])
            else:
                self.status.setText(self._describe(info))
                gb, ok = QInputDialog.getInt(
                    self.dialog, "Storage limit", "GB that all shared files together may use on "
                    "the server.\n1 GB of the disk is always left free, whatever you enter:",
                    round(info["max_gb"]), 1, 1000000)
                if ok:
                    run_async(self.dialog, lambda: shareserver.set_max_gb(gb), saved)
        self.status.setText("Asking the server…")
        run_async(self.dialog, shareserver.info, got)

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        from caracal import shareserver
        QGuiApplication.clipboard().setText((shareserver.load() or {}).get("key", ""))
        self.status.setText("Copied. Paste it on the other computer: Preferences → Sharing → "
                            "Use a code.")

    def _disconnect(self):
        from PySide6.QtWidgets import QMessageBox
        from caracal import shareserver
        if QMessageBox.question(self.dialog, "Sharing", "Disconnect this computer from the share "
                                "server?\n\nTo connect it again you need a code (from the "
                                "container's log after a restart) or another connected computer.") != QMessageBox.Yes:
            return
        shareserver.forget()
        self._refresh()

    def _help(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from caracal import shareserver
        QDesktopServices.openUrl(QUrl(shareserver.SETUP_URL))


class AllowDialog(QDialog):
    """Lets other computers ask to be connected to the share server while it's open."""

    def __init__(self, parent):
        from caracal import shareserver
        from caracal.background import run_async
        super().__init__(parent)
        self.setWindowTitle("Allow another computer")
        self.number = ""
        self.busy = True
        self.text = QLabel("Asking the server…")
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(420)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addWidget(self.text)
        lay.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.yes, self.no, self.end = (QPushButton(t) for t in ("Allow", "Refuse", "Close"))
        for b, fn, tip in (
                (self.yes, lambda: self._answer(True), "It can then make links on your server, "
                                                       "and see and remove the ones there."),
                (self.no, lambda: self._answer(False), "It isn't connected."),
                (self.end, self.reject, "Nobody can ask any more.")):
            b.setAutoDefault(False)         # Enter shouldn't let anyone in
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, f=fn: f())
            row.addWidget(b)
        lay.addLayout(row)
        self.host = (shareserver.load() or {}).get("url", "").replace("https://", "")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._look)
        self.timer.start(2000)
        self.finished.connect(self._close)
        self._show({"open": True, "waiting": []})
        run_async(self, shareserver.allow, self._ready)

    def _ready(self, _r, err):
        self.busy = False
        if err:
            self.timer.stop()
            self.text.setText(str(err))

    def _look(self):
        from caracal import shareserver
        from caracal.background import run_async
        if not self.busy:
            self.busy = True
            run_async(self, shareserver.asked, self._got, busy=False)

    def _got(self, got, err):
        self.busy = False
        if err:
            self.note.setText(str(err))
        elif self.timer.isActive():
            self._show(got)

    def _show(self, got):
        first = next(iter(got["waiting"]), None)
        self.number = first["number"] if first else ""
        self.yes.setVisible(first is not None)
        self.no.setVisible(first is not None)
        self.text.setTextFormat(Qt.PlainText)           # the name comes from the other side
        if first:
            self.text.setText("“%s” wants to connect, with the number %s.\n\nAllow it only if "
                              "that computer shows the same number." % (first["name"],
                                                                        first["number"]))
        elif got["open"]:
            self.text.setText(
                "On the other computer, open Preferences → Sharing in Caracal, enter %s and "
                "click Connect. It then appears here.\n\nThis works for 10 minutes, while this "
                "window is open." % self.host)
        else:
            self.timer.stop()
            self.text.setText("The 10 minutes are over. Close this and click Allow another "
                              "computer again if you still need it.")

    def _answer(self, ok):
        from caracal import shareserver
        from caracal.background import run_async
        number = self.number
        self.busy = True
        self.yes.setEnabled(False)
        self.no.setEnabled(False)

        def done(got, err):
            self.busy = False
            self.yes.setEnabled(True)
            self.no.setEnabled(True)
            self.note.setText(str(err) if err else "Allowed. It connects within a few seconds."
                              if ok else "Refused.")
            if not err:
                self._show(got)
        run_async(self, lambda: shareserver.answer(number, ok), done)

    def _close(self):
        """Nobody else can ask; one that was just allowed still gets its key."""
        from caracal import shareserver
        from caracal.background import run_async
        self.timer.stop()
        run_async(self.parent(), lambda: shareserver.allow(False), lambda _r, _e: None, busy=False)


class BackupPage:
    """Export / import settings to a file, and an optional sync file on a share."""

    def __init__(self, settings, dialog):
        from caracal import backup_bundle, compat, features, settings_io
        self.settings, self.dialog = settings, dialog
        self.groups = {}
        rows = []
        look_ok = features.on("features/desktop_look", settings)
        tips = {"drives": "Mapped SMB/NFS drives and SFTP/FTP/WebDAV/cloud locations. Passwords "
                          "are never saved in the file: restoring asks for each one.",
                "look": "The whole desktop's look, like Save this computer's look below. "
                        "Restoring opens Compare or apply so you choose what changes.",
                "appearance": "Caracal's theme settings plus the theme folder (colours, "
                              "custom icons, fonts, extra styles) and the icon pack it uses "
                              "when that's installed in your home folder."}
        for key, label in backup_bundle.parts(compat.WINDOWS, look_ok):
            cb = QCheckBox(label)
            cb.setChecked(True)
            cb.setToolTip(tips.get(key, "Include this in the backup file, and restore it from "
                                         "one. Untick to leave it out either way."))
            self.groups[key] = cb
            rows.append((None, cb))
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        exp = QPushButton("Back up to a file…")
        exp.setToolTip("Saves everything ticked above in one ZIP named after this computer "
                       "(%s)." % backup_bundle.default_name())
        exp.clicked.connect(self.export)
        imp = QPushButton("Restore from a file…")
        imp.setToolTip("Restores the ticked parts from a Caracal backup ZIP (or an older "
                       "settings .json file).")
        imp.clicked.connect(self.import_)
        bl.addWidget(exp)
        bl.addWidget(imp)
        bl.addStretch(1)
        rows.append((None, btns))
        self.what = group("Back up and restore", rows,
                          "One file with everything you tick, named after this computer, to "
                          "move to another computer or keep as a copy. Window positions, open "
                          "windows, recent files and the search index stay on this computer.")
        self.sync = QLineEdit(settings_io.sync_path(settings))
        self.sync.setPlaceholderText("Off. Pick a file on a network drive or synced folder")
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._pick_sync)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.sync, 1)
        rl.addWidget(browse)
        self.sync_groups = {}
        chosen = settings_io.sync_groups(settings)
        sg_rows = [("Sync file:", row)]
        for key, label in settings_io.GROUPS:
            cb = QCheckBox(label)
            cb.setToolTip("Keep this part the same on every computer that uses the sync file.")
            cb.setChecked(key in chosen)
            self.sync_groups[key] = cb
            sg_rows.append((None, cb))
        self.sync_box = group("Keep settings in sync", sg_rows,
                              "Every computer that points at the same file shares these "
                              "settings: Caracal reads the file when it starts (if it changed) "
                              "and writes it when you click OK here and when Caracal quits.")
        self.parts = [self.what, self.sync_box]
        if not compat.WINDOWS and features.on("features/desktop_look", settings):
            self.parts.append(self._look_group())

    def _look_group(self):
        from caracal import desktop_look as dl
        dk = dl.desktop()
        here = QLabel("This computer: %s%s" % (
            dl.DESKTOP_NAMES.get(dk, dk),
            "" if dk != "other" else " — only KDE Plasma and GNOME can be saved and applied; "
            "saved looks can still be opened for reference"))
        here.setWordWrap(True)
        self.look_themes = QCheckBox("Include themes and pictures from my home folder")
        self.look_themes.setChecked(True)
        self.look_themes.setToolTip("Icon packs, colour schemes, title bar themes, wallpaper and "
                                    "the start button image, so the other computer gets them "
                                    "too. Themes installed with the system are listed by "
                                    "package name instead.")
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        save = QPushButton("Save this computer's look…")
        save.clicked.connect(self._look_save)
        cmp_ = QPushButton("Compare or apply a saved look…")
        cmp_.clicked.connect(self._look_open)
        undo = QPushButton("Undo last apply…")
        undo.clicked.connect(self._look_undo)
        undo.setEnabled(bool(dl.backups()))
        self.look_undo = undo
        save.setEnabled(dk != "other")
        for b in (save, cmp_, undo):
            bl.addWidget(b)
        bl.addStretch(1)
        return group("Desktop look (themes, icons, title bars, start button)",
                     [(None, here), (None, self.look_themes), (None, btns)],
                     "Save how this desktop looks — global theme, colours, Plasma or GTK theme, "
                     "icons, mouse pointer, fonts, title bar theme, buttons and clicks, start "
                     "button image, wallpaper and, if you want, the whole panel layout — then "
                     "open the file on another computer to see what differs and apply what "
                     "you tick. Nothing changes until you press Apply.")

    def _look_save(self):
        from caracal import look_ui
        look_ui.save_look(self.dialog, self.look_themes.isChecked())

    def _look_open(self):
        from caracal import desktop_look as dl, look_ui
        look_ui.open_look(self.dialog)
        self.look_undo.setEnabled(bool(dl.backups()))

    def _look_undo(self):
        from caracal import look_ui
        look_ui.undo_last(self.dialog)

    def _chosen(self, boxes):
        return [k for k, cb in boxes.items() if cb.isChecked()]

    def _pick_sync(self):
        p, _f = QFileDialog.getSaveFileName(
            self.dialog, "Sync file", self.sync.text() or os.path.expanduser("~/caracal-settings.json"),
            "Caracal settings (*.json)", options=QFileDialog.DontConfirmOverwrite)
        if p:
            self.sync.setText(p)

    def export(self):
        from caracal import backup_bundle
        chosen = self._chosen(self.groups)
        if not chosen:
            QMessageBox.information(self.dialog, "Back up", "Tick at least one part.")
            return
        p, _f = QFileDialog.getSaveFileName(
            self.dialog, "Back up Caracal",
            os.path.join(os.path.expanduser("~"), backup_bundle.default_name()),
            "Caracal backup (*.zip)")
        if not p:
            return
        if not p.lower().endswith(".zip"):
            p += ".zip"
        self.dialog.save_without_closing()
        drives, locations = ([], [])
        if "drives" in chosen:
            drives, locations = _network_specs()
        look_tmp = None
        try:
            if "look" in chosen:
                look_tmp = self._capture_look()
            from caracal import look_ui
            summary = look_ui.busy(self.dialog, "Writing the backup…", lambda: backup_bundle.export(
                self.settings, p, chosen, drives, locations, look_tmp))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.dialog, "Back up", "Couldn't write it: %s" % exc)
            return
        finally:
            if look_tmp:
                import shutil
                shutil.rmtree(os.path.dirname(look_tmp), ignore_errors=True)
        bits = ["%d settings" % summary["settings"]]
        if summary["theme_files"]:
            bits.append("%d theme files" % summary["theme_files"])
        if summary["icon_theme"]:
            bits.append("the %s icon pack" % summary["icon_theme"])
        if summary["drives"] or summary["locations"]:
            bits.append("%d network drives/locations" % (summary["drives"] + summary["locations"]))
        if summary["look"]:
            bits.append("the desktop look")
        QMessageBox.information(self.dialog, "Back up", "Saved %s to %s." % (", ".join(bits), p))

    def _capture_look(self):
        """The desktop look in a temporary ZIP (None where it can't be read)."""
        import tempfile
        from caracal import desktop_look as dl, look_ui
        if dl.desktop() == "other":
            return None
        d = tempfile.mkdtemp(prefix="caracal-look-")
        path = os.path.join(d, "desktop-look.zip")
        themes = getattr(self, "look_themes", None)
        prof = look_ui.busy(self.dialog, "Reading this computer's look…",
                            lambda: dl.capture(packages=True))
        look_ui.busy(self.dialog, "Saving themes and pictures…",
                     lambda: dl.save(prof, path, bundle=themes is None or themes.isChecked()))
        return path

    def import_(self):
        from caracal import backup_bundle, settings_io
        p, _f = QFileDialog.getOpenFileName(
            self.dialog, "Restore Caracal", os.path.expanduser("~"),
            "Caracal backup (*.zip *.json);;All files (*)")
        if not p:
            return
        chosen = self._chosen(self.groups)
        if p.lower().endswith(".json"):          # an older settings-only export
            try:
                data = settings_io.read(p)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self.dialog, "Restore", "Couldn't read it: %s" % exc)
                return
            groups = [g for g in chosen if g in data.get("groups", []) or
                      (int(data.get("version", 1)) < 2 and "prefs" in data.get("groups", [])
                       and g in settings_io._SPLIT)]
            if not groups:
                QMessageBox.information(self.dialog, "Restore",
                                        "That file has none of the ticked parts.")
                return
            n = settings_io.apply(self.settings, data, groups)
            res = {"settings": n}
        else:
            try:
                man = backup_bundle.read_manifest(p)
                have = backup_bundle.contents(p)
            except (OSError, ValueError, KeyError) as exc:
                QMessageBox.warning(self.dialog, "Restore", "Couldn't read it: %s" % exc)
                return
            use = [c for c in chosen if c in have]
            if not use:
                QMessageBox.information(self.dialog, "Restore",
                                        "That file has none of the ticked parts.")
                return
            labels = dict(backup_bundle.parts())
            if QMessageBox.question(
                    self.dialog, "Restore",
                    "Restore from the backup of %s (%s)?\n\n%s" % (
                        man.get("host", "?"), time_text(man.get("created")),
                        "\n".join("• " + labels.get(c, c).split(" (")[0] for c in use))) \
                    != QMessageBox.Yes:
                return
            try:
                res = backup_bundle.restore(self.settings, p, use)
            except (OSError, ValueError, KeyError) as exc:
                QMessageBox.warning(self.dialog, "Restore", "Couldn't restore it: %s" % exc)
                return
        self.settings.sync()
        msg = "Restored %d settings" % res.get("settings", 0)
        if res.get("theme_files"):
            msg += " and %d theme files" % res["theme_files"]
        msg += ". Preferences will close so they take effect; some apply to new windows."
        later = []
        if res.get("drives_file") or res.get("locations_file"):
            later.append("network drives and locations (you'll be asked for each one's "
                         "password)")
        if res.get("look_file"):
            later.append("the desktop look (you choose what to apply)")
        if later:
            msg += "\n\nNext: " + " and ".join(later) + "."
        QMessageBox.information(self.dialog, "Restore", msg)
        self.dialog.imported = True
        self.dialog.reject()
        if later:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(300, lambda: _restore_later(res))

    def save(self):
        self.settings.setValue("settings/sync_file", self.sync.text().strip())
        self.settings.setValue("settings/sync_groups2",
                               ",".join(self._chosen(self.sync_groups)) or "-")
        if self.sync.text().strip():
            from caracal import settings_io
            settings_io.bounded(settings_io.sync_out, self.settings)


def time_text(ts):
    import time
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return "unknown date"


def _app_windows():
    from PySide6.QtWidgets import QApplication
    return QApplication.topLevelWidgets()


def _network_specs():
    """(drive specs, location specs) without ids or passwords, for a backup."""
    drives = []
    for w in _app_windows():
        if hasattr(w, "import_drives") and hasattr(w, "drives"):
            for d in w.drives or []:
                spec = {k: v for k, v in (getattr(d, "spec", None) or {}).items()
                        if k not in ("id", "spec_version")}
                if isinstance(spec.get("smb"), dict):
                    spec["smb"] = {k: v for k, v in spec["smb"].items() if k not in ("uid", "gid")}
                if spec:
                    drives.append(spec)
            break
    locations = []
    try:
        from caracal import user_mounts
        for loc in user_mounts.load_locations():
            locations.append({k: v for k, v in loc.spec.items() if k != "id"})
    except Exception:  # noqa: BLE001 - a backup without them beats no backup
        pass
    return drives, locations


def _restore_later(res):
    """After Preferences closed: drives through the drive manager, locations through the
    location dialog, the desktop look through Compare or apply."""
    wins = _app_windows()
    main = next((w for w in wins if hasattr(w, "import_drives") and hasattr(w, "drives")), None)
    explorer = next((w for w in wins if hasattr(w, "import_locations") and w.isVisible()), None)
    if explorer is None:
        explorer = next((w for w in wins if hasattr(w, "import_locations")), None)
    if res.get("drives_file") and main is not None:
        main.show_window()
        main.import_drives(res["drives_file"])
    if res.get("locations_file") and explorer is not None:
        explorer.import_locations(res["locations_file"])
    if res.get("look_file"):
        from caracal import look_ui
        look_ui.open_look(explorer or main, res["look_file"])


# -- Keyboard shortcuts -------------------------------------------------------------------

class ShortcutEditor(QWidget):
    """One row per Explorer command; double-click (or Record…) to set its keys. Several keys
    for one command are separated by “;”. Clashes are shown in red."""

    def __init__(self, settings, parent=None):
        from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QPushButton, QTableWidget, \
            QTableWidgetItem
        from caracal import shortcuts
        super().__init__(parent)
        self.settings = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(len(shortcuts.CATALOG), 2)
        self.table.setHorizontalHeaderLabels(["Command", "Keys"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(360)
        for r, (cid, label, _d) in enumerate(shortcuts.CATALOG):
            a = QTableWidgetItem(label)
            a.setFlags(a.flags() & ~Qt.ItemIsEditable)
            a.setData(Qt.UserRole, cid)
            self.table.setItem(r, 0, a)
            self.table.setItem(r, 1, QTableWidgetItem("; ".join(shortcuts.keys(settings, cid))))
        self.table.itemChanged.connect(lambda *_: self._check())
        lay.addWidget(self.table)
        row = QHBoxLayout()
        rec = QPushButton("Record keys…")
        rec.clicked.connect(self.record)
        row.addWidget(rec)
        reset = QPushButton("Default for this command")
        reset.clicked.connect(self.reset_selected)
        row.addWidget(reset)
        row.addStretch(1)
        self.clash = QLabel()
        self.clash.setStyleSheet("color: #d93025;")
        row.addWidget(self.clash)
        lay.addLayout(row)
        self._check()

    def mapping(self):
        from caracal import shortcuts
        from PySide6.QtGui import QKeySequence
        out = {}
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            seqs = []
            for k in shortcuts._split(self.table.item(r, 1).text()):
                q = QKeySequence(k)
                if not q.isEmpty():
                    seqs.append(q.toString())
            out[cid] = tuple(seqs)
        return out

    def _check(self):
        from PySide6.QtGui import QBrush, QColor
        from caracal import shortcuts
        clashes = shortcuts.conflicts(self.mapping())
        bad = {cid for ids in clashes.values() for cid in ids}
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            self.table.item(r, 1).setForeground(QBrush(QColor("#d93025")) if cid in bad else QBrush())
        self.table.blockSignals(False)
        self.clash.setText("%s is used twice" % ", ".join(sorted(clashes)) if clashes else "")

    def record(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QKeySequenceEdit
        r = self.table.currentRow()
        if r < 0:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Record keys — %s" % self.table.item(r, 0).text())
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Press the keys, then OK. Add keeps the current ones as well."))
        ed = QKeySequenceEdit()
        v.addWidget(ed)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        add = bb.addButton("Add", QDialogButtonBox.ActionRole)
        add.clicked.connect(lambda: (setattr(dlg, "adding", True), dlg.accept()))
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        ed.setFocus()
        if dlg.exec() and not ed.keySequence().isEmpty():
            k = ed.keySequence().toString()
            cur = self.table.item(r, 1).text().strip()
            self.table.item(r, 1).setText("%s; %s" % (cur, k) if getattr(dlg, "adding", False)
                                          and cur else k)

    def reset_selected(self):
        from caracal import shortcuts
        for r in {i.row() for i in self.table.selectedItems()} or {self.table.currentRow()}:
            if r >= 0:
                cid = self.table.item(r, 0).data(Qt.UserRole)
                self.table.item(r, 1).setText("; ".join(shortcuts.DEFAULTS[cid]))

    def reset_all(self):
        from caracal import shortcuts
        for r in range(self.table.rowCount()):
            cid = self.table.item(r, 0).data(Qt.UserRole)
            self.table.item(r, 1).setText("; ".join(shortcuts.DEFAULTS[cid]))

    def save(self):
        from caracal import shortcuts
        for cid, seqs in self.mapping().items():
            shortcuts.set_keys(self.settings, cid, seqs)


class ShortcutsPage:
    """Preferences → Desktop & Start menu: This PC, Downloads, Trash and other folders as
    desktop icons and start-menu entries that open in Caracal (Linux), or buttons to
    Windows' own settings for the same."""

    def __init__(self, settings, dialog):
        from PySide6.QtWidgets import QComboBox, QGridLayout, QPushButton
        from caracal import compat, launchers as shortcuts
        self.settings, self.dialog = settings, dialog
        self.parts = []
        if compat.WINDOWS:
            row = QWidget()
            lay = QVBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            b1 = QPushButton("Desktop icon settings…")
            b1.setToolTip("This PC, Recycle Bin, your user folder and Network on the desktop.")
            b1.clicked.connect(lambda: shortcuts.windows_settings("desktop"))
            b2 = QPushButton("Start menu folders…")
            b2.setToolTip("Downloads, Documents, File Explorer and more next to Start's "
                          "power button.")
            b2.clicked.connect(lambda: shortcuts.windows_settings("start"))
            lay.addWidget(b1)
            lay.addWidget(b2)
            self.parts = [group("Desktop & Start menu", [(None, row)],
                                "Windows keeps these itself: tick This PC, Recycle Bin and the "
                                "rest in its own settings.")]
            self.boxes = None
            return
        want = shortcuts.wanted(settings)
        self._start = want
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(24)
        for col, text in enumerate(("Shortcut", "On the desktop", "In the start menu")):
            h = QLabel("<b>%s</b>" % text)
            grid.addWidget(h, 0, col)
        self.boxes = {}
        for row, key in enumerate(shortcuts.ORDER, start=1):
            name = shortcuts.SHORTCUTS[key][0]
            grid.addWidget(QLabel(name), row, 0)
            d = QCheckBox("Show")
            d.setChecked(want["desktop"][key])
            d.setToolTip("An icon on the desktop that opens %s in Caracal." % name)
            m = QCheckBox("Show")
            m.setChecked(want["menu"][key])
            m.setToolTip("%s in the start menu (in Folders, or System without it). "
                         "Right-click it there → Add to Favorites to pin it." % name)
            grid.addWidget(d, row, 1)
            grid.addWidget(m, row, 2)
            self.boxes[key] = (d, m)
        self.category = QCheckBox("Add a “Folders” category to the start menu")
        self.category.setChecked(want["category"])
        self.category.setToolTip("Groups the start-menu shortcuts under Folders in the "
                                 "start menu's sidebar.")
        self.icons = QComboBox()
        self.icons.addItem("Same as Caracal's Explorer icons", "")
        try:
            from caracal.explorer import theme as xtheme
            for folder, name in xtheme.list_icon_themes():
                self.icons.addItem(name if name == folder else "%s (%s)" % (name, folder),
                                   folder)
        except Exception:
            pass
        self.icons.setCurrentIndex(max(0, self.icons.findData(want["icons"])))
        self.icons.setToolTip("Pick a Windows-style icon pack (e.g. Win11 or Windows 10 from "
                              "System Settings → Icons → Get New…) for the Windows look. "
                              "Your own pictures from Explorer → Icons win.")
        self.parts = [
            group("Shortcuts that open in Caracal", [(None, grid_w)],
                  "Like a fresh Windows install. Untick one to take it away again."),
            group("Start menu", [(None, self.category), ("Icons:", self.icons)],
                  "To put a folder in the start menu's Favorites: right-click it in the start "
                  "menu → Add to Favorites (KDE doesn't let apps do this for you). Right-click "
                  "Caracal in the taskbar or start menu for This PC, Home, Downloads, "
                  "Documents and Trash."),
        ]

    def save(self):
        if self.boxes is None:
            return
        from caracal import launchers as shortcuts
        s = self.settings
        now = {"desktop": {k: d.isChecked() for k, (d, _m) in self.boxes.items()},
               "menu": {k: m.isChecked() for k, (_d, m) in self.boxes.items()},
               "category": self.category.isChecked(), "icons": self.icons.currentData() or ""}
        if now == self._start and not shortcuts.configured(s):
            return            # never touched: Caracal adds nothing to the desktop by itself
        for key, (d, m) in self.boxes.items():
            s.setValue("shortcuts/desktop_" + key, d.isChecked())
            s.setValue("shortcuts/menu_" + key, m.isChecked())
        s.setValue("shortcuts/menu_category", self.category.isChecked())
        s.setValue("shortcuts/icons", self.icons.currentData() or "")
        s.setValue("shortcuts/configured", True)
        try:
            _changed, errors = shortcuts.apply(s)
        except Exception as exc:        # never let a desktop file stop Preferences saving
            errors = [str(exc)]
        if errors:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self.dialog, "Desktop & Start menu",
                                "Some shortcuts couldn't be written:\n" + "\n".join(errors))
