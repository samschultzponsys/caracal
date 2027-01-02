# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Every feature that can be switched off, in one list. Preferences → Features builds its
switches from FEATURES, and the code asks on("key") before doing the thing. Nearly all are on
by default (the few that cost time, like checking copies, are off); turning one off restores plain behaviour (e.g. F2 on several files renames only
the first one in place, Space just types a space)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    key: str            # QSettings key
    section: str
    title: str
    help: str = ""
    default: bool = True
    windows_default: object = None     # a different default on Windows (None: same)


SECTIONS = ("Navigation pane", "Address bar and search", "Files and folders", "Views and previews",
            "Copying and moving", "Tools", "Split view", "Tags", "Windows and sessions", "Mouse and keyboard",
            "Open/Save dialog", "Notepad", "Network drives", "Cloud drives", "Safety and updates")

FEATURES = (
    # navigation pane
    Feature("explorer/nav_follow", "Navigation pane", "Expand to the folder I'm in",
            "The left pane opens its tree down to the current folder."),
    Feature("explorer/nav_collapse", "Navigation pane", "Fold the branches I've left",
            "Keeps the tree short by collapsing folders you navigated away from."),
    Feature("explorer/nav_scroll", "Navigation pane", "Scroll to the folder I'm in",
            "The pane scrolls to show the open folder. Off: it only scrolls when you scroll "
            "it (or use the arrow keys), and never slides sideways.", default=False),
    Feature("features/pin_drop", "Navigation pane", "Drop a folder on Quick access to pin it",
            "Drag a folder onto Quick access in the left pane to pin it there. Off: pin with "
            "right-click → Pin to Quick access only."),
    Feature("features/pin_reorder", "Navigation pane", "Drag pinned folders to reorder them",
            "Drag pinned folders up and down in Quick access to change their order."),
    Feature("features/pin_expand", "Navigation pane", "Pinned folders expand like other folders",
            "Pinned folders get an arrow so you can open their subfolders right in the left pane."),
    Feature("features/frequent", "Navigation pane", "Frequent folders in Quick access / Home",
            "Remembers which folders you open most."),
    Feature("features/show_recent", "Navigation pane", "“Recent files” in Quick access",
            "Shows a Recent files entry in Quick access with the files you opened lately."),
    Feature("features/saved_search_nav", "Navigation pane", "Saved searches in Quick access",
            "Searches you saved appear under Quick access; click one to run it again."),
    Feature("features/status_dots", "Navigation pane", "Connection dots on network drives",
            "Green, amber or red dot for connected, slow and not responding."),
    # address bar and search
    Feature("features/crumb_drive_names", "Address bar and search", "Name drives in the address bar",
            "“This PC › My NAS › …” instead of the folder the drive is mounted on."),
    Feature("features/saved_searches", "Address bar and search", "Save searches (pin icon in the search box)",
            "A pin icon in the search box saves the current search so you can run it again later."),
    Feature("features/search_filters", "Address bar and search", "Search filters (size:, date:, type:, tag:…)",
            "Off: everything typed is matched against names."),
    Feature("features/index_listing", "Address bar and search",
            "Open indexed network folders instantly from the index",
            "Shows the index's copy while the live listing loads."),
    # files and folders
    Feature("features/notepad_own_taskbar", "Notepad", "Notepad gets its own taskbar button",
            "Notepad windows show up on the taskbar (and in Alt+Tab grouping) as Caracal "
            "Notepad, apart from Caracal's Explorer windows. Off: they're grouped with Caracal. "
            "Applies to Notepad windows opened after the change."),
    Feature("features/ribbon_color", "Views and previews", "Colourful command icons",
            "The ribbon and toolbar buttons get a colour per kind of command: Copy and Paste "
            "blue, Delete red, Rename amber, New green, views teal. Off: plain icons in the "
            "text colour. Not used with High contrast."),
    Feature("features/scroll_top", "Views and previews", "Jump-to-top button on scrolled lists",
            "Once the navigation pane or the file list is scrolled down, a wide bar with an "
            "up arrow across its top takes you back to the top."),
    Feature("features/show_new", "Views and previews",
            "Highlight settings and commands I haven't looked at yet",
            "Preferences rows you've never had on screen are tinted, and ribbon and toolbar "
            "buttons you've never hovered or clicked get a small dot (menu items are bold) until "
            "you do. Preferences → Mark all as seen clears them."),
    Feature("features/rename_keep_ext", "Files and folders",
            "Renaming selects the name but not the extension",
            "F2 highlights the name up to the extension, so typing keeps “.jpg”. The extension "
            "is still in the box: click or press End to change it. Off: the old behaviour (with "
            "extensions hidden, the extension can't be changed)."),
    Feature("features/batch_rename", "Files and folders", "Rename many files at once (F2 on a selection)",
            "Select several files and press F2 to rename them together: numbering, find and "
            "replace, dates and more."),
    Feature("features/quick_look", "Files and folders", "Quick look with Space",
            "Press Space on a file to preview it without opening an app. Space again closes the "
            "preview."),
    Feature("explorer/recent_track", "Files and folders", "Remember files I open (Recent files)",
            "Keep a list of files you open from Caracal, shown in Recent files. Off: nothing is "
            "recorded."),
    Feature("features/archive_menu", "Files and folders", "Extract all / Compress to ZIP in the right-click menu",
            "Adds Extract all and Compress to ZIP to the right-click menu for archives and "
            "selections."),
    Feature("features/header_filters", "Files and folders", "Filter buttons (▾) on column headers",
            "A small ▾ on each column header in Details view filters the list by that column "
            "(type, date, size…)."),
    Feature("features/convert_menu", "Files and folders",
            "Convert pictures, music, videos, PDFs, documents and e-books (right-click → Convert to)",
            "HEIC, JPEG XL, WebP, AVIF, MP3, Opus, MP4, WebM, PDF pages, Word/Excel/PowerPoint, "
            "EPUB/Kindle and more, plus Combine into one PDF, using the converters installed on your system. Includes “Convert and remove original”, which only "
            "removes the original once the new file has been checked."),
    Feature("features/convert_install", "Files and folders",
            "Offer to install a missing converter when a conversion needs one",
            "E.g. FFmpeg for videos or Pandoc for documents: Convert to shows “install … first”, "
            "and Caracal installs it with dnf/apt (asks for your password) or winget on Windows. "
            "Off: those conversions are just greyed out."),
    # views and previews
    Feature("features/thumbnails", "Views and previews", "Picture thumbnails",
            "Off: plain file icons in the icon views."),
    Feature("explorer/pdf_thumbs", "Views and previews", "PDF first page as thumbnail and preview",
            "PDFs show their first page as the thumbnail and in the preview pane. Off: PDFs show "
            "a plain icon."),
    Feature("explorer/fit_name", "Views and previews", "Name column fills the width (Details)",
            "In Details view the Name column grows to use the spare width, so long names aren't "
            "cut off."),
    Feature("features/meta_columns", "Views and previews", "Picture, music and document columns",
            "Reads details such as Dimensions, Length and Authors in the background."),
    Feature("features/thumbs_more", "Views and previews", "Thumbnails for photos from cameras, HEIC and 3D models",
            "Camera RAW (the preview inside the file), HEIC/AVIF, STL and OBJ models, plus anything "
            "your system has a thumbnailer for."),
    Feature("features/ql_rich", "Views and previews", "Quick look shows Markdown formatted and code in colour",
            "Quick look shows Markdown as formatted text and source code with colours, instead of"
            " plain text."),
    Feature("features/ql_audio", "Views and previews", "Quick look plays music and other audio",
            "Quick look plays music and other audio files, with a play/pause button."),
    Feature("features/archive_folders", "Files and folders", "Open ZIP and other archives like folders",
            "Double-click shows what's inside (a read-only copy); right-click → Extract all… still "
            "unpacks it next to the archive.", default=True),
    Feature("features/press_fx", "Views and previews", "Clicks you can see (buttons press in)",
            "Buttons and items visibly press in when clicked, so you can see the click "
            "registered."),
    Feature("explorer/busy_cursor", "Views and previews", "Busy cursor while something loads",
            "The mouse pointer shows a busy cursor while a folder or action is still loading."),
    Feature("explorer/show_load_times", "Views and previews", "Show how long network folders take to open",
            "The status bar says how long a network folder took to list, to help spot slow "
            "drives."),
    # copying and moving
    Feature("explorer/resume_copies", "Copying and moving", "Carry on after a network drop",
            "A copy that loses the share waits for it to come back (up to the time set on the "
            "Explorer page) and continues where it stopped."),
    Feature("explorer/transfer_queue", "Copying and moving", "One window for all copies",
            "Off: each copy gets its own progress window."),
    Feature("explorer/rich_conflicts", "Copying and moving", "Side-by-side “Replace or Skip” dialog",
            "Previews, sizes and dates of both files, plus Replace if newer and Skip all."),
    Feature("features/undo", "Copying and moving", "Undo with Ctrl+Z",
            "Ctrl+Z undoes the last rename, move, copy or delete (deleted items come back from "
            "the Trash)."),
    Feature("features/print", "Files and folders", "Right-click → Print",
            "Windows: prints with the file's own app, like File Explorer. Linux: PDFs, text and "
            "pictures go to the printer through CUPS; office documents through LibreOffice."),
    Feature("features/video_rotate", "Files and folders", "Rotate videos (right-click → Video)",
            "Lossless and quick: only the video's rotation is changed, nothing is re-encoded. "
            "Needs ffmpeg (Caracal offers to install it)."),
    Feature("features/picture_actions", "Files and folders", "Picture actions (rotate, smaller copy, save as)",
            "Right-click pictures → Picture. JPEG photos keep their date taken, camera and GPS details."),
    Feature("features/direct_share", "Files and folders",
            "Share straight from this computer (right-click → Share link…)",
            "Makes a link that downloads the file from this computer once, in any browser on the "
            "same network or VPN. Nothing is installed on the other side. This computer only "
            "listens while something is shared."),
    Feature("features/smb_share", "Files and folders", "Give access to… (share a folder on the network)",
            "Right-click a folder you own → Give access to…: asks which computers will open it "
            "and shares it over NFS (Linux), SMB (Windows, Macs, phones) or both. Installs "
            "Samba or the NFS server when first used."),
    Feature("features/backups", "Copying and moving", "Scheduled backups (File → Backups…)",
            "Nothing is backed up until you add a backup. Right-click a folder → Back up this "
            "folder… is the quickest way."),
    Feature("features/file_history", "Copying and moving", "File history (undo any recent change)",
            "Keeps a list of copies, moves, deletes and renames from every Explorer window, also "
            "after a restart, in ~/.local/state/caracal/history.json."),
    Feature("features/speed_limit", "Copying and moving", "Speed limit for copies",
            "Uses the limit set on the Copying page, so big copies leave room for everything else."),
    Feature("features/schedule_copies", "Copying and moving", "Start a copy later (Later… button)",
            "Copy and move windows get a Later… button to start the job at a time you choose "
            "(e.g. overnight)."),
    Feature("features/verify_copies", "Copying and moving", "Check every copied file arrived intact",
            "Reads each copy back and compares a checksum with the original; a copy that doesn't "
            "match is removed and reported. Safer on flaky networks, but copies take longer.",
            default=False),
    # tools
    Feature("features/photo_date_rename", "Tools", "Rename photos by the date they were taken",
            "Adds a Photo date tab to Rename (select several files → F2), and {taken} / {time} "
            "to numbered names."),
    Feature("features/desktop_look", "Tools", "Save and apply the desktop look",
            "Preferences → Backup and sync: save this computer's theme, icons, title bars, "
            "start button and wallpaper, and apply them on another computer."),
    Feature("features/command_search", "Tools", "Command search (Ctrl+Shift+P)",
            "Type a few letters to run any command, open a folder, drive, tag or setting."),
    Feature("features/duplicate_finder", "Tools", "Find duplicate files",
            "Finds copies and lookalikes of pictures, videos, music and any other file: right-click "
            "a folder → Find duplicate files…, or the button in the toolbar."),
    Feature("features/space_map", "Tools", "Space map",
            "Right-click a folder → Space map…: a coloured map of what takes up room."),
    # split view
    Feature("features/split_view", "Split view", "Split view (Ctrl+Shift+S)",
            "Shows two folders side by side in one window (Ctrl+Shift+S), handy for copying "
            "between them."),
    Feature("explorer/split_tabs", "Split view", "Tabs on the right-hand side",
            "In split view, the right-hand side gets its own row of tabs."),
    Feature("features/compare", "Split view", "Compare the two sides",
            "In split view, compare the two folders: files missing on one side or different are "
            "highlighted."),
    # tags
    Feature("explorer/tags", "Tags", "Tags (right-click → Tags, Tags column, tag: search)",
            "Give files coloured tags (right-click → Tags), show a Tags column and search with "
            "tag:name."),
    Feature("explorer/tag_tint", "Tags", "Tint items with their tag's colour",
            "Files with a tag get a light tint of that tag's colour in the file list."),
    Feature("features/tags_nav", "Tags", "Tags section in the navigation pane",
            "Lists every tag in use; click one to see what carries it. Also in the Open/Save dialog."),
    # windows and sessions
    Feature("features/tab_drag", "Windows and sessions", "Drag tabs to another window or out on their own",
            "Drag a tab to another Caracal window, or drop it outside to give it a window of its "
            "own."),
    Feature("features/tabs_middle_click", "Windows and sessions", "Middle-click opens a folder in a new tab",
            "Middle-click (wheel click) a folder to open it in a new tab, like a web browser."),
    Feature("features/session_restore", "Windows and sessions", "Reopen my Explorer windows",
            "When to reopen them is chosen on the Explorer page."),
    # mouse and keyboard
    Feature("features/mouse_back_forward", "Mouse and keyboard", "Mouse back/forward buttons",
            "The back and forward buttons on the side of your mouse go back and forward in "
            "Explorer."),
    Feature("features/ctrl_wheel_zoom", "Mouse and keyboard", "Ctrl + mouse wheel changes the icon size",
            "Hold Ctrl and turn the mouse wheel to make icons bigger or smaller. How many rows "
            "stay in view is set in Views and previews → Icon views."),
    Feature("features/type_ahead", "Mouse and keyboard", "Type a name to jump to it",
            "Start typing a name in a folder to jump to the first item that matches."),
    Feature("features/custom_shortcuts", "Mouse and keyboard", "Use my keyboard shortcuts",
            "The keys set on the Keyboard shortcuts page. Off: Caracal's standard keys."),
    # open/save dialog
    Feature("features/dialog_preview_on", "Open/Save dialog", "Preview pane",
            "Open and Save dialogs show a preview pane for the selected file."),
    Feature("features/dialog_drag_out", "Open/Save dialog", "Drag files out of the dialog",
            "Drag files from an Open/Save dialog into another app or folder."),
    Feature("features/dialog_enter_opens", "Open/Save dialog", "Enter opens a folder (instead of choosing it)",
            "In Open/Save dialogs, Enter on a folder opens it instead of choosing it."),
    Feature("features/dialog_quick_look", "Open/Save dialog", "Quick look with Space",
            "Press Space in an Open/Save dialog to preview the selected file."),
    Feature("features/dialog_recent", "Open/Save dialog", "Recent files in the dialog",
            "Open/Save dialogs list Recent files in their left pane."),
    # notepad
    Feature("editor/open_text", "Notepad", "Open text files in Caracal Notepad",
            "Enter or double-click on a text, JSON, YAML, config or log file in Explorer opens "
            "it in Caracal Notepad. Off: your desktop's default app. (To use Notepad outside "
            "Caracal too: Notepad → Tools → Make Caracal Notepad the default.) On Windows it's "
            "off by default, so files open in the app Windows is set to use.",
            windows_default=False),
    Feature("features/notepad_edit", "Notepad", "“Edit in Notepad” in the right-click menu",
            "Adds Edit in Notepad to the right-click menu for text files."),
    Feature("editor/tabs", "Notepad", "Tabs (open files as tabs in one window)",
            "Off: every file gets its own window, like Windows Notepad.", default=False),
    Feature("editor/color", "Notepad", "Colour code JSON, YAML and other code",
            "Notepad colours JSON, YAML, scripts and other code so it's easier to read."),
    Feature("editor/check", "Notepad", "Point out mistakes as I type and offer fixes",
            "JSON, YAML, XML, TOML and Python: mistakes are underlined, with a bar that says "
            "what's wrong and a Fix button."),
    Feature("editor/wrap", "Notepad", "Word wrap",
            "Long lines wrap onto the next line instead of scrolling sideways."),
    Feature("editor/statusbar", "Notepad", "Status bar (line, column, line endings, encoding)",
            "Shows Notepad's status bar: line and column, line endings, encoding and the version."),
    # network drives
    Feature("features/nfs_tip", "Network drives", "Tip when a faster NFS connection is available",
            "When an SMB drive's server also offers NFS (often faster on Linux), Caracal mentions"
            " it once."),
    Feature("features/mount_warnings", "Network drives", "Warn me when a network mount gets stuck",
            "Warns when a network drive stops answering, since a stuck mount can freeze apps that"
            " touch it."),
    Feature("features/offline_copies", "Network drives", "Offline copies of network folders",
            "Right-click a folder on a network drive → Keep a copy on this computer: synced both "
            "ways whenever the drive is reachable."),
    Feature("features/route_label", "Network drives", "Show how each drive is reached (LAN / VPN / WAN)",
            "Next to each drive in the navigation pane and on This PC: which network the server "
            "is reached through right now, from the network interface it uses."),
    Feature("features/offline_sync_on_connect", "Network drives", "Sync offline copies when their drive connects",
            "Instead of waiting for the next timed sync."),
    Feature("features/offline_nav", "Network drives", "Offline copies in the navigation pane",
            "An Offline section listing every offline copy, with when it last synced."),
    Feature("features/drive_health", "Network drives", "Keep a health history for each drive",
            "Drops, reconnects and how fast each drive answers (right-click → Drive health…)."),
    Feature("features/duplicate_check", "Network drives", "Tell me when a drive is mounted twice",
            "E.g. an old rclone service and Caracal both mounting the same cloud drive."),
    Feature("features/tidy_check", "Network drives", "Point out drives in stray folders and leftover mount folders",
            "E.g. a drive still at ~/SpazcatDrive2 after a merge, or an empty ~/SpazcatDrive "
            "left behind. Offers to move the drive or remove the empty folder; folders with "
            "files in them are never deleted."),
    Feature("features/wake_on_lan", "Network drives", "Wake-on-LAN before connecting",
            "For drives with “Wake this server” filled in: Caracal wakes the NAS and waits for "
            "it before connecting."),
    Feature("features/network_aware", "Network drives", "Connect drives only on their networks",
            "Drives with “Connect only on these networks” set connect and disconnect as you "
            "move between networks (your own drives), or ask first (system drives)."),
    # cloud drives (rclone files-on-demand locations; server features need Nextcloud/FileRun)
    Feature("features/sync_status", "Cloud drives", "Sync status on files",
            "Files that are only on the server show a faded icon (with a small cloud on larger icons); files waiting to upload get an amber arrow. Files on this device look normal."),
    Feature("features/uploads_list", "Cloud drives", "Uploads list (right-click a cloud drive → Uploads…)",
            "Right-click a cloud drive → Uploads… lists files still waiting to upload, and why if"
            " one keeps failing."),
    Feature("features/upload_problems", "Cloud drives", "Warn about uploads that keep failing",
            "Every few minutes Caracal reads each cloud drive's log. A file that has failed to "
            "upload 3 times gets a notice. When the server can't confirm uploads with a "
            "checksum (FileRun does this), checksums are turned off for that drive so files "
            "stop being sent again and again."),
    Feature("features/free_up_folder", "Cloud drives", "Free up space on one folder or file",
            "Right-click → Free up space removes this device's copy; it stays on the server."),
    Feature("features/share_links", "Cloud drives", "Share links (right-click → Share link…)",
            "Nextcloud and FileRun: makes a public link and copies it, or shows the one there is. "
            "Files from anywhere else on this computer are copied to the drive first."),
    Feature("features/server_versions", "Cloud drives", "Previous versions and the server's recycle bin",
            "Nextcloud and FileRun: restore an earlier version of a file or something deleted on "
            "another device."),
    Feature("features/server_thumbs", "Cloud drives", "Thumbnails from the server",
            "Nextcloud and FileRun: pictures that aren't on this device show the server's preview "
            "instead of downloading the whole file."),
    Feature("features/server_search", "Cloud drives", "Search the whole server",
            "Nextcloud and FileRun: searching in a cloud drive also asks the server, so files in "
            "folders you haven't opened are found too."),
    Feature("features/private_folder", "Cloud drives", "Private (encrypted) folders",
            "Right-click a cloud drive → Add a private folder…: files are encrypted on this "
            "computer before they upload (rclone crypt)."),
    Feature("features/offline_size_check", "Cloud drives", "Check there's room before keeping a folder offline",
            "Before keeping a folder offline, Caracal checks it fits on this computer and warns "
            "if it's tight."),
    Feature("features/metered_pause", "Cloud drives", "Pause uploads on metered connections",
            "On a phone hotspot or mobile data, cloud drives hold back uploads (downloads keep "
            "working). A notice offers Resume anyway."),
    # safety and updates (stay on in safe mode)
    Feature("features/low_space", "Safety and updates", "Low-space warnings",
            "This computer, connected network drives and cloud drive quotas; the level is on "
            "the General page. At most once a day per place."),
    Feature("features/whats_new", "Safety and updates", "Show What's new after an update",
            "Lists new features, which are on or off, and what needs setting up. Also in Help."),
    Feature("features/support_info", "Safety and updates", "Help → Copy support info",
            "Copies versions, desktop, drives (no passwords or addresses) and recent errors, "
            "ready to paste into a bug report."),
    Feature("features/stutter_log", "Safety and updates", "Record short stutters (troubleshooting)",
            "Notes every pause of the window longer than 0.4 s, with what Caracal was doing, in "
            "~/.local/state/caracal/crashes/stutters.log. Help → Copy support info includes the "
            "latest ones. Leave it off normally.", default=False),
    Feature("features/crash_reports", "Safety and updates", "Show a report window when something goes wrong",
            "Errors are always saved to ~/.local/state/caracal/crashes; this also shows them, at most "
            "once per run, with Copy and Report buttons."),
    Feature("features/safe_start", "Safety and updates", "Offer safe mode after a start that failed",
            "Safe mode starts Caracal with every optional feature off for that run (nothing is saved)."),
    Feature("features/rollback", "Safety and updates", "Keep the previous version to go back to",
            "Updating keeps the version you had; if a new version fails to start twice Caracal offers "
            "to go back. Also in Help → Go back to the previous version."),
)

BY_KEY = {f.key: f for f in FEATURES}
_settings = None


def _store():
    global _settings
    if _settings is None:
        from PySide6.QtCore import QSettings
        _settings = QSettings("caracal", "caracal")
    return _settings


SAFETY = ("features/crash_reports", "features/safe_start", "features/rollback",
          "features/support_info")


def on(key, settings=None):
    """Is the feature on? Unknown keys count as on. In safe mode every feature is off."""
    from caracal import crashlog
    if crashlog.SAFE and key in BY_KEY and not key.startswith(SAFETY):
        return False
    f = BY_KEY.get(key)
    default = f.default if f else True
    if f is not None and f.windows_default is not None:
        from caracal import compat
        if compat.WINDOWS:
            default = f.windows_default
    v = (settings if settings is not None else _store()).value(key, default)
    if isinstance(v, bool):
        return v
    return str(v).lower() in ("true", "1")


def set_on(key, value, settings=None):
    (settings if settings is not None else _store()).setValue(key, bool(value))


def use(settings):
    """Read from this QSettings object from now on (tests point it at a temporary file)."""
    global _settings
    _settings = settings
