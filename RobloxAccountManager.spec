# -*- mode: python ; coding: utf-8 -*-
"""Windows build; preserve helper dispatch and WebView2 runtime assets.

Onedir (not onefile) is deliberate: onefile extracts to %TEMP%\\_MEIxxxxx and
users hit "Tcl data directory ..._tcl_data not found" when that extraction
is disturbed by antivirus or temp cleanup. Onedir keeps _internal beside
the EXE so nothing is extracted at startup. Set RAM_ONEFILE=1 to build the
single-file EXE instead (self-extracts to %TEMP% at each start): Tcl/Tk data
is bundled explicitly either way, and release CI probes --self-check (a real
Tcl interpreter) on the built EXE before publishing.
"""
import glob
import os
import sys

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)


datas = [("THIRD_PARTY_NOTICES.txt", ".")]
datas += [(path, "licenses") for path in glob.glob("licenses/*") if os.path.isfile(path)]
binaries = []
for package, subdir in (("webview", "lib"), ("webview", "js"), ("pythonnet", None)):
    datas += collect_data_files(package, subdir=subdir)
for package in ("webview", "pythonnet", "clr_loader"):
    binaries += collect_dynamic_libs(package)

# Tkinter runtime data, added explicitly: pyi_rth_tkinter raises
# FileNotFoundError at startup when _tcl_data/_tk_data are absent.
_tcl_base = os.path.join(sys.base_prefix, "tcl")
for _src_name, _dest_name in (("tcl8.6", "_tcl_data"), ("tk8.6", "_tk_data")):
    _src_dir = os.path.join(_tcl_base, _src_name)
    if os.path.isdir(_src_dir):
        datas.append((_src_dir, _dest_name))
for _dll_name in ("tcl86t.dll", "tk86t.dll"):
    _dll_path = os.path.join(_tcl_base, _dll_name)
    if os.path.isfile(_dll_path):
        binaries.append((_dll_path, "."))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    # http.client/SSL encode URL hosts with the idna codec at runtime.
    # Codec modules load lazily, so static analysis misses them and the
    # frozen EXE then fails EVERY request with LookupError("unknown
    # encoding: idna"). Bundle the whole encodings package explicitly.
    hiddenimports=[
        "encodings.idna",
        "clr",
        "clr_loader",
        "pythonnet",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "ram_app.i18n",
        "ram_app.customization",
        "ram_app.settings_dialog",
    ] + collect_submodules("encodings"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

_exe_kwargs = dict(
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

if os.environ.get("RAM_ONEFILE") == "1":
    # Single-file EXE: binaries+datas go inside the bootloader archive.
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        exclude_binaries=False,
        **_exe_kwargs,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        **_exe_kwargs,
    )

    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="RobloxAccountManager",
    )
