"""Integration regressions at the unified workspace's local UI boundaries."""

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QScrollArea

from udb import host_client, setup
from udb.bridge_style import Switch
from udb.desktop import DesktopController
from udb.manager import make_app
from udb.manager_dialogs import SourceDialog
from udb.workspace_window import Workspace


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    app = make_app()
    previous = app.property("udb_language")
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    monkeypatch.setattr(host_client, "status", lambda _agent: {})
    window = Workspace(DesktopController(tmp_path, monitor=False))
    window.timer.stop()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()
    app.setProperty("udb_language", previous)


def test_explicit_background_stop_requests_cleanup_when_health_is_unknown(
    workspace, monkeypatch
):
    calls = []
    monkeypatch.setattr(workspace, "run_background", lambda fn: fn())
    monkeypatch.setattr(host_client, "command", lambda _agent, op: calls.append(op))
    workspace.stop_host_local()
    assert calls == ["stop_all"]
    assert json.loads((workspace.agent.state / "host-settings.json").read_text()) == {
        "enabled": False
    }
    assert not (workspace.agent.state / "computer-access.dpapi").exists()


def test_unknown_invitation_outcome_is_actionable_and_never_replayed(
    workspace, monkeypatch
):
    answers = iter(["https://example.workers.dev", "a" * 32, "synthetic-invite"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a: (next(answers), True))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
    )
    calls = []

    def uncertain(*args):
        calls.append(True)
        raise RuntimeError(
            "Claim outcome unknown; ask the administrator to revoke before retrying."
        )

    monkeypatch.setattr("udb.cloud_pair.claim_device", uncertain)
    workspace.connection_tools.invite_pair()
    deadline = time.monotonic() + 3
    while workspace.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    assert not workspace.busy
    assert "outcome unknown" in workspace.notice.text()
    assert "revoke before retrying" in workspace.notice.text()
    for _ in range(3):
        workspace.refresh()
    assert calls == [True]
    assert not (workspace.agent.home / "cloud-pairing.json").exists()


def test_mcp_status_pill_expires_with_authenticated_evidence(workspace, monkeypatch):
    (workspace.agent.home / "cloud-pairing.json").write_text(
        json.dumps({"relay": setup.PRIVATE_RELAY, "device_id": "b" * 32})
    )
    monkeypatch.setattr(workspace.controller, "cloud_state", lambda: (True, False))
    monkeypatch.setattr(
        setup,
        "inspect",
        lambda _settings: {
            "credential_valid": True,
            "cloud_agent_online": True,
            "authenticated_mcp_verified": True,
        },
    )
    workspace.refresh()
    workspace.check_connection()
    deadline = time.monotonic() + 3
    while workspace.probe is not None and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    assert workspace.connection_tools.mcp._status == ("Recent call verified", "ready")
    workspace.checked_at -= 61
    workspace.refresh()
    assert workspace.connection_tools.mcp._status == ("Not verified", "neutral")


def test_blocked_status_mirroring_updates_switch_thumb_without_writing(workspace):
    calls = []
    switch = Switch("Owner permission", False, calls.append)
    with QSignalBlocker(switch):
        switch.setChecked(True)
    assert switch.position == 1.0 and switch.isChecked()
    with QSignalBlocker(switch):
        switch.setChecked(False)
    assert switch.position == 0.0 and not switch.isChecked()
    assert calls == []
    switch.deleteLater()


def test_source_checksum_and_long_path_fit_compact_dialog(workspace):
    class Source:
        def listing(self, *args, **kwargs):
            return {"items": [{"path": "source.py", "directory": False}]}

        def read(self, *args):
            return {"text": "print('literal')", "sha256": "a" * 64}

    dialog = SourceDialog(Source(), "synthetic-project", workspace)
    try:
        dialog.resize(560, 360)
        dialog.open_item(dialog.files.item(0))
        dialog.breadcrumb.setText("nested/" * 20 + "source.py")
        dialog.show()
        QApplication.processEvents()
        assert dialog.code.toPlainText() == "print('literal')"
        assert "a" * 64 in dialog.sha.text()
        for scroll in dialog.findChildren(QScrollArea):
            assert scroll.horizontalScrollBar().maximum() == 0
            assert scroll.widget().width() <= scroll.viewport().width()
        # Long literals remain intact and copyable; neither field can edit
        # owner data or impose its text length on the dialog.
        assert dialog.sha.isReadOnly() and dialog.breadcrumb.isReadOnly()
        dialog.sha.selectAll()
        assert dialog.sha.selectedText() == "SHA256  " + "a" * 64
        dialog.breadcrumb.selectAll()
        assert dialog.breadcrumb.selectedText() == "nested/" * 20 + "source.py"
        for field in (dialog.sha, dialog.breadcrumb):
            assert field.height() >= field.minimumSizeHint().height()
            assert field.width() <= dialog.width() - 40
    finally:
        dialog.close()
        dialog.deleteLater()
