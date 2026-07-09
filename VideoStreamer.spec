# -*- mode: python ; coding: utf-8 -*-
"""
VideoStreamer.spec
PyInstaller ビルド設定

使い方:
    pyinstaller VideoStreamer.spec

出力: dist/VideoStreamer.exe (Windows) / dist/VideoStreamer (Linux)
"""

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ["ui.py"],
    pathex=[],
    binaries=[],
    datas=[
        # static/ フォルダを同梱 (index.html)
        ("static", "static"),
        # server.py を同梱 (ui.py がサブプロセスで起動する)
        ("server.py", "."),
    ],
    hiddenimports=[
        "flask",
        "flask.templating",
        "werkzeug",
        "werkzeug.serving",
        "werkzeug.routing",
        "jinja2",
        "click",
        "qrcode",
        "PIL",
        "PIL.ImageTk",
        "tkinter",
        "tkinter.ttk",
        "tkinter.scrolledtext",
        "tkinter.messagebox",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="VideoStreamer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,       # Tkinter アプリなのでコンソール非表示
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Windows 用アイコン (用意する場合)
    # icon="icon.ico",
)
