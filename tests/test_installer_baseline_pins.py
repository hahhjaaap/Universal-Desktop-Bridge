"""Published installer baselines must be pinned and verified before use."""

import hashlib
import io

import pytest

from tools import check_installer


def test_published_upgrade_versions_and_hash_pins():
    assert check_installer.PUBLISHED_UPGRADES == {
        "0.13.0": "0.14.0",
        "0.16.0": "0.17.0",
    }
    for assets in check_installer.PUBLISHED_BASELINES.values():
        assert set(assets) == {"install.ps1", "udb-windows-x64.zip"}
        for digest in assets.values():
            assert len(bytes.fromhex(digest)) == 32
            assert digest != "0" * 64


def test_published_baseline_download_is_versioned_and_checked(tmp_path, monkeypatch):
    payloads = {"udb-windows-x64.zip": b"archive", "install.ps1": b"installer"}
    monkeypatch.setitem(
        check_installer.PUBLISHED_BASELINES,
        "0.16.0",
        {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()},
    )
    requests = []

    def download(request, timeout):
        requests.append(request.full_url)
        assert timeout == 60
        return io.BytesIO(payloads[request.full_url.rsplit("/", 1)[-1]])

    monkeypatch.setattr(check_installer.urllib.request, "urlopen", download)
    installer, archive = check_installer.fetch_published_baseline(tmp_path, "0.16.0")
    assert installer.read_bytes() == payloads["install.ps1"]
    assert archive.read_bytes() == payloads["udb-windows-x64.zip"]
    assert len(requests) == 2
    assert all("/releases/download/v0.16.0/" in url for url in requests)


def test_changed_baseline_bytes_are_rejected(tmp_path, monkeypatch):
    def download(request, timeout):
        return io.BytesIO(b"unexpected bytes")

    monkeypatch.setattr(check_installer.urllib.request, "urlopen", download)
    with pytest.raises(ValueError, match="Published v0.16.0.*pinned SHA-256"):
        check_installer.fetch_published_baseline(tmp_path, "0.16.0")
