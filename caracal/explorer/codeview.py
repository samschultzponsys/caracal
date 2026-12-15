# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Light syntax colouring for quick look: keywords, strings, comments and numbers for the
common languages. Not a parser, just enough to make code easy to read at a glance."""

import re

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

HASH = {"py", "sh", "bash", "zsh", "rb", "pl", "r", "yaml", "yml", "toml", "conf", "cfg", "ini",
        "desktop", "service", "cmake", "dockerfile", "tf", "nix", "ps1", "mk", "makefile"}
SLASH = {"c", "h", "cpp", "cc", "hpp", "cxx", "java", "js", "jsx", "ts", "tsx", "go", "rs", "cs",
         "kt", "swift", "dart", "php", "scss", "less", "css", "gradle", "m", "json", "vue", "qml"}
DASH = {"sql", "lua", "hs"}
MARKUP = {"html", "htm", "xml", "svg", "xhtml", "ui", "qrc", "plist"}
CODE_EXTS = HASH | SLASH | DASH | MARKUP
MARKDOWN_EXTS = {"md", "markdown", "mdown", "mkd"}

KEYWORDS = (
    "and as assert async await break case catch class const continue def default defer del do "
    "elif else enum except export extends false final finally fn for foreach from func function "
    "global go if impl import in interface is lambda let loop match mod module mut namespace new "
    "nil none not null or package pass private protected pub public raise return self static "
    "struct super switch template then this throw true try type typedef typeof union unsafe use "
    "using var void volatile where while with yield None True False select insert update delete "
    "create table into values join left right inner outer on group by order limit begin end "
    "local fi esac done echo export"
).split()


def language(name):
    low = name.lower()
    if low in ("makefile", "dockerfile", "cmakelists.txt"):
        return "makefile" if low == "makefile" else low.split(".")[0]
    return low.rsplit(".", 1)[-1] if "." in low else ""


def _fmt(color, bold=False, italic=False):
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    f.setFontItalic(italic)
    return f


class Highlighter(QSyntaxHighlighter):
    def __init__(self, document, ext, dark=False):
        super().__init__(document)
        pal = ({"kw": "#c792ea", "str": "#c3e88d", "com": "#7f8c98", "num": "#f78c6c",
                "tag": "#82aaff", "attr": "#ffcb6b"} if dark else
               {"kw": "#7a3e9d", "str": "#2f7d32", "com": "#8a8f98", "num": "#b45309",
                "tag": "#1d4ed8", "attr": "#a16207"})
        self.rules = []
        self.block_comment = None
        self.comment_fmt = _fmt(pal["com"], italic=True)
        if ext in MARKUP:
            self.rules += [(QRegularExpression(r"</?[\w:.-]+"), _fmt(pal["tag"], bold=True)),
                           (QRegularExpression(r"\b[\w:-]+(?==)"), _fmt(pal["attr"])),
                           (QRegularExpression(r"\"[^\"]*\"|'[^']*'"), _fmt(pal["str"]))]
            self.block_comment = ("<!--", "-->")
            return
        words = "|".join(re.escape(k) for k in KEYWORDS)
        flags = QRegularExpression.CaseInsensitiveOption if ext == "sql" else \
            QRegularExpression.NoPatternOption
        self.rules.append((QRegularExpression(r"\b(?:%s)\b" % words, flags), _fmt(pal["kw"], bold=True)))
        self.rules.append((QRegularExpression(r"\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b"),
                           _fmt(pal["num"])))
        self.rules.append((QRegularExpression(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`[^`]*`"),
                           _fmt(pal["str"])))
        if ext in HASH or ext == "makefile":
            self.rules.append((QRegularExpression(r"#[^\n]*"), self.comment_fmt))
        if ext in SLASH:
            self.rules.append((QRegularExpression(r"//[^\n]*"), self.comment_fmt))
            self.block_comment = ("/*", "*/")
        if ext in DASH:
            self.rules.append((QRegularExpression(r"--[^\n]*"), self.comment_fmt))

    def highlightBlock(self, text):
        for rx, fmt in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)
        if not self.block_comment:
            return
        start_s, end_s = self.block_comment
        self.setCurrentBlockState(0)
        inside = self.previousBlockState() == 1
        i = 0
        while i <= len(text):
            if inside:
                body = i
            else:
                j = text.find(start_s, i)
                if j < 0:
                    break
                i, body = j, j + len(start_s)
            k = text.find(end_s, body)
            if k < 0:
                self.setFormat(i, len(text) - i, self.comment_fmt)
                self.setCurrentBlockState(1)
                break
            self.setFormat(i, k + len(end_s) - i, self.comment_fmt)
            i, inside = k + len(end_s), False
