"""Exercise the desktop entry point with disposable profiles and no remote access."""

import json
import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtSvg")

from PySide6.QtCore import QPoint, QRect, QTimer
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
    ctl.save_settings({"language": "en", "theme": "dark", "motion": False})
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
    win.go("settings")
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
    assert live.timeline.topLevelItem(0).toolTip(2) == "Needs review"
    live.filters.buttons()[2].click()
    assert live.timeline.topLevelItem(0).toolTip(2) == "Result returned"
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


@pytest.mark.parametrize("locale", ["en", "vi"])
@pytest.mark.parametrize("paired", [False, True])
def test_layout_stays_within_viewport_at_navigation_breakpoints(
    screen, monkeypatch, locale, paired
):
    win = screen
    if paired:
        pair = (setup.PRIVATE_RELAY, "a" * 32)
        (win.agent.home / "cloud-pairing.json").write_text(
            json.dumps(dict(relay=pair[0], device_id=pair[1]))
        )
        connection.remember_route(win.agent.home, pair, True, reconnect=True)
        monkeypatch.setattr(win.controller, "alive", lambda name: name == "cloud")
    win.preference("language", locale)
    QApplication.processEvents()
    for width in (710, 900, 980, 1024, 1170):
        win.resize(width, 650)
        for index in range(win.stack.count()):
            win.navigate(index)
            QApplication.processEvents()
            assert win.width() == width
            for control in (win.heading, win.quick, win.pause, win.cut):
                if control.isVisible():
                    bounds = QRect(control.mapTo(win, QPoint(0, 0)), control.size())
                    assert win.rect().contains(bounds), (locale, width, index)
            page = win.stack.currentWidget()
            if isinstance(page, QScrollArea):
                assert page.horizontalScrollBar().maximum() == 0, (locale, width, index)


@pytest.mark.parametrize(
    ("key", "attribute", "value"),
    [
        ("theme", "appearance", "light"),
        ("language", "locale_picker", "vi"),
        ("motion", "motion", True),
    ],
)
def test_failed_preference_save_restores_control_and_can_retry(
    screen, monkeypatch, key, attribute, value
):
    win = screen
    win.navigate(4)
    before = win.controller.settings()
    app = QApplication.instance()
    properties = {k: app.property(k) for k in ("udb_theme", "udb_language", "motion")}
    control = getattr(win, attribute)
    old = control.isChecked() if key == "motion" else control.currentData()

    def change():
        if key == "motion":
            control.click()
        else:
            control.setCurrentIndex(control.findData(value))
            control.activated.emit(control.currentIndex())
        app.processEvents()

    def fail(_):
        raise OSError("synthetic storage failure")

    with monkeypatch.context() as patcher:
        patcher.setattr(win.controller, "save_settings", fail)
        change()
    assert win.notice.isVisible()
    assert win.controller.settings() == before
    assert (control.isChecked() if key == "motion" else control.currentData()) == old
    assert {k: app.property(k) for k in properties} == properties
    change()
    assert win.controller.settings()[key] == value
    assert not win.notice.isVisible()


def test_settings_can_convert_verified_background_startup(screen, monkeypatch):
    win = screen
    state = dict(supported=True, enabled=True, matches_current=True, gui_enabled=False)
    calls = []
    monkeypatch.setattr(autostart, "status", lambda _: state)

    def change(settings, enabled, *, replace_owned):
        calls.append((enabled, replace_owned))
        state["gui_enabled"] = enabled

    monkeypatch.setattr(autostart, "set_gui_startup", change)
    win.navigate(4)
    assert win.startup.isEnabled() and not win.startup.isChecked()
    assert "background" in win.startup_note.text()
    win.startup.click()
    assert calls == [(True, True)] and win.startup.isChecked()
    assert not win.startup_note.isVisible()
    state.update(matches_current=False, gui_enabled=False)
    win.startup_state()
    assert not win.startup.isEnabled()


def test_advanced_routes_share_one_window_preferences_and_operation(
    screen, monkeypatch
):
    import threading

    from PySide6.QtWidgets import QMainWindow

    controller = screen.controller
    for old_index, new_index in enumerate((5, 6, 7, 3, 2, 8)):
        screen.open_advanced(old_index)
        assert screen.stack.currentIndex() == new_index
    managers = [
        widget
        for widget in QApplication.topLevelWidgets()
        if isinstance(widget, QMainWindow)
        and getattr(widget, "controller", None) is controller
    ]
    assert managers == [screen]
    assert screen.project_tools.controller is controller
    assert screen.computer_tools.controller is controller
    writes = []
    save = controller.save_settings

    def record(prefs):
        writes.append(prefs)
        save(prefs)

    monkeypatch.setattr(controller, "save_settings", record)
    screen.go("settings")
    choice = screen.appearance.findData("light")
    screen.appearance.setCurrentIndex(choice)
    screen.appearance.activated.emit(choice)
    screen.preference("motion", True)
    assert screen.appearance.currentData() == "light"
    assert screen.motion.isChecked()
    assert len(writes) == 2
    release = threading.Event()
    results = []
    try:
        screen.run_background(lambda: release.wait(5), results.append)
        assert screen.busy
        screen.run_background(lambda: results.append("duplicate"))
        screen.pause_desktop_local(True)
        assert desktop_control.paused(screen.agent)
        screen.go("projects")
        assert screen.busy and not controller.closed.is_set()
    finally:
        release.set()
    until = time.monotonic() + 5
    while screen.busy and time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.01)
    assert results == [True]
    assert not screen.busy and not controller.closed.is_set()


def test_overview_pending_count_matches_review_after_expiry(screen):
    agent = screen.agent
    with agent.connect() as db:
        for name, created in (("old", 0), ("live", time.time())):
            db.execute(
                "INSERT INTO requests(id,kind,status,created) VALUES (?, 'write','pending',?)",
                (name, created),
            )
    assert agent.pending_local(count_only=True) == 1
    assert [r["id"] for r in agent.pending_local()] == ["live"]


def test_worker_submission_failure_releases_shared_operation(screen, monkeypatch):
    def unavailable(*_):
        raise RuntimeError("pool unavailable")

    monkeypatch.setattr(manager.Worker, "start", unavailable)
    outcomes = []
    screen.run_background(lambda: outcomes.append("ran"), outcomes.append)
    assert outcomes == [None]
    assert not screen.busy and screen.worker is None
    assert screen.action.isEnabled() and screen.notice.isVisible()
