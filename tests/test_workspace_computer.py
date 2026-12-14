"""Computer controls fail closed and keep owner actions reachable on small screens."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtSvg")

from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from udb import desktop_control, host_client
from udb.desktop import DesktopController
from udb.manager import make_app
from udb.workspace_computer import ComputerPage


@pytest.fixture
def computer(tmp_path, monkeypatch):
    app = make_app()
    previous = app.property("udb_language")
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    host = dict(
        enabled=False,
        worker_ready=True,
        resources=dict(admission_ready=True, cpu_percent=10, ram_percent=25),
        emergency_hotkey_available=True,
        sessions=[],
    )
    monkeypatch.setattr(host_client, "status", lambda _agent: host)

    class Owner(QMainWindow):
        def __init__(self):
            super().__init__()
            self.controller = DesktopController(tmp_path, monitor=False)
            self.agent = self.controller.agent
            self.busy = False
            self.computer_tools = ComputerPage(self)
            self.setCentralWidget(self.computer_tools.build())

        def refresh(self):
            self.computer_tools.refresh()

        def pause_desktop_local(self, value):
            desktop_control.pause_local(self.agent, value)
            self.refresh()

        def browser_presentation_local(self, value):
            raise AssertionError("No real browser actions in UI fixture")

        def stop_host_local(self):
            raise AssertionError("No real host cleanup in UI fixture")

        def run_background(self, function):
            raise AssertionError("No real background jobs in UI fixture")

    owner = Owner()
    owner.resize(580, 270)
    owner.show()
    app.processEvents()
    yield owner, owner.computer_tools, host
    owner.controller.close()
    owner.close()
    owner.deleteLater()
    app.processEvents()
    app.setProperty("udb_language", previous)


def test_refresh_cannot_create_background_or_browser_permissions(computer):
    owner, controls, host = computer
    host["enabled"] = True
    controls.refresh()
    assert controls.host_enabled.isChecked()
    assert controls.browser_start_button.isEnabled()
    assert not (owner.agent.state / "host-settings.json").exists()
    assert not (owner.agent.state / "browser-settings.json").exists()
    assert not (owner.agent.state / "computer-access.dpapi").exists()


def test_failed_enable_restores_the_actual_toggle(computer, monkeypatch):
    owner, controls, _ = computer
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    def fail(*_args):
        raise OSError("Synthetic read-only settings")

    monkeypatch.setattr(host_client, "atomic_json", fail)
    controls.host_enabled.click()
    assert warnings == ["Synthetic read-only settings"]
    assert not controls.host_enabled.isChecked()
    assert not controls.browser_start_button.isEnabled()
    assert not (owner.agent.state / "host-settings.json").exists()


def test_failed_remember_signin_does_not_claim_it_was_saved(computer, monkeypatch):
    owner, controls, _ = computer
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    def fail(*_args):
        raise OSError("Synthetic saved-login failure")

    monkeypatch.setattr("udb.browser_settings.set_remember_login_local", fail)
    controls.browser_remember.click()
    assert warnings == ["Synthetic saved-login failure"]
    assert not controls.browser_remember.isChecked()
    assert not (owner.agent.state / "browser-settings.json").exists()


def test_unreadable_health_clears_readiness_but_allows_emergency_actions(
    computer, monkeypatch
):
    owner, controls, host = computer
    host["enabled"] = True
    controls.refresh()
    assert controls.browser_start_button.isEnabled()

    def fail(_agent):
        raise OSError("Private failure details")

    monkeypatch.setattr(host_client, "status", fail)
    controls.refresh()
    assert controls.desktop_state_pill._status == ("Unknown", "neutral")
    assert not controls.browser_start_button.isEnabled()
    assert not controls.workspace_start_button.isEnabled()
    assert not controls.browser_login_button.isEnabled()
    assert not controls.host_enabled.isEnabled()
    assert controls.host_stop_button.isEnabled()
    controls.desktop_pause_button.click()
    assert desktop_control.paused(owner.agent)
    assert controls.desktop_resume_button.isEnabled()
    assert "Private" not in controls.desktop_pause_status.text()


def test_session_preview_does_not_leak_tasks_or_identifiers(computer):
    _, controls, host = computer
    host["enabled"] = True
    host["sessions"] = [
        dict(
            session_id="a" * 32,
            kind="browser",
            tabs=2,
            presentation="visible",
            task="<b>Private medical report</b>",
        )
    ]
    controls.refresh()
    item = controls.host_sessions.topLevelItem(0)
    displayed = " ".join(item.text(i) + item.toolTip(i) for i in range(3))
    assert "Private medical" not in displayed
    assert "a" * 32 not in displayed
    assert "<b>" not in displayed
    assert item.text(1) == "You're in control"
    assert controls.browser_background_button.isEnabled()
    assert not controls.browser_remember.isEnabled()
    host["resources"]["admission_ready"] = False
    controls.refresh()
    assert not controls.browser_background_button.isEnabled()


def test_explicit_unknown_pause_is_not_reread_or_treated_as_resumed(
    computer, monkeypatch
):
    _, controls, host = computer
    host["enabled"] = True
    monkeypatch.setattr(
        desktop_control,
        "paused",
        lambda _agent: pytest.fail("A shared unknown snapshot must stay unknown"),
    )
    controls.refresh(host=host, paused=None)
    assert controls.desktop_state_pill._status == ("Unknown", "neutral")
    assert controls.desktop_pause_button.isEnabled()
    assert not controls.desktop_resume_button.isEnabled()


def test_emergency_controls_fit_compact_height_and_body_still_scrolls(computer):
    owner, controls, _ = computer
    controls.scroll.verticalScrollBar().setValue(
        controls.scroll.verticalScrollBar().maximum()
    )
    QApplication.processEvents()
    assert owner.height() == 270
    assert controls.scroll.verticalScrollBar().maximum() > 0
    assert controls.scroll.horizontalScrollBar().maximum() == 0
    for button in (
        controls.desktop_pause_button,
        controls.desktop_resume_button,
        controls.host_stop_button,
    ):
        assert button.isVisible()
        assert owner.rect().contains(button.mapTo(owner, button.rect().topLeft()))
        assert owner.rect().contains(button.mapTo(owner, button.rect().bottomRight()))
    controls.desktop_pause_button.click()
    assert desktop_control.paused(owner.agent)
