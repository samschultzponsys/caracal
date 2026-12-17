# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""What's new to you: settings you have never looked at and commands you have never used or
hovered get a highlight until you do. Preferences rows count as seen once they've been on
screen for a moment; ribbon/command-bar buttons once you hover them long enough for the
tooltip or click them; menu items once you hover or pick them; command search entries once
you run them. Remembered as short hashes in QSettings ("seen/settings", "seen/commands").
Preferences → Features → "Highlight settings and commands I haven't looked at" turns it off."""

import hashlib
import re

from PySide6.QtCore import QEvent, QObject, QTimer, Signal

KINDS = ("settings", "commands")
FEATURE = "features/show_new"
_sets = {}
_dirty = set()


class _Notifier(QObject):
    changed = Signal(str)          # kind


notifier = None
_save_timer = None


def _store():
    from caracal import features
    return features._store()


def _notify(kind):
    global notifier
    if notifier is None:
        notifier = _Notifier()
    notifier.changed.emit(kind)


def clean(text):
    """The part of a label that names the thing: no &, shortcut hint, ellipsis or colon."""
    t = (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&")
    t = re.sub(r"\s*\((?:[A-Z][a-z]*\+)*[A-Za-z0-9]+\)\s*$", "", t)   # "Rename (F2)"
    t = t.replace("…", "").replace("...", "").replace("▾", "").strip().rstrip(":").strip()
    t = re.sub(r"\s+\d+(\.\d+)+$", "", t)                              # "About Caracal 6.3"
    return " ".join(t.split()).lower()


def _h(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _load(kind):
    if kind not in _sets:
        v = _store().value("seen/" + kind, [])
        if isinstance(v, str):
            v = [x for x in v.split(",") if x]
        _sets[kind] = set(v or [])
    return _sets[kind]


def reload():
    """Forget the in-memory copy (tests, or after another process changed it)."""
    _sets.clear()


def enabled():
    from caracal import features
    return features.on(FEATURE)


def is_new(kind, name):
    name = clean(name)
    return bool(name) and enabled() and _h(name) not in _load(kind)


def mark(kind, name):
    name = clean(name)
    if not name:
        return
    s = _load(kind)
    h = _h(name)
    if h in s:
        return
    s.add(h)
    _save_later(kind)
    _notify(kind)


def mark_all(kind, names):
    s = _load(kind)
    before = len(s)
    s.update(_h(clean(n)) for n in names if clean(n))
    if len(s) != before:
        _save_later(kind)
        _notify(kind)


def forget(kind=None):
    """Show everything as new again."""
    for k in (KINDS if kind is None else (kind,)):
        _sets[k] = set()
        _store().setValue("seen/" + k, [])
        _notify(k)


def _save_later(kind):
    global _save_timer
    _dirty.add(kind)
    if _save_timer is None:
        _save_timer = QTimer()
        _save_timer.setSingleShot(True)
        _save_timer.timeout.connect(save)
    _save_timer.start(500)


def save():
    for k in list(_dirty):
        _store().setValue("seen/" + k, sorted(_sets.get(k, ())))
    _dirty.clear()
    try:
        _store().sync()
    except Exception:  # noqa: BLE001 - best effort
        pass


# -- commands: buttons and menus ------------------------------------------------------------

def button_name(btn):
    return btn.text() or (btn.toolTip() or "").split(" (")[0] or btn.accessibleName()


class _ButtonWatch(QObject):
    """A small accent dot in the corner of a button you haven't hovered or clicked yet."""

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (QEvent.ToolTip, QEvent.MouseButtonRelease):
            name = button_name(obj)
            if is_new("commands", name):
                mark("commands", name)
        elif t in (QEvent.Resize, QEvent.Show):
            _place_dot(obj)
        return False


_watch = None


def _place_dot(btn):
    dot = getattr(btn, "_new_dot", None)
    if dot is not None:
        dot.move(btn.width() - dot.width() - 2, 2)


def refresh_button(btn):
    """Show or hide the button's dot to match whether it's new."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    new = is_new("commands", button_name(btn))
    dot = getattr(btn, "_new_dot", None)
    if new and dot is None:
        dot = QLabel(btn)
        dot.setFixedSize(8, 8)
        dot.setAttribute(Qt.WA_TransparentForMouseEvents)
        dot.setToolTip("")
        dot.setObjectName("NewDot")
        dot.setStyleSheet("background: palette(highlight); border-radius: 4px;")
        btn._new_dot = dot
        _place_dot(btn)
    if dot is not None:
        dot.setVisible(new)
    return new


def track_button(btn):
    """Dot a toolbar/ribbon button until it's hovered or clicked."""
    global _watch
    if _watch is None:
        _watch = _ButtonWatch()
    if getattr(btn, "_new_tracked", False):
        return btn
    btn._new_tracked = True
    btn.installEventFilter(_watch)
    refresh_button(btn)
    if notifier is None:
        _notify("commands")            # creates the notifier
    notifier.changed.connect(lambda k, b=btn: k == "commands" and _alive(b) and refresh_button(b))
    return btn


def _alive(w):
    try:
        w.objectName()
        return True
    except RuntimeError:
        return False


def track_menu(menu, mode="all"):
    """Bold the items of `menu` you haven't hovered or picked yet. mode "top": only the
    menu's own items (its submenus list files or apps, not commands); "all": submenus too."""
    if getattr(menu, "_new_tracked", False):
        return menu
    menu._new_tracked = True
    menu.aboutToShow.connect(lambda m=menu: _style_menu(m, mode))
    menu.hovered.connect(lambda a: a.text() and is_new("commands", a.text()) and
                         mark("commands", a.text()))
    if menu.isVisible() or menu.actions():
        _style_menu(menu, mode)
    return menu


def _style_menu(menu, mode):
    for a in menu.actions():
        if a.isSeparator() or not a.text():
            continue
        f = a.font()
        f.setBold(is_new("commands", a.text()))
        a.setFont(f)
        sub = a.menu()
        if sub is not None and mode == "all":
            track_menu(sub, "all")


def set_dot(widget, on):
    """A dot on any widget (the ribbon tabs: something inside is new)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    dot = getattr(widget, "_new_dot", None)
    if on and dot is None:
        global _watch
        if _watch is None:
            _watch = _ButtonWatch()
        dot = QLabel(widget)
        dot.setFixedSize(8, 8)
        dot.setAttribute(Qt.WA_TransparentForMouseEvents)
        dot.setObjectName("NewDot")
        dot.setStyleSheet("background: palette(highlight); border-radius: 4px;")
        widget._new_dot = dot
        widget.installEventFilter(_Placer(widget))
        _place_dot(widget)
    if dot is not None:
        dot.setVisible(on)


class _Placer(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Resize, QEvent.Show):
            _place_dot(obj)
        return False


def mark_all_commands():
    """Every command Caracal can show you right now counts as seen: toolbar and ribbon
    buttons, the items of tracked menus, and the command search's commands."""
    from PySide6.QtWidgets import QApplication, QMenu, QToolButton
    names = []
    for w in QApplication.allWidgets():
        if isinstance(w, QToolButton) and getattr(w, "_new_tracked", False):
            names.append(button_name(w))
        elif isinstance(w, QMenu) and getattr(w, "_new_tracked", False):
            w.aboutToShow.emit()             # fill it the way opening it would
            stack = [w]
            while stack:
                m = stack.pop()
                for a in m.actions():
                    if a.text():
                        names.append(a.text())
                    if a.menu() is not None and getattr(a.menu(), "_new_tracked", False):
                        stack.append(a.menu())
        cmds = getattr(w, "commands", None)
        if callable(cmds) and w.isWindow() and type(w).__name__ == "ExplorerWindow":
            try:
                names += [c.title for c in cmds() if c.group not in ("Go to", "Tags")]
            except Exception:  # noqa: BLE001 - best effort
                pass
    mark_all("commands", names)


def count_new_buttons(widget):
    from PySide6.QtWidgets import QToolButton
    return sum(1 for b in widget.findChildren(QToolButton)
               if getattr(b, "_new_tracked", False) and is_new("commands", button_name(b)))
