# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""What kind of text a file holds, what's wrong with it and how to fix it. No Qt imports.

check(lang, text) returns Problems; each fixable one carries the edits that fix it, so the
editor can apply one (undoable) or all of them. JSON gets its own forgiving parser, so it can
say *why* a file isn't JSON (trailing comma, comments, single quotes, a lone backslash…)
instead of one cryptic error, and format_json() re-indents without touching values. YAML is
checked line by line for the mistakes that break configs (tabs, indentation that doesn't line
up, "key:value", duplicate keys), then by PyYAML when it's installed."""

import json
import re
import warnings
from dataclasses import dataclass, field

# language id -> menu name. Ids are also the extension codeview colours by.
LANGUAGES = {
    "": "Plain text", "json": "JSON", "jsonc": "JSON with comments", "yaml": "YAML",
    "xml": "XML", "html": "HTML", "toml": "TOML", "ini": "INI / config", "py": "Python",
    "sh": "Shell script", "md": "Markdown", "js": "JavaScript", "ts": "TypeScript",
    "css": "CSS", "sql": "SQL", "c": "C / C++", "java": "Java", "go": "Go", "rs": "Rust",
    "dockerfile": "Dockerfile",
}
CHECKED = {"json", "jsonc", "yaml", "xml", "toml", "py"}     # have check()
FORMATTABLE = {"json"}                                       # have format_document()

_EXT = {
    "json": "json", "geojson": "json", "webmanifest": "json", "har": "json", "ipynb": "json",
    "jsonc": "jsonc", "json5": "jsonc", "code-workspace": "jsonc",
    "yaml": "yaml", "yml": "yaml", "xml": "xml", "svg": "xml", "xsd": "xml", "xsl": "xml",
    "plist": "xml", "ui": "xml", "qrc": "xml", "rss": "xml", "atom": "xml", "kml": "xml",
    "gpx": "xml", "csproj": "xml", "html": "html", "htm": "html", "xhtml": "html",
    "toml": "toml", "ini": "ini", "conf": "ini", "cfg": "ini", "desktop": "ini",
    "service": "ini", "mount": "ini", "automount": "ini", "timer": "ini", "socket": "ini",
    "properties": "ini", "env": "ini", "py": "py", "pyw": "py", "sh": "sh", "bash": "sh",
    "zsh": "sh", "md": "md", "markdown": "md", "js": "js", "mjs": "js", "cjs": "js",
    "jsx": "js", "ts": "ts", "tsx": "ts", "css": "css", "scss": "css", "less": "css",
    "sql": "sql", "c": "c", "h": "c", "cpp": "c", "cc": "c", "hpp": "c", "cxx": "c",
    "java": "java", "kt": "java", "cs": "java", "go": "go", "rs": "rs",
}
# JSON files that are allowed comments and trailing commas
_JSONC_NAMES = {"tsconfig.json", "jsconfig.json", "settings.json", "keybindings.json",
                "launch.json", "tasks.json", "devcontainer.json", ".eslintrc.json",
                "extensions.json", "argv.json"}
_NAMES = {"dockerfile": "dockerfile", "containerfile": "dockerfile", ".bashrc": "sh",
          ".bash_profile": "sh", ".profile": "sh", ".zshrc": "sh", "pkgbuild": "sh",
          ".gitconfig": "ini", ".editorconfig": "ini", "docker-compose.yml": "yaml",
          "compose.yaml": "yaml", ".clang-format": "yaml"}


@dataclass
class Problem:
    line: int                 # 1-based
    col: int                  # 1-based
    message: str
    severity: str = "error"   # "error" or "warning"
    fix: str = ""             # what the fix does ("" = no automatic fix)
    edits: list = field(default_factory=list)   # [(start, end, new_text)] offsets into text
    start: int = 0            # offset of the problem (for underlining)
    length: int = 1


class FormatError(ValueError):
    pass


# -- detection --------------------------------------------------------------------------

def from_name(name):
    """Language from a file name alone ("" when it says nothing)."""
    low = (name or "").rsplit("/", 1)[-1].lower()
    if low in _NAMES:
        return _NAMES[low]
    if low in _JSONC_NAMES:
        return "jsonc"
    if "." not in low.strip("."):
        return ""
    return _EXT.get(low.rsplit(".", 1)[-1], "")


_YAML_LINE = re.compile(r"""^\s*(?:-\s+)?(?:"[^"]*"|'[^']*'|[A-Za-z_][\w .\-/]*)\s*:(?:\s|$)""")
_YAML_ITEM = re.compile(r"^\s*-(?:\s|$)")


def sniff(text):
    """Guess the language from the content (for .txt, no extension, or a new document)."""
    head = text[:20000].lstrip("\ufeff \t\r\n")
    if not head:
        return ""
    first = head.split("\n", 1)[0]
    if first.startswith("#!"):
        if "python" in first:
            return "py"
        if re.search(r"\b(ba|z|da|k)?sh\b", first):
            return "sh"
        return ""
    if head[0] in "{[":
        stripped = text.rstrip()
        if stripped.endswith(("}", "]")) or len(text) > 20000:
            if head[0] == "[" and re.match(r"\[[\w .:-]+\]\s*\n", head):
                return "ini"          # [section] header, not a JSON array
            return "json"
    if head.startswith("<?xml"):
        return "xml"
    if re.match(r"<!doctype html|<html", head, re.I):
        return "html"
    lines = [ln for ln in head.split("\n")[:200]
             if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return ""
    if lines[0].strip() == "---" or lines[0].startswith("%YAML"):
        return "yaml"
    if re.match(r"\[[^\]]+\]\s*$", lines[0].strip()):
        if sum(1 for ln in lines if re.match(r"\s*[\w.-]+\s*=", ln)) >= 1:
            return "toml" if any(re.search(r'=\s*("|\[|\{|true\b|false\b|\d)', ln)
                                 for ln in lines) and not any(":" in ln.split("=")[0]
                                                              for ln in lines) else "ini"
    yamlish = sum(1 for ln in lines if _YAML_LINE.match(ln) or _YAML_ITEM.match(ln))
    if yamlish >= 2 and yamlish >= 0.6 * len(lines) and \
            any(_YAML_LINE.match(ln) for ln in lines):
        return "yaml"
    return ""


def detect(name, text):
    """Language for a file: its name first; plain .txt and unnamed files by content."""
    lang = from_name(name)
    if lang:
        return lang
    return sniff(text)


# -- helpers -------------------------------------------------------------------------------

def _line_starts(text):
    starts = [0]
    i = text.find("\n")
    while i >= 0:
        starts.append(i + 1)
        i = text.find("\n", i + 1)
    return starts


def _pos(starts, offset):
    """(line, col), both 1-based, of an offset."""
    import bisect
    ln = bisect.bisect_right(starts, offset) - 1
    return ln + 1, offset - starts[ln] + 1


def _offset(starts, line, col, text):
    """Offset of 1-based (line, col), clamped to the text."""
    line = max(1, min(line, len(starts)))
    return max(0, min(starts[line - 1] + max(col, 1) - 1, len(text)))


def apply_edits(text, edits):
    """Apply [(start, end, new)] edits; overlapping ones after the first are skipped."""
    keep, last_end = [], -1
    for start, end, new in sorted(set(edits), key=lambda e: (e[0], e[1])):
        if start < last_end:
            continue
        keep.append((start, end, new))
        last_end = end
    for start, end, new in reversed(keep):
        text = text[:start] + new + text[end:]
    return text


def fix_all(lang, text):
    """(new text, number of problems fixed). Runs again while fixes reveal more fixes."""
    fixed = 0
    for _ in range(5):
        probs = [p for p in check(lang, text) if p.edits]
        if not probs:
            break
        edits = [e for p in probs for e in p.edits]
        new = apply_edits(text, edits)
        if new == text:
            break
        fixed += len(probs)
        text = new
    return text, fixed


def check(lang, text):
    """Problems in text, sorted by position. Unknown languages have none."""
    fn = {"json": _check_json, "jsonc": lambda t: _check_json(t, lenient=True),
          "yaml": _check_yaml, "xml": _check_xml, "toml": _check_toml,
          "py": _check_python}.get(lang)
    if fn is None or not text.strip():
        return []
    try:
        probs = fn(text)
    except RecursionError:
        probs = [Problem(1, 1, "Too deeply nested to check.", "warning")]
    probs.sort(key=lambda p: (p.line, p.col))
    return probs


def format_document(lang, text, indent=2):
    if lang in ("json", "jsonc"):
        return format_json(text, indent)
    raise FormatError("Formatting isn't available for this kind of file.")


# -- JSON ------------------------------------------------------------------------------------

@dataclass
class _Tok:
    kind: str      # p (punctuation), str, ustr (unterminated), num, word, com, bad
    start: int
    end: int
    text: str


_NUM = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_WORD = re.compile(r"[A-Za-z_$][\w$\-]*")
_QUOTES = {'"': '"', "'": "'", "\u201c": "\u201d", "\u201d": "\u201d", "\u2018": "\u2019",
           "\u2019": "\u2019"}
_CLOSERS = {'"': '"', "'": "'", "\u201c": "\u201d\u201c\"", "\u201d": "\u201d\u201c\"",
            "\u2018": "\u2019\u2018'", "\u2019": "\u2019\u2018'"}


def _json_tokens(text):
    i, n = 0, len(text)
    toks = []
    while i < n:
        c = text[i]
        if c in " \t\r\n\ufeff\u00a0":
            i += 1
        elif c in "{}[]:,":
            toks.append(_Tok("p", i, i + 1, c))
            i += 1
        elif c in _QUOTES:
            closers = _CLOSERS[c]
            j = i + 1
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] in closers:
                    break
                j += 1
            if j >= n or text[j] == "\n":
                toks.append(_Tok("ustr", i, min(j, n), text[i:j]))
                i = j
            else:
                toks.append(_Tok("str", i, j + 1, text[i:j + 1]))
                i = j + 1
        elif text.startswith("//", i) or c == "#":
            j = text.find("\n", i)
            j = n if j < 0 else j
            toks.append(_Tok("com", i, j, text[i:j]))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            toks.append(_Tok("com", i, j, text[i:j]))
            i = j
        else:
            m = _NUM.match(text, i)
            if m:
                toks.append(_Tok("num", i, m.end(), m.group()))
                i = m.end()
                continue
            m = _WORD.match(text, i)
            if m:
                toks.append(_Tok("word", i, m.end(), m.group()))
                i = m.end()
                continue
            toks.append(_Tok("bad", i, i + 1, c))
            i += 1
    return toks


class _Stop(Exception):
    pass


_ESC_OK = set('"\\/bfnrtu')
_WORDS = {"True": "true", "False": "false", "None": "null", "TRUE": "true",
          "FALSE": "false", "NULL": "null", "Null": "null", "nil": "null"}


class _JsonChecker:
    def __init__(self, text, toks, lenient):
        self.text, self.toks, self.lenient = text, toks, lenient
        self.i = 0
        self.starts = _line_starts(text)
        self.probs = []

    def add(self, start, end, msg, fix="", edits=(), severity="error"):
        ln, col = _pos(self.starts, start)
        self.probs.append(Problem(ln, col, msg, severity, fix, list(edits), start,
                                  max(1, end - start)))

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def stop(self, tok, msg):
        pos = tok.start if tok else len(self.text.rstrip())
        self.add(pos, pos + 1, msg)
        raise _Stop

    # strings ----------------------------------------------------------------------------
    def string(self, t):
        body = t.text[1:-1]
        straight = t.text[0] == '"' and t.text[-1] == '"'
        out, i, bad_esc, ctrl = [], 0, [], []
        while i < len(body):
            ch = body[i]
            if ch == "\\":
                nxt = body[i + 1] if i + 1 < len(body) else ""
                if nxt == "'" and not straight:
                    out.append("'")
                elif nxt in _ESC_OK and nxt:
                    if nxt == "u" and not re.match(r"[0-9a-fA-F]{4}", body[i + 2:i + 6]):
                        bad_esc.append(i)
                        out.append("\\\\u")
                    else:
                        out.append(ch + nxt)
                else:
                    bad_esc.append(i)
                    out.append("\\\\" + nxt)
                i += 2
                continue
            if ch == '"' and not straight:
                out.append('\\"')
            elif ch in "\t\r" or ord(ch) < 0x20:
                ctrl.append(i)
                out.append({"\t": "\\t", "\r": "\\r"}.get(ch, "\\u%04x" % ord(ch)))
            else:
                out.append(ch)
            i += 1
        fixed = '"%s"' % "".join(out)
        if not straight:
            self.add(t.start, t.end, "JSON text must be in straight double quotes (\"…\").",
                     "Use double quotes", [(t.start, t.end, fixed)])
        elif bad_esc:
            pos = t.start + 1 + bad_esc[0]
            self.add(pos, pos + 2, "A backslash in JSON starts an escape like \\n; to write a "
                     "backslash itself (e.g. in a Windows path) write \\\\.",
                     "Double the backslash", [(t.start, t.end, fixed)])
        elif ctrl:
            pos = t.start + 1 + ctrl[0]
            self.add(pos, pos + 1, "Tabs and other control characters inside a string must be "
                     "written as \\t, \\n…", "Escape it", [(t.start, t.end, fixed)])
        return fixed

    # values -----------------------------------------------------------------------------
    def value(self, ctx="value"):
        t = self.take()
        if t is None:
            self.stop(None, "The JSON ends too early: a %s is missing." % ctx)
        if t.kind == "p":
            if t.text == "{":
                return self.obj(t)
            if t.text == "[":
                return self.arr(t)
            self.stop(t, "Expected a %s here, found “%s”." % (ctx, t.text))
        if t.kind == "str":
            self.string(t)
        elif t.kind == "ustr":
            self.stop(t, "This text is missing its closing quote.")
        elif t.kind == "num":
            self.number(t)
        elif t.kind == "word":
            w = t.text
            if w in ("true", "false", "null"):
                pass
            elif w in _WORDS:
                self.add(t.start, t.end, "JSON writes this as “%s”." % _WORDS[w],
                         "Change to %s" % _WORDS[w], [(t.start, t.end, _WORDS[w])])
            elif w in ("NaN", "Infinity", "undefined"):
                self.add(t.start, t.end, "JSON has no %s; use null or a number." % w)
            else:
                self.add(t.start, t.end, "Text values need double quotes.", "Add quotes",
                         [(t.start, t.end, json.dumps(w))])
        elif t.kind == "com":   # filtered out before parsing; never here
            pass
        else:
            self.stop(t, "“%s” can't appear here." % t.text)

    def number(self, t):
        s = t.text
        good = s
        if s.startswith("+"):
            good = good[1:]
        if re.match(r"-?0[xX]", good):
            v = int(good.replace("-", ""), 16) * (-1 if good.startswith("-") else 1)
            good = str(v)
        else:
            neg = good.startswith("-")
            body = good[1:] if neg else good
            if body.startswith("."):
                body = "0" + body
            if body.endswith("."):
                body = body[:-1]
            body = body.replace(".e", "e").replace(".E", "E")
            m = re.match(r"0+(?=\d)", body)
            if m:
                body = body[m.end():]
            good = ("-" if neg else "") + body
        if good != s:
            self.add(t.start, t.end, "“%s” isn't a valid JSON number." % s, "Change to %s" % good,
                     [(t.start, t.end, good)])

    def obj(self, open_tok):
        keys = {}
        t = self.peek()
        if t is not None and t.kind == "p" and t.text == "}":
            self.take()
            return
        while True:
            t = self.take()
            if t is None:
                self.unclosed(open_tok)
            if t.kind == "str":
                key = self.string(t)
            elif t.kind in ("word", "num"):
                key = json.dumps(t.text)
                self.add(t.start, t.end, "Names in JSON need double quotes.", "Add quotes",
                         [(t.start, t.end, key)])
            elif t.kind == "ustr":
                self.stop(t, "This name is missing its closing quote.")
            elif t.kind == "p" and t.text == "}":
                self.stop(t, "Expected a name before “}”.")
            else:
                self.stop(t, "Expected a name in double quotes, found “%s”." % t.text)
            try:
                kval = json.loads(key)
            except ValueError:
                kval = key
            if kval in keys:
                ln = keys[kval]
                self.add(t.start, t.end, "“%s” is already used on line %d; only one of them "
                         "will count." % (kval, ln), severity="warning")
            else:
                keys[kval] = _pos(self.starts, t.start)[0]
            colon = self.peek()
            if colon is not None and colon.kind == "p" and colon.text == ":":
                self.take()
            elif colon is not None and colon.kind == "bad" and colon.text == "=":
                self.take()
                self.add(colon.start, colon.end, "JSON uses “:” between a name and its value.",
                         "Change to :", [(colon.start, colon.end, ":")])
            else:
                self.add(t.end, t.end + 1, "Missing “:” after the name.", "Add :",
                         [(t.end, t.end, ":")])
            self.value("value for “%s”" % kval)
            prev_end = self.toks[self.i - 1].end
            t = self.take()
            if t is None:
                self.unclosed(open_tok)
            if t.kind == "p" and t.text == "}":
                return
            if t.kind == "p" and t.text == ",":
                nxt = self.peek()
                if nxt is not None and nxt.kind == "p" and nxt.text == "}":
                    if not self.lenient:
                        self.add(t.start, t.end, "Remove the comma after the last item; JSON "
                                 "doesn't allow it.", "Remove comma", [(t.start, t.end, "")])
                    self.take()
                    return
                continue
            if t.kind in ("str", "word", "num"):
                self.add(prev_end - 1, prev_end, "Missing comma between items.", "Add comma",
                         [(prev_end, prev_end, ",")])
                self.i -= 1
                continue
            self.stop(t, "Expected “,” or “}” here, found “%s”." % t.text)

    def arr(self, open_tok):
        t = self.peek()
        if t is not None and t.kind == "p" and t.text == "]":
            self.take()
            return
        while True:
            self.value("value")
            prev_end = self.toks[self.i - 1].end
            t = self.take()
            if t is None:
                self.unclosed(open_tok)
            if t.kind == "p" and t.text == "]":
                return
            if t.kind == "p" and t.text == ",":
                nxt = self.peek()
                if nxt is not None and nxt.kind == "p" and nxt.text == "]":
                    if not self.lenient:
                        self.add(t.start, t.end, "Remove the comma after the last item; JSON "
                                 "doesn't allow it.", "Remove comma", [(t.start, t.end, "")])
                    self.take()
                    return
                continue
            if t.kind in ("str", "word", "num") or (t.kind == "p" and t.text in "{["):
                self.add(prev_end - 1, prev_end, "Missing comma between items.", "Add comma",
                         [(prev_end, prev_end, ",")])
                self.i -= 1
                continue
            self.stop(t, "Expected “,” or “]” here, found “%s”." % t.text)

    def unclosed(self, open_tok):
        ln = _pos(self.starts, open_tok.start)[0]
        close = "}" if open_tok.text == "{" else "]"
        end = len(self.text.rstrip())
        self.add(open_tok.start, open_tok.end, "The “%s” on line %d is never closed." %
                 (open_tok.text, ln), "Add %s at the end" % close,
                 [(end, end, ("\n" if self.text[end - 1:end] in "}]" else "") + close)])
        raise _Stop


def _comment_edit(text, tok):
    """Remove a comment, and its whole line if nothing else is on it."""
    ls = text.rfind("\n", 0, tok.start) + 1
    le = text.find("\n", tok.end)
    le = len(text) if le < 0 else le
    if not text[ls:tok.start].strip() and not text[tok.end:le].strip():
        return (ls, min(le + 1, len(text)), "")
    start = tok.start
    while start > ls and text[start - 1] in " \t":
        start -= 1
    return (start, tok.end, "")


def _check_json(text, lenient=False):
    toks = _json_tokens(text)
    chk = _JsonChecker(text, [t for t in toks if t.kind != "com"], lenient)
    if not lenient:
        for t in toks:
            if t.kind == "com":
                chk.add(t.start, t.end, "JSON doesn't allow comments.", "Remove comment",
                        [_comment_edit(text, t)])
    try:
        if not chk.toks:
            return chk.probs
        chk.value()
        extra = chk.peek()
        if extra is not None:
            if extra.kind == "p" and extra.text in "}]":
                chk.add(extra.start, extra.end, "There's an extra “%s” here." % extra.text,
                        "Remove it", [(extra.start, extra.end, "")])
            else:
                chk.add(extra.start, extra.end, "There's more after the end of the JSON. "
                        "(Two documents? Wrap them in [ ] with a comma between.)")
    except _Stop:
        pass
    probs = chk.probs
    if not lenient and not any(p.severity == "error" for p in probs):
        try:
            json.loads(text)
        except ValueError as e:
            ln, col = getattr(e, "lineno", 1), getattr(e, "colno", 1)
            starts = chk.starts
            probs.append(Problem(ln, col, "Not valid JSON: %s." % getattr(e, "msg", str(e)),
                                 start=_offset(starts, ln, col, text)))
    return probs


def format_json(text, indent=2):
    """Re-indent JSON (indent=0: everything on one line). Values are copied as written, so
    numbers and escapes don't change. Fixable problems are fixed first."""
    probs = check("json", text)
    if any(p.severity == "error" and not p.edits for p in probs):
        p = next(p for p in probs if p.severity == "error" and not p.edits)
        raise FormatError("Line %d: %s" % (p.line, p.message))
    text, _n = fix_all("json", text)
    toks = [t for t in _json_tokens(text) if t.kind != "com"]
    pad = " " * indent if indent else ""
    nl = "\n" if indent else ""
    out, level, i = [], 0, 0
    while i < len(toks):
        v = toks[i].text
        if v in "{[":
            close = "}" if v == "{" else "]"
            if i + 1 < len(toks) and toks[i + 1].text == close:
                out.append(v + close)
                i += 2
                continue
            level += 1
            out.append(v + nl + pad * level)
        elif v in "}]":
            level -= 1
            out.append(nl + pad * level + v)
        elif v == ",":
            out.append("," + nl + pad * level)
        elif v == ":":
            out.append(": " if indent else ":")
        else:
            out.append(v)
        i += 1
    return "".join(out) + ("\n" if indent else "")


# -- YAML ------------------------------------------------------------------------------------

_KEY = re.compile(r"""^((?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^\s#'"\[\]{},&*!|>%@`?-][^#]*?
                   |-[^\s#][^#]*?|\?\s[^#]*?))\s*:(?=\s|$)""", re.X)
_NOSPACE = re.compile(r"^([A-Za-z_][\w.-]*):([^\s/:\\])")
_BLOCK = re.compile(r"^[|>][+-]?\d*[+-]?\s*(#.*)?$")
_PROPS = re.compile(r"^(?:[&!][^\s]*\s*)+(#.*)?$")      # value is only an anchor/tag


def _strip_comment(s):
    """Text before a # comment (a # that starts the value or follows a space)."""
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'" and (i == 0 or s[i - 1] in " :[{,-"):
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _bracket_depth(s):
    depth, q = 0, None
    for ch in s:
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
    return depth


def _indent_unit(lines):
    deltas = {}
    prev = 0
    for ln in lines:
        if not ln.strip() or ln.lstrip().startswith("#") or "\t" in ln[:len(ln) - len(ln.lstrip())]:
            continue
        ind = len(ln) - len(ln.lstrip(" "))
        if ind > prev:
            deltas[ind - prev] = deltas.get(ind - prev, 0) + 1
        prev = ind
    return max(deltas, key=lambda d: (deltas[d], -d)) if deltas else 2


def _check_yaml(text):
    raw_lines = text.split("\n")
    starts = _line_starts(text)
    probs = []
    unit = _indent_unit(raw_lines)

    def add(ln, col, length, msg, fix="", edits=(), severity="error"):
        start = starts[ln - 1] + col - 1
        probs.append(Problem(ln, col, msg, severity, fix, list(edits), start, max(1, length)))

    # stack of open block levels: [indent, keys {name: line}, opened_by_line]
    stack = [[-1, {}]]
    expect_child = False       # previous line was "key:" (or "-") with nothing after it
    prev_scalar = None         # (indent, line) of a previous "key: value" line
    block_indent = None        # inside a | or > block scalar: indent of its owner
    flow_depth = 0
    quote_open = None
    item_lines = {}            # indent -> lines that are "- " items there
    prev_col = 0               # indent of the last name: value line

    for n, line in enumerate(raw_lines):
        if _YAML_ITEM.match(line.replace("\t", " ")):
            ind = len(line) - len(line.lstrip(" \t"))
            item_lines.setdefault(ind, set()).add(n)

    for n, raw in enumerate(raw_lines, 1):
        line = raw.rstrip("\r")
        stripped = line.strip()
        lead = line[:len(line) - len(line.lstrip(" \t"))]
        ind = len(lead.expandtabs(unit))
        if "\t" in lead:
            # a tab could mean 2, 4 or 8 spaces: take the width that lines up with a level
            levels = [lv[0] for lv in stack if lv[0] >= 0]
            widths = sorted((unit, 4, 8, 2), key=lambda w: len(lead.expandtabs(w)) != prev_col)
            for width in widths:
                if len(lead.expandtabs(width)) in levels:
                    ind = len(lead.expandtabs(width))
                    break
        if block_indent is not None:
            if not stripped or ind > block_indent:
                continue
            block_indent = None
        if quote_open:
            if quote_open in line:
                quote_open = None
            continue
        if flow_depth > 0:
            flow_depth += _bracket_depth(_strip_comment(line))
            continue
        if not stripped or stripped.startswith("#"):
            continue
        if stripped in ("---", "...") or stripped.startswith(("--- ", "%")):
            stack = [[-1, {}]]
            expect_child, prev_scalar = False, None
            continue
        if "\t" in lead:
            add(n, 1, len(lead), "YAML can't be indented with tabs; use spaces.",
                "Use spaces", [(starts[n - 1], starts[n - 1] + len(lead), " " * ind)])

        content = line.lstrip(" \t")
        # "-item" where the neighbouring lines are "- item"
        m = re.match(r"-([^\s\-].*)$", content)
        if m and (n - 2 in item_lines.get(len(lead), ()) or n in item_lines.get(len(lead), ())):
            off = starts[n - 1] + len(lead) + 1
            add(n, len(lead) + 1, 1, "A list item needs a space after the “-”.", "Add space",
                [(off, off, " ")], "warning")
            content = "- " + content[1:]

        # list markers: "- - key: v" opens nested levels
        col = ind
        is_item = False
        while content.startswith("-") and (len(content) == 1 or content[1] in " \t"):
            is_item = True
            # sequence entry at col
            while stack[-1][0] > col:
                stack.pop()
            if stack[-1][0] < col:
                stack.append([col, {}])
            item_body = content[1:].lstrip(" \t")
            col += len(content) - len(item_body)
            content = item_body
            stack.append([col, {}])        # mapping inside this item starts here
            expect_child = not content
        if not content:
            prev_scalar = None
            continue

        km = _KEY.match(content)
        nospace = None if km else _NOSPACE.match(content)
        if nospace and (stack[-1][1] or not is_item):
            off = starts[n - 1] + line.index(content) + nospace.end(1) + 1
            add(n, off - starts[n - 1], 1, "Put a space after the “:” — without it YAML reads "
                "“%s” as one piece of text, not a name and a value." % content.split()[0],
                "Add space", [(off, off, " ")], "warning")
            km = re.match(r"^([A-Za-z_][\w.-]*)", content)

        if km is None:
            # plain text: a continuation of the value above, a list scalar, or a flow value
            if not is_item and prev_scalar is not None and ind > prev_scalar[0]:
                continue
            value = _strip_comment(content)
            flow_depth = max(0, _bracket_depth(value))
            if value[:1] in "\"'" and value.count(value[0]) == 1:
                quote_open = value[0]
            prev_scalar = (ind, n) if not is_item else None
            expect_child = False
            continue

        key = km.group(1).strip()
        if not is_item:
            top = stack[-1][0]
            if col > top:
                if not expect_child and prev_scalar is not None and stack[-1][1]:
                    # "a: 1\n   b: 2": b is indented under a line that already has a value
                    target = top
                    add(n, 1, col, "This line is indented further than the line above, but "
                        "that line already has a value. Line it up with the line above, or "
                        "remove the value above.", "Line up with line %d" % prev_scalar[1],
                        [(starts[n - 1], starts[n - 1] + len(lead), " " * target)])
                    col = target
                else:
                    stack.append([col, {}])
            elif col < top:
                popped = None
                while stack[-1][0] > col:
                    popped = stack.pop()[0]
                if stack[-1][0] != col:
                    levels = [stack[-1][0], popped]
                    target = min((lv for lv in levels if lv is not None and lv >= 0),
                                 key=lambda lv: (abs(lv - col), lv), default=0)
                    add(n, 1, max(col, 1), "This line's indentation (%d) doesn't line up with "
                        "any level above (%s)." % (col, ", ".join(
                            str(lv) for lv in sorted({lv for lv in levels if lv is not None
                                                      and lv >= 0}))),
                        "Indent to %d" % target,
                        [(starts[n - 1], starts[n - 1] + len(lead), " " * target)])
                    if target != stack[-1][0]:
                        stack.append([target, {}])
                    col = target
        prev_col = col
        level_keys = stack[-1][1]
        name = key.strip("\"'")
        if name in level_keys and not name.startswith("<<"):
            add(n, line.index(content) + 1, len(key), "“%s” is already set on line %d at this "
                "level; only one of them will count." % (name, level_keys[name]))
        else:
            level_keys[name] = n
        value = _strip_comment(content[km.end():].strip())
        if not value or _PROPS.match(value):
            expect_child, prev_scalar = True, None
        elif _BLOCK.match(value):
            # block scalar lines must be indented more than the key
            block_indent = ind if not is_item else col - 1
            expect_child, prev_scalar = False, None
        else:
            if value[:1] not in "\"'[{&*!" and re.search(r":(\s|$)", value):
                vstart = starts[n - 1] + line.index(content) + km.end()
                vstart += len(content[km.end():]) - len(content[km.end():].lstrip())
                add(n, vstart - starts[n - 1] + 1, len(value), "This value contains “: ”, "
                    "which YAML reads as another name. Put the value in quotes.",
                    "Add quotes", [(vstart, vstart + len(value), json.dumps(value))])
            expect_child = False
            prev_scalar = (col, n)
            flow_depth = max(0, _bracket_depth(value))
            if value[:1] in "\"'" and not (len(value) > 1 and value.endswith(value[0])):
                quote_open = value[0]

    if not any(p.severity == "error" or p.edits for p in probs):
        probs += _pyyaml_problems(text, starts, {p.line for p in probs})
    return probs


def _pyyaml_problems(text, starts, seen):
    try:
        import yaml
    except ImportError:
        return []
    base = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

    class Loader(base):
        pass
    # custom tags (!Ref, !include, !!python/…) are fine for a syntax check
    Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
    Loader.add_multi_constructor("tag:", lambda loader, suffix, node: None)
    try:
        for _doc in yaml.load_all(text, Loader=Loader):
            pass
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        ln, col = (mark.line + 1, mark.column + 1) if mark else (1, 1)
        if ln in seen:
            return []
        msg = (e.problem or str(e)).strip()
        if e.context:
            msg = "%s (%s)" % (msg, e.context)
        msg = msg[:1].upper() + msg[1:].rstrip(".")
        return [Problem(ln, col, "YAML: %s." % msg,
                        start=_offset(starts, ln, col, text))]
    except yaml.YAMLError as e:
        return [Problem(1, 1, "YAML: %s" % e)]
    except Exception:
        return []
    return []


# -- XML, TOML, Python -----------------------------------------------------------------------

def _check_xml(text):
    from xml.parsers import expat
    p = expat.ParserCreate()
    try:
        p.Parse(text.lstrip("\ufeff"), True)
    except expat.ExpatError as e:
        starts = _line_starts(text)
        msg = expat.errors.messages.get(e.code, str(e)) if hasattr(expat.errors, "messages") \
            else str(e)
        return [Problem(e.lineno, e.offset + 1, "XML: %s." % msg,
                        start=_offset(starts, e.lineno, e.offset + 1, text))]
    return []


def _check_toml(text):
    try:
        import tomllib
    except ImportError:
        return []
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        msg = str(e)
        m = re.search(r"\(at line (\d+), column (\d+)\)", msg)
        ln, col = (int(m.group(1)), int(m.group(2))) if m else (1, 1)
        msg = re.sub(r"\s*\(at .*?\)", "", msg)
        return [Problem(ln, col, "TOML: %s." % msg.rstrip("."),
                        start=_offset(_line_starts(text), ln, col, text))]
    return []


def _check_python(text):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "<editor>", "exec", dont_inherit=True)
    except SyntaxError as e:
        ln, col = e.lineno or 1, e.offset or 1
        return [Problem(ln, col, "Python: %s." % (e.msg or "syntax error"),
                        start=_offset(_line_starts(text), ln, col, text))]
    except (ValueError, MemoryError, OverflowError):
        return []
    return []
