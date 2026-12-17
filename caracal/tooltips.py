# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Hover explanations for settings and fields that don't set their own tooltip.

install(app) adds an event filter: when a checkbox, list, number box or text box is first
shown without a tooltip, its explanation is looked up here by its label (the checkbox's
text, or the label next to it in a form). Text boxes' clear (✕) buttons get "Clear".
Explanations written next to a control in its own code always win."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFormLayout, QLabel,
                               QLineEdit, QRadioButton, QSlider, QWidget)

CONTROLS = (QCheckBox, QRadioButton, QComboBox, QAbstractSpinBox, QLineEdit, QSlider)


def norm(text):
    """'&Font size:' -> 'font size'"""
    return " ".join((text or "").replace("&", "").strip().rstrip(":").split()).lower()


# label (as norm() gives it) -> explanation
TIPS = {
    # --- Preferences: appearance
    "theme": "Light, dark, or follow the system setting (changes when your desktop does).",
    "icon theme": "The set of icons Caracal uses for folders, files and buttons.",
    "use the system font": "Use your desktop's font and size. Off: choose a font and size below.",
    "font": "The font Caracal uses everywhere, when not using the system font.",
    "font size": "Text size in points, when not using the system font.",
    "row height": "Height of each row in Details and List views. Smaller fits more files.",
    # --- Preferences: tray
    "show caracal in the system tray": "An icon in the tray for drives, notifications and quick actions.",
    "closing the window keeps caracal running in the tray":
        "Closing the window only hides it; drives, backups and checks keep running. Quit from "
        "the tray menu.",
    "notify me when a drive fails or disconnects":
        "A desktop notification when a drive can't connect or drops off.",
    "start caracal in the tray when i log in":
        "Starts Caracal quietly in the tray each time you sign in, so drives and backups are "
        "looked after.",
    "tray icon": "Colour, white or dark tray icon: pick the one that's easiest to see on your "
                 "panel.",
    "tray icon lights up when a drive is connected":
        "The tray icon changes when at least one drive is connected.",
    # --- Preferences: drives
    "default folder for new drives":
        "Where new drives are mounted, e.g. /mnt or your home folder. You can still change it "
        "for each drive.",
    "new drives connect on first access":
        "New drives connect when a program first opens them, instead of right away "
        "(automount). Faster startup, short pause on first use.",
    "new drives reconnect at startup": "New drives connect again every time the computer starts.",
    "default idle disconnect":
        "New drives disconnect after this many minutes without use (0 = never). They connect "
        "again on next access.",
    "status refresh": "How often the drives window checks each drive's state.",
    # --- Preferences: offline copies
    "ask where to put each offline copy":
        "Ask for a folder each time you keep something offline. Off: copies go in the default "
        "offline folder.",
    "sync them every": "How often offline copies are synced with the network folder while "
                       "the drive is connected.",
    # --- Preferences: search index
    "update right away when i change files from this computer":
        "Files you add, rename or delete through Caracal show up in search at once, without "
        "waiting for the next index run.",
    "pause indexing on battery power": "Indexing waits while a laptop runs on battery.",
    "skip recycle bins, snapshots and nas system folders":
        "Leaves out #recycle, .snapshot, @eaDir and similar folders, which are full of copies "
        "you don't want in search results.",
    # --- Preferences: Explorer
    "layout": "Windows 11 (Home page, simple ribbon) or Windows 10 (This PC, full ribbon) "
              "style.",
    "show tabs": "A tab row in Explorer windows, like a web browser.",
    "open new windows to": "The folder a new Explorer window starts in.",
    "click items as follows": "Single-click to open (like a web page) or double-click to open "
                              "(single-click selects).",
    "file sizes": "Show sizes in KB/MB/GB (1000s, like Windows) or KiB/MiB/GiB (1024s).",
    "7-zip commands": "Where 7-Zip's commands appear in the right-click menu: in a submenu, at "
                      "the top level, or not at all.",
    "terminal app": "The terminal Open in Terminal uses. Leave empty to use your desktop's "
                    "default.",
    "quick access": "Rename the Quick access section of the left pane.",
    "home (windows 11 layout)": "Rename the Home page shown in the Windows 11 layout.",
    "this pc": "Rename This PC in the left pane.",
    "network": "Rename the Network section in the left pane.",
    "trash (e.g. recycle bin)": "Rename the Trash, e.g. to Recycle Bin.",
    "home folder": "Rename your home folder in the left pane.",
    # --- Explorer ribbon / Notepad
    "file name extensions": "Show the end of file names like .pdf and .jpg.",
    "hidden items": "Show hidden files and folders (names starting with a dot).",
    "match case": "Only find text with the same capital and small letters.",
    "whole word": "Only find whole words, not parts of longer words.",
    # --- Map network drive (SMB / NFS)
    "sign in with": "How to sign in to the share: user name and password, as a guest, or "
                    "Kerberos (your domain sign-in).",
    "user name": "Your account on the server.",
    "password": "Saved for this drive only, readable by the system (root) and nobody else.",
    "domain": "Windows domain or workgroup, if the server needs one. Usually empty.",
    "smb version": "Which SMB protocol to use. Automatic picks the best the server offers; "
                   "set it only for old NAS boxes.",
    "encrypt traffic (needs smb 3)": "Encrypts everything sent to and from the share. A "
                                     "little slower; needs SMB 3.",
    "nfs version": "Which NFS version to use. Automatic tries the newest first.",
    "reconnect at startup": "Connect this drive again every time the computer starts.",
    "disconnect when idle": "Disconnect after this many minutes without use (0 = never). It "
                            "connects again when a program opens it.",
    "read-only": "Files on the drive can be opened but not changed, added or deleted.",
    "show in the file manager sidebar": "Also list this drive in other file managers' "
                                        "sidebars (Files, Dolphin…).",
    "extra options": "Extra mount options passed to the system as they are, separated by "
                     "commas. For experts; leave empty normally.",
    "server": "The computer that shares the files: a name like nas.local or an address like "
              "192.168.1.10.",
    "share": "The shared folder's name on the server.",
    "name": "The name shown for this drive in Caracal.",
    "mount point": "The folder on this computer where the drive's files appear.",
    "folder": "The folder on this computer where the drive's files appear.",
    "local folder": "The folder on this computer where the files appear.",
    # --- Cloud / SFTP / FTP / WebDAV location
    "type": "What kind of server this is: a cloud drive (Nextcloud, FileRun…), SFTP, FTP, "
            "FTPS or WebDAV.",
    "server type": "Which cloud product the server runs. Detect asks the server.",
    "port": "The network port. Leave the default unless the server uses another one.",
    "path": "The folder on the server to show. Empty or / for everything.",
    "url": "The full WebDAV address, e.g. https://example.com/remote.php/dav/files/me/.",
    "key file": "The SSH private key to sign in with. Empty uses your default key or SSH "
                "agent.",
    "connect only on": "Only connect on these networks (e.g. home Wi-Fi); disconnect when "
                       "you leave them. Empty: any network.",
    "wake this server": "The server's network card address (MAC), to wake it with "
                        "Wake-on-LAN before connecting.",
    "cache": "How much of this computer's disk files on demand may use, and how long unused "
             "files stay.",
    "reconnect when i sign in": "Connect this location again every time you sign in.",
    "show in other file managers' sidebar (dolphin, files, …)":
        "Also list this location in other file managers' sidebars.",
    # --- Preferences: general and others
    "show file name extensions": "Show the end of file names like .pdf and .jpg.",
    "show hidden files and folders": "Show hidden files and folders (names starting with a dot).",
    "ask before moving items to the trash": "Confirm before Delete moves files to the Trash.",
    "show item counts in group headers": "When a folder is grouped (by type, date…), each "
                                         "group's header says how many items it has.",
    "make it the default file manager (open folders and “show in folder” with it)":
        "Folders opened from other apps (Downloads, Show in folder…) open in Caracal. Off "
        "puts your previous file manager back.",
    "check for updates automatically":
        "Looks for a new Caracal on GitHub (every hour by default, and after sleep). A red "
        "dot on the version number means one is ready; click it to update.",
    "ask before removing a drive": "Confirm before a drive is removed from Caracal (the share "
                                   "itself is never touched).",
    "accent color": "The highlight colour for selections and buttons. Empty uses your "
                    "desktop's.",
    "sync file": "A settings file kept in a synced folder (e.g. on a cloud drive) to keep "
                 "several computers' settings the same.",
    # backup and sync: what goes in a settings export / import
    "preferences (all the options in this window)": "Include all of these preferences.",
    "pinned folders, quick access and toolbar": "Include pinned folders, the Quick access "
                                                "list and toolbar buttons.",
    "folder views, columns and layout": "Include each folder's view, sort order, columns and "
                                        "window layout.",
    "saved searches": "Include searches you saved.",
    "tag colours and tag names": "Include your tags and their colours.",
    # map network drive / locations
    "protocol": "SMB for Windows shares and most NAS boxes; NFS for Linux/Unix servers (often "
                "faster on Linux).",
    "address": "The server's web address, e.g. https://cloud.example.com.",
    "app password": "A password made for this app in the server's security settings, not "
                    "your normal sign-in password. Sign in with browser makes one for you.",
    "ssh key": "Sign in with an SSH key file instead of a password. Empty uses your default "
               "key or SSH agent.",
    # --- backups
    "back up": "The folder to back up.",
    "to": "Where the backup goes: a network drive, USB disk or another folder.",
    "keep": "Snapshots: a dated, browsable copy each run (unchanged files take no extra "
            "space). Mirror: one copy kept identical to the folder.",
    "how many": "How many snapshots to keep. The oldest are removed after a new one is made.",
    "when": "How often the backup runs while Caracal is in the tray.",
    "day": "The day of the week for weekly backups.",
    "time": "The time of day the backup runs.",
    "run on schedule": "Run this backup automatically. Off: only when you click Run now.",
    # --- Convert to
    "format": "The kind of file to make.",
    "quality": "Higher keeps more detail and makes bigger files.",
    "next to each original": "Where the new files go. Empty: in the same folder as each "
                             "original.",
    "pictures": "Make pictures smaller: the longest side in pixels, or keep the size.",
    "leave out location, camera and other hidden details":
        "Removes GPS position, camera model and similar details from the new files. Good "
        "for sharing.",
    "even out the volume (music and sound)": "Makes quiet and loud files play at a similar "
                                             "loudness.",
    "keep the originals": "The originals stay where they are.",
    "move the originals to the trash once each new file checks out":
        "After each new file is opened and checked against its original, the original goes "
        "to the Trash (you can restore it).",
    "delete the originals for good once each new file checks out":
        "Same check, but the originals are deleted for good. They can't be restored.",
    "thorough check before removing: open every frame of the new file":
        "Decodes every pixel or frame of the new file before the original is removed. "
        "Slower, but catches damaged output.",
    "give the new files the originals' dates": "The new files get the originals' "
                                               "modification dates, so they sort the same.",
    "jpeg → jpeg xl: repack without any loss (can be turned back into the exact jpeg)":
        "JPEG XL can store a JPEG about 20% smaller with no change at all; the exact JPEG "
        "can be recreated later.",
    "page size for pictures": "The page size pictures are placed on in the PDF. Picture "
                              "size keeps each page the size of its picture.",
    # --- cloud drives
    "again": "Type the password again to make sure there's no typo.",
    "i've stored this password somewhere safe. without it the files can't be opened — not "
    "even by the server's owner.": "Without this password the private folder can't be "
                                   "opened by anyone. Caracal can't recover it.",
    "expires on": "The link stops working after this date.",
    "allow changes (upload, edit, delete)": "People with the link can also add, change and "
                                            "delete files. Off: they can only view and "
                                            "download.",
}

# text boxes with no label: their placeholder text says what goes in them
PLACEHOLDER_TIPS = {
    "search settings (e.g. thumbnails, tray, copy, tags)": "Type to find a setting on any "
                                                           "page.",
    "find": "Text to look for. Enter finds the next one, Shift+Enter the previous.",
    "replace with": "Text to put in place of what's found.",
    "next to each original": "Where the new files go. Empty: in the same folder as each "
                             "original.",
    "the link appears here and is copied": "The share link. It's already copied; paste it "
                                           "anywhere.",
}


def form_label(w):
    """The text of the label next to w in a form layout, or ''."""
    win = w.window()
    for form in win.findChildren(QFormLayout):
        lab = form.labelForField(w)
        if lab is None and w.parentWidget() is not None:
            lab = form.labelForField(w.parentWidget())       # field wrapped in a row widget
            if lab is not None and len(w.parentWidget().findChildren(type(w))) != 1:
                lab = None
        if isinstance(lab, QLabel):
            return lab.text()
    return ""


def label_of(w):
    if isinstance(w, (QCheckBox, QRadioButton)) and w.text().strip():
        return w.text()
    return form_label(w)


def tip_for(w):
    t = TIPS.get(norm(label_of(w)))
    if t:
        return t
    if isinstance(w, QLineEdit) and w.placeholderText():
        return PLACEHOLDER_TIPS.get(norm(w.placeholderText()), "")
    return ""


def apply(w):
    """Give w (a control) its explanation if it has no tooltip of its own."""
    if isinstance(w, QLineEdit):
        clear = w.findChild(QAction, "_q_qlineeditclearaction")
        if clear is not None and not clear.toolTip().strip("& "):
            clear.setToolTip("Clear")
        if isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)):
            return
    if not isinstance(w, CONTROLS) or (w.toolTip() or "").strip():
        return
    t = tip_for(w)
    if t:
        w.setToolTip(t)


class _Filter(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and isinstance(obj, CONTROLS):
            try:
                apply(obj)
            except RuntimeError:
                pass
        return False


_filter = None


def install(app):
    global _filter
    if _filter is None:
        _filter = _Filter(app)
        app.installEventFilter(_filter)
    return _filter


def missing(root):
    """Controls under root (shown or not) that have no tooltip even after apply(): for
    tests and audits. [(class name, label or placeholder)]"""
    out = []
    for w in root.findChildren(QWidget):
        if not isinstance(w, CONTROLS):
            continue
        if isinstance(w, QLineEdit) and isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)):
            continue
        apply(w)
        if not (w.toolTip() or "").strip():
            out.append((type(w).__name__, label_of(w) or (w.placeholderText()
                                                          if isinstance(w, QLineEdit) else "")))
    return out

