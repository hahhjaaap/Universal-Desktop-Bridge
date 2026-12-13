"""Headless-to-GUI handoff uses a confirmed, graceful stop and an exclusive lease."""

import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from udb import (
    core,
    headless,
    manager,
    manager_quick,
    owner_command,
    setup_gui,
    workspace_window,
)


class Lease:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.attempts = []

    def getLockInfo(self):
        return True, 421, "synthetic-host", "synthetic-udb"

    def tryLock(self, wait):
        self.attempts.append(wait)
        return self.acquired

    def unlock(self):
        pytest.fail("A failed handoff must never release another owner's lease")


@pytest.fixture
def handoff(monkeypatch, tmp_path):
    app = manager.make_app()
    previous = app.property("udb_language")
    app.setProperty("udb_language", "en")
    state = dict(pid=421, instance="a" * 32)
    warnings, information, calls = [], [], []
    monkeypatch.setattr(owner_command, "headless_state", lambda _: dict(state))
    monkeypatch.setattr(owner_command, "executable", lambda _: Path("synthetic.exe"))
    monkeypatch.setattr(
        owner_command,
        "stop",
        lambda *args, **kwargs: (
            calls.append((args, kwargs)) or {"manager_running": False}
        ),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(
        QMessageBox, "information", lambda *args: information.append(args[2])
    )
    original_exec = QMessageBox.exec

    def answer(role):
        def choose(box):
            button = next(b for b in box.buttons() if box.buttonRole(b) == role)
            QTimer.singleShot(0, button.click)
            return original_exec(box)

        monkeypatch.setattr(QMessageBox, "exec", choose)

    answer(QMessageBox.ButtonRole.AcceptRole)
    yield SimpleNamespace(
        app=app,
        home=tmp_path,
        state=state,
        calls=calls,
        warnings=warnings,
        information=information,
        answer=answer,
    )
    app.processEvents()
    app.setProperty("udb_language", previous)


def test_keep_running_never_sends_stop_or_takes_lease(handoff):
    handoff.answer(QMessageBox.ButtonRole.RejectRole)
    lease = Lease()
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert not handoff.calls and not lease.attempts
    assert not handoff.warnings


def test_confirmed_handoff_waits_responsively_and_preserves_preferences(
    handoff, monkeypatch
):
    state_dir = handoff.home / "state"
    state_dir.mkdir()
    preference = state_dir / "setup-connection.json"
    before = b'{"synthetic": true, "reconnect": false}'
    preference.write_bytes(before)
    entered, release = threading.Event(), threading.Event()
    observed = []

    def stop(home, executable, *, wait):
        handoff.calls.append((home, executable, wait))
        entered.set()
        if not release.wait(5):
            raise RuntimeError("The GUI event loop did not service its timer")
        return {"manager_running": False}

    monkeypatch.setattr(owner_command, "stop", stop)
    pulse = QTimer()
    pulse.setInterval(5)

    def check_progress():
        dialog = handoff.app.activeModalWidget()
        if isinstance(dialog, manager._GuiHandoff) and entered.is_set():
            dialog.reject()
            dialog.close()
            observed.append(dialog.isVisible() and dialog.pending)
            release.set()
            pulse.stop()

    pulse.timeout.connect(check_progress)
    pulse.start()
    lease = Lease()
    try:
        assert manager._handoff_to_gui(handoff.home, lease)
    finally:
        release.set()
        pulse.stop()
    assert observed == [True]
    assert handoff.calls == [(handoff.home, Path("synthetic.exe"), 15)]
    assert lease.attempts == [1000]
    assert preference.read_bytes() == before
    assert not handoff.warnings


@pytest.mark.parametrize("report", [{"manager_running": True}, {}, None])
def test_unconfirmed_stop_does_not_acquire_or_force_release(
    handoff, monkeypatch, report
):
    monkeypatch.setattr(owner_command, "stop", lambda *a, **kw: report)
    lease = Lease()
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert not lease.attempts
    assert len(handoff.warnings) == 1


def test_stop_error_is_sanitized_and_not_retried(handoff, monkeypatch):
    def fail(*args, **kwargs):
        handoff.calls.append((args, kwargs))
        raise RuntimeError("SYNTHETIC_PRIVATE_STATE")

    monkeypatch.setattr(owner_command, "stop", fail)
    lease = Lease()
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert len(handoff.calls) == 1 and not lease.attempts
    assert "SYNTHETIC_PRIVATE_STATE" not in " ".join(handoff.warnings)


def test_new_lock_holder_is_preserved_after_stop(handoff):
    lease = Lease(acquired=False)
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert len(handoff.calls) == 1 and lease.attempts == [1000]
    assert len(handoff.warnings) == 1


@pytest.mark.parametrize("state", [None, dict(pid=999, instance="a" * 32)])
def test_unverified_headless_process_is_never_stopped(handoff, monkeypatch, state):
    monkeypatch.setattr(owner_command, "headless_state", lambda _: state)
    lease = Lease()
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert not handoff.calls and not lease.attempts
    assert len(handoff.information) == 1


def test_changed_session_after_confirmation_is_not_stopped(handoff, monkeypatch):
    states = iter([handoff.state, dict(pid=421, instance="b" * 32)])
    monkeypatch.setattr(owner_command, "headless_state", lambda _: next(states))
    lease = Lease()
    assert not manager._handoff_to_gui(handoff.home, lease)
    assert not handoff.calls and not lease.attempts
    assert len(handoff.warnings) == 1


@pytest.mark.parametrize("action", [None, "reconnect"])
def test_handoff_enters_full_workspace_and_honors_saved_reconnect(
    handoff, monkeypatch, action
):
    events = []
    state_dir = handoff.home / "state"
    state_dir.mkdir()
    agent = SimpleNamespace(home=handoff.home, state=state_dir)
    lease = Lease()
    answers = iter([False, True])
    monkeypatch.setattr(lease, "tryLock", lambda _: next(answers))
    monkeypatch.setattr(lease, "setStaleLockTime", lambda _: None, raising=False)
    monkeypatch.setattr(lease, "unlock", lambda: events.append("unlock"))
    monkeypatch.setattr(manager, "QLockFile", lambda _: lease)
    monkeypatch.setattr(manager, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(manager, "_show_existing", lambda _: False)
    monkeypatch.setattr(core, "Agent", lambda _: agent)
    monkeypatch.setattr(headless, "manager_status", lambda _: {"mode": "headless"})
    monkeypatch.setattr(setup_gui, "startup_action", lambda _: action)
    monkeypatch.setattr(manager, "apply_theme", lambda *a: None)
    monkeypatch.setattr(
        manager,
        "make_app",
        lambda: SimpleNamespace(setProperty=handoff.app.setProperty, exec=lambda: 0),
    )

    class Controller:
        def __init__(self, home):
            assert handoff.calls
            self.closed = threading.Event()
            events.append("controller")

        def settings(self):
            return {"language": "en"}

        def start_host(self):
            events.append("host")

        def start_cloud(self, **kwargs):
            assert kwargs["reconnect"] is True
            events.append("reconnect")

        def close(self):
            self.closed.set()
            events.append("closed")

    class Window:
        def __init__(self, controller):
            self.settings = object()

        def show(self):
            events.append("full window")

        def run_background(self, operation):
            operation()

    monkeypatch.setattr(manager, "DesktopController", Controller)
    monkeypatch.setattr(workspace_window, "Workspace", Window)
    monkeypatch.setattr(
        manager_quick,
        "QuickControls",
        lambda _: SimpleNamespace(install_tray=lambda: events.append("tray")),
    )
    assert manager.run(handoff.home) == 0
    assert events == [
        "controller",
        "host",
        "tray",
        "full window",
        *(["reconnect"] if action == "reconnect" else []),
        "closed",
        "unlock",
    ]


def test_real_qt_lease_resolves_only_current_owner(tmp_path):
    import os

    from PySide6.QtCore import QLockFile

    path = str(tmp_path / "manager.lock")
    owner = QLockFile(path)
    contender = QLockFile(path)
    assert owner.tryLock(0)
    try:
        assert not contender.tryLock(0)
        assert manager._lock_owner(contender) == os.getpid()
    finally:
        owner.unlock()
    assert manager._lock_owner(contender) is None
