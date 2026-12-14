"""Acceptance of the single Orbit shell, compact layout, and locale rebuilds."""

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow

from udb.desktop import DesktopController
from udb.manager import MainWindow, make_app
from udb.manager_selftest import assert_page_layout
from udb.workspace_window import Workspace


@pytest.fixture
def unified(tmp_path, monkeypatch):
    app = make_app()
    previous = app.property("udb_language")
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    monkeypatch.setattr(
        "udb.autostart.status", lambda _: dict(supported=False, enabled=False)
    )
    monkeypatch.setattr(
        "udb.host_client.status",
        lambda _: dict(worker_ready=False, enabled=False, sessions=[]),
    )
    controller = DesktopController(tmp_path, monitor=False)
    controller.save_settings(dict(language="en", motion=False, theme="dark"))
    window = MainWindow(tmp_path, controller)
    window.resize(720, 390)
    window.show()
    app.processEvents()
    try:
        yield window
    finally:
        window._keep_in_tray = False
        window.close()
        window.deleteLater()
        app.processEvents()
        app.setProperty("udb_language", previous)


@pytest.mark.parametrize("language", ["en", "vi"])
def test_all_unified_pages_keep_natural_height_on_short_windows(unified, language):
    window = unified
    window.preference("language", language)
    QTest.qWait(20)
    assert window.size().width() == 720 and window.size().height() == 390
    assert window.stack.count() == 9
    for index in range(window.stack.count()):
        window.navigate(index)
        QTest.qWait(20)
        assert_page_layout(window)
        assert window.pause.isVisible() and window.header_privilege.isVisible()


def test_compatibility_entry_and_old_routes_never_create_a_second_manager(unified):
    window = unified
    assert isinstance(window, Workspace)
    for index, expected in enumerate((5, 6, 7, 3, 2, 8)):
        window.open_advanced(index)
        QApplication.processEvents()
        assert window.stack.currentIndex() == expected
        assert window.controller is window.project_tools.controller
        assert window.controller is window.computer_tools.controller
        visible = [
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, QMainWindow)
            and widget.isVisible()
            and getattr(widget, "controller", None) is window.controller
        ]
        assert visible == [window]
    assert not window.controller.closed.is_set()


def test_language_rebuild_keeps_selection_filters_and_fresh_permissions(unified):
    window = unified
    agent = window.agent
    for project in ("alpha", "beta"):
        source = agent.home / "projects" / project
        source.mkdir(parents=True)
        agent.register_local(project, str(source), True)
    with agent.connect() as db:
        for suffix in ("1", "2"):
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?)",
                (
                    suffix * 32,
                    "running",
                    json.dumps({"project": "beta", "language": "python"}),
                ),
            )
    window.go("projects")
    tools = window.project_tools
    beta = next(
        tools.projects.topLevelItem(i)
        for i in range(tools.projects.topLevelItemCount())
        if tools.projects.topLevelItem(i).text(0) == "beta"
    )
    tools.projects.setCurrentItem(beta)
    window.go("jobs")
    tools.job_search.setText("beta")
    tools.job_group_filter.setCurrentIndex(tools.job_group_filter.findData("Đang chạy"))
    tools.jobs.setCurrentItem(tools.jobs.topLevelItem(1))
    tools.job_tabs.setCurrentWidget(tools.activity_panel)
    before = tools.state()
    assert before["project"] == "beta"
    assert before["job"]
    window.preference("language", "vi")
    QTest.qWait(30)
    assert window.stack.currentIndex() == 7
    assert window.project_tools is not tools
    assert window.project_tools.state() == before
    assert not window.project_tools.source_auto.isChecked()
    assert not window.project_tools.sandbox_auto.isChecked()
    assert not (agent.state / "computer-access.dpapi").exists()
    assert not (agent.home / "cloud-pairing.json").exists()


def test_navigation_shortcuts_cover_all_routes_in_one_shell(unified):
    window = unified
    window.activateWindow()
    for index in range(window.stack.count()):
        key = Qt.Key.Key_1 + index
        QTest.keyClick(window, key, Qt.KeyboardModifier.ControlModifier)
        QApplication.processEvents()
        assert window.stack.currentIndex() == index
        assert window.nav[index].isChecked()
    assert not (window.agent.state / "computer-access.dpapi").exists()


def test_language_change_waits_for_pending_local_operation(unified):
    import threading
    import time

    window = unified
    previous_tools = window.project_tools
    release = threading.Event()
    completed = []
    try:
        window.run_background(lambda: release.wait(3), completed.append)
        window.preference("language", "vi")
        QApplication.processEvents()
        assert window.busy
        assert window.project_tools is previous_tools
        assert window.controller.settings()["language"] == "vi"
        window.pause_desktop_local(True)
        assert window.paused is True
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while window.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()
    assert completed == [True]
    assert not window.busy
    assert window.project_tools is not previous_tools
    assert window.heading.text() == "Tổng quan"
    assert not window.controller.closed.is_set()
    assert not (window.agent.state / "computer-access.dpapi").exists()
