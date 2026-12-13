"""Real Qt, disposable Windows profiles and simulated authenticated relay replies."""

import json
import os
import threading
import time
from urllib.error import HTTPError

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit

from udb import autostart, computer_access, connection, setup, setup_gui
from udb.config import Settings
from udb.desktop import DesktopController
from udb.onboarding import paired_cloud

DEVICE = "a" * 32
TOKEN = "synthetic-" + "c" * 48
RELAY = setup.PRIVATE_RELAY
ACCOUNT = RELAY + "/v1/account/mcp"


def pair(home, device=DEVICE):
    (home / "cloud-pairing.json").write_text(
        json.dumps({"relay": RELAY, "device_id": device})
    )


@pytest.fixture
def profile(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = Settings(tmp_path, tmp_path / "work")
    monkeypatch.setattr(setup_gui, "effective", lambda _: settings)
    monkeypatch.setattr(setup_gui, "foreground", lambda _: True)
    monkeypatch.setattr(setup.cloud_secrets, "load_device_token", lambda *_: TOKEN)
    monkeypatch.setattr(
        autostart, "status", lambda _: {"supported": False, "enabled": False}
    )
    monkeypatch.setattr(
        setup_gui.webbrowser, "open", lambda *_: pytest.fail("Unexpected browser")
    )
    monkeypatch.setattr(setup, "fleet_link_status", lambda *_: True)
    ctl = DesktopController(tmp_path, monitor=False)
    yield app, settings, ctl
    ctl.close()


def complete(app, dialog):
    until = time.monotonic() + 5
    while dialog.worker and time.monotonic() < until:
        app.processEvents()
        time.sleep(0.005)
    assert not dialog.worker


def test_first_run_and_reboot_use_verified_account_route_without_repeating_oauth(
    profile, monkeypatch
):
    app, settings, ctl = profile
    home = settings.home
    assert setup_gui.startup_action(home) == "welcome"
    calls = []
    monkeypatch.setattr(
        setup_gui.webbrowser, "open", lambda url: calls.append(url) or True
    )

    def enroll(home, browser, **kwargs):
        browser(RELAY + "/v1/setup/enrollments/" + DEVICE + "/approval?code=12345ABCDE")
        pair(home)

    monkeypatch.setattr(setup, "enroll", enroll)

    def request(_opener, url, **kwargs):
        calls.append(url)
        if url.endswith("/challenge"):
            assert kwargs["proof"] == TOKEN
            return 200, {}
        return 200, {"protocol": 2, "browser_enrollment": True}

    monkeypatch.setattr(setup, "_request_json", request)
    statuses = iter([(False, False), (True, False), (True, True)])

    def remote(*args):
        online, verified = next(statuses)
        return {
            "account_fleet": True,
            "cloud_agent_online": online,
            "authenticated_mcp_verified": verified,
        }

    monkeypatch.setattr(setup, "device_status", remote)
    monkeypatch.setattr(
        ctl, "start_process", lambda name, argv: calls.append((name, argv))
    )
    dialog = setup_gui.SetupDialog(ctl.agent, ctl)
    dialog.show()
    assert not calls
    dialog.next.click()
    complete(app, dialog)
    assert dialog.phase == "ready" and not dialog.error
    assert len(calls) == 4 and "approval?code" in calls[1]
    assert calls[2][0] == "cloud" and "--disable-terminal" in calls[2][1]
    assert calls[3].endswith("/challenge")
    assert connection.cloud_mcp_url(home) == ACCOUNT
    assert setup_gui.startup_action(home) == "resume"
    dialog.reject()
    # Close on the last page, then return after the short status proof expires.
    monkeypatch.setattr(
        setup,
        "device_status",
        lambda *_: {"account_fleet": True, "cloud_agent_online": True},
    )
    dialog = setup_gui.SetupDialog(ctl.agent, ctl)
    dialog.show()
    dialog.next.click()
    complete(app, dialog)
    assert dialog.phase == "permissions" and len(calls) == 4
    dialog.language.setCurrentIndex(0)
    assert "Previously verified" in dialog.title.text()
    assert "No fresh authenticated MCP evidence" in dialog.detail.text()
    assert "bridge_status" in dialog.detail.text()
    dialog.language.setCurrentIndex(1)
    assert "Đã xác minh trước đó" in dialog.title.text()
    assert "Chưa có bằng chứng MCP xác thực mới" in dialog.detail.text()
    assert dialog.next.text() == "Hoàn tất"
    dialog.next.click()
    assert setup_gui.startup_action(home) == "reconnect"
    assert not (ctl.agent.state / computer_access.NAME).exists()
    assert TOKEN not in "".join(
        p.read_text() for p in ctl.agent.state.glob("setup*.json")
    )
    setup_gui.disconnect(ctl)
    assert setup_gui.startup_action(home) is None
    assert connection.cloud_mcp_url(home) == ACCOUNT


def test_preferences_never_follow_a_different_device_or_corrupt_state(profile):
    _, settings, ctl = profile
    home = settings.home
    pair(home)
    assert setup_gui.startup_action(home) is None
    connection.remember_route(home, paired_cloud(home), True, reconnect=True)
    assert setup_gui.startup_action(home) == "reconnect"
    pair(home, "b" * 32)
    assert setup_gui.startup_action(home) is None
    assert connection.cloud_mcp_url(home).endswith("/v1/devices/" + "b" * 32 + "/mcp")
    (ctl.agent.state / "setup-connection.json").write_text(
        '{"reconnect": true, "fleet": true}'
    )
    assert setup_gui.startup_action(home) is None


@pytest.mark.parametrize(
    "status,reason",
    [(403, "denied"), (401, "denied"), (429, "limited"), (503, "network")],
)
def test_revocation_or_network_failure_preserves_pairing_without_launch(
    profile, monkeypatch, status, reason
):
    _, settings, ctl = profile
    pair(settings.home)
    before = (settings.home / "cloud-pairing.json").read_bytes()

    def denied(*_):
        raise HTTPError(RELAY, status, TOKEN, None, None)

    monkeypatch.setattr(setup, "device_status", denied)
    monkeypatch.setattr(ctl, "start_cloud", lambda **kw: pytest.fail("No launch"))
    events = []
    assert (
        setup_gui._run(
            settings, ctl, threading.Event(), lambda *args: events.append(args)
        )
        == reason
    )
    assert TOKEN not in repr(events)
    assert (settings.home / "cloud-pairing.json").read_bytes() == before


def test_close_prevents_launch_and_resume_keeps_verification_challenge(
    profile, monkeypatch
):
    _, settings, ctl = profile
    pair(settings.home)
    stop = threading.Event()

    def cancel(*_):
        stop.set()
        return {"cloud_agent_online": False}

    monkeypatch.setattr(setup, "device_status", cancel)
    monkeypatch.setattr(ctl, "start_cloud", lambda **kw: pytest.fail("No launch"))
    setup_gui._run(settings, ctl, stop, lambda *_: None)
    stop.clear()
    monkeypatch.setattr(setup, "device_status", lambda *_: {"cloud_agent_online": True})

    def network(*a, **kw):
        raise OSError(TOKEN)

    monkeypatch.setattr(setup, "_request_json", network)

    def attempt():
        assert setup_gui._run(settings, ctl, stop, lambda *_: None) == "network"
        assert setup_gui.startup_action(settings.home) == "resume"
        return setup.read_journal(settings.home)["challenge"]

    assert attempt() == attempt()


def test_local_permission_needs_typed_phrase_and_foreground_and_can_be_revoked(
    profile, monkeypatch
):
    app, _, ctl = profile
    changes = []
    monkeypatch.setattr(
        computer_access, "_issue", lambda agent, ttl: changes.append(ttl)
    )
    monkeypatch.setattr(
        computer_access, "revoke_local", lambda agent: changes.append("revoke")
    )

    def confirm():
        dialog = app.activeModalWidget()
        buttons = dialog.findChild(QDialogButtonBox)
        allow = next(
            b
            for b in buttons.buttons()
            if buttons.buttonRole(b) == QDialogButtonBox.ButtonRole.AcceptRole
        )
        phrase = dialog.findChild(QLineEdit)
        if phrase:
            phrase.setText("yes")
            assert not allow.isEnabled()
            phrase.setText("ALLOW COMPUTER")
        allow.click()

    for active in (False, True):
        monkeypatch.setattr(setup_gui, "foreground", lambda _, active=active: active)
        QTimer.singleShot(0, confirm)
        setup_gui.permissions(ctl.agent, None)
        assert changes == ([8 * 3600] if active else [])
    monkeypatch.setattr(computer_access, "summary", lambda _: {"enabled": True})
    QTimer.singleShot(0, confirm)
    setup_gui.permissions(ctl.agent, None, True)
    assert changes == [8 * 3600, "revoke"]


def test_sign_in_starts_only_consented_pairing_with_terminal_off(profile, monkeypatch):
    _, settings, ctl = profile
    home = settings.home
    pair(home)
    called = []
    monkeypatch.setattr(ctl, "start_process", lambda name, argv: called.append(argv))
    ctl.start_cloud(safe_settings=settings, reconnect=True)
    assert not called
    connection.remember_route(home, paired_cloud(home), True, reconnect=True)
    ctl.start_cloud(safe_settings=settings, reconnect=True)
    assert (
        len(called) == 1
        and "cloud-agent" in called[0]
        and "--disable-terminal" in called[0]
    )
    assert TOKEN not in repr(called) and "--access" not in called[0]
    pair(home, "b" * 32)
    ctl.start_cloud(safe_settings=settings, reconnect=True)
    assert len(called) == 1


def test_setup_can_explicitly_convert_owned_background_startup(profile, monkeypatch):
    app, _, ctl = profile
    current = dict(
        supported=True, enabled=True, matches_current=True, gui_enabled=False
    )
    calls = []
    monkeypatch.setattr(autostart, "status", lambda _: current)

    def change(settings, value, *, replace_owned):
        calls.append((value, replace_owned))
        current.update(gui_enabled=value, enabled=value)

    monkeypatch.setattr(autostart, "set_gui_startup", change)
    dialog = setup_gui.SetupDialog(ctl.agent, ctl)
    dialog.show()
    app.processEvents()
    assert dialog.logon.isEnabled() and not dialog.logon.isChecked()
    assert not calls
    dialog.logon.click()
    assert calls == [(True, True)] and dialog.logon.isChecked()
    dialog.logon.click()
    assert calls == [(True, True), (False, False)] and not dialog.logon.isChecked()
    dialog.reject()


def test_finishing_setup_preserves_unchosen_background_startup(profile, monkeypatch):
    _, settings, ctl = profile
    pair(settings.home)
    monkeypatch.setattr(
        autostart,
        "status",
        lambda _: dict(
            supported=True, enabled=True, matches_current=True, gui_enabled=False
        ),
    )
    monkeypatch.setattr(
        autostart,
        "set_gui_startup",
        lambda *a, **kw: pytest.fail("Unchecked legacy startup must be preserved"),
    )
    dialog = setup_gui.SetupDialog(ctl.agent, ctl)
    dialog.phase = "permissions"
    dialog.info = dict(device=DEVICE, endpoint=ACCOUNT, fleet=True)
    dialog.render()
    assert dialog.logon.isEnabled() and not dialog.logon.isChecked()
    dialog.save()
    assert not dialog.error
    assert setup.read_journal(settings.home)["phase"] == "authenticated_mcp_verified"
    assert not (settings.home / "state/computer-access.dpapi").exists()
