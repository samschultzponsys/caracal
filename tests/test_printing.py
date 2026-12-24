# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
from unittest import mock

from caracal.explorer import printing


class PrintingTest(unittest.TestCase):
    def test_linux_commands(self):
        with mock.patch.object(printing, "office_printer", lambda: "/usr/bin/soffice"):
            cmds = printing.commands(["/a/x.pdf", "/a/y.png", "/a/z.docx"], "Office", 2)
        self.assertEqual(cmds[0], ["lp", "-n", "2", "-d", "Office", "--", "/a/x.pdf", "/a/y.png"])
        self.assertEqual(cmds[1], ["/usr/bin/soffice", "--headless", "--pt", "Office", "/a/z.docx"])
        self.assertEqual(len(cmds), 3)                  # LibreOffice once per copy

    def test_default_printer(self):
        with mock.patch.object(printing, "office_printer", lambda: None):
            self.assertEqual(printing.commands(["/a/x.txt", "/a/z.docx"], "", 1),
                             [["lp", "-n", "1", "--", "/a/x.txt"]])

    def test_can_print_linux(self):
        d = tempfile.mkdtemp()
        pdf, doc, zipf = (os.path.join(d, n) for n in ("a.pdf", "b.docx", "c.zip"))
        for p in (pdf, doc, zipf):
            open(p, "w").close()
        with mock.patch.object(printing, "WINDOWS", False), \
                mock.patch.object(printing.shutil, "which",
                                  lambda c: "/usr/bin/lp" if c == "lp" else None):
            self.assertTrue(printing.can_print(pdf))
            self.assertFalse(printing.can_print(doc))   # no LibreOffice
            self.assertFalse(printing.can_print(zipf))
            self.assertFalse(printing.can_print(d))     # folders
        with mock.patch.object(printing, "WINDOWS", False), \
                mock.patch.object(printing.shutil, "which", lambda c: None):
            self.assertFalse(printing.can_print(pdf))   # no CUPS


if __name__ == "__main__":
    unittest.main()
