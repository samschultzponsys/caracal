# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Compare the folders on the two sides of a split view: what's only on one side, which
side has the newer copy, and which files differ in size. One level (the folders shown);
sub-folders count as present or missing. Qt-free."""

import os

MTIME_SLACK = 2.0           # FAT and some SMB servers round times to 2 s


def _listing(folder, show_hidden=False):
    out = {}
    with os.scandir(folder) as it:
        for e in it:
            if not show_hidden and e.name.startswith("."):
                continue
            try:
                st = e.stat(follow_symlinks=False)
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            out[e.name] = (is_dir, st.st_size, st.st_mtime)
    return out


def compare(left, right, show_hidden=False):
    """{"only_left", "only_right", "newer_left", "newer_right", "differ", "same"}: lists of
    names. Raises OSError when a side can't be read."""
    a, b = _listing(left, show_hidden), _listing(right, show_hidden)
    res = {k: [] for k in ("only_left", "only_right", "newer_left", "newer_right", "differ",
                           "same")}
    for name in sorted(set(a) | set(b), key=str.lower):
        if name not in b:
            res["only_left"].append(name)
        elif name not in a:
            res["only_right"].append(name)
        else:
            (da, sa, ma), (db, sb, mb) = a[name], b[name]
            if da or db:
                res["same" if da == db else "differ"].append(name)
            elif ma > mb + MTIME_SLACK:
                res["newer_left"].append(name)
            elif mb > ma + MTIME_SLACK:
                res["newer_right"].append(name)
            elif sa != sb:
                res["differ"].append(name)
            else:
                res["same"].append(name)
    return res


def marks(res, side):
    """{name: kind} for one side ("left"/"right"): "only", "newer", "older", "differ"."""
    other = "right" if side == "left" else "left"
    out = {}
    for n in res["only_" + side]:
        out[n] = "only"
    for n in res["newer_" + side]:
        out[n] = "newer"
    for n in res["newer_" + other]:
        out[n] = "older"
    for n in res["differ"]:
        out[n] = "differ"
    return out
