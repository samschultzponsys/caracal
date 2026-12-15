# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Saved searches in Quick access: [{"id", "name", "query", "folder"}] in QSettings
explorer/saved_searches, shared by Explorer and the Open/Save dialog. A saved search shows
in the navigation pane as location "search:<id>"; opening it runs the query in its folder
("" = everywhere that's indexed)."""

import json
import uuid

HELP = ("Search filters (combine them, e.g.  report kind:pdf modified:thismonth):\n"
        "  kind:pdf  kind:picture  kind:video  kind:music  kind:document  kind:folder\n"
        "  ext:jpg,png        size:>100MB  size:<1KB\n"
        "  modified:today  yesterday  thisweek  lastweek  thismonth  lastmonth  30d  2026-11\n"
        "  tag:red            folder:projects        content:\"exact words\" (indexed folders)\n"
        "  *.log  report_??.txt  (wildcards)")


def load(settings):
    try:
        data = json.loads(settings.value("explorer/saved_searches", "") or "[]")
    except ValueError:
        return []
    return [d for d in data if isinstance(d, dict) and d.get("id") and d.get("query")] \
        if isinstance(data, list) else []


def save(settings, items):
    settings.setValue("explorer/saved_searches", json.dumps(items))


def add(settings, name, query, folder):
    items = load(settings)
    item = {"id": uuid.uuid4().hex[:12], "name": name or query, "query": query,
            "folder": folder or ""}
    items.append(item)
    save(settings, items)
    return item


def remove(settings, sid):
    save(settings, [i for i in load(settings) if i["id"] != sid])


def rename(settings, sid, name):
    items = load(settings)
    for i in items:
        if i["id"] == sid and name:
            i["name"] = name
    save(settings, items)


def find(settings, loc):
    if not loc.startswith("search:"):
        return None
    sid = loc[len("search:"):]
    return next((i for i in load(settings) if i["id"] == sid), None)
