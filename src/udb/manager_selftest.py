"""Disposable acceptance checks for the single Orbit workspace.

The same entry point runs from source and the packaged Windows executable. It
never opens a real profile, starts a Cloud Agent, or approves a proposed change.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def _bounds(widget, owner):
    from PySide6.QtCore import QPoint, QRect

    return QRect(widget.mapTo(owner, QPoint(0, 0)), widget.size())


def assert_page_layout(window):
    """Catch the compressed labels/overlapping cards seen in the old Advanced UI."""
    from PySide6.QtWidgets import QLabel, QScrollArea

    page = window.stack.currentWidget()
    for control in (window.heading, window.quick, window.pause, window.cut):
        if control.isVisible():
            assert window.rect().contains(_bounds(control, window)), (
                "Persistent control lies outside the window",
                window.stack.currentIndex(),
                control.text(),
                _bounds(control, window),
            )
    for scroll in page.findChildren(QScrollArea) + [page]:
        if isinstance(scroll, QScrollArea):
            assert scroll.horizontalScrollBar().maximum() == 0, (
                "Page overflows horizontally",
                window.stack.currentIndex(),
                scroll.objectName(),
            )
            if scroll.widget() is not None:
                assert scroll.widget().width() <= scroll.viewport().width(), (
                    "Scroll content is clipped horizontally",
                    window.stack.currentIndex(),
                )
    labels = [
        label
        for label in page.findChildren(QLabel)
        if label.isVisibleTo(window) and label.text().strip()
    ]
    for label in labels:
        required = (
            label.heightForWidth(label.width())
            if label.wordWrap()
            else label.fontMetrics().height()
        )
        assert label.height() >= required, (
            "Text was compressed vertically",
            window.stack.currentIndex(),
            label.text(),
            label.size(),
            required,
        )
    for index, label in enumerate(labels):
        for other in labels[index + 1 :]:
            if label.parentWidget() is other.parentWidget():
                assert not label.geometry().intersects(other.geometry()), (
                    "Sibling labels overlap",
                    window.stack.currentIndex(),
                    label.text(),
                    other.text(),
                )


def _seed_history(controller):
    """Seed bounded literal source/log data without invoking a runner."""
    jid = "a" * 32
    job = controller.agent.state / "jobs" / jid
    (job / "input").mkdir(parents=True)
    (job / "output").mkdir()
    script = 'print("<b>literal source</b>")\n'
    (job / "input" / "task.py").write_text(script, encoding="utf-8")
    (job / "output" / "output.log").write_text(
        "old line\n" * 5000 + "live <b>literal output</b>\n", encoding="utf-8"
    )
    with controller.agent.connect() as db:
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?)",
            (
                jid,
                "reviewing",
                json.dumps({"project": "demo", "language": "python"}),
            ),
        )
    return script


def _review_without_approving(window, source, request, captures):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from . import desktop_vm
    from .manager_dialogs import ApprovalDialog, SourceDialog

    agent = window.agent
    window.go("projects")
    tools = window.project_tools
    assert tools.projects.topLevelItemCount() == 1
    assert tools.selected_project["id"] == "demo"
    assert tools.pending_rows[request["request_id"]]["status"] == "pending"
    assert tools.review_button.isEnabled()
    window.go("approvals")
    assert tools.requests.topLevelItemCount() == 1
    dialog = ApprovalDialog(agent, tools.pending_rows[request["request_id"]], window)
    try:
        dialog.show()
        QApplication.processEvents()
        assert not dialog.approve.isEnabled()
        assert dialog.full.toPlainText() == 'print("<b>literal source</b>")\n'
        dialog.reviewed.setFocus()
        QTest.keyClick(dialog.reviewed, Qt.Key.Key_Space)
        assert dialog.reviewed.isChecked() and dialog.approve.isEnabled()
        if captures:
            assert dialog.grab().save(str(captures / "approval-dialog.png"))
        assert not (source / "gui-proof.py").exists()
        assert agent.request_status(request["request_id"])["status"] == "pending"
    finally:
        dialog.reject()
        dialog.deleteLater()
        QApplication.processEvents()
    browse = SourceDialog(agent, "demo", window)
    try:
        found = False
        for index in range(browse.files.count()):
            item = browse.files.item(index)
            entry = item.data(Qt.ItemDataRole.UserRole)
            if entry.get("path") == "hello.py":
                browse.open_item(item)
                found = True
                break
        assert found and browse.code.toPlainText() == "value = 1\n"
    finally:
        browse.close()
        browse.deleteLater()
        QApplication.processEvents()
    from unittest.mock import patch

    with patch.object(desktop_vm, "available", return_value=True):
        proposal = agent.propose_desktop("demo", "Synthetic permission preview", 600)
    window.refresh()
    permission = ApprovalDialog(
        agent, tools.pending_rows[proposal["request_id"]], window
    )
    try:
        permission.show()
        QApplication.processEvents()
        assert permission.is_desktop and not permission.approve.isEnabled()
        assert "Sandbox guest only" in permission.preview.toPlainText()
        if captures:
            assert permission.grab().save(str(captures / "desktop-permission.png"))
    finally:
        permission.reject()
        permission.deleteLater()
        QApplication.processEvents()
    assert agent.request_status(proposal["request_id"])["status"] == "pending"


def _visit_pages(app, window, captures, *, full_matrix):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea

    locales = ("en", "vi") if full_matrix else ("vi",)
    appearances = ("light", "dark") if full_matrix else ("dark",)
    # Native Windows may cap large windows at the current monitor's work
    # area (unlike the offscreen test platform). Keep the exact compact case;
    # exercise the wider layout within the actual desktop when possible.
    available = window.screen().availableGeometry()
    wide = (1140, 750)
    if app.platformName() == "windows":
        # Fail explicitly if the runner cannot host the supported compact
        # client area plus native decorations. Never silently shrink or skip
        # the requested layout checks at a higher scale.
        assert available.width() >= 744 and available.height() >= 446, (
            "Windows test display is too small for the 720x390 client area",
            available.size().toTuple(),
            window.devicePixelRatioF(),
            "Use a larger physical display or lower Windows scaling",
        )
        wide = (
            min(wide[0], available.width() - 24),
            min(wide[1], available.height() - 56),
        )
    viewports = ((720, 390), wide) if full_matrix else ((720, 390),)
    for locale in locales:
        window.go("settings")
        choice = window.locale_picker.findData(locale)
        window.locale_picker.setCurrentIndex(choice)
        window.locale_picker.activated.emit(choice)
        QTest.qWait(20)
        assert window.heading.text() == ("Settings" if locale == "en" else "Cài đặt")
        assert window.controller.settings()["language"] == locale
        assert not window.startup.isEnabled() and not window.reconnect.isEnabled()
        for appearance in appearances:
            window.go("settings")
            choice = window.appearance.findData(appearance)
            window.appearance.setCurrentIndex(choice)
            window.appearance.activated.emit(choice)
            assert window.controller.settings()["theme"] == appearance
            for width, height in viewports:
                window.resize(width, height)
                QTest.qWait(20)
                assert window.size().toTuple() == (width, height), (
                    "Native window did not accept the requested logical size",
                    (width, height),
                    window.size().toTuple(),
                    window.minimumSize().toTuple(),
                    available.size().toTuple(),
                    app.platformName(),
                )
                assert window.stack.count() == 9
                for index, button in enumerate(window.nav):
                    # Scrolling the rail is part of navigating on short screens.
                    ancestor = button.parentWidget()
                    while ancestor is not None:
                        if isinstance(ancestor, QScrollArea):
                            ancestor.ensureWidgetVisible(button)
                            break
                        ancestor = ancestor.parentWidget()
                    button.click()
                    QTest.qWait(20)
                    assert window.stack.currentIndex() == index
                    assert button.isChecked() and button.accessibleName()
                    assert window.rect().contains(_bounds(button, window))
                    assert_page_layout(window)
                    if captures and (full_matrix or index in (2, 3, 5, 6, 7, 8)):
                        name = f"workspace-{index}-{locale}-{appearance}-{width}.png"
                        assert window.grab().save(str(captures / name))
                # Local emergency controls stay visible as Computer's body scrolls.
                window.go("computer")
                computer = window.computer_tools
                computer.scroll.verticalScrollBar().setValue(
                    computer.scroll.verticalScrollBar().maximum()
                )
                app.processEvents()
                for control in (
                    computer.desktop_pause_button,
                    computer.desktop_resume_button,
                    computer.host_stop_button,
                ):
                    assert control.isVisible()
                    assert window.rect().contains(_bounds(control, window))


def self_test(preview_dir=None):
    """Run native/frozen acceptance using disposable synthetic owner state only."""
    import tempfile
    from unittest.mock import patch

    from PySide6.QtCore import Qt, QThreadPool
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMainWindow, QScrollArea

    from .activity import Activity
    from .desktop import DesktopController
    from .desktop_control import paused
    from .manager import make_app
    from .ui_theme import apply_theme
    from .workspace_window import Workspace

    app = make_app()
    previous = {
        key: app.property(key)
        for key in ("udb_language", "motion", "udb_theme_preference")
    }
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    captures = Path(preview_dir) if preview_dir else None
    if captures:
        captures.mkdir(parents=True, exist_ok=True)
    expected_scale = float(os.environ.get("UDB_GUI_EXPECTED_SCALE", "0"))
    full_matrix = expected_scale in (0.0, 1.0)
    with tempfile.TemporaryDirectory(prefix="udb-unified-gui-") as temp:
        root = Path(temp).resolve()
        source = root / "source"
        source.mkdir()
        (source / "hello.py").write_text("value = 1\n", encoding="utf-8")
        controller = DesktopController(root / "bridge", monitor=False)
        agent = controller.agent
        controller.save_settings({"language": "en", "theme": "dark", "motion": False})
        agent.register_local("demo", str(source), True)
        request = agent.propose_write(
            "demo", "gui-proof.py", 'print("<b>literal source</b>")\n', "NEW"
        )
        script = _seed_history(controller)
        writer = Activity(agent.home)
        writer.emit("call", "bridge_status", "synthetic-preview")
        writer.emit("result", "bridge_status", "synthetic-preview", "PASS", 12)
        host = dict(
            worker_ready=True,
            enabled=False,
            emergency_hotkey_available=True,
            sessions=[],
            resources=dict(
                cpu_percent=12,
                ram_percent=38,
                available_mib=8192,
                admission_ready=True,
            ),
        )
        window = None
        try:
            with (
                patch("udb.host_client.status", return_value=host),
                patch(
                    "udb.autostart.status",
                    return_value=dict(supported=False, enabled=False),
                ),
            ):
                window = Workspace(controller)
                window.show()
                app.processEvents()
                if expected_scale:
                    assert abs(window.devicePixelRatioF() - expected_scale) < 0.02, (
                        "Qt did not apply the requested display scale",
                        expected_scale,
                        window.devicePixelRatioF(),
                    )
                _review_without_approving(window, source, request, captures)
                projects = window.project_tools
                projects.jobs.setCurrentItem(projects.jobs.topLevelItem(0))
                projects.show_job()
                assert projects.job_script.toPlainText() == script
                assert "live <b>literal output</b>" in projects.job_output.toPlainText()
                _visit_pages(app, window, captures, full_matrix=full_matrix)
                for old_index, new_index in enumerate((5, 6, 7, 3, 2, 8)):
                    window.open_advanced(old_index)
                    app.processEvents()
                    assert window.stack.currentIndex() == new_index
                    managers = [
                        item
                        for item in app.topLevelWidgets()
                        if isinstance(item, QMainWindow)
                        and getattr(item, "controller", None) is controller
                    ]
                    assert managers == [window], "Advanced created a second manager"
                window.open_live()
                window.live.poll()
                app.processEvents()
                assert window.live.timer.isActive()
                assert window.live.timeline.topLevelItemCount() == 2
                window.go("overview")
                assert not window.live.timer.isActive()
                window.pause.setFocus()
                QTest.keyClick(window.pause, Qt.Key.Key_Space)
                assert paused(agent)
                QTest.keyClick(window.pause, Qt.Key.Key_Space)
                assert not paused(agent)
                window.show_quick()
                quick = window.quick_controls
                quick.resize(440, 390)
                QTest.qWait(30)
                assert quick.height() <= 390
                for control in (
                    quick.pause_button,
                    quick.resume_button,
                    quick.handoff_button,
                    quick.stop_button,
                    quick.setup_button,
                    quick.expand_button,
                ):
                    assert control.isVisible() and quick.rect().contains(
                        _bounds(control, quick)
                    )
                assert not quick.pause_button.visibleRegion().isEmpty()
                assert not quick.expand_button.visibleRegion().isEmpty()
                scroll = quick.findChild(QScrollArea)
                assert scroll is not None
                scroll.ensureWidgetVisible(quick.live)
                app.processEvents()
                assert not quick.live.visibleRegion().isEmpty()
                assert scroll.horizontalScrollBar().maximum() == 0
                quick.pause_button.click()
                assert paused(agent) and quick.resume_button.isEnabled()
                quick.resume_button.click()
                assert not paused(agent)
                if captures:
                    assert quick.grab().save(str(captures / "quick-small.png"))
                if quick.install_tray():
                    assert not window.close() and not window.isVisible()
                    assert not controller.closed.is_set()
                    assert not quick.close()
                    quick.tray.hide()
                    window._keep_in_tray = False
                    app.setQuitOnLastWindowClosed(True)
                quick.hide()
                window.show_manager()
                with agent.connect() as db:
                    db.execute("UPDATE requests SET created=0")
                window.go("approvals")
                window.refresh()
                current = window.project_tools
                assert not current.approval_review.isEnabled()
                assert current.requests.topLevelItemCount() == 0
                assert not (source / "gui-proof.py").exists()
                assert not (agent.state / "computer-access.dpapi").exists()
                assert not (agent.home / "cloud-pairing.json").exists()
                assert not controller.children and controller.host_service is None
                assert window.close() and controller.closed.is_set()
                assert not window.timer.isActive() and not window.live.timer.isActive()
                assert QThreadPool.globalInstance().waitForDone(2000)
        finally:
            if window is not None:
                window._keep_in_tray = False
                window.close()
                window.deleteLater()
                app.processEvents()
            controller.close()
            app.setProperty("udb_language", previous["udb_language"])
            app.setProperty("motion", previous["motion"])
            apply_theme(app, previous["udb_theme_preference"])
