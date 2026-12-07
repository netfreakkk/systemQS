# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Origin Island v3 standalone bundle."""

import glob
import os
import shutil
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

winsdk_datas, winsdk_bins, winsdk_hidden = collect_all("winsdk")
# Drop .pyi stubs from winsdk_datas to keep installer compact
winsdk_datas = [(src, dst) for (src, dst) in winsdk_datas if not src.lower().endswith(".pyi")]

hidden = [
    "island",
    "island.backend",
    "island.config",
    "island.desktop_widgets",
    "island.display",
    "island.glass",
    "island.icons",
    "island.phone_bridge",
    "island.settings_window",
    "island.taskbar",
    "island.theme",
    "island.wallpaper",
    "island.widgets",
    "island.window",
    "island.workers",
    "PyQt6.QtMultimedia",
    "PyQt6.QtMultimediaWidgets",
    "PyQt6.QtSvg",
    "PyQt6.QtNetwork",
    "pycaw",
    "pycaw.pycaw",
    "comtypes",
    "comtypes.stream",
    "wmi",
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "win32com",
    "pythoncom",
    "pywintypes",
    "screen_brightness_control",
    "qrcode",
    "qrcode.image.pil",
    "PIL",
    "PIL.Image",
    "psutil",
] + winsdk_hidden + collect_submodules("screen_brightness_control") + collect_submodules("pycaw")

excludes = [
    "tkinter",
    "customtkinter",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "IPython",
    "PyQt6.QtWebEngineCore",
    "PyQt6.QtWebEngineWidgets",
    "PyQt6.QtQuick",
    "PyQt6.QtQuickWidgets",
    "PyQt6.QtQml",
    "PyQt6.Qt3DCore",
    "PyQt6.Qt3DRender",
    "PyQt6.QtPdf",
    "PyQt6.QtSql",
    "PyQt6.QtTest",
    "PyQt6.QtBluetooth",
    "PyQt6.QtDesigner",
    "PyQt6.QtHelp",
]

a = Analysis(
    [os.path.join(ROOT, "quick_settings.pyw")],
    pathex=[ROOT],
    binaries=winsdk_bins,
    datas=winsdk_datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OriginIsland",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=os.path.join(SPECPATH, "OriginIsland.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="OriginIsland",
)
