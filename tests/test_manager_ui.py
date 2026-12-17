"""Real Qt layout and owner-control behavior using only disposable local state."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from udb.desktop import DesktopController
from udb.desktop_control import paused


@pytest.fixture
def manager(tmp_path, monkeypatch):
    from udb.manager import MainWindow, make_app

    app = make_app()
    before = app.property("udb_language")
    app.setProperty("udb_language", "vi")
    app.setProperty("motion", False)
    host = dict(
        worker_ready=True,
        enabled=True,
        resources=dict(
            admission_ready=True, cpu_percent=12, ram_percent=40, available_mib=8000
        ),
        sessions=[],
        emergency_hotkey_available=True,
    )
    monkeypatch.setattr("udb.host_client.status", lambda agent: host)
    controller = DesktopController(tmp_path, monitor=False)
    window = MainWindow(tmp_path, controller)
    window.timer.stop()
    window.project_tools.refresh()
    window.go("computer")
    window.resize(960, 680)
    window.show()
    app.processEvents()
    yield window, host
    window.close()
    window.deleteLater()
    app.processEvents()
    app.setProperty("udb_language", before)


def test_emergency_controls_remain_visible_when_body_is_scrolled(manager):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    assert window.stack.currentIndex() == 8
    scroll = window.computer_tools.scroll
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    QApplication.processEvents()
    for button in (
        window.computer_tools.desktop_pause_button,
        window.computer_tools.desktop_resume_button,
        window.computer_tools.host_stop_button,
    ):
        assert button.isVisible()
        assert window.rect().contains(button.mapTo(window, button.rect().center()))


def test_pause_and_resume_update_local_state_without_granting_access(manager):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window, _ = manager
    assert not window.computer_tools.desktop_resume_button.isEnabled()
    QTest.mouseClick(
        window.computer_tools.desktop_pause_button, Qt.MouseButton.LeftButton
    )
    assert (
        paused(window.agent) and window.computer_tools.desktop_resume_button.isEnabled()
    )
    assert "tạm dừng" in window.computer_tools.desktop_state_title.text()
    QTest.mouseClick(
        window.computer_tools.desktop_resume_button, Qt.MouseButton.LeftButton
    )
    assert not paused(window.agent)
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_browser_handoff_controls_reflect_real_session_state(manager):
    window, host = manager
    assert not window.computer_tools.browser_background_button.isEnabled()
    host["sessions"] = [
        dict(
            session_id="a" * 32,
            kind="browser",
            tabs=2,
            task="Synthetic task",
            presentation="visible",
        )
    ]
    window.computer_tools.refresh()
    assert window.computer_tools.browser_background_button.isEnabled()
    assert not window.computer_tools.browser_login_button.isEnabled()
    assert "Bạn điều khiển" in window.computer_tools.desktop_state_pill.text()
    row = window.computer_tools.host_sessions.topLevelItem(0)
    assert row.text(0) == "Trình duyệt riêng" and row.text(1) == "Bạn điều khiển"
    assert "a" * 32 not in " ".join(row.text(i) for i in range(3))


def test_unknown_worker_does_not_claim_ai_is_ready(manager):
    window, host = manager
    host["worker_ready"] = False
    window.computer_tools.refresh()
    assert "Chưa sẵn sàng" in window.computer_tools.desktop_state_pill.text()
    assert not window.computer_tools.browser_start_button.isEnabled()
    assert window.computer_tools.desktop_pause_button.isEnabled()


def test_unavailable_hotkey_has_a_visible_button_fallback(manager):
    window, host = manager
    assert "Backspace" in window.computer_tools.desktop_hotkey_hint.text()
    host["emergency_hotkey_available"] = False
    window.computer_tools.refresh()
    assert "chưa sẵn sàng" in window.computer_tools.desktop_hotkey_hint.text()
    assert "Backspace" not in window.computer_tools.desktop_hotkey_hint.text()
    assert window.computer_tools.desktop_pause_button.isEnabled()


def test_cards_stack_on_compact_window_without_horizontal_clipping(manager):
    from PySide6.QtTest import QTest

    window, host = manager
    host["sessions"] = [
        dict(
            session_id="b" * 32,
            kind="browser",
            tabs=1,
            task="Preview",
            presentation="background",
        )
    ]
    window.computer_tools.refresh()
    window.resize(1220, 820)
    QTest.qWait(50)
    browser_card = window.computer_tools.browser_card
    sessions_card = window.computer_tools.sessions_card
    assert sessions_card.x() > browser_card.x()
    window.resize(720, 500)
    QTest.qWait(50)
    assert window.width() == 720
    assert sessions_card.y() > browser_card.y()
    scroll = window.computer_tools.scroll
    scroll.ensureWidgetVisible(window.computer_tools.host_sessions)
    QTest.qWait(50)
    viewport = scroll.viewport()
    assert viewport.rect().contains(
        window.computer_tools.host_sessions.mapTo(
            viewport, window.computer_tools.host_sessions.rect().center()
        )
    )
    assert window.computer_tools.host_sessions.width() <= viewport.width()


def test_project_grant_labels_update_without_changing_project_records(manager):
    window, _ = manager
    root = window.agent.home / "projects" / "demo"
    root.mkdir(parents=True)
    window.agent.register_local("demo", str(root), True)
    window.project_tools._refresh_projects()
    assert window.project_tools.projects.currentItem().text(1) == "Ghi có giới hạn"
    window.agent.set_source_autonomy_local("demo", True)
    window.project_tools._refresh_projects()
    assert window.project_tools.projects.currentItem().text(1) == "AI tự sửa"
    assert window.project_tools.source_auto.isChecked()
    window.agent.set_source_autonomy_local("demo", False)
    window.project_tools._refresh_projects()
    assert window.project_tools.projects.currentItem().text(1) == "Ghi có giới hạn"
    assert not window.project_tools.source_auto.isChecked()


def test_replacing_a_protected_root_updates_the_list_with_the_same_row_count(manager):
    window, _ = manager
    first, second = window.agent.home / "first", window.agent.home / "second"
    first.mkdir()
    second.mkdir()
    window.agent.protect_local(str(first))
    window.project_tools._refresh_security()
    assert window.project_tools.protected.topLevelItem(0).text(0) == str(first)
    with window.agent.connect() as db:
        db.execute("DELETE FROM protected")
    window.agent.protect_local(str(second))
    window.project_tools._refresh_security()
    assert window.project_tools.protected.topLevelItem(0).text(0) == str(second)


def test_project_refresh_failure_does_not_block_desktop_pause_state(
    manager, monkeypatch
):
    from udb.desktop_control import pause_local

    window, _ = manager

    def unavailable():
        raise OSError("Synthetic unavailable project")

    window.go("projects")
    monkeypatch.setattr(window.agent, "projects", unavailable)
    pause_local(window.agent, True)
    window.refresh()
    assert "Đã tạm dừng" in window.computer_tools.desktop_state_pill.text()
    assert window.computer_tools.desktop_resume_button.isEnabled()
    assert window.project_tools.project_notice.text()
    assert not window.project_tools.source_auto.isEnabled()


def test_pending_payload_updates_preserve_the_selected_request(manager):
    import json
    import time

    from PySide6.QtCore import Qt

    window, _ = manager
    first, second = "c" * 32, "d" * 32
    payload = {"project": "demo", "path": "first.py", "diff": "reviewed preview"}
    with window.agent.connect() as db:
        db.execute(
            "INSERT INTO requests VALUES (?,?,?,?,?,?,?)",
            (first, "write", json.dumps(payload), "", time.time(), "pending", "{}"),
        )
    window.project_tools._refresh_requests()
    assert window.project_tools.pending_title.text() == "first.py"
    payload["path"] = "changed.py"
    with window.agent.connect() as db:
        db.execute(
            "UPDATE requests SET payload=? WHERE id=?", (json.dumps(payload), first)
        )
        db.execute(
            "INSERT INTO requests VALUES (?,?,?,?,?,?,?)",
            (
                second,
                "write",
                json.dumps(payload),
                "",
                time.time() - 1,
                "pending",
                "{}",
            ),
        )
    window.project_tools._refresh_requests()
    assert (
        window.project_tools.requests.currentItem().data(0, Qt.ItemDataRole.UserRole)
        == first
    )
    assert window.project_tools.pending_title.text() == "changed.py"


def test_closing_session_is_visible_and_does_not_offer_new_browser_actions(manager):
    window, host = manager
    host["sessions"] = [
        dict(
            session_id="a" * 32,
            kind="browser",
            tabs=1,
            presentation="visible",
            task="fixture",
            closing=True,
        )
    ]
    window.computer_tools.refresh()
    assert "Đang đóng" in window.computer_tools.desktop_state_pill.text()
    assert window.computer_tools.host_sessions.topLevelItem(0).text(1) == "Đang đóng"
    assert not window.computer_tools.browser_login_button.isEnabled()
    assert not window.computer_tools.browser_background_button.isEnabled()


def test_return_button_observes_resource_admission_like_the_host_service(manager):
    window, host = manager
    host["sessions"] = [
        dict(
            session_id="a" * 32,
            kind="browser",
            tabs=1,
            presentation="visible",
            task="fixture",
        )
    ]
    host["resources"]["admission_ready"] = False
    window.computer_tools.refresh()
    assert not window.computer_tools.browser_background_button.isEnabled()


def test_stop_button_retries_cleanup_when_background_mode_is_already_disabled(
    manager, monkeypatch
):
    window, host = manager
    host["enabled"] = False
    host["sessions"] = [
        dict(session_id="a" * 32, kind="browser", tabs=0, task="fixture", closing=True)
    ]
    window.computer_tools.refresh()
    calls = []
    monkeypatch.setattr(window, "run_background", lambda fn: fn())
    monkeypatch.setattr("udb.host_client.command", lambda agent, op: calls.append(op))
    assert window.computer_tools.host_stop_button.isEnabled()
    window.stop_host_local()
    assert calls == ["stop_all"]


def test_failed_window_close_explains_cleanup_and_allows_retry(manager, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    window, _ = manager
    close = window.controller.close
    failures, warnings = [1], []

    def flaky():
        if failures[0]:
            failures[0] -= 1
            raise OSError("Simulated cleanup failure")
        close()

    monkeypatch.setattr(window.controller, "close", flaky)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    assert window.close() is False
    assert window.isVisible() and not window._closing and window.timer.isActive()
    assert not warnings
    assert window.notice.isVisible()
    assert "thoát" in window.notice.text()
    assert window.close() is True


def test_theme_picker_is_persistent_without_altering_grants(manager):
    from PySide6.QtWidgets import QApplication

    from udb.ui_theme import current_theme

    window, _ = manager
    window.go("settings")
    chooser = window.appearance
    assert chooser.accessibleName() and chooser.count() == 3
    before = window.agent.projects()
    for value in ("light", "dark", "system"):
        choice = chooser.findData(value)
        chooser.setCurrentIndex(choice)
        chooser.activated.emit(choice)
        QApplication.processEvents()
        assert window.controller.settings()["theme"] == value
        if value != "system":
            assert current_theme().name == value
        assert window.agent.projects() == before
        assert not (window.agent.state / "computer-access.dpapi").exists()
        assert window.pause.isEnabled()


def test_compact_navigation_keeps_accessible_routes_and_local_pause(manager):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    window.resize(1140, 750)
    QApplication.processEvents()
    expanded_width = window.rail.width()
    window.resize(720, 390)
    QApplication.processEvents()
    assert window.rail.width() < expanded_width
    for index, button in enumerate(window.nav):
        assert button.text() == ""
        assert button.accessibleName() == window.navigation[index][1]
        assert button.toolTip()
        button.click()
        assert window.stack.currentIndex() == index
        assert window.pause.isEnabled()
    window.resize(1140, 750)
    QApplication.processEvents()
    assert window.rail.width() == expanded_width
    assert all(button.text().strip() for button in window.nav)
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_dashboard_displays_independent_connection_evidence(manager, monkeypatch):
    window, _ = manager
    evidence = window.connection_tools
    assert evidence.worker._status[1] == "ready"
    assert evidence.mcp._status[1] == "neutral"
    monkeypatch.setattr(window.controller, "cloud_state", lambda: (True, False))
    window.refresh()
    assert "chạy" in evidence.cloud._status[0].lower()
    assert evidence.mcp._status[1] == "neutral"
    assert "Chưa xác minh" in window.evidence.text()
    monkeypatch.setattr(window.controller, "cloud_state", lambda: (False, False))
    window.refresh()
    assert evidence.cloud._status[1] != "ready"


def test_failed_health_refresh_clears_stale_green_status(manager, monkeypatch):
    window, _ = manager

    def fail(*_args):
        raise OSError("Synthetic PRIVATE worker failure")

    monkeypatch.setattr("udb.host_client.status", fail)
    window.refresh()
    assert window.connection_tools.worker._status[1] == "neutral"
    assert window.pause.isEnabled()
    assert window.connection_tools.mcp._status[1] == "neutral"
    monkeypatch.setattr(window.controller, "cloud_state", fail)
    window.refresh()
    assert window.connection_tools.cloud._status[1] == "neutral"
    assert not window.device_connect.isEnabled()
    assert "PRIVATE" not in window.connection_tools.cloud.toolTip()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_security_inventory_discloses_unsandboxed_access(manager, monkeypatch):
    from PySide6.QtWidgets import QLabel

    window, _ = manager
    baseline = window.agent.projects()
    monkeypatch.setattr("udb.computer_access.summary", lambda _agent: {"enabled": True})
    window.go("permissions")
    window.refresh()
    assert window.grant_state._status == ("Bật", "paused")
    descriptions = " ".join(
        label.text() for label in window.stack.currentWidget().findChildren(QLabel)
    )
    assert "Sandbox" in descriptions
    assert "udb revoke-access" in descriptions
    assert "chặn" in descriptions or "bảo vệ" in descriptions
    monkeypatch.setattr(
        "udb.computer_access.summary", lambda _agent: {"enabled": False}
    )
    window.refresh()
    assert window.grant_state._status == ("Tắt", "neutral")
    assert window.agent.projects() == baseline
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_security_inventory_fails_closed_without_changing_owner_permissions(
    manager, monkeypatch
):
    window, _ = manager

    def unavailable(_agent):
        raise OSError("Synthetic PRIVATE grant failure")

    monkeypatch.setattr("udb.computer_access.summary", unavailable)
    window.refresh()
    assert window.grant_state._status == ("Chưa rõ", "neutral")
    assert not window.grant.isEnabled()
    assert "kiểm tra" in window.grant_detail.text().lower()
    assert "PRIVATE" not in window.grant_detail.text()
    assert window.pause.isEnabled()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_activity_filters_update_without_touching_job_contents(manager):
    import json

    window, _ = manager
    with window.agent.connect() as db:
        for jid, status, project in (
            ("1" * 32, "running", "alpha"),
            ("2" * 32, "failed", "beta"),
            ("3" * 32, "completed", "gamma"),
        ):
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?)",
                (
                    jid,
                    status,
                    json.dumps(
                        {"project": project, "language": "python", "script": "SECRET"}
                    ),
                ),
            )
    window.project_tools._refresh_jobs()
    assert window.project_tools.jobs.topLevelItemCount() == 3
    window.project_tools.job_group_filter.setCurrentText("Cần chú ý")
    assert window.project_tools.jobs.topLevelItemCount() == 1
    assert window.project_tools.jobs.topLevelItem(0).text(0) == "beta"
    window.project_tools.job_search.setText("alpha")
    assert window.project_tools.jobs.topLevelItemCount() == 0
    assert "0/3" in window.project_tools.job_filter_feedback.text()
    window.project_tools.job_search.setText("")
    assert window.project_tools.jobs.topLevelItemCount() == 1
    window.project_tools.job_group_filter.setCurrentText("Tất cả")
    assert window.project_tools.jobs.topLevelItemCount() == 3
    assert window.agent.connect is not None
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_copy_safe_diagnostics_command_and_keyboard_shortcuts(manager):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    assert "Ctrl+3" not in window.controller.settings()
    window.go("devices")
    button = window.connection_tools.doctor_copy
    assert button.accessibleName()
    button.click()
    assert QApplication.clipboard().text() == "udb doctor --cloud --json"
    window.go("computer")
    QTest.keyClick(window, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert window.stack.currentIndex() == 2
    window.go("jobs")
    assert window.project_tools.job_search.accessibleName()


def test_paired_cloud_ui_copies_cloud_readiness_probe(manager, monkeypatch):
    import json
    import time

    from PySide6.QtWidgets import QApplication

    window, _ = manager
    (window.agent.home / "cloud-pairing.json").write_text(
        json.dumps(
            {
                "relay": "https://example.workers.dev",
                "device_id": "a" * 32,
            }
        ),
        encoding="utf-8",
    )
    window.go("devices")
    window.refresh()
    window.connection_tools.doctor_copy.click()
    assert QApplication.clipboard().text() == "udb doctor --cloud --json"
    reports = [
        (
            {"result": "failed", "reason": "oauth_challenge_missing_or_wrong_status"},
            "OAuth",
        ),
        ({"result": "passed_public_preflight"}, "ChatGPT"),
    ]
    for report, expected in reports:
        monkeypatch.setattr(
            "udb.cloud_preflight.paired_report", lambda _home, value=report: value
        )
        window.connection_tools.probe_button.click()
        until = time.monotonic() + 3
        while window.busy and time.monotonic() < until:
            QApplication.processEvents()
            time.sleep(0.01)
        assert not window.busy
        assert expected in window.connection_tools.probe_status.text()
        assert window.connection_tools.mcp._status[1] == "neutral"
    assert not (window.agent.home / "cloud-device-token").exists()


def test_activity_timeline_uses_only_presented_metadata(manager, monkeypatch):
    window, _ = manager
    events = [
        {
            "seq": 1,
            "kind": "result",
            "tool": "computer_files",
            "status": "PASS",
            "at": 0,
            "details": {
                "action": "read",
                "content": "PRIVATE SECRET FROM FILE",
            },
        }
    ]
    monkeypatch.setattr(window.project_tools.activity_feed, "poll", lambda: events)
    window.project_tools._refresh_activity()
    assert window.project_tools.activity_timeline.topLevelItemCount() == 1
    row = window.project_tools.activity_timeline.topLevelItem(0)
    displayed = " ".join(row.text(i) for i in range(3))
    assert "Tệp trên máy" in displayed
    assert "PASS" in displayed
    assert row.toolTip(2) == "Đã trả kết quả"
    assert "PRIVATE SECRET" not in displayed
    window.project_tools._refresh_activity()
    assert window.project_tools.activity_timeline.topLevelItemCount() == 1
    events[:] = []
    window.project_tools._refresh_activity()
    assert window.project_tools.activity_timeline.topLevelItemCount() == 0


def test_persistent_app_header_tracks_navigation_not_remote_authorization(manager):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    for route, index in (("approvals", 6), ("jobs", 7), ("computer", 8)):
        window.go(route)
        assert window.heading.text() == window.navigation[index][1]
        for width, height in ((720, 390), (1220, 820)):
            window.resize(width, height)
            QApplication.processEvents()
            assert window.heading.isVisible() and window.header_privilege.isVisible()
            assert window.pause.isEnabled()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_audit_export_never_contains_raw_payload_or_ids(manager, monkeypatch, tmp_path):
    import json

    from PySide6.QtWidgets import QFileDialog, QMessageBox

    window, _ = manager
    secret = "SENSITIVE_PAYLOAD"
    event = {
        "seq": 9,
        "kind": "result",
        "status": "PASS",
        "tool": "computer_files",
        "call_id": "SECRET_CALL_ID",
        "at": 0,
        "details": {"content": secret, "action": "read"},
    }
    monkeypatch.setattr(window.project_tools.activity_feed, "poll", lambda: [event])
    target = tmp_path / "owner-export.json"
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a: (str(target), "JSON")
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
    window.project_tools.export_activity()
    data = target.read_text(encoding="utf-8")
    records = json.loads(data)
    assert len(records) == 1
    assert set(records[0]) == {"time", "tool", "state"}
    assert records[0]["tool"].startswith("Tệp trên máy")
    assert secret not in data
    assert "SECRET_CALL_ID" not in data
    # Exclusive creation must not overwrite an existing owner file.
    target.write_text("OWNER KEEP", encoding="utf-8")
    window.project_tools.export_activity()
    assert target.read_text(encoding="utf-8") == "OWNER KEEP"


def test_mcp_activity_tab_stays_available_with_no_sandbox_jobs(manager, monkeypatch):
    window, _ = manager
    tools = window.project_tools
    assert tools.jobs.topLevelItemCount() == 0
    monkeypatch.setattr(
        tools.activity_feed,
        "poll",
        lambda: [
            dict(
                seq=1,
                kind="result",
                tool="host_browser",
                status="PASS",
                at=0,
                details={},
            )
        ],
    )
    tools._refresh_activity()
    tools._refresh_jobs()
    assert not tools.job_tabs.isVisible()
    window.go("jobs")
    tools.job_tabs.setCurrentWidget(tools.activity_panel)
    assert tools.job_tabs.isVisible()
    assert tools.activity_timeline.topLevelItemCount() == 1
    # The single Live route remains separately reachable from all pages.
    window.open_live()
    assert window.stack.currentWidget() is window.live


def test_live_window_keeps_call_and_result_with_manager_running(manager):
    from udb.activity import Activity
    from udb.activity_gui import LiveWindow

    owner, _ = manager
    writer = Activity(owner.agent.home)
    viewer = LiveWindow(owner.agent.home)
    try:
        writer.emit("call", "bridge_status", "fixture")
        viewer.poll()
        assert viewer.timeline.topLevelItem(0).text(2) == "CALLING"
        writer.emit("result", "bridge_status", "fixture", "PASS", 34)
        viewer.poll()
        result, call = (viewer.timeline.topLevelItem(i) for i in range(2))
        assert result.text(1) == "bridge_status"
        assert result.text(2) == "PASS" and result.text(3) == "34 ms"
        assert result.text(4) == call.text(4) == "fixture"
        assert call.text(2) == "CALLING"
    finally:
        viewer.timer.stop()
        viewer.close()


def test_security_posture_panel_is_owner_local_and_read_only(manager, monkeypatch):
    from udb.desktop_control import pause_local

    window, _ = manager
    tools = window.project_tools
    window.go("permissions")
    assert tools.security_approval_status._status == ("0 yêu cầu", "neutral")
    assert tools.security_autonomy_status._status == ("Không bật", "neutral")
    assert tools.security_pause_status._status == ("Chưa tạm dừng", "neutral")
    assert tools.security_observed.text()
    pause_local(window.agent, True)
    try:
        window.refresh()
        assert tools.security_pause_status._status == ("Đang tạm dừng", "owner")
        assert "nền" in tools.security_pause_status.toolTip()
        assert window.computer_tools.desktop_resume_button.isEnabled()
    finally:
        pause_local(window.agent, False)
    monkeypatch.setattr(
        window.agent, "source_autonomy_projects", lambda: {"synthetic-project"}
    )
    window.refresh()
    assert tools.security_autonomy_status._status == ("1 dự án", "paused")
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_security_posture_never_keeps_successful_state_after_read_failure(
    manager, monkeypatch
):
    window, _ = manager
    tools = window.project_tools
    assert tools.security_pause_status._status[0] == "Chưa tạm dừng"

    def unavailable(*_args, **_kwargs):
        raise OSError("Synthetic status failure")

    window.go("permissions")
    monkeypatch.setattr("udb.desktop_control.paused", unavailable)
    monkeypatch.setattr(window.agent, "pending_local", unavailable)
    monkeypatch.setattr(window.agent, "source_autonomy_projects", unavailable)
    window.refresh()
    for pill in (
        tools.security_pause_status,
        tools.security_approval_status,
        tools.security_autonomy_status,
    ):
        assert pill._status == ("Chưa xác minh", "neutral")
    assert window.pause.isEnabled()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_global_privilege_indicator_warns_about_unsandboxed_scope(manager, monkeypatch):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    monkeypatch.setattr("udb.computer_access.summary", lambda _agent: {"enabled": True})
    window.refresh()
    assert window.header_privilege._status[1] == "paused"
    assert "ngoài Sandbox" in window.header_scope.text()
    for index in range(window.stack.count()):
        window.navigate(index)
        QApplication.processEvents()
        assert window.header_privilege.isVisible()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_global_privilege_indicator_fails_closed_and_distinguishes_scopes(
    manager, monkeypatch
):
    window, _ = manager
    monkeypatch.setattr(
        "udb.computer_access.summary", lambda _agent: {"enabled": False}
    )
    window.refresh()
    assert window.header_privilege._status == ("Quyền Windows · tắt", "neutral")

    def unreadable(_agent):
        raise OSError("PRIVATE_UNTRUSTED_PATH")

    monkeypatch.setattr("udb.computer_access.summary", unreadable)
    window.refresh()
    assert window.header_privilege._status == ("Quyền Windows · chưa rõ", "neutral")
    assert "PRIVATE_UNTRUSTED_PATH" not in window.header_privilege.toolTip()
    assert window.pause.isEnabled()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_connection_onboarding_only_uses_observed_local_health(manager, monkeypatch):
    window, host = manager
    assert window.connection_tools.worker._status[1] == "ready"
    assert window.connection_tools.mcp._status[1] == "neutral"
    host["worker_ready"] = False
    window.refresh()
    assert window.connection_tools.worker._status[1] != "ready"
    host["worker_ready"] = True
    window.refresh()
    assert window.connection_tools.worker._status[1] == "ready"
    monkeypatch.setattr(window.controller, "cloud_state", lambda: (True, False))
    window.refresh()
    assert "chạy" in window.connection_tools.cloud._status[0].lower()
    assert window.connection_tools.mcp._status[1] == "neutral"
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_onboarding_fail_closed_if_host_or_cloud_status_unreadable(
    manager, monkeypatch
):
    window, _ = manager
    monkeypatch.setattr(window.controller, "cloud_state", lambda: (True, False))
    window.refresh()
    assert "chạy" in window.connection_tools.cloud._status[0].lower()

    def unavailable(*_args, **_kwargs):
        raise OSError("untrusted status error secret")

    monkeypatch.setattr("udb.host_client.status", unavailable)
    monkeypatch.setattr(window.controller, "cloud_state", unavailable)
    window.refresh()
    for pill in (
        window.connection_tools.worker,
        window.connection_tools.cloud,
        window.connection_tools.mcp,
    ):
        assert pill._status[1] == "neutral"
        assert "untrusted" not in pill.toolTip()
    assert window.pause.isEnabled()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_reduced_motion_is_persistent_and_does_not_change_ai_permissions(manager):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    app = QApplication.instance()
    before = window.agent.projects()
    window.go("settings")
    before_motion = window.motion.isChecked()
    window.motion.click()
    assert app.property("motion") is not before_motion
    assert window.controller.settings()["motion"] is not before_motion
    assert window.agent.projects() == before
    assert window.pause.isEnabled()
    window.motion.click()
    assert app.property("motion") is before_motion
    assert window.controller.settings()["motion"] is before_motion
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_reduced_motion_save_error_restores_previous_state(manager, monkeypatch):
    from PySide6.QtWidgets import QApplication

    window, _ = manager
    app = QApplication.instance()
    previous = app.property("motion")
    checked = window.motion.isChecked()
    monkeypatch.setattr(
        window.controller, "save_settings", lambda *_: (_ for _ in ()).throw(OSError())
    )
    window.motion.click()
    assert window.motion.isChecked() is checked
    assert app.property("motion") == previous
    assert window.notice.isVisible()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_failed_pending_refresh_hides_stale_approvals_and_recovers(
    manager, monkeypatch
):
    from PySide6.QtWidgets import QTreeWidgetItem

    window, _ = manager
    window.go("approvals")
    request = QTreeWidgetItem(["Stale project", "Sửa file", "100 giây"])
    window.project_tools.requests.addTopLevelItem(request)
    window.project_tools.pending_rows = {"old": {"id": "old"}}
    window.project_tools.pending_title.setText("Old approval")
    window.project_tools.pending_code.setPlainText("Old diff or script")
    window.project_tools.requests.setVisible(True)
    window.project_tools.pending_code.setVisible(True)
    window.project_tools.approval_review.setEnabled(True)
    window.project_tools.review_button.setEnabled(True)
    original = window.project_tools._refresh_requests

    def unavailable():
        raise OSError("Simulated unavailable pending request database")

    monkeypatch.setattr(window.project_tools, "_refresh_requests", unavailable)
    window.refresh()
    assert window.project_tools.pending_rows == {}
    assert window.project_tools.requests.topLevelItemCount() == 0
    assert window.project_tools.pending_code.toPlainText() == ""
    assert "Chưa xác minh" in window.project_tools.pending_title.text()
    assert not window.project_tools.approval_review.isEnabled()
    assert not window.project_tools.review_button.isEnabled()
    assert not window.project_tools.media_auto.isEnabled()
    assert window.project_tools.approval_notice.text()

    monkeypatch.setattr(window.project_tools, "_refresh_requests", original)
    window.refresh()
    assert window.project_tools.media_auto.isEnabled()
    assert window.project_tools.requests.topLevelItemCount() == 0


def test_failed_media_autonomy_read_does_not_leave_checkbox_inert(manager, monkeypatch):
    window, _ = manager
    window.go("permissions")
    original = window.agent.media_autonomy

    def unavailable():
        raise OSError("Simulated temporary settings read failure")

    monkeypatch.setattr(window.agent, "media_autonomy", unavailable)
    window.refresh()
    assert not window.project_tools.media_auto.signalsBlocked()
    assert not window.project_tools.media_auto.isEnabled()
    monkeypatch.setattr(window.agent, "media_autonomy", original)
    window.refresh()
    assert window.project_tools.media_auto.isEnabled()
    assert not window.project_tools.media_auto.signalsBlocked()


@pytest.mark.parametrize(
    "method",
    ["sandbox_authorization", "source_autonomy_authorization"],
)
def test_failed_selected_project_permission_read_disables_grant_toggles(
    manager, monkeypatch, method
):
    window, _ = manager
    root = window.agent.home / "projects" / "owned-permission-project"
    root.mkdir(parents=True)
    window.agent.register_local("owner-test", str(root), True)
    window.project_tools._refresh_projects()
    assert window.project_tools.selected_project

    original = getattr(window.agent, method)

    def unavailable(*_args, **_kwargs):
        raise OSError("Cannot read grants")

    monkeypatch.setattr(window.agent, method, unavailable)
    window.project_tools.project_selected()
    assert not window.project_tools.sandbox_auto.isEnabled()
    assert not window.project_tools.source_auto.isEnabled()
    assert not window.project_tools.sandbox_auto.signalsBlocked()
    assert not window.project_tools.source_auto.signalsBlocked()
    assert "Không xác minh được" in window.project_tools.project_access.text()

    monkeypatch.setattr(window.agent, method, original)
    window.project_tools.project_selected()
    assert window.project_tools.sandbox_auto.isEnabled()
    assert window.project_tools.source_auto.isEnabled()
    assert not window.project_tools.sandbox_auto.signalsBlocked()
    assert not window.project_tools.source_auto.signalsBlocked()


def test_corrupted_common_room_database_shows_local_warning(manager, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    window, _ = manager
    root = window.agent.home / "corrupted-project"
    room = root / "chatgpt-workspace"
    room.mkdir(parents=True)
    database = room / "workspace.sqlite3"
    database.write_bytes(b"not a valid SQLite database")
    window.project_tools.selected_project = {"id": "owned-demo"}
    monkeypatch.setattr(window.agent, "project", lambda _id: (None, root))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    window.project_tools.open_common_room()

    assert len(warnings) == 1
    assert database.read_bytes() == b"not a valid SQLite database"
    assert list(room.glob("workspace*.sqlite3")) == [database]
