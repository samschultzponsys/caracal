# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Colours for Notepad. JSON and YAML get their own highlighters (names, values, anchors,
document markers); everything else reuses quick look's light colouring (explorer.codeview)."""

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from caracal.explorer import codeview

# language id -> extension codeview knows
_CODEVIEW = {"jsonc": "json", "xml": "xml", "html": "html", "toml": "toml", "ini": "ini",
             "py": "py", "sh": "sh", "js": "js", "ts": "ts", "css": "css", "sql": "sql",
             "c": "c", "java": "java", "go": "go", "rs": "rs", "dockerfile": "dockerfile"}


def palette(dark):
    return ({"key": "#82aaff", "str": "#c3e88d", "num": "#f78c6c", "kw": "#c792ea",
             "com": "#7f8c98", "punct": "#89ddff", "anchor": "#ffcb6b", "doc": "#ff5370",
             "head": "#82aaff"} if dark else
            {"key": "#1d4ed8", "str": "#2f7d32", "num": "#b45309", "kw": "#7a3e9d",
             "com": "#8a8f98", "punct": "#0e7490", "anchor": "#a16207", "doc": "#b91c1c",
             "head": "#1d4ed8"})


def _fmt(color, bold=False, italic=False):
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    f.setFontItalic(italic)
    return f


class _RuleHighlighter(QSyntaxHighlighter):
    """Regex rules applied in order (later rules paint over earlier ones)."""

    rules = ()

    def highlightBlock(self, text):
        for rx, fmt, group in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(group), m.capturedLength(group), fmt)


class JsonHighlighter(_RuleHighlighter):
    def __init__(self, document, dark=False, comments=True):
        super().__init__(document)
        p = palette(dark)
        r = QRegularExpression
        self.rules = [
            (r(r"[{}\[\],:]"), _fmt(p["punct"]), 0),
            (r(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), _fmt(p["num"]), 0),
            (r(r"\b(?:true|false|null)\b"), _fmt(p["kw"], bold=True), 0),
            (r(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"), _fmt(p["str"]), 0),
            (r(r"(\"(?:\\.|[^\"\\])*\"|[A-Za-z_$][\w$]*)\s*:"), _fmt(p["key"], bold=True), 1),
            (r(r"(?<![\w\"'])//.*$|^\s*#.*$"), _fmt(p["com"], italic=True), 0),
        ]


class YamlHighlighter(_RuleHighlighter):
    def __init__(self, document, dark=False):
        super().__init__(document)
        p = palette(dark)
        r = QRegularExpression
        self.rules = [
            (r(r"^\s*(?:-\s+)*\K-(?=\s|$)|^\s*\K-(?=\s)"), _fmt(p["punct"], bold=True), 0),
            (r(r"(?<=[:\-\[,]\s)\s*\K(?:-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|0x[0-9a-fA-F]+)\s*$"),
             _fmt(p["num"]), 0),
            (r(r"(?<=[:\-\[,]\s)\s*\K(?:true|false|yes|no|on|off|null|True|False|Yes|No|On|Off|"
               r"Null|NULL|TRUE|FALSE|~)\s*$"), _fmt(p["kw"], bold=True), 0),
            (r(r"[&*][\w.-]+|![\w!/.:-]*"), _fmt(p["anchor"]), 0),
            (r(r"\"(?:\\.|[^\"\\])*\"|'(?:''|[^'])*'"), _fmt(p["str"]), 0),
            (r(r"^\s*(?:-\s+)*((?:\"[^\"]*\"|'[^']*'|[^\s#'\"\-?:,\[\]{}&*!|>][^#]*?|<<))\s*:(?=\s|$)"),
             _fmt(p["key"], bold=True), 1),
            (r(r"^(?:---|\.\.\.)(?=\s|$)|^%.*$"), _fmt(p["doc"], bold=True), 0),
            (r(r"(?:^|\s)\K#.*$"), _fmt(p["com"], italic=True), 0),
        ]


class MarkdownHighlighter(_RuleHighlighter):
    def __init__(self, document, dark=False):
        super().__init__(document)
        p = palette(dark)
        r = QRegularExpression
        self.rules = [
            (r(r"`[^`]+`"), _fmt(p["str"]), 0),
            (r(r"\*\*[^*]+\*\*|__[^_]+__"), _fmt(p["kw"], bold=True), 0),
            (r(r"\[[^\]]*\]\([^)]*\)"), _fmt(p["key"]), 0),
            (r(r"^\s*(?:[-*+]|\d+\.)\s"), _fmt(p["punct"], bold=True), 0),
            (r(r"^#{1,6}\s.*$"), _fmt(p["head"], bold=True), 0),
            (r(r"^\s*>.*$"), _fmt(p["com"], italic=True), 0),
        ]


def make(document, lang, dark=False):
    """A highlighter for lang on document, or None for plain text."""
    if lang == "json":
        return JsonHighlighter(document, dark)
    if lang == "yaml":
        return YamlHighlighter(document, dark)
    if lang == "md":
        return MarkdownHighlighter(document, dark)
    ext = _CODEVIEW.get(lang)
    if ext:
        return codeview.Highlighter(document, ext, dark)
    return None
