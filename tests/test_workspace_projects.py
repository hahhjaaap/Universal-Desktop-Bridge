"""Real Orbit project pages with disposable local projects and owner decisions."""

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtSvg")

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
)

from udb.desktop import DesktopController
from udb.ui_theme import apply_theme
from udb.workspace_components import page
from udb.workspace_projects import ProjectPages


class Owner(QMainWindow):
    busy = False

    def go(self, route):
        self.route = route

    def refresh(self):
        self.project_tools.refresh()


def build(owner):
    tools = ProjectPages(owner)
    owner.project_tools = tools
    stack = QStackedWidget()
    protection, layout = page()
    layout.addWidget(tools.build_protection())
    layout.addStretch()
    for builder in (tools.build_projects, tools.build_approvals, tools.build_jobs):
        stack.addWidget(builder())
    stack.addWidget(protection)
    owner.setCentralWidget(stack)
    owner.stack = stack
    tools.refresh()
    return tools


@pytest.fixture
def project_ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    before = app.property("udb_language"), app.property("motion")
    app.setProperty("udb_language", "en")
    app.setProperty("motion", False)
    apply_theme(app, "dark")
    owner = Owner()
    owner.controller = DesktopController(tmp_path, monitor=False)
    owner.agent = owner.controller.agent
    tools = build(owner)
    owner.resize(620, 390)
    owner.show()
    app.processEvents()
    yield owner, tools
    owner.close()
    owner.controller.close()
    owner.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.setProperty("udb_language", before[0])
    app.setProperty("motion", before[1])


def register(tools, name="demo"):
    root = tools.agent.home / "projects" / name
    root.mkdir(parents=True)
    tools.agent.register_local(name, str(root), True)
    tools._refresh_projects()
    return root


def request(tools, *, rid="a" * 32, kind="write", created=None, **payload):
    with tools.agent.connect() as db:
        db.execute(
            "INSERT INTO requests VALUES (?,?,?,?,?,?,?)",
            (
                rid,
                kind,
                json.dumps(payload),
                "synthetic-review-hash",
                created if created is not None else time.time(),
                "pending",
                "{}",
            ),
        )
    return rid


def test_source_toggle_requires_local_confirmation_and_rechecks_revocation(
    project_ui, monkeypatch
):
    owner, tools = project_ui
    root = register(tools)
    confirmations = []

    def deny(*args):
        confirmations.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", deny)
    tools.source_auto.click()
    assert len(confirmations) == 1
    assert confirmations[0][0] is owner
    assert confirmations[0][-1] == QMessageBox.StandardButton.No
    assert not tools.source_auto.isChecked()
    assert tools.agent.source_autonomy_authorization("demo", str(root)) is None

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes
    )
    tools.source_auto.click()
    assert tools.source_auto.isChecked()
    assert tools.agent.source_autonomy_authorization("demo", str(root))
    tools.agent.set_source_autonomy_local("demo", False)
    tools._refresh_projects()
    assert not tools.source_auto.isChecked()
    assert tools.projects.currentItem().text(1) == "Scoped writes"
    assert not (tools.agent.state / "computer-access.dpapi").exists()


def test_selected_project_permissions_fail_closed_and_recover(project_ui, monkeypatch):
    _, tools = project_ui
    register(tools)
    original = tools.agent.source_autonomy_authorization

    def unreadable(*_):
        raise OSError("Synthetic grant failure")

    monkeypatch.setattr(tools.agent, "source_autonomy_authorization", unreadable)
    tools.project_selected()
    assert not tools.sandbox_auto.isEnabled()
    assert not tools.source_auto.isEnabled()
    assert not tools.source_auto.signalsBlocked()
    assert "could not be verified" in tools.project_access.text()
    monkeypatch.setattr(tools.agent, "source_autonomy_authorization", original)
    tools.project_selected()
    assert tools.sandbox_auto.isEnabled() and tools.source_auto.isEnabled()


def test_source_confirmation_cannot_switch_to_a_different_selected_project(
    project_ui, monkeypatch
):
    _, tools = project_ui
    alpha = register(tools, "alpha")
    beta = register(tools, "beta")
    tools.projects.setCurrentItem(tools.projects.topLevelItem(0))

    def selection_changes(*_):
        tools.projects.setCurrentItem(tools.projects.topLevelItem(1))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", selection_changes)
    tools.source_auto.click()
    assert tools.agent.source_autonomy_authorization("alpha", str(alpha))
    assert tools.agent.source_autonomy_authorization("beta", str(beta)) is None
    assert tools.selected_project["id"] == "beta"
    assert not tools.source_auto.isChecked()


def test_changed_project_root_is_not_granted_after_a_stale_confirmation(
    project_ui, monkeypatch
):
    _, tools = project_ui
    alpha = register(tools, "alpha")
    replacement = alpha.parent / "replacement"
    replacement.mkdir()
    warnings = []

    def root_changes(*_):
        with tools.agent.connect() as db:
            db.execute(
                "UPDATE projects SET root=? WHERE id='alpha'", (str(replacement),)
            )
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", root_changes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    tools.source_auto.click()
    assert len(warnings) == 1 and "folder changed" in warnings[0]
    assert tools.agent.source_autonomy_authorization("alpha", str(alpha)) is None
    assert tools.agent.source_autonomy_authorization("alpha", str(replacement)) is None


def test_sandbox_task_keeps_the_project_chosen_before_the_task_dialog(
    project_ui, monkeypatch
):
    owner, tools = project_ui
    register(tools, "alpha")
    register(tools, "beta")
    tools.projects.setCurrentItem(tools.projects.topLevelItem(0))
    proposals = []

    def task_dialog(*_):
        tools.projects.setCurrentItem(tools.projects.topLevelItem(1))
        return "A synthetic guest-only task", True

    def propose(project, task, seconds, *, owner_initiated):
        proposals.append((project, task, seconds, owner_initiated))
        return {"status": "queued_sandbox"}

    monkeypatch.setattr(QInputDialog, "getMultiLineText", task_dialog)
    monkeypatch.setattr(tools.agent, "propose_desktop", propose)
    tools.propose_desktop_local()
    assert proposals == [("alpha", "A synthetic guest-only task", 600, True)]
    assert owner.route == "jobs"


def test_sandbox_restart_hint_retains_the_bounded_cache(project_ui, monkeypatch):
    from pathlib import Path

    _, tools = project_ui
    hint = tools.agent.state / "sandbox-setup-result.json"
    hint.write_text('{"RestartNeeded":true}', encoding="utf-8")
    original = Path.open
    reads = []

    def counted(path, *args, **kwargs):
        if path == hint:
            reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    monkeypatch.setattr("udb.sandbox.available", lambda: False)
    tools._refresh_sandbox()
    tools._refresh_sandbox()
    assert len(reads) == 1
    assert "restarting Windows" in tools.sandbox_label.text()
    assert tools.sandbox_label.text() == tools.sandbox_job_hint.text()
    monkeypatch.setattr("udb.sandbox.available", lambda: True)
    tools._refresh_sandbox()
    assert "components are installed" in tools.sandbox_label.text()
    assert "successful VM check" in tools.sandbox_label.text()
    assert len(reads) == 1


def test_review_reads_latest_payload_and_never_reuses_expired_request(
    project_ui, monkeypatch
):
    owner, tools = project_ui
    rid = request(tools, project="demo", path="old.py", diff="old")
    tools._refresh_requests()
    assert tools.pending_title.text() == "old.py"
    latest = {"project": "demo", "path": "new.py", "diff": "new"}
    with tools.agent.connect() as db:
        db.execute(
            "UPDATE requests SET payload=? WHERE id=?", (json.dumps(latest), rid)
        )
    seen = []

    class Dialog:
        def __init__(self, agent, row, parent):
            assert agent is tools.agent and parent is owner
            seen.append(row)

        def exec(self):
            pass

        def deleteLater(self):
            pass

    monkeypatch.setattr("udb.workspace_projects.ApprovalDialog", Dialog)
    tools.review(rid)
    assert json.loads(seen[0]["payload"]) == latest
    with tools.agent.connect() as db:
        db.execute("UPDATE requests SET created=? WHERE id=?", (time.time() - 601, rid))
    tools.review(rid)
    assert len(seen) == 1
    assert tools.pending_rows == {}
    assert not tools.approval_review.isEnabled()


def test_media_request_has_its_own_kind_and_stale_approvals_clear(
    project_ui, monkeypatch
):
    _, tools = project_ui
    request(tools, kind="media", project="video", filename="allowed.mp4")
    tools._refresh_requests()
    assert tools.requests.topLevelItem(0).text(1) == "Video download"
    assert tools.pending_title.text() == "allowed.mp4"
    assert tools.approval_review.isEnabled()
    original = tools.agent.media_autonomy

    def unreadable():
        raise OSError("Do not display this untrusted path")

    monkeypatch.setattr(tools.agent, "media_autonomy", unreadable)
    tools.refresh()
    assert tools.pending_rows == {}
    assert tools.pending_count is None
    assert tools.requests.topLevelItemCount() == 0
    assert not tools.approval_review.isEnabled()
    assert not tools.review_button.isEnabled()
    assert not tools.media_auto.isEnabled()
    assert not tools.media_auto.signalsBlocked()
    assert "untrusted path" not in tools.notice
    monkeypatch.setattr(tools.agent, "media_autonomy", original)
    tools.refresh()
    assert tools.media_auto.isEnabled()
    assert tools.pending_count == 1


def test_job_filter_uses_data_keys_and_preserves_read_only_metadata_search(project_ui):
    _, tools = project_ui
    with tools.agent.connect() as db:
        db.executemany(
            "INSERT INTO jobs VALUES (?,?,?)",
            [
                ("c" * 32, "completed", '{"project":"done","language":"python"}'),
                ("d" * 32, "running", '{"project":"active","language":"python"}'),
            ],
        )
    tools._refresh_jobs()
    assert tools.jobs.topLevelItemCount() == 2
    tools.job_group_filter.setCurrentIndex(1)
    assert tools.job_group_filter.currentText() == "Running"
    assert tools.job_group_filter.currentData() == "Đang chạy"
    assert tools.jobs.topLevelItemCount() == 1
    assert tools.jobs.topLevelItem(0).text(0) == "active"
    tools.job_search.setText("not-in-metadata")
    assert tools.jobs.topLevelItemCount() == 0
    assert tools.job_output.toPlainText() == tools.job_script.toPlainText() == ""
    assert not tools.stop_desktop.isEnabled()
    with tools.agent.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_language_rebuild_restores_selected_project_filter_and_tab(project_ui):
    owner, tools = project_ui
    register(tools, "alpha")
    register(tools, "beta")
    tools.projects.setCurrentItem(tools.projects.topLevelItem(1))
    tools.job_search.setText("beta")
    tools.job_group_filter.setCurrentIndex(3)
    tools.job_tabs.setCurrentIndex(2)
    snapshot = tools.state()
    QApplication.instance().setProperty("udb_language", "vi")
    rebuilt = build(owner)
    rebuilt.restore_state(snapshot)
    QApplication.processEvents()
    assert rebuilt.selected_project["id"] == "beta"
    assert rebuilt.job_search.text() == "beta"
    assert rebuilt.job_group_filter.currentData() == "Đã xong"
    assert rebuilt.job_tabs.currentIndex() == 2
    assert rebuilt.projects.currentItem().text(1) == "Ghi có giới hạn"
    assert not rebuilt.source_auto.isChecked()
    tools.deleteLater()


def test_protected_folder_replacement_updates_even_with_the_same_count(project_ui):
    _, tools = project_ui
    first = tools.agent.home / "first"
    second = tools.agent.home / "second"
    first.mkdir()
    second.mkdir()
    tools.agent.protect_local(str(first))
    tools._refresh_protection()
    assert tools.protected.topLevelItem(0).text(0) == str(first)
    with tools.agent.connect() as db:
        db.execute("DELETE FROM protected")
    tools.agent.protect_local(str(second))
    tools._refresh_protection()
    assert tools.protected.topLevelItem(0).text(0) == str(second)


@pytest.mark.parametrize("language", ["en", "vi"])
def test_project_tool_pages_scroll_without_horizontal_clipping(project_ui, language):
    owner, _ = project_ui
    QApplication.instance().setProperty("udb_language", language)
    tools = build(owner)
    owner.resize(560, 360)
    for index in range(owner.stack.count()):
        owner.stack.setCurrentIndex(index)
        QApplication.processEvents()
        scroll = owner.stack.currentWidget()
        assert scroll.horizontalScrollBar().maximum() == 0
        assert owner.width() == 560 and owner.height() == 360
    assert not (tools.agent.state / "computer-access.dpapi").exists()
    assert tools.agent.projects() == []
