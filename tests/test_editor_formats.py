# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Caracal Notepad's checks and fixes (no Qt)."""
import json
import unittest

from caracal.editor import formats as f


def msgs(lang, text):
    return [(p.line, p.fix) for p in f.check(lang, text)]


class Detect(unittest.TestCase):
    def test_names(self):
        self.assertEqual(f.detect("a/b.json", ""), "json")
        self.assertEqual(f.detect("x.yml", ""), "yaml")
        self.assertEqual(f.detect("tsconfig.json", ""), "jsonc")
        self.assertEqual(f.detect("Dockerfile", ""), "dockerfile")

    def test_content(self):
        self.assertEqual(f.detect("notes.txt", '{"a": 1}'), "json")
        self.assertEqual(f.detect("", "a: 1\nb:\n  - x\n"), "yaml")
        self.assertEqual(f.detect("", "<?xml version='1.0'?><a/>"), "xml")
        self.assertEqual(f.detect("", "#!/usr/bin/env python3\nprint(1)\n"), "py")
        self.assertEqual(f.detect("", "Dear Sam,\nthanks: for the cat.\nBye\n"), "")


class Json(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(f.check("json", '{"a": [1, 2.5e3, "x\\n"], "b": null}'), [])

    def test_common_mistakes_fixed(self):
        text = ("{\n  // note\n  a: 'x',\n  \"p\": \"C:\\Users\",\n  \"t\": True,\n"
                "  \"l\": [1, 2,],\n  \"n\": 1\n  \"m\": .5\n}")
        probs = f.check("json", text)
        self.assertEqual(len(probs), 8)
        fixed, n = f.fix_all("json", text)
        self.assertEqual(json.loads(fixed), {"a": "x", "p": "C:\\Users", "t": True,
                                             "l": [1, 2], "n": 1, "m": 0.5})

    def test_unclosed_and_duplicate(self):
        probs = f.check("json", '{"a": [1, 2}')
        self.assertTrue(probs and probs[0].severity == "error")
        dup = f.check("json", '{"a": 1, "a": 2}')
        self.assertEqual([p.severity for p in dup], ["warning"])

    def test_jsonc_allows_comments_and_trailing_commas(self):
        self.assertEqual(f.check("jsonc", '{\n// hi\n"a": 1,\n}'), [])

    def test_format_keeps_values(self):
        out = f.format_json('{"a":1.50e3,"b":[],"c":{"d":"\\u00e9"}}')
        self.assertEqual(out, '{\n  "a": 1.50e3,\n  "b": [],\n  "c": {\n    "d": "\\u00e9"\n  }\n}\n')
        self.assertEqual(f.format_json('{ "a" : [1, 2] }', 0), '{"a":[1,2]}')
        with self.assertRaises(f.FormatError):
            f.format_json('{"a": NaN}')


class Yaml(unittest.TestCase):
    def test_valid(self):
        text = ("on:\n  push:\n    branches: [main]\njobs:\n  b:\n    steps:\n"
                "      - uses: x@v4\n      - run: |\n          echo a: b\n          x\n"
                "list:\n- 1\n- 2\nurl: http://x\n")
        self.assertEqual(f.check("yaml", text), [])

    def test_tabs(self):
        fixed, n = f.fix_all("yaml", "a:\n\tb: 1\n")
        self.assertEqual((fixed, n), ("a:\n  b: 1\n", 1))

    def test_indent_after_value(self):
        self.assertEqual(f.fix_all("yaml", "a: 1\n  b: 2\n")[0], "a: 1\nb: 2\n")

    def test_dedent_to_nothing(self):
        self.assertEqual(f.fix_all("yaml", "a:\n    b: 1\n   c: 2\n")[0], "a:\n    b: 1\n    c: 2\n")

    def test_missing_spaces(self):
        self.assertEqual(f.fix_all("yaml", "name:value\nx: 1\n")[0], "name: value\nx: 1\n")
        self.assertEqual(f.fix_all("yaml", "l:\n  - a\n  -b\n")[0], "l:\n  - a\n  - b\n")

    def test_colon_in_value(self):
        self.assertEqual(f.fix_all("yaml", "cmd: echo a: b\n")[0], 'cmd: "echo a: b"\n')

    def test_duplicate(self):
        probs = f.check("yaml", "a: 1\nb: 2\na: 3\n")
        self.assertEqual([(p.line, bool(p.edits)) for p in probs], [(3, False)])


class Others(unittest.TestCase):
    def test_xml_toml_python(self):
        self.assertEqual(f.check("xml", "<a><b/></a>"), [])
        self.assertEqual(f.check("xml", "<a><b></a>")[0].line, 1)
        self.assertEqual(f.check("toml", 'a = "x"\n'), [])
        self.assertEqual(f.check("toml", "a = \n")[0].line, 1)
        self.assertEqual(f.check("py", "x = 1\n"), [])
        self.assertEqual(f.check("py", "x = 1\ndef f(:\n")[0].line, 2)

    def test_apply_edits_skips_overlaps(self):
        self.assertEqual(f.apply_edits("abcdef", [(1, 3, "X"), (2, 4, "Y"), (5, 5, "!")]),
                         "aXde!f")


if __name__ == "__main__":
    unittest.main()
