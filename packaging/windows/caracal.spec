# -*- mode: python -*-
# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
# PyInstaller recipe for Caracal for Windows. A folder build (not one-file): Caracal starts
# fast every time (Win+E, double-clicked folders), and the installer wraps the folder.
# Run from the repository root: pyinstaller packaging/windows/caracal.spec

import os

ROOT = os.path.abspath(".")

a = Analysis(
    [os.path.join(ROOT, "packaging", "windows", "launch.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "data", "icons"), os.path.join("data", "icons")),
        (os.path.join(ROOT, "CHANGELOG.md"), "."),
        (os.path.join(ROOT, "LICENSE"), "."),
        (os.path.join(ROOT, "NOTICE"), "."),
        (os.path.join(ROOT, "THIRD_PARTY_LICENSES.md"), "."),
    ],
    hiddenimports=["PySide6.QtSvg", "PySide6.QtMultimedia", "PySide6.QtPrintSupport",
                   "caracal.win.smoke", "yaml",
                   "cryptography.hazmat.primitives.ciphers.aead"],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtSql",
              "PySide6.QtTest", "PySide6.QtDesigner", "gi"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Caracal",
    icon=os.path.join(ROOT, "build", "caracal.ico"),
    console=False,
    version=os.path.join(ROOT, "build", "version-info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="Caracal")
