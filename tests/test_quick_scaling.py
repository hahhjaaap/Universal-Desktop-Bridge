"""Compact controls remain usable on a high-DPI screen with little logical height."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtSvg")

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtWidgets import QApplication

from udb import desktop_control, host_client
from udb.desktop import DesktopController
from udb.manager import make_app
from udb.manager_quick import QuickControls
from udb.ui_theme import apply_theme
from udb.workspace_window import Workspace


@pytest.fixture
def owner(tmp_path, monkeypatch):
    app = make_app()
    previous = app.property("udb_language")
    app.setProperty("motion", False)
    host = dict(
        enabled=True,
        worker_ready=True,
        sessions=[
            dict(session_id="a" * 32, kind="browser", presentation="visible", tabs=2)
        ],
        resources=dict(admission_ready=False),
        emergency_hotkey_available=False,
    )
    monkeypatch.setattr(host_client, "status", lambda _agent: host)
    window = Workspace(DesktopController(tmp_path, monitor=False))
    yield window
    window._keep_in_tray = False
    window._quit_requested = True
    window.close()
    QThreadPool.globalInstance().waitForDone(2000)
    app.processEvents()
    window.deleteLater()
    app.processEvents()
    app.setProperty("udb_language", previous)


@pytest.mark.parametrize("language", ["en", "vi"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_small_height_keeps_emergency_controls_and_main_window_reachable(
    owner, language, theme
):
    app = QApplication.instance()
    app.setProperty("udb_language", language)
    apply_theme(app, theme)
    owner.show_quick()
    panel = owner.quick_controls
    panel.resize(440, 390)
    app.processEvents()
    assert panel.size().toTuple() == (440, 390)
    panel.activity_scroll.verticalScrollBar().setValue(
        panel.activity_scroll.verticalScrollBar().maximum()
    )
    app.processEvents()
    assert panel.activity_scroll.horizontalScrollBar().maximum() == 0
    for button in (
        panel.pause_button,
        panel.resume_button,
        panel.handoff_button,
        panel.stop_button,
        panel.expand_button,
    ):
        assert button.isVisible()
        assert panel.rect().contains(button.mapTo(panel, button.rect().topLeft()))
        assert panel.rect().contains(button.mapTo(panel, button.rect().bottomRight()))
        assert button.width() >= button.minimumSizeHint().width()
    assert not panel.handoff_button.isEnabled(), "Resource admission is still enforced"
    panel.pause_button.click()
    assert desktop_control.paused(owner.agent)
    assert panel.resume_button.isEnabled()
    panel.expand_button.click()
    assert owner.isVisible() and not panel.isVisible()
    assert owner.stack.currentIndex() == 0
    assert not (owner.agent.state / "computer-access.dpapi").exists()


def test_late_log_completion_does_not_touch_a_deleted_panel(owner, monkeypatch):
    callbacks = {}

    class DeferredWorker:
        def __init__(self, _fn):
            pass

        def start(self, done, failed):
            callbacks.update(done=done, failed=failed)

    monkeypatch.setattr("udb.manager_quick.Worker", DeferredWorker)
    panel = QuickControls(owner)
    panel.poll_activity()
    assert callbacks
    panel.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # A reader can complete after its window has been closed by the owner.
    # Both completion paths must release their worker without touching Qt.
    callbacks["done"]([])
    callbacks["failed"]("private filesystem failure")
    assert panel.worker is None


def test_log_worker_start_failure_preserves_local_pause(owner, monkeypatch):
    class BrokenWorker:
        def __init__(self, _fn):
            pass

        def start(self, _done, _failed):
            raise RuntimeError("synthetic queue failure")

    monkeypatch.setattr("udb.manager_quick.Worker", BrokenWorker)
    owner.show_quick()
    panel = owner.quick_controls
    panel.poll_activity()
    assert panel.worker is None
    assert panel._activity_unavailable
    panel.pause_button.click()
    assert desktop_control.paused(owner.agent)
    assert "synthetic" not in panel.activity_note.text()
