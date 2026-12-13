import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from udb.computer_jobs import Jobs, compact_command
from udb.core import Agent, PolicyError


def test_ordinary_commands_are_unchanged():
    args = ["-Command", "Write-Output 7"]
    assert compact_command("powershell.exe", args) == ("powershell.exe", args)


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_compact_expands_to_existing_powershell_job():
    target, args = compact_command("udb:compact", ["Report 42"])
    assert Path(target).is_file()
    assert args[:3] == ["-NoProfile", "-NonInteractive", "-Command"]
    assert args[3].endswith("\nReport 42")
    assert "function Get-UdbDownload" in args[3]
    for invalid in ([], [" "], ["a", "b"], ["x" * 12001]):
        with pytest.raises(PolicyError):
            compact_command("udb:compact", invalid)


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_compact_real_powershell_verified_file_and_json(tmp_path):
    def run(code):
        # Reproduce a runner where the optional Get-FileHash cmdlet is
        # unavailable, without modifying the host's installed modules.
        unavailable = "function Get-FileHash { throw 'Get-FileHash is unavailable' }; "
        exe, args = compact_command("udb:compact", [unavailable + code])
        return subprocess.run(
            [exe, *args], cwd=tmp_path, capture_output=True, text=True, timeout=20
        )

    binary = tmp_path / "binary data.bin"
    payload = bytes(range(256)) * 4097
    binary.write_bytes(payload)
    qbinary = "'" + str(binary).replace("'", "''") + "'"
    result = run(f"Report (Udb-Sha {qbinary})")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == hashlib.sha256(payload).hexdigest()
    # A disposed read stream must not keep the file locked on Windows.
    binary.unlink()

    file = tmp_path / "config.json"
    q = "'" + str(file).replace("'", "''") + "'"
    result = run(
        f"$h=Set-UdbJson {q} @{{name='test';count=42}} NEW; Report @{{sha=$h;data=(Udb-Json {q})}}"
    )
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)
    assert row["sha"] == hashlib.sha256(file.read_bytes()).hexdigest()
    assert row["data"] == {"name": "test", "count": 42}
    old = file.read_bytes()
    wrong = run(f"Set-UdbJson {q} @{{count=0}} NEW")
    assert wrong.returncode and file.read_bytes() == old
    reused = run(
        f"Report (Get-UdbDownload 'https://example.invalid/x' {q} '{row['sha']}' {len(old)})"
    )
    assert reused.returncode == 0, reused.stderr
    assert json.loads(reused.stdout)["verified"]
    wrong = run(
        f"Get-UdbDownload 'http://example.invalid/x' {q} '{row['sha']}' {len(old)}"
    )
    assert wrong.returncode and file.read_bytes() == old

    changed = run(
        f"$h=Set-UdbJson {q} @{{name='updated';count=43}} '{row['sha']}'; Report $h"
    )
    assert changed.returncode == 0, changed.stderr
    assert json.loads(file.read_text(encoding="utf-8")) == {
        "name": "updated",
        "count": 43,
    }
    assert json.loads(changed.stdout) == hashlib.sha256(file.read_bytes()).hexdigest()
    assert not list(tmp_path.glob("*.backup"))


@pytest.mark.skipif(os.name != "nt", reason="Windows Job object")
def test_compact_real_owned_job(tmp_path):
    # Isolated test Job, no production grants or settings.
    agent = Agent(tmp_path / "test-home")
    work = tmp_path / "work"
    work.mkdir()
    manager = Jobs(agent, lambda: "fixture")
    try:
        result = manager.start(
            "udb:compact", ["Report @{value=42}"], str(work), 20, "fixture"
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            row = manager.process("read", result["job_id"])
            if row["status"] != "running":
                break
            time.sleep(0.05)
        assert row["status"] == "exited" and row["exit_code"] == 0, row
        assert json.loads(row["output"]) == {"value": 42}
    finally:
        manager.close()
