"""Build the package-local extension for the current Python interpreter."""

from __future__ import annotations

import filecmp
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    cargo = shutil.which("cargo")
    if not cargo:
        raise SystemExit("Building UDB native code requires a stable Rust toolchain")
    target = root / "build" / "rust"
    subprocess.run(
        [
            cargo,
            "build",
            "--manifest-path",
            str(root / "native/Cargo.toml"),
            "--locked",
            "--release",
            "--target-dir",
            str(target),
        ],
        env={
            **os.environ,
            "PYO3_PYTHON": sys.executable,
            "PYO3_BUILD_EXTENSION_MODULE": "1",
        },
        cwd=root,
        check=True,
    )
    library = {"win32": "udb_native.dll", "darwin": "libudb_native.dylib"}.get(
        sys.platform, "libudb_native.so"
    )
    source = target / "release" / library
    extension = root / "src/udb" / ("_native" + sysconfig.get_config_var("EXT_SUFFIX"))
    # A loaded .pyd cannot be replaced on Windows. Leave identical builds alone.
    if extension.is_symlink() or not (
        extension.is_file() and filecmp.cmp(source, extension, shallow=False)
    ):
        with tempfile.TemporaryDirectory(dir=extension.parent) as staging:
            temporary = Path(staging) / extension.name
            shutil.copyfile(source, temporary)
            temporary.replace(extension)
    # Catch missing DLLs, wrong ABI or a different installed package before freezing.
    sys.path.insert(0, str(root / "src"))
    from udb import _native

    if (
        not extension.samefile(_native.__file__)
        or _native.base64_text(b"UDB") != "VURC"
    ):
        raise RuntimeError("UDB native extension verification failed")
    print(extension)


if __name__ == "__main__":
    main()
