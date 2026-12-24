# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Look-and-feel check on a real Windows desktop (test builds only, from source).

Runs Caracal for Windows on the runner's real desktop (not offscreen) and prints to the
log: the Qt style, which icon names don't resolve, whether file icons come from Windows,
whether files reach other programs (clipboard as CF_HDROP, and a real drag into another
process), plus screenshots as base64 PNG between ===PNG name=== / ===END=== lines (the
log is the only output: no artifacts)."""

import base64
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)


def say(*a):
    print(*a, flush=True)


TARGET = r'''
import sys
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import Qt
out = sys.argv[1]
class T(QLabel):
    def __init__(self):
        super().__init__("Drop here")
        self.setAlignment(Qt.AlignCenter)
        self.setAcceptDrops(True)
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
    def dragEnterEvent(self, e):
        e.acceptProposedAction()
    def dragMoveEvent(self, e):
        e.acceptProposedAction()
    def dropEvent(self, e):
        md = e.mimeData()
        with open(out, "w", encoding="utf-8") as fh:
            fh.write("formats=%r\nurls=%r\naction=%r\n" % (
                md.formats(), [u.toLocalFile() for u in md.urls()], e.proposedAction()))
        e.acceptProposedAction()
        QApplication.instance().quit()
app = QApplication(sys.argv)
t = T()
t.setGeometry(int(sys.argv[2]), int(sys.argv[3]), 260, 200)
t.show()
open(out + ".ready", "w").close()
app.exec()
'''

INJECT = r'''
import ctypes, sys, time
ctypes.windll.user32.SetProcessDPIAware()
u = ctypes.windll.user32
x1, y1, x2, y2 = map(int, sys.argv[1:5])
time.sleep(1.5)
u.SetCursorPos(x1, y1); time.sleep(0.3)
u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.3)   # left down
for i in range(1, 41):
    u.SetCursorPos(x1 + (x2 - x1) * i // 40, y1 + (y2 - y1) * i // 40)
    time.sleep(0.04)
time.sleep(0.8)
u.mouse_event(0x0004, 0, 0, 0, 0)                     # left up
'''


def main():
    tmp = tempfile.mkdtemp(prefix="caracal-look-")
    for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                     ("XDG_CACHE_HOME", "cache"), ("XDG_STATE_HOME", "state")):
        os.environ[var] = os.path.join(tmp, sub)
        os.makedirs(os.environ[var], exist_ok=True)
    docs = os.path.join(tmp, "Documents")
    os.makedirs(os.path.join(docs, "Projects"), exist_ok=True)
    for name, data in (("notes.txt", b"hello"), ("report.docx", b"PK"), ("photo.png", b""),
                       ("data.csv", b"a,b"), ("archive.zip", b"PK"), ("page.html", b"<p>"),
                       ("script.py", b"print()"), ("drag me.txt", b"drag")):
        with open(os.path.join(docs, name), "wb") as fh:
            fh.write(data)

    from PySide6.QtCore import QCoreApplication, QEventLoop, QSettings, QTimer, QFileInfo
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication, QFileIconProvider, QStyleFactory
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.path.join(tmp, "settings"))
    QCoreApplication.setOrganizationName("caracal-look")
    app = QApplication(["caracal"])
    app.setQuitOnLastWindowClosed(False)

    def spin(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def shot(name):
        try:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            pm = QGuiApplication.primaryScreen().grabWindow(0)
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            pm.save(buf, "PNG")
            say("===PNG %s===" % name)
            for line in textwrap.wrap(base64.b64encode(bytes(ba)).decode(), 4000):
                say(line)
            say("===END===")
        except Exception as e:
            say("screenshot %s failed: %s" % (name, e))

    say("Qt style:", app.style().name(), "available:", QStyleFactory.keys())
    say("icon theme:", repr(QIcon.themeName()), "fallback:", repr(QIcon.fallbackThemeName()),
        "search paths:", QIcon.themeSearchPaths())
    say("screen:", QGuiApplication.primaryScreen().geometry(),
        "dpr:", QGuiApplication.primaryScreen().devicePixelRatio())

    import caracal
    say("Caracal", caracal.__version__)
    from caracal.explorer import theme
    theme.get()                                  # installs the Windows look
    from caracal.win import look, assoc
    say("glyph font:", repr(look.glyph_font()), "accent:", look.accent(),
        "theme accent:", theme.get().data.get("accent"))
    for ext in ("txt", "docx", "png", "zip", "py", "csv", ""):
        say("type %-5s %r" % (ext, look.type_name(ext)))
    for n in ("notes.txt", "photo.png", "page.html"):
        say("open with %s: %s" % (n, ", ".join("%s%s [%s]" % (h.name, "*" if h.default else "", h.cls)
                                                for h in assoc.handlers(os.path.join(docs, n)))))
    for n in ("folder", "computer", "user-trash", "network-workgroup", "folder-documents",
              "drive-harddisk", "folder-remote", "text-x-python", "view-list-details", "tag"):
        i = QIcon.fromTheme(n)
        say("icon %-20s null=%s sizes=%s" % (n, i.isNull(), [s.width() for s in i.availableSizes()]))
    names = set()
    for dirpath, _d, files in os.walk(os.path.join(ROOT, "caracal")):
        for f in files:
            if f.endswith(".py"):
                with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                    s = fh.read()
                names |= set(re.findall(r'fromTheme\(\s*"([^"]+)"', s))
    for _slot, (_desc, ns) in theme.ICON_SLOTS.items():
        names |= set(ns)
    missing = sorted(n for n in names if QIcon.fromTheme(n).isNull())
    say("icon names: %d used, %d missing on Windows:" % (len(names), len(missing)))
    say("  " + " ".join(missing))
    slots_std = []
    t = theme.get()
    for slot, (_desc, ns) in theme.ICON_SLOTS.items():
        if not t._file(slot) and all(QIcon.fromTheme(n).isNull() for n in ns):
            slots_std.append(slot)
    say("slots with no theme icon (Qt style fallback or blank):", " ".join(slots_std))

    prov = QFileIconProvider()
    generic = prov.icon(QFileIconProvider.File).cacheKey()
    for n in ("notes.txt", "report.docx", "photo.png", "archive.zip"):
        real = prov.icon(QFileInfo(os.path.join(docs, n)))
        by_name = t.name_icon(n, False)
        say("file icon %-12s real-path %s, by-name %s" % (
            n, "generic" if real.cacheKey() == generic else "own",
            "generic" if by_name.cacheKey() == generic else
            ("null" if by_name.isNull() else "own")))

    from caracal.win import controller
    ctl = controller.WinController(start_in_tray=True)
    ctl.open_explorer(docs)
    spin(2000)
    w = ctl.explorers[-1]
    w.setGeometry(0, 0, 700, 560)
    w.raise_()
    w.activateWindow()
    spin(1500)
    shot("explorer")

    # Extra large and Large icons: real pictures (big and tiny) next to plain file types
    try:
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
        for name, wh in (("landscape.png", (1200, 800)), ("tiny.png", (40, 40))):
            img = QImage(wh[0], wh[1], QImage.Format_RGB32)
            p = QPainter(img)
            g = QLinearGradient(0, 0, wh[0], wh[1])
            g.setColorAt(0, QColor("#1d6fd8"))
            g.setColorAt(1, QColor("#f0a030"))
            p.fillRect(img.rect(), g)
            p.end()
            img.save(os.path.join(docs, name))
        w.refresh()
        for mode in ("xl", "large"):
            w.set_view(mode)
            spin(3500)
            shot("explorer-" + mode)
        w.set_view("details")
        spin(800)
    except Exception:
        import traceback
        say("big icons failed:", traceback.format_exc())

    # context menu on a file
    try:
        drag_file = os.path.join(docs, "drag me.txt")
        w.select_paths([drag_file])
        spin(300)
        view = w.current_view()
        idx = view.currentIndex()
        rect = view.visualRect(idx)

        def grab_and_close():
            shot("context-menu")
            pop = QApplication.activePopupWidget()
            if pop:
                pop.close()
        QTimer.singleShot(1200, grab_and_close)
        w._view_menu_at(view, rect.center())
    except Exception as e:
        say("context menu failed:", repr(e))
    spin(500)

    # files on the clipboard as other programs see them (CF_HDROP)
    try:
        import ctypes
        from ctypes import wintypes
        md = w.model.mimeData([w.model.index_for_path(os.path.join(docs, "notes.txt"))])
        QApplication.clipboard().setMimeData(md)
        spin(300)
        u, s32 = ctypes.windll.user32, ctypes.windll.shell32
        u.GetClipboardData.restype = wintypes.HANDLE
        s32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        u.OpenClipboard(None)
        has = u.IsClipboardFormatAvailable(15)
        got = ""
        if has:
            h = u.GetClipboardData(15)
            buf = ctypes.create_unicode_buffer(1024)
            s32.DragQueryFileW(h, 0, buf, 1024)
            got = buf.value
        u.CloseClipboard()
        say("clipboard CF_HDROP:", bool(has), repr(got))
    except Exception as e:
        say("clipboard check failed:", repr(e))

    # a real drag into another program
    try:
        out = os.path.join(tmp, "dropped.txt")
        tx, ty = 720, 300
        tscript = os.path.join(tmp, "target.py")
        with open(tscript, "w") as fh:
            fh.write(TARGET)
        iscript = os.path.join(tmp, "inject.py")
        with open(iscript, "w") as fh:
            fh.write(INJECT)
        target = subprocess.Popen([sys.executable, tscript, out, str(tx), str(ty)])
        for _ in range(60):
            if os.path.exists(out + ".ready"):
                break
            spin(250)
        spin(1000)
        w.select_paths([drag_file])
        spin(300)
        view = w.current_view()
        idx = view.currentIndex()
        r = view.visualRect(idx)
        p = view.viewport().mapToGlobal(r.center())
        dpr = w.devicePixelRatioF()
        x1, y1 = int(p.x() * dpr), int(p.y() * dpr)
        x2, y2 = int((tx + 130) * dpr), int((ty + 100) * dpr)
        say("drag from %d,%d (%s) to %d,%d" % (x1, y1, idx.data(), x2, y2))
        shot("before-drag")
        inj = subprocess.Popen([sys.executable, iscript, str(x1), str(y1), str(x2), str(y2)])
        for _ in range(60):
            spin(250)
            if inj.poll() is not None and (os.path.exists(out) or target.poll() is not None):
                break
        spin(1500)
        if os.path.exists(out):
            with open(out, encoding="utf-8") as fh:
                say("DRAG RESULT:\n" + fh.read())
        else:
            say("DRAG RESULT: nothing dropped on the other program")
            shot("after-drag")
        target.kill()
        # and onto a folder inside Caracal (the shell's data must come back in as files)
        notes = os.path.join(docs, "notes.txt")
        w.select_paths([notes])
        spin(300)
        idx = view.currentIndex()
        p1 = view.viewport().mapToGlobal(view.visualRect(idx).center())
        pidx = w.model.index_for_path(os.path.join(docs, "Projects"))
        p2 = view.viewport().mapToGlobal(view.visualRect(pidx).center())
        inj = subprocess.Popen([sys.executable, iscript, str(int(p1.x() * dpr)), str(int(p1.y() * dpr)),
                                str(int(p2.x() * dpr)), str(int(p2.y() * dpr))])
        for _ in range(40):
            spin(250)
            if inj.poll() is not None:
                break
        spin(3000)
        say("INTERNAL DROP: in Projects=%s, still here=%s" % (
            os.path.exists(os.path.join(docs, "Projects", "notes.txt")), os.path.exists(notes)))
    except Exception as e:
        import traceback
        say("drag test failed:", traceback.format_exc())

    # Preferences → Appearance
    try:
        from caracal.dialogs import PreferencesDialog
        d = PreferencesDialog(ctl.settings, w)
        d.move(40, 40)
        d.show()
        d.pages.show_page("Appearance")
        spin(800)
        shot("preferences")
        say("preferences save:", d.save_without_closing())
        d.reject()
    except Exception:
        import traceback
        say("preferences failed:", traceback.format_exc())

    # dark mode as Windows draws it
    try:
        w.set_theme_mode("dark")
        spin(1000)
        shot("explorer-dark")
    except Exception as e:
        say("dark failed:", repr(e))
    # App icon → File Explorer's icon: Caracal's shortcuts follow, Notepad's doesn't
    try:
        import subprocess as sp
        import tempfile as tf
        from caracal.win import shortcuts
        sd = tf.mkdtemp(prefix="caracal-lnk-")
        exe = os.path.join(sd, "Caracal.exe")         # the filter wants Caracal.exe
        open(exe, "wb").close()
        mk = ("$ws = New-Object -ComObject WScript.Shell; "
              "$a = $ws.CreateShortcut('{d}\\Caracal.lnk'); $a.TargetPath = '{e}'; $a.Save(); "
              "$b = $ws.CreateShortcut('{d}\\Notepad.lnk'); $b.TargetPath = '{e}'; "
              "$b.Arguments = '--edit'; $b.Save()").format(d=sd, e=exe)
        sp.run(["powershell", "-NoProfile", "-Command", mk], capture_output=True, timeout=60)
        shortcuts.shortcut_dirs = lambda: [sd]
        shortcuts.apply(shortcuts.EXPLORER_ICON)
        rd = ("$ws = New-Object -ComObject WScript.Shell; foreach ($n in 'Caracal','Notepad') "
              "{{ $s = $ws.CreateShortcut('{d}\\' + $n + '.lnk'); "
              "Write-Output ($n + ' icon: ' + $s.IconLocation) }}").format(d=sd)
        out = sp.run(["powershell", "-NoProfile", "-Command", rd], capture_output=True,
                     text=True, timeout=60).stdout
        say("shortcut icons:", out.strip().replace("\n", " | "))
    except Exception:
        import traceback
        say("shortcut icons failed:", traceback.format_exc())
    say("done")
    os._exit(0)


if __name__ == "__main__":
    main()
