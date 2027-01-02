# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""`Caracal.exe --smoke-test [log file]`: start the real Windows app offscreen (controller,
Explorer on a local folder and a drive root, This PC, Network, Preferences, Notepad,
Map network drive, search, copy and Recycle Bin, the shell switches) and fail on any Python
error. The release build runs it against the built .exe before publishing, so a Windows
build that can't start never reaches anyone. Output goes to the log file (a windowed .exe
has no console) and to stdout."""

import os
import shutil
import sys
import tempfile
import traceback

errors = []
_log = []


def say(text):
    _log.append(text)
    try:
        print(text, flush=True)
    except Exception:
        pass


def run():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    tmp = tempfile.mkdtemp(prefix="caracal-smoke-")
    for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                     ("XDG_CACHE_HOME", "cache"), ("XDG_STATE_HOME", "state")):
        os.environ[var] = os.path.join(tmp, sub)
        os.makedirs(os.environ[var], exist_ok=True)
    docs = os.path.join(tmp, "Documents")
    os.makedirs(os.path.join(docs, "Sub folder"), exist_ok=True)
    with open(os.path.join(docs, "notes.md"), "w", encoding="utf-8") as fh:
        fh.write("# Notes\n")
    log_path = next((a for a in sys.argv[sys.argv.index("--smoke-test") + 1:]
                     if not a.startswith("--")), "") if "--smoke-test" in sys.argv else ""

    def hook(*exc):
        errors.append("".join(traceback.format_exception(*exc)))
    sys.excepthook = hook

    from PySide6.QtCore import QCoreApplication, QEventLoop, QSettings, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    # settings in a throwaway place, never the user's registry
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.path.join(tmp, "settings"))
    QCoreApplication.setOrganizationName("caracal-smoke")
    app = QApplication(["caracal", "--smoke-test"])
    app.setQuitOnLastWindowClosed(False)
    QMessageBox.exec = lambda self: 0
    for name in ("warning", "information", "critical", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.No))

    def spin(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def step(label, fn):
        try:
            fn()
            say("ok   " + label)
        except Exception:
            errors.append("%s:\n%s" % (label, traceback.format_exc()))
            say("FAIL " + label)

    def check(label, cond, detail=""):
        if cond:
            say("ok   " + label)
        else:
            errors.append("%s %s" % (label, detail))
            say("FAIL %s %s" % (label, detail))

    import caracal
    from caracal import paths as pth
    say("Caracal for Windows %s from %s (frozen=%s)" % (
        caracal.__version__, os.path.dirname(caracal.__file__), getattr(sys, "frozen", False)))
    from caracal import updater
    from caracal.win import controller, netdrives, volumes
    ctl = None

    def start():
        nonlocal ctl
        ctl = controller.WinController(start_in_tray=True)
    step("controller", start)
    check("drive letters", bool(volumes.letters()) or sys.platform != "win32", str(volumes.letters()))
    step("mapped drives", lambda: say("     %d mapped drive(s)" % len(netdrives.load_drives())))
    if ctl is not None:
        step("explorer window", lambda: ctl.open_explorer(docs))
        spin(1500)
        w = ctl.explorers[-1] if ctl.explorers else None
        check("explorer opened", w is not None)
        if w is not None:
            root = pth.root_of(docs)
            for page in ("caracal:home", "caracal:thispc", "caracal:network", "caracal:recent",
                         root, docs):
                step("go " + page, lambda p=page: w.go(p))
                spin(400)
            check("location is native", w.current_location() == docs,
                  "%r != %r" % (w.current_location(), docs))
            step("address bar", lambda: w.address.set_location(docs) if hasattr(w, "address")
                 else None)
            step("up from a drive root", lambda: (w.go(root), spin(300), w.up()))
            spin(300)
            check("up from the root goes to This PC", w.current_location() == "caracal:thispc",
                  repr(w.current_location()))
            step("back to documents", lambda: w.go(docs))
            spin(800)
            step("command list", lambda: w.commands())
            step("split view", lambda: (w.set_split(True), spin(300), w.set_split(False)))
            notes = os.path.join(docs, "notes.md")
            step("quick look", lambda: (w.select_paths([notes]), spin(300), w.quick_look(),
                                        spin(500), w.quick_look()))
            dest = os.path.join(docs, "Sub folder")
            step("copy a file", lambda: w.run_op("copy", [notes], dest))
            for _ in range(20):
                spin(250)
                if os.path.exists(os.path.join(dest, "notes.md")):
                    break
            check("copied", os.path.exists(os.path.join(dest, "notes.md")))
            junk = os.path.join(docs, "junk.txt")
            with open(junk, "w") as fh:
                fh.write("x")
            step("recycle bin", lambda: w.run_op("trash", [junk]))
            for _ in range(20):
                spin(250)
                if not os.path.exists(junk):
                    break
            check("moved to the Recycle Bin", not os.path.exists(junk))

        def prefs():
            from caracal.dialogs import PreferencesDialog
            d = PreferencesDialog(ctl.settings, w)
            d.show()
            d.pages.search.setText("copy")
            d.pages.search.setText("")
            d.pages.show_page("Appearance")
            if d.save_without_closing() is False:     # OK did nothing in 5.7
                raise AssertionError("Preferences didn't save")
            d.reject()
        step("preferences", prefs)

        def duplicates():
            """Two copies: found by a background check, one goes to the Recycle Bin."""
            from unittest import mock
            from caracal.explorer import dupesui
            folder = os.path.join(docs, "dupes")
            os.makedirs(folder)
            data = os.urandom(400_000)
            for n in ("a.bin", "a (1).bin"):
                with open(os.path.join(folder, n), "wb") as fh:
                    fh.write(data)
            dlg = dupesui.SetupDialog(w, [folder])
            dlg.preset.setCurrentIndex(3)
            dlg._use_preset(3)
            dlg.min_kb.setValue(1)
            dlg.start()
            job = dlg.job
            for _ in range(100):
                if job.groups is not None:
                    break
                spin(100)
            if not job.groups or len(job.groups[0].files) != 2:
                raise AssertionError("not found: %r, %s" % (job.groups, job.task.detail))
            res = job.window
            res.tick("shortest")
            res.verify.setChecked(True)
            with mock.patch.object(res, "_sure", return_value=True):
                res.remove_ticked()
                for _ in range(100):
                    if res.removal is None:
                        break
                    spin(100)
            left = os.listdir(folder)
            job.discard()
            if left != ["a.bin"]:
                raise AssertionError("left: %r" % left)
            from caracal import dupcheck
            if os.listdir(dupcheck.journal_dir()):
                raise AssertionError("journal left behind")
        step("find duplicate files", duplicates)

        def mapdlg():
            from caracal.win.mapdialog import MapDriveDialog, remote_from
            d = MapDriveDialog(w, r"\\nas\media")
            d.show()
            d.reject()
            r = remote_from("nfs", "nas:/export/media")[0]
            if r != r"\\nas\export\media":
                raise AssertionError(r)
        step("map network drive dialog", mapdlg)

        def notepad():
            from caracal.editor import window as notepad_w
            cfg = os.path.join(docs, "config.json")
            with open(cfg, "w") as fh:
                fh.write('{"a": 1,}\n')
            n = notepad_w.open_paths([cfg])
            spin(600)
            doc = n.doc()
            if not doc.problems:
                errors.append("notepad: the trailing comma in config.json wasn't reported")
            doc.fix_all()
            doc.format_document()
            n.findbar.open(True)
            n.close()
        step("notepad", notepad)
        step("search window", lambda: (ctl.open_search("notes", docs), spin(800)))
        step("index status", lambda: None)
        step("refresh", ctl.refresh)

        def indexed_search():
            """Index the Documents folder, then search inside it from Explorer (in 7.5 and
            before, searching an indexed folder found nothing on Windows)."""
            from caracal import indexdb
            ctl.index.add_folder(docs)
            for _ in range(60):
                spin(250)
                conn = indexdb.connect(readonly=True)
                if conn is not None:
                    try:
                        q = indexdb.parse_query("notes")
                        q.folder = docs
                        found = indexdb.search(conn, q)[0]
                    except Exception:
                        found = []
                    finally:
                        conn.close()
                    if found:
                        break
            else:
                raise AssertionError("the index never found notes.md in %s" % docs)
            if w is None:
                return
            w.go(docs)
            spin(500)
            w.search.setText("notes")
            w.run_search()
            spin(1500)
            names = [w.results_model.item(r, 0).text()
                     for r in range(w.results_model.rowCount())]
            if "notes.md" not in names:
                raise AssertionError("Explorer search in an indexed folder: %r" % names)
            proc = getattr(ctl.index, "_proc", None)
            if getattr(ctl.index, "worker_error", None) or proc is None or not proc.alive():
                raise AssertionError("the index worker process didn't run: %s"
                                     % getattr(ctl.index, "worker_error", "not started"))
            say("     index worker process %d" % proc.proc.pid)
            w._end_search(clear_box=True)
        step("index a folder and search it", indexed_search)

        def update_check():
            """The real update check over HTTPS (the frozen app's TLS backend) and the
            Windows installer in the latest release."""
            from PySide6.QtNetwork import QSslSocket
            if not QSslSocket.supportsSsl():
                raise AssertionError("no TLS backend in the build: %s"
                                     % QSslSocket.availableBackends())
            up = ctl.updates
            if getattr(sys, "frozen", False) and up.kind != "win":
                raise AssertionError("install kind %r, not win" % up.kind)
            up.check(manual=True)
            for _ in range(80):
                spin(250)
                if not up._checking:
                    break
            err = up.cache.get("error", "")
            if err and "rate limit" not in err:
                raise AssertionError(err)
            rel = up.cache.get("release")
            # (the release being built is published before its installer is uploaded)
            if rel and rel.get("version") != caracal.__version__ and \
                    not updater.pick_assets(rel, "win"):
                raise AssertionError("no Windows installer in release %s" % rel.get("version"))
            say("     update check: %s" % (err or "ok, latest %s" % (rel or {}).get("version")))
        step("update check over HTTPS", update_check)

        def volume_boost():
            """Over 100 %: quick look takes the player's sound as it plays (Booster). Says
            which media backend the build has and whether any sound reached it."""
            import glob
            import math
            import struct
            import tempfile
            import wave
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from caracal.explorer import quicklook
            import PySide6
            base = os.path.dirname(PySide6.__file__)
            plugins = sorted(os.path.basename(f) for f in
                             glob.glob(os.path.join(base, "**", "multimedia", "*.dll"),
                                       recursive=True))
            ffdlls = sorted(os.path.basename(f) for f in
                            glob.glob(os.path.join(base, "av*.dll")) +
                            glob.glob(os.path.join(base, "sw*.dll")))
            say("     media plugins %s, ffmpeg dlls %s, QT_MEDIA_BACKEND=%r" % (
                plugins, ffdlls, os.environ.get("QT_MEDIA_BACKEND")))
            path = os.path.join(tempfile.mkdtemp(), "tone.wav")
            with wave.open(path, "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(b"".join(struct.pack("<hh", v, v) for v in (
                    int(8000 * math.sin(i / 44100 * 2 * math.pi * 440))
                    for i in range(44100 * 4))))
            pl = QMediaPlayer()
            pl.setAudioOutput(QAudioOutput(pl))
            got = []
            try:
                b = quicklook.Booster(pl)
                say("     boost format %d Hz x%d %s" % (b.fmt.sampleRate(), b.fmt.channelCount(),
                                                       b.kind))
                out = b.out
            except Exception as exc:  # noqa: BLE001 - no sound card on the runner
                from PySide6.QtMultimedia import QAudioBufferOutput
                say("     no boost sink (%s): checking the player alone" % exc)
                b, out = None, QAudioBufferOutput(pl)
            import threading
            main = threading.get_ident()
            threads_seen = set()
            out.audioBufferReceived.connect(
                lambda buf: (got.append(buf.byteCount()),
                             threads_seen.add("UI" if threading.get_ident() == main
                                              else "player's own")))
            pl.setAudioBufferOutput(out)         # as quick look does: wired up before playing
            if b is not None:
                b.active, b.gain = True, 2.0
            pl.setSource(QUrl.fromLocalFile(path))
            pl.play()
            for _ in range(12):
                spin(250)
            say("     boost: %d sound buffers in 3 s on the %s thread (%s, state %s)" % (
                len(got), "/".join(sorted(threads_seen)) or "-",
                pl.errorString() or "no error", pl.playbackState()))
            if b is not None:
                say("     boost sink: %s (%d bytes played, as %d Hz x%d %s)" % (
                    b.problem() or "playing", b.wrote, b.fmt.sampleRate(),
                    b.fmt.channelCount(), b.kind))
            pl.stop()
            if b is not None:
                b.stop()
        step("volume boost (sound past 100 %)", volume_boost)

    def shell_switches():
        from caracal.win import shell
        if sys.platform != "win32":
            return
        before = (shell.folders_enabled(), shell.autostart_enabled())
        shell.set_folders(True)
        assert shell.folders_enabled() and shell.win_e_enabled()
        shell.set_folders(before[0])
        assert shell.folders_enabled() == before[0]
        shell.set_autostart(True)
        assert shell.autostart_enabled()
        shell.set_autostart(before[1])
    step("open folders in Caracal on/off", shell_switches)

    def windows_look():
        """File Explorer's icons and type names, Open with, and the shell's drag data."""
        if sys.platform != "win32":
            return
        from caracal.win import assoc, dragdrop, look
        notes = os.path.join(docs, "notes.md")
        for what, value in (("file icon", look.ext_icon("txt")), ("folder icon", look.folder_icon()),
                            ("This PC icon", look.place_icon("this-pc")),
                            ("type name", look.type_name("txt"))):
            if not value:
                raise AssertionError("no %s" % what)
        assoc.handlers(notes)
        obj = dragdrop.data_object([notes])
        if not obj:
            raise AssertionError("no shell drag data")
        dragdrop._release(obj)
    step("Windows icons, types, Open with and drag data", windows_look)
    spin(1000)
    if ctl is not None:
        ctl.index.stop()

    def index_encryption():
        """The real DPAPI and the encrypted index lifecycle (after the app's own index
        stopped and wiped its working copy)."""
        import sqlite3
        from caracal import indexstore
        from caracal.win import dpapi
        if sys.platform != "win32":
            return
        if dpapi.unprotect(dpapi.protect(b"caracal")) != b"caracal":
            raise AssertionError("DPAPI round trip")
        if not indexstore.crypto_available():
            raise AssertionError("cryptography is missing from the build")
        indexstore._state.update(mode=None, note="")
        indexstore.set_chosen_mode("encrypted")
        if indexstore.effective_mode() != "encrypted":
            raise AssertionError("mode %s: %s" % (indexstore.effective_mode(), indexstore.note()))
        rt = indexstore.active_path()
        con = sqlite3.connect(rt)
        con.execute("CREATE TABLE IF NOT EXISTS smoke(v TEXT)")
        con.execute("INSERT INTO smoke VALUES('smoke-secret-name')")
        con.commit()
        con.close()
        if not indexstore.save():
            raise AssertionError("save failed")
        with open(indexstore.encrypted_path(), "rb") as fh:
            if b"smoke-secret-name" in fh.read():
                raise AssertionError("snapshot isn't encrypted")
        indexstore.end_session()
        if os.path.exists(rt):
            raise AssertionError("working copy left behind")
        indexstore._state.update(mode=None, note="")
        con = sqlite3.connect(indexstore.active_path())
        rows = con.execute("SELECT v FROM smoke").fetchall()
        con.close()
        if rows != [("smoke-secret-name",)]:
            raise AssertionError("not restored: %r" % rows)
        indexstore.end_session()
    step("index encryption (DPAPI)", index_encryption)
    if errors:
        say("\nSMOKE TEST FAILED (%d problem%s):\n" % (len(errors), "" if len(errors) == 1 else "s"))
        for e in errors:
            say(e)
    else:
        say("Smoke test passed.")
    if log_path:
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(_log) + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    os._exit(1 if errors else 0)
