# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Right-click → Print.

The system's print dialog (Qt Print Support: native on Windows, CUPS on Linux) picks the
printer and copies, then:
Windows: the file type's own print command (ShellExecute "printto"/"print", what File
Explorer's Print runs: Notepad, Word, the Photos app…), so it prints the way that app does.
Linux: CUPS (`lp`). PDFs, PostScript, text and pictures go straight to the printer; office
documents are printed by LibreOffice when it's installed.
"""
import os
import shutil
import subprocess
import sys

WINDOWS = sys.platform == "win32"

DIRECT = {"pdf", "ps", "txt", "text", "log", "md", "csv", "json", "xml", "ini", "conf", "cfg",
          "py", "sh", "c", "h", "cpp", "js", "css", "html", "htm",
          "jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp", "pnm", "ppm"}
OFFICE = {"doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "ppt", "pptx", "odp", "odg"}

_verbs = {}


def _ext(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def _has_print_verb(ext):
    """Windows: does this file type have a Print command? (registry, cached)"""
    if ext in _verbs:
        return _verbs[ext]
    ok = False
    try:
        import winreg
        root = winreg.HKEY_CLASSES_ROOT

        def has(key):
            try:
                winreg.CloseKey(winreg.OpenKey(root, key))
                return True
            except OSError:
                return False
        progids = []
        try:
            with winreg.OpenKey(root, "." + ext) as k:
                progids.append(winreg.QueryValue(k, None))
        except OSError:
            pass
        try:
            uc = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.%s\UserChoice" % ext
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uc) as k:
                progids.insert(0, winreg.QueryValueEx(k, "ProgId")[0])
        except OSError:
            pass
        keys = [p + r"\shell\print" for p in progids if p]
        keys += [r"SystemFileAssociations\.%s\shell\print" % ext]
        if ext in ("jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp"):
            keys.append(r"SystemFileAssociations\image\shell\print")
        ok = any(has(k) for k in keys)
    except Exception:
        ok = ext in ("txt", "pdf") or ext in DIRECT
    _verbs[ext] = ok
    return ok


def office_printer():
    return shutil.which("soffice") or shutil.which("libreoffice")


def can_print(path):
    """Can this file be printed from the right-click menu?"""
    if not path or os.path.isdir(path):
        return False
    ext = _ext(path)
    if WINDOWS:
        return _has_print_verb(ext)
    if not shutil.which("lp"):
        return False
    return ext in DIRECT or (ext in OFFICE and bool(office_printer()))


def printers():
    """Linux: (names, default) from CUPS."""
    names, default = [], ""
    try:
        out = subprocess.run(["lpstat", "-e"], capture_output=True, text=True, timeout=5).stdout
        names = [n.strip() for n in out.splitlines() if n.strip()]
    except Exception:
        pass
    try:
        out = subprocess.run(["lpstat", "-d"], capture_output=True, text=True, timeout=5).stdout
        if ":" in out:
            default = out.split(":", 1)[1].strip()
    except Exception:
        pass
    if default and default not in names:
        names.insert(0, default)
    return names, default


def commands(paths, printer, copies):
    """Linux: the commands that print `paths` (one list per command)."""
    out = []
    direct = [p for p in paths if _ext(p) in DIRECT]
    office = [p for p in paths if _ext(p) in OFFICE]
    if direct:
        cmd = ["lp", "-n", str(max(1, copies))]
        if printer:
            cmd += ["-d", printer]
        out.append(cmd + ["--"] + direct)
    so = office_printer()
    if office and so:
        for _ in range(max(1, copies)):
            cmd = [so, "--headless"]
            cmd += ["--pt", printer] if printer else ["-p"]
            out.append(cmd + office)
    return out


def _has_verb(ext, verb):
    _has_print_verb(ext)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "." + ext) as k:
            progid = winreg.QueryValue(k, None)
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + "\\shell\\" + verb))
        return True
    except Exception:
        return False


def run_windows(paths, printer="", copies=1):
    """Windows: each file's own Print command (ShellExecute "printto" to the chosen printer
    when the app has it, else "print" to the default printer). Returns [(path, error)]."""
    import ctypes
    errors = []
    for p in paths:
        p = os.path.normpath(p)
        for _ in range(max(1, copies)):
            try:
                if printer and _has_verb(_ext(p), "printto"):
                    r = ctypes.windll.shell32.ShellExecuteW(None, "printto", p,
                                                            '"%s"' % printer, None, 0)
                    if r <= 32:
                        raise OSError("Windows error %d" % r)
                else:
                    os.startfile(p, "print")
            except OSError as e:
                errors.append((p, str(e)))
                break
    return errors


def run_linux(paths, printer, copies):
    errors = []
    for cmd in commands(paths, printer, copies):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                errors.append((" ".join(os.path.basename(c) for c in cmd[-3:]),
                               (r.stderr or r.stdout or "failed").strip()))
        except Exception as e:
            errors.append((cmd[0], str(e)))
    return errors


def print_files(parent, paths, notify=None):
    """Right-click → Print. Asks for the printer on Linux; never blocks the window."""
    from PySide6.QtWidgets import QMessageBox
    from caracal.background import run_async
    paths = [p for p in paths if can_print(p)]
    if not paths:
        return
    n = len(paths)
    what = "“%s”" % os.path.basename(paths[0]) if n == 1 else "%d files" % n

    def done(errors, err):
        errors = errors or ([("", str(err))] if err else [])
        if errors:
            QMessageBox.warning(parent, "Print", "Couldn't print:\n\n" + "\n".join(
                ("%s: %s" % (os.path.basename(p), e)) if p else e for p, e in errors[:8]))
        elif notify:
            notify("Sent %s to the printer" % what)

    choice = ask_printer(parent, what)
    if choice is None:
        return
    printer, copies = choice
    if WINDOWS:
        run_async(parent, lambda: run_windows(paths, printer, copies), done, busy=False)
    else:
        run_async(parent, lambda: run_linux(paths, printer, copies), done, busy=False)


def ask_printer(parent, what):
    """The system's print dialog (Qt Print Support: the native one on Windows, CUPS'
    printers on Linux). (printer name, copies) or None when cancelled. Falls back to a
    small CUPS printer list if Qt's print support isn't there."""
    try:
        from PySide6.QtPrintSupport import QAbstractPrintDialog, QPrintDialog, QPrinter
    except ImportError:
        if WINDOWS:
            return "", 1
        dlg = PrintDialog(parent, what)
        return dlg.choice() if dlg.exec() else None
    printer = QPrinter()
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle("Print %s" % what)
    dlg.setOption(QAbstractPrintDialog.PrintSelection, False)
    dlg.setOption(QAbstractPrintDialog.PrintPageRange, False)
    dlg.setOption(QAbstractPrintDialog.PrintCurrentPage, False)
    dlg.setOption(QAbstractPrintDialog.PrintToFile, False)
    if not dlg.exec():
        return None
    return printer.printerName(), max(1, printer.copyCount())


def _dialog_class():
    from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                                   QSpinBox)

    class _PrintDialog(QDialog):
        def __init__(self, parent, what):
            super().__init__(parent)
            self.setWindowTitle("Print")
            lay = QFormLayout(self)
            lay.addRow(QLabel("Print %s" % what))
            self.printer = QComboBox()
            names, default = printers()
            for nm in names:
                self.printer.addItem(nm + ("  (default)" if nm == default else ""), nm)
            if not names:
                self.printer.addItem("Default printer", "")
            self.printer.setToolTip("The printers CUPS knows. Add printers in your desktop's "
                                    "printer settings.")
            lay.addRow("Printer:", self.printer)
            self.copies = QSpinBox()
            self.copies.setRange(1, 99)
            self.copies.setToolTip("How many copies of each file.")
            lay.addRow("Copies:", self.copies)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText("Print")
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            lay.addRow(bb)

        def choice(self):
            return self.printer.currentData() or "", self.copies.value()
    return _PrintDialog


def PrintDialog(parent, what):          # noqa: N802 - built lazily (Qt only when needed)
    return _dialog_class()(parent, what)
