import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

from dms.version import __version__


APP_NAME = os.environ.get("FASTGRAPH_APP_NAME", "FastGraph Beta").strip() or "FastGraph Beta"
BUNDLE_ID = (
    os.environ.get("FASTGRAPH_BUNDLE_ID", "com.dms.fastgraph").strip()
    or "com.dms.fastgraph"
)

BRAND_PLUGIN = os.environ.get("FASTGRAPH_BRAND_PLUGIN", "").strip()
_brand_imports = collect_submodules(BRAND_PLUGIN) if BRAND_PLUGIN else []
_brand_datas = collect_data_files(BRAND_PLUGIN) if BRAND_PLUGIN else []

_stylesheet_datas = collect_data_files("dms", includes=["stylesheets/*.qss"])

_hook_dir = Path("build") / "runtime_hooks"
_hook_dir.mkdir(parents=True, exist_ok=True)
_hook_path = _hook_dir / "fastgraph_app_name.py"
_hook_lines = ["import os", f"os.environ.setdefault('FASTGRAPH_APP_NAME', {APP_NAME!r})"]
if BRAND_PLUGIN:
    _hook_lines.append(f"os.environ.setdefault('FASTGRAPH_BRAND_PLUGIN', {BRAND_PLUGIN!r})")
APP_MODE = os.environ.get("FASTGRAPH_MODE", "").strip()
if APP_MODE:
    _hook_lines.append(f"os.environ.setdefault('FASTGRAPH_MODE', {APP_MODE!r})")
_hook_path.write_text("\n".join(_hook_lines) + "\n", encoding="utf-8")


a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("HRTFs", "HRTFs"), ("Bounds", "Bounds"), *_stylesheet_datas, *_brand_datas],
    hiddenimports=["PyQt6.QtMultimedia", "PyQt6.QtMultimediaWidgets", *_brand_imports],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(_hook_path)],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    name=APP_NAME,
    icon="fastgraph.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX corrupts Qt DLLs on Windows; see docs/adr/0017.
    console=False,
    disable_windowed_traceback=False,
    exclude_binaries=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,  # UPX corrupts Qt DLLs on Windows; see docs/adr/0017.
    name=APP_NAME,
)

app = BUNDLE(
    coll,
    name=f"{APP_NAME}.app",
    icon="build/FastGraph.icns",
    bundle_identifier=BUNDLE_ID,
    info_plist={
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__,
        "NSMicrophoneUsageDescription": (
            "DMS Fastgraph needs microphone access to record headphone measurements."
        ),
        "NSCameraUsageDescription": (
            "DMS Fastgraph needs camera access to attach R&D documentation photos."
        ),
    },
)
