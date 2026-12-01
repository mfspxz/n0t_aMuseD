# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: single-file standalone n0t_aMuseD.
# Build (from the repo root):
#   .venv\Scripts\pyinstaller packaging\n0t_aMuseD.spec --distpath dist --workpath build
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

SRC = os.path.abspath(os.path.join(SPECPATH, "..", "src"))

datas = []
binaries = []
hiddenimports = []

for pkg in ("wsgidav", "cheroot", "curl_cffi", "noiseprotocol", "google.protobuf"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Noise-protocol descriptor blobs and gateway routes table.
sys.path.insert(0, SRC)
datas += collect_data_files(
    "muse_drive", includes=["gateway/*.bin", "gateway/*.json"]
)

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[SRC],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["muse_drive.cli", "muse_drive.wizard", "muse_drive.gateway"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="n0t_aMuseD",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
