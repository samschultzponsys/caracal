# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Explorer keyboard shortcuts: the defaults and the user's changes (Preferences → Keyboard
shortcuts). Stored as shortcuts/<id> = "Ctrl+X; Shift+Del" ("" turns a command's keys off).
Qt-free."""

# (id, label, default key sequences)
CATALOG = (
    ("back", "Back", ("Alt+Left", "Backspace")),
    ("forward", "Forward", ("Alt+Right",)),
    ("up", "Up one level", ("Alt+Up",)),
    ("refresh", "Refresh", ("F5", "Ctrl+R")),
    ("address", "Edit the address", ("Ctrl+L", "Alt+D", "F4")),
    ("search", "Search", ("Ctrl+F", "Ctrl+E", "F3")),
    ("new_tab", "New tab", ("Ctrl+T",)),
    ("close_tab", "Close tab", ("Ctrl+W",)),
    ("next_tab", "Next tab", ("Ctrl+Tab",)),
    ("prev_tab", "Previous tab", ("Ctrl+Shift+Tab",)),
    ("new_window", "New window", ("Ctrl+N",)),
    ("new_folder", "New folder", ("Ctrl+Shift+N",)),
    ("rename", "Rename", ("F2",)),
    ("delete", "Delete (to Trash)", ("Delete", "Ctrl+D")),
    ("delete_now", "Delete permanently", ("Shift+Delete",)),
    ("select_all", "Select all", ("Ctrl+A",)),
    ("copy", "Copy", ("Ctrl+C",)),
    ("cut", "Cut", ("Ctrl+X",)),
    ("paste", "Paste", ("Ctrl+V",)),
    ("undo", "Undo", ("Ctrl+Z",)),
    ("properties", "Properties", ("Alt+Return",)),
    ("preview", "Show or hide the preview pane", ("Alt+P",)),
    ("hidden", "Show or hide hidden files", ("Ctrl+H",)),
    ("copy_path", "Copy as path", ("Ctrl+Shift+C",)),
    ("view_xl", "Extra large icons", ("Ctrl+Shift+1",)),
    ("view_large", "Large icons", ("Ctrl+Shift+2",)),
    ("view_medium", "Medium icons", ("Ctrl+Shift+3",)),
    ("view_small", "Small icons", ("Ctrl+Shift+4",)),
    ("view_list", "List", ("Ctrl+Shift+5",)),
    ("view_details", "Details", ("Ctrl+Shift+6",)),
    ("split", "Split view on or off", ("Ctrl+Shift+S",)),
    ("other_side", "Switch to the other side (split view)", ("F6",)),
    ("command_search", "Command search", ("Ctrl+Shift+P",)),
)
LABELS = {i: label for i, label, _d in CATALOG}
DEFAULTS = {i: d for i, _l, d in CATALOG}


def _split(text):
    return tuple(k.strip() for k in str(text).split(";") if k.strip())


def keys(settings, cid, custom=True):
    """Key sequences for command cid: the user's (if custom and set) or the defaults."""
    if custom and settings is not None:
        v = settings.value("shortcuts/" + cid, None)
        if v is not None:
            return _split(v)
    return DEFAULTS.get(cid, ())


def set_keys(settings, cid, seqs):
    """Store seqs for cid; the defaults remove the stored value."""
    seqs = tuple(s for s in seqs if s)
    if seqs == DEFAULTS.get(cid):
        settings.remove("shortcuts/" + cid)
    else:
        settings.setValue("shortcuts/" + cid, "; ".join(seqs))


def conflicts(mapping):
    """{key sequence (lower case): [ids]} for keys used by more than one command."""
    seen = {}
    for cid, seqs in mapping.items():
        for s in seqs:
            seen.setdefault(s.lower(), []).append(cid)
    return {k: v for k, v in seen.items() if len(v) > 1}
