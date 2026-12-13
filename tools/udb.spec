from pathlib import Path
import os
import sysconfig

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from udb.components import verified_assets

base = Path(SPECPATH).parent
asset_root = Path(os.environ.get("UDB_BUILD_ASSETS", str(base / "build-assets")))
components = verified_assets(asset_root)
binaries = [
    (str(asset_root / item["binary"]), "udb/runtime/bin")
    for item in components
]
# build --exe compiles and verifies this exact interpreter's extension first.
native = base / "src/udb" / ("_native" + sysconfig.get_config_var("EXT_SUFFIX"))
if native.is_file():
    binaries.append((str(native), "udb"))
assets = collect_data_files(
    "udb",
    includes=["*.ps1", "companion/*.ps1", "build_info.json", "plugin.template.json"],
)
# collect_data_files excludes Python sources by default. The Sandbox broker
# hashes and stages this standalone guest payload as bytes, even in a frozen app.
assets.append((str(base / "src/udb/desktop_guest.py"), "udb"))
# Shared action/grant definitions are required at runtime in both build layouts.
assets.append((str(base / "src/udb/tool_families.json"), "udb"))
assets += collect_data_files("mcp") + copy_metadata("mcp", recursive=True)
assets.append((str(base / "install.ps1"), "udb"))
if components:
    assets.append((str(asset_root / "components.json"), "udb/runtime"))
    assets += [
        (str(asset_root / item["license"]), "udb/runtime/licenses")
        for item in components
    ]
hidden = (
    collect_submodules("udb")
    + collect_submodules("uvicorn")
    + ["anyio._backends._asyncio", "win32cred", "win32timezone"]
)
a = Analysis(
    [str(base / "tools/frozen_entry.py")],
    pathex=[str(base / "src")],
    binaries=binaries,
    datas=assets,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
layout = os.environ.get("UDB_BUILD_LAYOUT", "onefile")
if layout == "onedir":
    name = os.environ.get("UDB_COLLECTION_NAME", "udb")
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Invalid standalone directory name")
    exe = EXE(
        pyz, a.scripts, [], exclude_binaries=True,
        name="udb", debug=False, strip=False, upx=False, console=True,
    )
    bundle = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)
elif layout == "onefile":
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas, [],
        name="udb", debug=False, strip=False, upx=False, console=True,
    )
else:
    raise ValueError("Unsupported standalone layout")
