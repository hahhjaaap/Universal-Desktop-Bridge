#!/usr/bin/env python3
"""Exercise native/frozen Orbit at real Qt display scale factors in fresh processes."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", type=Path, help="Frozen udb.exe to verify")
    parser.add_argument("--preview-dir", type=Path)
    parser.add_argument("--scales", nargs="+", type=float, default=[1, 1.25, 1.5, 1.75])
    args = parser.parse_args()
    command = (
        [str(args.executable.resolve())]
        if args.executable
        else [sys.executable, "-m", "udb"]
    )
    for scale in args.scales:
        if not 0.75 <= scale <= 3:
            parser.error("Display scale must be between 0.75 and 3")
        env = dict(os.environ)
        env.update(
            QT_SCALE_FACTOR=str(scale),
            QT_SCALE_FACTOR_ROUNDING_POLICY="PassThrough",
            UDB_GUI_EXPECTED_SCALE=str(scale),
        )
        # Use the native Windows plugin in CI. Linux's developer check is headless.
        if os.name != "nt":
            env.setdefault("QT_QPA_PLATFORM", "offscreen")
        child = [*command, "_worker", "core", "--gui-check"]
        if args.preview_dir:
            target = args.preview_dir / f"scale-{scale * 100:g}"
            child += ["--gui-qa-dir", str(target.resolve())]
        print(f"Checking the unified GUI at {scale * 100:g}%", flush=True)
        subprocess.run(child, env=env, check=True, timeout=180)
    print("All requested display scales passed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
