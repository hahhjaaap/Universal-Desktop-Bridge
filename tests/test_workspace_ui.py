"""Exercise the desktop entry point with disposable profiles and no remote access."""

import json
import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtSvg")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QScrollArea

from udb import autostart, connection, desktop_control, manager, setup, setup_gui
from udb.activity import Activity
from udb.desktop import DesktopController
from udb.manager_quick import QuickControls
from udb.workspace_window import Workspace


@pytest.fixture
def screen(tmp_path, monkeypatch):
    app = manager.make_app()
    before = app.property("udb_language")
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    ctl = DesktopController(tmp_path, monitor=False)
    monkeypatch.setattr(
        autostart, "status", lambda _: dict(supported=False, enabled=False)
    )
    win = Workspace(ctl)
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()
    app.setProperty("udb_language", before)


def test_responsive_navigation_and_saved_language(screen):
    win = screen
    win.resize(720, 500)
    for i, button in enumerate(win.nav):
        button.click()
        QApplication.processEvents()
        assert button.isChecked() and button.accessibleName()
        assert win.stack.currentIndex() == i
        assert win.pause.isVisible()
        for scroll in win.stack.currentWidget().findChildren(QScrollArea) + [
            win.stack.currentWidget()
        ]:
            if isinstance(scroll, QScrollArea):
                assert scroll.horizontalScrollBar().maximum() == 0
    win.appearance.activated.emit(win.appearance.findData("light"))
    win.locale_picker.activated.emit(win.locale_picker.findData("vi"))
    QApplication.processEvents()
    assert win.heading.text() == "Cài đặt"
    assert win.controller.settings()["theme"] == "light"
    assert win.controller.settings()["language"] == "vi"
    assert not win.reconnect.isEnabled()
    assert not win.startup.isEnabled()
    win.resize(1140, 750)
    assert win.nav[0].text().strip() == "Tổng quan"


def test_quick_controls_and_local_pause(screen):
    win = screen
    win.show_quick()
    quick = win.quick_controls
    assert not quick.resume_button.isEnabled()
    quick.pause_button.click()
    assert desktop_control.paused(win.agent)
    assert win.pause.text() == "Resume desktop"
    assert quick.resume_button.isEnabled()
    quick.resume_button.click()
    assert not desktop_control.paused(win.agent)
    quick.live.click()
    assert win.stack.currentWidget() == win.live and not quick.isVisible()
    win.nav[0].click()
    assert not win.live.timer.isActive()


def test_live_filters_and_redacts_metadata(screen):
    win = screen
    writer = Activity(win.agent.home)
    writer.emit("call", "bridge_status", "test")
    writer.emit("result", "bridge_status", "test", "PASS", 15)
    writer.emit("result", "private_name", "error", "ERROR", 1)
    win.open_live()
    live = win.live
    live.poll()
    assert live.timeline.topLevelItemCount() == 3
    live.filters.buttons()[3].click()
    assert live.timeline.topLevelItemCount() == 1
    assert live.timeline.topLevelItem(0).text(1) == "Other UDB tool"
    win.navigate(0)
    assert win.event_rows[0][1].text() == "Other UDB tool"


def test_disconnect_clears_reconnect_and_evidence(screen, monkeypatch):
    win = screen
    home = win.agent.home
    pair = (setup.PRIVATE_RELAY, "a" * 32)
    (home / "cloud-pairing.json").write_text(
        json.dumps(dict(relay=pair[0], device_id=pair[1]))
    )
    connection.remember_route(home, pair, True, reconnect=True)
    state = SimpleNamespace(active=True)
    monkeypatch.setattr(win.controller, "alive", lambda name: state.active)
    monkeypatch.setattr(
        win.controller, "stop_process", lambda name: setattr(state, "active", False)
    )
    win.refresh()
    assert win.cut.isVisible() and win.reconnect.isChecked()
    assert "not been verified" in win.evidence.text()
    win.cut.click()
    deadline = time.monotonic() + 5
    while win.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert not win.busy and not state.active
    assert not win.cut.isVisible()
    assert setup_gui.startup_action(home) is None
    assert connection.connection_options(home, pair)["reconnect"] is False


def test_startup_shows_full_window_even_with_tray(tmp_path, monkeypatch):
    app = manager.make_app()
    before = app.property("udb_language")
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(DesktopController, "start_host", lambda _: None)
    monkeypatch.setattr(QuickControls, "install_tray", lambda _: True)
    monkeypatch.setattr(
        autostart, "enable_new_gui", lambda _: pytest.fail("existing profile")
    )
    observed = []

    def check():
        for window in app.topLevelWidgets():
            if isinstance(window, Workspace) and window.agent.home == tmp_path:
                observed.append((window.isVisible(), window.quick_controls.isVisible()))
                window.close()
        app.quit()

    QTimer.singleShot(200, check)
    try:
        manager.run(tmp_path)
    finally:
        app.setProperty("udb_language", before)
    assert observed == [(True, False)]
    assert not (tmp_path / "state/manager.lock").exists()
