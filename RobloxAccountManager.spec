# -*- mode: python ; coding: utf-8 -*-
"""Windows onefile build; preserve helper dispatch and WebView2 runtime assets."""
import glob
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs


datas = [("THIRD_PARTY_NOTICES.txt", ".")]
datas += [(path, "licenses") for path in glob.glob("licenses/*") if os.path.isfile(path)]
# The animated window is plain files served by an in-process HTTP server, so the
# HTML/CSS/JS tree has to travel with the exe (webui_server resolves it next to
# the module, which is _MEIPASS/ram_app/webui once frozen).
datas += [("ram_app/webui", "ram_app/webui")]
binaries = []
for package, subdir in (("webview", "lib"), ("webview", "js"), ("pythonnet", None)):
    datas += collect_data_files(package, subdir=subdir)
for package in ("webview", "pythonnet", "clr_loader"):
    binaries += collect_dynamic_libs(package)

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "clr",
        "clr_loader",
        "pythonnet",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "ram_app.i18n",
        "ram_app.customization",
        "ram_app.settings_dialog",
        "ram_app.session_health", "ram_app.workflow",
        "ram_app.webapp", "ram_app.webbridge", "ram_app.webui_server",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="RobloxAccountManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
