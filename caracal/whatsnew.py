# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""What's new after an update: the CHANGELOG.md notes of every version since the one you
were using, then from the feature list what's on now (and where to turn it off), what's off
(and where to turn it on), and what needs setting up. Shown once after each update and
from Help."""

import html
import os
import re

from caracal import __version__, features

# version each switchable feature arrived in (older ones aren't listed)
SINCE = {
    # 3.8
    "features/command_search": "3.8", "features/duplicate_finder": "3.8",
    "features/space_map": "3.8", "features/photo_date_rename": "3.8",
    "features/tags_nav": "3.8", "features/thumbs_more": "3.8", "features/ql_rich": "3.8",
    "features/ql_audio": "3.8", "features/archive_folders": "3.8",
    "features/custom_shortcuts": "3.8",
    # 4.0
    "features/crash_reports": "4.0", "features/safe_start": "4.0", "features/rollback": "4.0",
    "features/sync_status": "4.0", "features/uploads_list": "4.0",
    "features/free_up_folder": "4.0", "features/share_links": "4.0",
    "features/server_versions": "4.0", "features/server_thumbs": "4.0",
    "features/server_search": "4.0", "features/offline_size_check": "4.0",
    "features/metered_pause": "4.0", "features/tab_drag": "4.0",
    "features/file_history": "4.0", "features/backups": "4.0", "features/whats_new": "4.0",
    "features/support_info": "4.0", "features/wake_on_lan": "4.0",
    "features/network_aware": "4.0", "features/private_folder": "4.0",
    "features/smb_share": "4.0", "features/picture_actions": "4.0",
    "features/low_space": "4.0",
    # 4.1
    "features/offline_sync_on_connect": "4.1", "features/offline_nav": "4.1",
    # 4.2
    "editor/open_text": "4.2", "features/notepad_edit": "4.2", "editor/tabs": "4.2",
    "editor/color": "4.2", "editor/check": "4.2",
    # 4.3
    "features/tidy_check": "4.3",
    # 4.4
    "features/route_label": "4.4",
    # 4.5
    "features/convert_menu": "4.5",
    # 4.7
    "features/desktop_look": "4.7",
    # 4.9
    "features/upload_problems": "4.9",
    # 5.3
    "features/convert_install": "5.3",
    # 6.3 - 7.0
    "features/rename_keep_ext": "6.3", "features/show_new": "6.4",
    "features/scroll_top": "6.6", "features/notepad_own_taskbar": "7.0",
    "explorer/nav_scroll": "7.4", "features/ribbon_color": "7.5",
    # 11.8
    "features/direct_share": "11.8",
}

MAX_NOTES = 10          # versions of notes shown; older ones are in the full changelog

# things that do nothing until you set them up: (since, title, what to do, action)
# action: "backups", "prefs:<page>:<search>", or "" (instructions only)
SETUP = (
    ("4.7", "Make two computers look the same", "Preferences → Backup and sync → Desktop look: "
     "save this computer's theme, icons, title bars and start button, then open the file on "
     "the other computer and apply what you tick.", "prefs:Backup and sync:desktop look"),
    ("4.1", "A size limit for offline copies", "Preferences → Network drives → Offline copies: "
     "set “Limit offline copies to” and Caracal warns before going over it.",
     "prefs:Network drives:offline"),
    ("4.1", "Choose a folder for each offline copy", "Preferences → Network drives → "
     "Offline copies → “Ask where to put each offline copy”.", "prefs:Network drives:offline"),
    ("4.0", "Scheduled backups", "File → Backups…, or right-click a folder → Back up this "
     "folder…. Choose where, how often and how many dated copies to keep.", "backups"),
    ("4.0", "Wake-on-LAN for a NAS", "Edit a network drive and fill in “Wake this server” "
     "with its network card's address (MAC). Caracal wakes it before connecting.", ""),
    ("4.0", "Drives that connect only on chosen Wi-Fi networks", "Edit a drive and list the "
     "networks under “Connect only on these networks”.", ""),
    ("4.0", "Encrypted private folder", "Right-click a cloud drive → Add a private (encrypted) "
     "folder…. Files are encrypted on this computer before they upload.", ""),
    ("4.0", "Share a folder over the network", "Right-click a folder → Give access to…. "
     "Tick who will open it (Windows, Macs, Linux, phones) and Caracal picks NFS, SMB or "
     "both, and installs what's needed.", ""),
    ("4.0", "High-contrast theme", "Preferences → Appearance → Theme.",
     "prefs:Appearance:contrast"),
    ("3.8", "Your own keyboard shortcuts", "Preferences → Keyboard shortcuts.",
     "prefs:Keyboard shortcuts:"),
)


def _vt(v):
    try:
        a, b = str(v).split(".")[:2]
        return int(a), int(b)
    except ValueError:
        return (0, 0)


def new_since(seen, current=__version__):
    """Feature objects added after version `seen` (up to this version)."""
    lo, hi = _vt(seen), _vt(current)
    return [f for f in features.FEATURES
            if f.key in SINCE and lo < _vt(SINCE[f.key]) <= hi]


def setup_since(seen, current=__version__):
    lo, hi = _vt(seen), _vt(current)
    return [s for s in SETUP if lo < _vt(s[0]) <= hi]


def changelog_text():
    """CHANGELOG.md next to the package (source tree, PyInstaller folder) or installed."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "..", "CHANGELOG.md"), "/usr/share/caracal/CHANGELOG.md"):
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            continue
    return ""


def notes_since(seen, current=__version__, text=None):
    """[(version, date, markdown)] from CHANGELOG.md for versions after `seen` up to
    `current`, newest first."""
    text = changelog_text() if text is None else text
    lo, hi = _vt(seen), _vt(current)
    out = []
    for m in re.finditer(r"^## \[([0-9.]+)\](?:\s*-\s*(\S+))?[^\n]*\n(.*?)(?=^## \[|\Z)",
                         text, re.M | re.S):
        if lo < _vt(m.group(1)) <= hi:
            out.append((m.group(1), m.group(2) or "", m.group(3).strip()))
    return out


def _inline(text):
    e = html.escape(text, quote=False)
    e = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e)
    e = re.sub(r"`([^`]+)`", r"<code>\1</code>", e)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<a href='\2'>\1</a>", e)


def md_html(md):
    """The little Markdown CHANGELOG.md uses: ### headings, - bullets (indented lines
    continue them), paragraphs, **bold**, `code`, [links](https://…)."""
    out, item, para = [], None, []
    in_list = False

    def end_item():
        nonlocal item
        if item is not None:
            out.append("<li>%s</li>" % _inline(" ".join(item)))
            item = None

    def end_block():
        nonlocal para, in_list
        end_item()
        if in_list:
            out.append("</ul>")
            in_list = False
        if para:
            out.append("<p>%s</p>" % _inline(" ".join(para)))
            para = []
    for raw in md.splitlines():
        line = raw.strip()
        if line.startswith(("- ", "* ")):
            end_item()
            if not in_list:
                end_block()
                out.append("<ul>")
                in_list = True
            item = [line[2:]]
        elif line and item is not None and raw[:1] in (" ", "\t"):
            item.append(line)
        elif not line:
            end_block()
        elif line.startswith("#"):
            end_block()
            out.append("<h4>%s</h4>" % _inline(line.lstrip("#").strip()))
        else:
            if in_list:
                end_block()
            para.append(line)
    end_block()
    return "".join(out)


def page_html(seen, settings=None, current=__version__):
    """The What's new page (HTML for a QTextBrowser). Links: "feature:<key>" opens the
    Features page at that switch; "action:<action>" opens what SETUP names."""
    e = html.escape
    new = new_since(seen, current)
    on_now = [f for f in new if features.on(f.key, settings)]
    off_now = [f for f in new if not features.on(f.key, settings)]
    setup = setup_since(seen, current)
    out = ["<h2>What's new in Caracal %s</h2>" % e(current)]
    if seen:
        out.append("<p>Since version %s you were using.</p>" % e(seen))
    notes = notes_since(seen or previous(current), current)
    for v, date, md in notes[:MAX_NOTES]:
        out.append("<h3>Version %s%s</h3>%s" % (e(v), (" <small>(%s)</small>" % e(date)) if date else "",
                                         md_html(md)))
    if len(notes) > MAX_NOTES:
        out.append("<p>…and %d earlier versions: see the <a href='action:changelog'>full "
                   "changelog</a>.</p>" % (len(notes) - MAX_NOTES))
    if on_now or off_now or setup:
        out.append("<h3>Switches</h3><p>Every feature has a switch in <b>Preferences → "
                   "Features</b>. New since %s:</p>" % e(seen or previous(current)))
    if on_now:
        out.append("<h4>On now</h4><ul>")
        for f in on_now:
            out.append("<li><b>%s</b>%s<br><a href='feature:%s'>Turn off in Preferences → "
                       "Features → %s</a></li>" % (
                           e(f.title), (" — " + e(f.help)) if f.help else "", e(f.key),
                           e(f.section)))
        out.append("</ul>")
    if off_now:
        out.append("<h4>Off — turn on if you want them</h4><ul>")
        for f in off_now:
            out.append("<li><b>%s</b>%s<br><a href='feature:%s'>Turn on in Preferences → "
                       "Features → %s</a></li>" % (
                           e(f.title), (" — " + e(f.help)) if f.help else "", e(f.key),
                           e(f.section)))
        out.append("</ul>")
    if setup:
        out.append("<h4>Needs setting up</h4><p>These do nothing until you set them up:</p><ul>")
        for _v, title, how, action in setup:
            link = (" <a href='action:%s'>Open</a>" % e(action)) if action else ""
            out.append("<li><b>%s</b> — %s%s</li>" % (e(title), e(how), link))
        out.append("</ul>")
    if not (notes or on_now or off_now or setup):
        out.append("<p>Fixes and improvements. See the changelog for details.</p>")
    out.append("<p><a href='action:changelog'>Full changelog</a></p>")
    return "".join(out)


def should_show(settings, current=__version__):
    """(show?, version last seen). Fresh installs record the version without showing."""
    seen = str(settings.value("whatsnew/seen", "") or "")
    if not seen:
        if not [k for k in settings.allKeys() if not k.startswith("whatsnew/")]:
            settings.setValue("whatsnew/seen", current)     # a fresh install
            return False, ""
        seen = "3.9"            # updated from a version before What's new existed
    if _vt(seen) >= _vt(current):
        return False, seen
    return features.on("features/whats_new", settings), seen


def mark_seen(settings, current=__version__):
    settings.setValue("whatsnew/seen", current)


def previous(current=__version__):
    """The version before current (4.0 -> 3.9, 4.3 -> 4.2)."""
    a, b = _vt(current)
    return "%d.%d" % ((a, b - 1) if b else (a - 1, 9))
