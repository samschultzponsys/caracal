# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Matching for the command search (Ctrl+Shift+P). Qt-free."""

from dataclasses import dataclass, field


@dataclass
class Command:
    title: str
    run: object                      # callable
    group: str = ""                  # "Go to", "View", …
    keys: str = ""                   # shortcut shown on the right
    words: str = ""                  # extra words that should find it
    extra: dict = field(default_factory=dict)


def score(query, text):
    """How well query matches text: 0 = no match, higher is better. Every query character
    must appear in order; word starts and runs score more, so "nf" finds "New folder"."""
    q = query.lower().strip()
    if not q:
        return 1
    t = text.lower()
    if q in t:
        return 1000 - t.index(q) + (200 if t.startswith(q) else 0) \
            + (100 if t.index(q) == 0 or t[t.index(q) - 1] in " /-_›:" else 0)
    pos, total, run = 0, 0, 0
    for ch in q:
        if ch == " ":
            continue
        i = t.find(ch, pos)
        if i < 0:
            return 0
        start = i == 0 or t[i - 1] in " /-_›:"
        run = run + 1 if i == pos else 0
        total += 10 + (15 if start else 0) + run * 5 - min(i - pos, 10)
        pos = i + 1
    return max(total, 1)


def rank(query, commands, limit=60):
    """Commands matching query, best first (ties keep their given order)."""
    scored = []
    for n, c in enumerate(commands):
        s = max(score(query, c.title), score(query, "%s %s" % (c.group, c.title)) - 5,
                score(query, c.words) // 2 if c.words else 0)
        if s:
            scored.append((-s, n, c))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [c for _s, _n, c in scored[:limit]]
