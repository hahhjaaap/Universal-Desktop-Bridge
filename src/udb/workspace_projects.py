"""Owner-local project tools inside the single Orbit workspace.

These are pages, not another application window.  They use the same controller,
language and lifetime as their owner.  Presentation never grants permissions;
the existing Agent and local review dialogs remain the authorization boundary.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSignalBlocker, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QTreeWidgetItem,
    QWidget,
)

from .activity_gui import READ_ERRORS, event_hint, event_title, render_timeline
from .activity_presenter import ActivityFeed
from .bridge_style import Button, Picker, Switch, box, card, entry, line, text, vector
from .bridge_style import strings as tr
from .core import reject_links
from .manager_dialogs import ApprovalDialog, SourceDialog
from .manager_job_refresh import should_reload_job_details
from .manager_widgets import DiffHighlighter, StatusPill
from .sandbox_refresh_cache import SandboxRestartCache
from .ui_jobs import job_metadata, visible_jobs
from .ui_theme import current_theme
from .workspace_components import actions, page, tree


def _description(layout, message):
    layout.addWidget(text(message, "Muted", True))


def _notice(layout):
    notice = text("", "Note", True)
    notice.hide()
    layout.addWidget(notice)
    return notice


def _output(placeholder, height=180):
    output = QPlainTextEdit()
    output.setReadOnly(True)
    output.setPlaceholderText(placeholder)
    output.setMinimumHeight(height)
    return output


class ProjectPages(QObject):
    """Project actions and bounded, fail-closed status for Orbit's tool pages."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.agent = owner.agent
        self.controller = owner.controller
        self.selected_project = None
        self.pending_rows = {}
        self.pending_count = None
        self.last_signature = None
        self.last_pending = None
        self.last_job_signature = None
        self._protected_signature = None
        self._last_project_auth_check = 0.0
        self._sandbox_restart_cache = SandboxRestartCache()
        self.activity_feed = ActivityFeed(self.agent.home, retain_transitions=True)
        self.activity_signature = None
        self.notice = ""
        self.read_errors = {}
        self._built = set()

    @property
    def busy(self):
        return self.owner.busy

    def state(self):
        """View state only; never preserve grant decisions across a rebuild."""

        def selected_id(name):
            view = getattr(self, name, None)
            item = view.currentItem() if view else None
            value = item.data(0, Qt.ItemDataRole.UserRole) if item else None
            return value.get("id") if isinstance(value, dict) else value

        return {
            "project": selected_id("projects"),
            "request": selected_id("requests"),
            "job": selected_id("jobs"),
            "search": self.job_search.text() if "jobs" in self._built else "",
            "group": self.job_group_filter.currentData()
            if "jobs" in self._built
            else "Tất cả",
            "job_tab": self.job_tabs.currentIndex() if "jobs" in self._built else 0,
        }

    def restore_state(self, state):
        """Restore selection/filtering using newly read local data and rights."""
        if not isinstance(state, dict):
            return
        if "jobs" in self._built:
            with QSignalBlocker(self.job_search), QSignalBlocker(self.job_group_filter):
                self.job_search.setText(str(state.get("search", "")))
                self.job_group_filter.setCurrentIndex(
                    max(0, self.job_group_filter.findData(state.get("group")))
                )
            self.job_tabs.setCurrentIndex(
                min(max(0, state.get("job_tab", 0)), self.job_tabs.count() - 1)
            )
        self.refresh()
        for name, key in (
            ("projects", "project"),
            ("requests", "request"),
            ("jobs", "job"),
        ):
            value = state.get(key)
            view = getattr(self, name, None)
            if value is None or view is None:
                continue
            for index in range(view.topLevelItemCount()):
                item = view.topLevelItem(index)
                data = item.data(0, Qt.ItemDataRole.UserRole)
                if (data.get("id") if isinstance(data, dict) else data) == value:
                    view.setCurrentItem(item)
                    break

    def build_projects(self):
        view, layout = page()
        _description(
            layout,
            tr(
                "Choose the folders UDB can work in. Source edits and Sandbox sessions have separate permissions.",
                "Chọn thư mục UDB được làm việc. Quyền sửa mã nguồn và chạy Sandbox được quản lý riêng.",
            ),
        )
        self.project_notice = _notice(layout)
        inventory, items = card(gap=13)
        items.addWidget(text(tr("Source projects", "Dự án mã nguồn"), "Title", True))
        self.add_project_button = Button(
            tr("Add project", "Thêm dự án"), "folder", self.add_project, "Primary"
        )
        items.addWidget(actions(self.add_project_button))
        self.projects = tree([tr("Project", "Dự án"), tr("Access", "Quyền truy cập")])
        self.projects.setAccessibleName(tr("Registered projects", "Dự án đã đăng ký"))
        self.projects.setMinimumHeight(160)
        self.projects.itemSelectionChanged.connect(self.project_selected)
        self.projects.itemDoubleClicked.connect(lambda *_: self.open_source())
        items.addWidget(self.projects)
        self.projects_empty = text(
            tr(
                "No projects yet. Add a source folder to browse files and review proposed changes.",
                "Chưa có dự án. Thêm thư mục mã nguồn để xem tệp và kiểm tra các thay đổi được đề xuất.",
            ),
            "Muted",
            True,
        )
        items.addWidget(self.projects_empty)
        layout.addWidget(inventory)

        details, body = card(gap=15)
        self.project_title = text(tr("Project access", "Quyền dự án"), "Title", True)
        body.addWidget(self.project_title)
        self.project_path = QLineEdit()
        self.project_path.setReadOnly(True)
        self.project_path.setMinimumWidth(0)
        self.project_path.setPlaceholderText(tr("Source folder", "Thư mục mã nguồn"))
        self.project_path.setAccessibleName(tr("Project folder", "Thư mục dự án"))
        body.addWidget(self.project_path)
        self.project_access = text("", "Muted", True)
        body.addWidget(self.project_access)
        self.sandbox_auto = Switch(
            tr("Automatic Sandbox work", "AI tự làm việc trong Sandbox"),
            False,
            self.set_sandbox_autonomy,
        )
        self.source_auto = Switch(
            tr("Automatic source edits", "AI tự sửa mã nguồn"),
            False,
            self.set_source_autonomy,
        )
        body.addWidget(text("", "Ray"))
        body.addLayout(
            entry(
                "pc",
                tr("Sandbox work", "Làm việc trong Sandbox"),
                tr(
                    "Let this project open a virtual desktop and run scripts there. This does not grant access to the host desktop or permission to change original files.",
                    "Cho dự án mở desktop ảo và chạy script trong đó. Quyền này không cho điều khiển máy chính hay sửa tệp gốc.",
                ),
                self.sandbox_auto,
            )
        )
        self.sandbox_label = text("", "Fine", True)
        body.addWidget(self.sandbox_label)
        body.addWidget(text("", "Ray"))
        body.addLayout(
            entry(
                "folder",
                tr(
                    "Source edits without individual approval",
                    "Sửa mã nguồn không duyệt từng tệp",
                ),
                tr(
                    "Only inside this writable project. Important files stay blocked; each change keeps a backup and SHA256 record.",
                    "Chỉ trong dự án có quyền ghi này. Tệp quan trọng vẫn bị chặn; mỗi thay đổi lưu bản sao và mã SHA256.",
                ),
                self.source_auto,
            )
        )
        self.view_source_button = Button(
            tr("Browse source", "Xem mã nguồn"), "folder", self.open_source
        )
        self.common_room_button = Button("Common Room", "live", self.open_common_room)
        self.common_room_button.setToolTip(
            tr(
                "Read and send messages in this registered project's existing Common Room.",
                "Đọc và gửi tin trong Common Room hiện có của dự án đã đăng ký.",
            )
        )
        self.revoke_button = Button(
            tr("Remove access", "Thu hồi quyền"), "close", self.revoke, "Alert"
        )
        body.addWidget(
            actions(
                self.view_source_button, self.common_room_button, self.revoke_button
            )
        )
        layout.addWidget(details)

        pending, body = card(gap=12)
        body.addWidget(
            text(tr("Waiting for your review", "Chờ bạn xem xét"), "Title", True)
        )
        self.pending_title = text("", "Strong", True)
        self.pending_hint = text("", "Muted", True)
        body.addWidget(self.pending_title)
        body.addWidget(self.pending_hint)
        self.pending_code = _output(tr("No new changes.", "Chưa có thay đổi mới."), 140)
        self.pending_code.setMaximumHeight(190)
        self.rail_highlight = DiffHighlighter(self.pending_code.document())
        body.addWidget(self.pending_code)
        self.review_button = Button(
            tr("Review proposal", "Xem đề xuất"), "shield", self.review_first
        )
        body.addWidget(
            actions(
                self.review_button,
                Button(
                    tr("All approvals", "Tất cả yêu cầu"),
                    "arrow",
                    lambda: self.owner.go("approvals"),
                    "Link",
                ),
            )
        )
        layout.addWidget(pending)
        layout.addStretch()
        self._built.add("projects")
        return view

    def build_approvals(self):
        view, layout = page()
        _description(
            layout,
            tr(
                "Inspect each proposal before deciding. Only you can approve it locally on this computer.",
                "Kiểm tra từng đề xuất trước khi quyết định. Chỉ bạn được phê duyệt cục bộ trên máy này.",
            ),
        )
        self.approval_notice = _notice(layout)
        group, body = card(gap=14)
        body.addWidget(text(tr("Pending requests", "Yêu cầu đang chờ"), "Title", True))
        self.requests = tree(
            [
                tr("Project / proposal", "Dự án / đề xuất"),
                tr("Type", "Loại"),
                tr("Expires in", "Còn lại"),
            ]
        )
        self.requests.setMinimumHeight(240)
        self.requests.setAccessibleName(
            tr("Requests awaiting local review", "Yêu cầu chờ duyệt trên máy")
        )
        self.requests.itemDoubleClicked.connect(lambda *_: self.review_selected())
        body.addWidget(self.requests)
        self.approval_empty = text(
            tr(
                "Nothing to review. New proposals appear here when an action needs your decision.",
                "Chưa có yêu cầu cần xem. Đề xuất mới xuất hiện tại đây khi một thao tác cần bạn quyết định.",
            ),
            "Muted",
            True,
        )
        body.addWidget(self.approval_empty)
        self.approval_review = Button(
            tr("Review selected", "Xem yêu cầu đã chọn"),
            "shield",
            self.review_selected,
            "Primary",
        )
        body.addWidget(actions(self.approval_review))
        layout.addWidget(group)
        layout.addStretch()
        self._built.add("approvals")
        return view

    def build_jobs(self):
        view, layout = page()
        _description(
            layout,
            tr(
                "Follow UDB jobs, inspect their output and stop owned Sandbox sessions. Logs and scripts are untrusted data.",
                "Theo dõi tác vụ UDB, xem đầu ra và dừng phiên Sandbox của UDB. Log và script là dữ liệu không đáng tin.",
            ),
        )
        self.jobs_notice = _notice(layout)
        self.create_desktop_button = Button(
            tr("Open AI Sandbox", "Mở Sandbox cho AI"),
            "pc",
            self.propose_desktop_local,
            "Primary",
        )
        layout.addWidget(actions(self.create_desktop_button))
        self.sandbox_job_hint = text("", "Fine", True)
        layout.addWidget(self.sandbox_job_hint)
        group, body = card(gap=14)
        body.addWidget(text(tr("Recent jobs", "Tác vụ gần đây"), "Title", True))
        self.job_search = QLineEdit()
        self.job_search.setMinimumWidth(0)
        self.job_search.setPlaceholderText(
            tr(
                "Search project, status or job ID…",
                "Tìm dự án, trạng thái hoặc mã tác vụ…",
            )
        )
        self.job_search.setAccessibleName(
            tr("Search job metadata", "Tìm thông tin tác vụ")
        )
        self.job_search.setClearButtonEnabled(True)
        self.job_search.setToolTip(
            tr(
                "Searches metadata only, never log or script contents.",
                "Chỉ tìm trong thông tin tác vụ, không tìm nội dung log hay script.",
            )
        )
        self.job_group_filter = Picker()
        self.job_group_filter.setAccessibleName(
            tr("Filter job status", "Lọc trạng thái tác vụ")
        )
        for english, vietnamese in (
            ("All jobs", "Tất cả"),
            ("Running", "Đang chạy"),
            ("Needs attention", "Cần chú ý"),
            ("Finished", "Đã xong"),
        ):
            # ui_jobs uses stable group keys. Display language never changes filtering.
            self.job_group_filter.addItem(tr(english, vietnamese), vietnamese)
        self.job_search.textChanged.connect(lambda *_: self.refresh_jobs())
        self.job_group_filter.currentIndexChanged.connect(
            lambda *_: self.refresh_jobs()
        )
        body.addWidget(actions(self.job_search, self.job_group_filter))
        self.job_filter_feedback = text("", "Fine", True)
        body.addWidget(self.job_filter_feedback)
        self.jobs = tree(
            [
                tr("Project", "Dự án"),
                tr("Runtime", "Môi trường"),
                tr("Status", "Trạng thái"),
                tr("Job ID", "Mã tác vụ"),
            ]
        )
        self.jobs.setAccessibleName(tr("UDB jobs", "Tác vụ của UDB"))
        self.jobs.setMinimumHeight(210)
        self.jobs.itemSelectionChanged.connect(self.show_job)
        body.addWidget(self.jobs)
        self.jobs_empty = text(
            tr(
                "No matching jobs. Approved Python, PowerShell and Sandbox tasks will appear here.",
                "Không có tác vụ phù hợp. Tác vụ Python, PowerShell và Sandbox đã duyệt sẽ xuất hiện tại đây.",
            ),
            "Muted",
            True,
        )
        body.addWidget(self.jobs_empty)
        layout.addWidget(group)

        detail, body = card(gap=14)
        body.addWidget(
            text(tr("Output and history", "Đầu ra và lịch sử"), "Title", True)
        )
        self.job_tabs = QTabWidget()
        self.job_tabs.setMinimumHeight(270)
        self.job_output = _output(
            tr("Select a job to view its output.", "Chọn tác vụ để xem đầu ra.")
        )
        self.job_script = _output(
            tr(
                "Select a job to view its approved script.",
                "Chọn tác vụ để xem script đã duyệt.",
            )
        )
        self.job_tabs.addTab(self.job_output, tr("Output", "Đầu ra"))
        self.job_tabs.addTab(self.job_script, tr("Approved script", "Script đã duyệt"))
        self.activity_panel = QWidget()
        activity_layout = box(self.activity_panel, pad=10, gap=10)
        self.activity_timeline = tree(
            [
                tr("Time", "Lúc"),
                tr("Tool", "Công cụ"),
                tr("Status", "Trạng thái"),
                tr("Duration", "Thời gian"),
                tr("Call ID", "Mã gọi"),
            ]
        )
        self.activity_timeline.setAccessibleName(
            tr("UDB activity metadata", "Metadata hoạt động UDB")
        )
        self.activity_timeline.setMinimumHeight(180)
        activity_layout.addWidget(self.activity_timeline)
        self.activity_notice = text("", "Note", True)
        self.activity_notice.hide()
        activity_layout.addWidget(self.activity_notice)
        self.activity_export_button = Button(
            tr("Export safe metadata", "Xuất metadata đã lọc"),
            "out",
            self.export_activity,
        )
        self.activity_export_button.setToolTip(
            tr(
                "Exports up to 40 time, tool and state records. No contents, secrets or session IDs.",
                "Xuất tối đa 40 bản ghi thời gian, công cụ và trạng thái. Không chứa nội dung, bí mật hay mã phiên.",
            )
        )
        activity_layout.addWidget(actions(self.activity_export_button))
        self.job_tabs.addTab(self.activity_panel, tr("Activity", "Hoạt động"))
        body.addWidget(self.job_tabs)
        self.stop_desktop = Button(
            tr("Stop Sandbox", "Dừng Sandbox"),
            "stop",
            self.stop_selected_desktop,
            "Alert",
        )
        self.stop_desktop.setEnabled(False)
        body.addWidget(actions(self.stop_desktop))
        body.addWidget(
            text(
                tr(
                    "Sandbox mouse and keyboard actions stay inside the guest. Close its window or use Stop to end the session.",
                    "Chuột và bàn phím Sandbox chỉ hoạt động trong máy ảo. Đóng cửa sổ hoặc bấm Dừng để kết thúc phiên.",
                ),
                "Fine",
                True,
            )
        )
        layout.addWidget(detail)
        layout.addStretch()
        self._built.add("jobs")
        return view

    def build_protection(self):
        container = QWidget()
        layout = box(container, gap=18)
        posture, body = card(gap=14)
        body.addWidget(
            text(tr("Project safeguards", "Bảo vệ trong dự án"), "Title", True)
        )
        body.addWidget(
            text(
                tr(
                    "Current local observations. Project permissions and full computer access are separate.",
                    "Trạng thái vừa đọc trên máy. Quyền dự án và quyền máy toàn diện được quản lý riêng.",
                ),
                "Muted",
                True,
            )
        )
        self.security_approval_status = StatusPill()
        self.security_autonomy_status = StatusPill()
        self.security_pause_status = StatusPill()
        for heading, pill in (
            (
                tr("Pending approvals", "Yêu cầu chờ duyệt"),
                self.security_approval_status,
            ),
            (
                tr("Automatic source edits", "Tự sửa mã nguồn"),
                self.security_autonomy_status,
            ),
            (tr("Desktop input", "Đầu vào Windows"), self.security_pause_status),
        ):
            body.addLayout(line(text(heading, "Fine", True), None, pill))
        self.security_observed = text("", "Fine", True)
        body.addWidget(self.security_observed)
        layout.addWidget(posture)

        folders, body = card(gap=14)
        body.addWidget(
            text(tr("Protected folders", "Thư mục được bảo vệ"), "Title", True)
        )
        body.addWidget(
            text(
                tr(
                    "These exclusions apply to project tools. Separately granted full computer access can still reach files available to your Windows account.",
                    "Các đường dẫn này bị chặn với công cụ dự án. Quyền máy toàn diện được cấp riêng vẫn có thể truy cập tệp mà tài khoản Windows đọc được.",
                ),
                "Muted",
                True,
            )
        )
        self.protection_notice = _notice(body)
        self.protected = tree(
            [
                tr(
                    "Folder blocked from project tools",
                    "Thư mục bị chặn với công cụ dự án",
                )
            ]
        )
        self.protected.setMinimumHeight(140)
        body.addWidget(self.protected)
        self.protected_empty = text(
            tr(
                "No extra folders added. Built-in protection for checkpoints, datasets and credentials still applies to project tools.",
                "Chưa thêm thư mục. Công cụ dự án vẫn chặn checkpoint, bộ dữ liệu và thông tin đăng nhập theo quy tắc mặc định.",
            ),
            "Fine",
            True,
        )
        body.addWidget(self.protected_empty)
        self.protect_button = Button(
            tr("Protect a folder", "Bảo vệ thêm thư mục"), "shield", self.protect
        )
        body.addWidget(actions(self.protect_button))
        layout.addWidget(folders)

        media, body = card(gap=14)
        body.addWidget(text(tr("Video downloads", "Tải video"), "Title", True))
        self.media_auto = Switch(
            tr("Automatic allowed video downloads", "Tự tải video được cho phép"),
            False,
            self.set_media_autonomy,
        )
        body.addLayout(
            entry(
                "down",
                tr(
                    "Download without individual approval",
                    "Không duyệt riêng từng video",
                ),
                tr(
                    "HTTPS HLS from owner-allowed domains only, saved as MP4 in Downloads. This does not allow Windows commands.",
                    "Chỉ tải HLS HTTPS từ tên miền chủ máy cho phép, lưu MP4 trong Downloads. Quyền này không cho chạy lệnh Windows.",
                ),
                self.media_auto,
            )
        )
        layout.addWidget(media)
        self._built.add("protection")
        return container

    def _set_pill(self, name, title, tone="neutral", detail=""):
        if pill := getattr(self, name, None):
            pill.set_status(title, tone)
            pill.setToolTip(detail)

    def refresh(self):
        self.read_errors = {}
        for key, fn, required in (
            ("projects", self._refresh_projects, "projects"),
            ("approvals", self._refresh_requests, "approvals"),
            ("jobs", self._refresh_jobs, "jobs"),
            ("activity", self._refresh_activity, "jobs"),
            ("protection", self._refresh_security, "protection"),
        ):
            if required not in self._built:
                continue
            try:
                fn()
            except Exception:
                self._unavailable(key)
        self.notice = " · ".join(self.read_errors.values())
        self._refresh_sandbox()

    def _refresh_sandbox(self):
        # Component presence is a hint, not proof that a VM can run. Only the
        # setup-result JSON uses the existing bounded cache; permissions and
        # the real Sandbox launch still validate current state independently.
        from .sandbox import available

        try:
            installed = available()
            needs_restart = self._sandbox_restart_cache.read(
                self.agent.state / "sandbox-setup-result.json"
            )
        except (OSError, ValueError):
            message = tr(
                "Sandbox status could not be verified.",
                "Chưa xác minh được trạng thái Sandbox.",
            )
        else:
            message = (
                tr(
                    "Sandbox components are installed. Running a task still requires a successful VM check.",
                    "Đã cài thành phần Sandbox. Cần kiểm tra chạy máy ảo thành công trước khi dùng tác vụ.",
                )
                if installed
                else tr(
                    "Sandbox is unavailable. The previous setup requires restarting Windows.",
                    "Sandbox chưa khả dụng. Lần thiết lập trước yêu cầu khởi động lại Windows.",
                )
                if needs_restart
                else tr(
                    "Sandbox is unavailable; guest tasks cannot run. See the Sandbox setup instructions before trying a task.",
                    "Sandbox chưa khả dụng nên chưa chạy được tác vụ máy ảo. Xem hướng dẫn thiết lập Sandbox trước khi thử tác vụ.",
                )
            )
        for name in ("sandbox_label", "sandbox_job_hint"):
            if hint := getattr(self, name, None):
                hint.setText(message)

    def _unavailable(self, area):
        unknown = tr("Unverified", "Chưa xác minh")
        messages = {
            "projects": tr(
                "Projects could not be refreshed. Try Refresh before changing access.",
                "Không cập nhật được dự án. Hãy làm mới trước khi đổi quyền.",
            ),
            "approvals": tr(
                "Approvals could not be verified. Refresh before reviewing a request.",
                "Chưa xác minh được yêu cầu. Hãy làm mới trước khi duyệt.",
            ),
            "jobs": tr(
                "Job status could not be refreshed.",
                "Không cập nhật được trạng thái tác vụ.",
            ),
            "activity": tr(
                "Activity history is unavailable.", "Chưa đọc được lịch sử hoạt động."
            ),
            "protection": tr(
                "Folder protection could not be verified.",
                "Chưa xác minh được thư mục bảo vệ.",
            ),
        }
        self.read_errors[area] = messages[area]
        notice_name = {
            "projects": "project_notice",
            "approvals": "approval_notice",
            "jobs": "jobs_notice",
            "activity": "activity_notice",
            "protection": "protection_notice",
        }[area]
        if notice := getattr(self, notice_name, None):
            notice.setText(messages[area])
            notice.show()
        if area == "projects":
            self.last_signature = None
            with QSignalBlocker(self.projects):
                self.projects.clear()
            self.selected_project = None
            self.project_selected()
            self.project_access.setText(messages[area])
            self.projects_empty.hide()
            self._set_pill("security_autonomy_status", unknown)
        elif area == "approvals":
            self.pending_rows = {}
            self.pending_count = None
            self.last_pending = None
            self.requests.clear()
            self.requests.hide()
            self.approval_empty.hide()
            self.approval_review.setEnabled(False)
            if "projects" in self._built:
                self.pending_title.setText(
                    tr("Unverified pending requests", "Chưa xác minh yêu cầu chờ duyệt")
                )
                self.pending_hint.setText(messages[area])
                self.pending_code.clear()
                self.pending_code.hide()
                self.review_button.setEnabled(False)
            if hasattr(self, "media_auto"):
                self.media_auto.setEnabled(False)
            self._set_pill("security_approval_status", unknown)
        elif area == "jobs":
            self.last_job_signature = None
            with QSignalBlocker(self.jobs):
                self.jobs.clear()
            self.job_output.clear()
            self.job_script.clear()
            self.stop_desktop.setEnabled(False)
            self.jobs_empty.hide()
        elif area == "activity":
            self.activity_timeline.clear()
            self.activity_signature = None
        elif area == "protection":
            self._protected_signature = None
            self.protected.clear()
            self.protected_empty.hide()
            self.security_observed.setText(
                tr(
                    "Some local status could not be verified.",
                    "Chưa xác minh được một số trạng thái cục bộ.",
                )
            )

    def _refresh_projects(self):
        projects = self.agent.projects()
        source_auto_projects = set(self.agent.source_autonomy_projects())
        count = len(source_auto_projects)
        self._set_pill(
            "security_autonomy_status",
            tr(f"{count} projects", f"{count} dự án")
            if count
            else tr("Off", "Không bật"),
            "paused" if count else "neutral",
            tr(
                "Source editing is limited to granted projects; it is not full computer access.",
                "Quyền tự sửa chỉ trong dự án đã cấp, không phải quyền máy toàn diện.",
            ),
        )
        signature = (
            current_theme().name,
            tuple(
                (p["id"], p["root"], p["writable"], p["id"] in source_auto_projects)
                for p in projects
            ),
        )
        if signature != self.last_signature:
            selected = self.selected_project["id"] if self.selected_project else None
            with QSignalBlocker(self.projects):
                self.projects.clear()
                for project in projects:
                    access = (
                        tr("Automatic edits", "AI tự sửa")
                        if project["id"] in source_auto_projects
                        else tr("Scoped writes", "Ghi có giới hạn")
                        if project["writable"]
                        else tr("Read only", "Chỉ đọc")
                    )
                    item = QTreeWidgetItem([project["id"], access])
                    item.setIcon(0, QIcon(vector("folder")))
                    item.setData(0, Qt.ItemDataRole.UserRole, project)
                    item.setToolTip(0, project["root"])
                    self.projects.addTopLevelItem(item)
                    if project["id"] == selected:
                        self.projects.setCurrentItem(item)
                if projects and not self.projects.selectedItems():
                    self.projects.setCurrentItem(self.projects.topLevelItem(0))
            self.last_signature = signature
            self.project_selected()
        elif time.monotonic() - self._last_project_auth_check >= 10.0:
            self.project_selected()
        self.projects.setVisible(bool(projects))
        self.projects_empty.setVisible(not projects)
        self.project_notice.hide()
        return source_auto_projects

    def project_selected(self):
        self._last_project_auth_check = time.monotonic()
        rows = self.projects.selectedItems()
        self.selected_project = (
            rows[0].data(0, Qt.ItemDataRole.UserRole) if rows else None
        )
        automatic = source_granted = False
        verified = not self.selected_project
        if self.selected_project:
            try:
                automatic = bool(
                    self.agent.sandbox_authorization(
                        self.selected_project["id"], self.selected_project["root"]
                    )
                )
                source_granted = bool(
                    self.agent.source_autonomy_authorization(
                        self.selected_project["id"], self.selected_project["root"]
                    )
                )
            except (OSError, ValueError, sqlite3.Error):
                automatic = source_granted = False
            else:
                verified = True
        for control, granted, available in (
            (self.sandbox_auto, automatic, bool(self.selected_project) and verified),
            (
                self.source_auto,
                source_granted,
                bool(self.selected_project)
                and bool(self.selected_project["writable"])
                and verified,
            ),
        ):
            with QSignalBlocker(control):
                control.setChecked(granted)
            control.setEnabled(available)
        for button in (
            self.view_source_button,
            self.common_room_button,
            self.revoke_button,
        ):
            button.setEnabled(bool(self.selected_project))
        if self.selected_project:
            self.project_title.setText(self.selected_project["id"])
            self.project_path.setText(self.selected_project["root"])
            self.project_path.setCursorPosition(0)
            self.project_path.setToolTip(self.selected_project["root"])
            self.project_access.setText(
                tr(
                    "Project access could not be verified; refresh before changing it.",
                    "Không xác minh được quyền dự án; làm mới trước khi thay đổi.",
                )
                if not verified
                else (
                    tr(
                        "Valid source edits run automatically with backups.",
                        "Mã nguồn hợp lệ được sửa tự động, có bản sao.",
                    )
                    if source_granted
                    else tr(
                        "Source writes are available with review.",
                        "Có thể ghi mã nguồn qua phê duyệt.",
                    )
                    if self.selected_project["writable"]
                    else tr("Original files are read only.", "Tệp gốc chỉ được đọc.")
                )
                + (
                    tr(" Sandbox is automatic.", " Sandbox đã bật tự động.")
                    if automatic
                    else tr(" Sandbox autonomy is off.", " Sandbox chưa bật tự động.")
                )
            )
        else:
            self.project_title.setText(tr("Project access", "Quyền dự án"))
            self.project_path.clear()
            self.project_path.setToolTip("")
            self.project_access.setText(
                tr(
                    "Select a source project to manage access.",
                    "Chọn dự án mã nguồn để quản lý quyền.",
                )
            )

    def _refresh_requests(self):
        # Media settings and pending requests are fresh local reads. A temporary
        # error cannot leave a checked toggle or cached approval actionable.
        media_enabled = self.agent.media_autonomy()
        rows = self.agent.pending_local()
        payloads = [json.loads(row["payload"]) for row in rows]
        if any(not isinstance(payload, dict) for payload in payloads):
            raise ValueError("Invalid local request payload")
        if hasattr(self, "media_auto"):
            with QSignalBlocker(self.media_auto):
                self.media_auto.setChecked(media_enabled)
            self.media_auto.setEnabled(not self.busy)
        self.pending_rows = {row["id"]: row for row in rows}
        self.pending_count = len(rows)
        self._set_pill(
            "security_approval_status",
            tr(f"{len(rows)} requests", f"{len(rows)} yêu cầu"),
            "paused" if rows else "neutral",
            tr(
                "Waiting for a local decision; this is not a grant.",
                "Đang chờ quyết định cục bộ; chưa phải quyền được cấp.",
            ),
        )
        signature = tuple(
            (row["id"], row["kind"], row["payload"], row["created"]) for row in rows
        )
        if signature != self.last_pending:
            current = self.requests.currentItem()
            selected = current.data(0, Qt.ItemDataRole.UserRole) if current else None
            with QSignalBlocker(self.requests):
                self.requests.clear()
                for request, payload in zip(rows, payloads, strict=True):
                    item = QTreeWidgetItem(
                        [
                            str(payload.get("project", ""))
                            + " / "
                            + str(
                                payload.get(
                                    "path",
                                    payload.get(
                                        "task",
                                        payload.get(
                                            "filename", payload.get("language", "")
                                        ),
                                    ),
                                )
                            ),
                            self._request_kind(request["kind"]),
                            "",
                        ]
                    )
                    item.setData(0, Qt.ItemDataRole.UserRole, request["id"])
                    self.requests.addTopLevelItem(item)
                    if request["id"] == selected:
                        self.requests.setCurrentItem(item)
                if rows and not self.requests.selectedItems():
                    self.requests.setCurrentItem(self.requests.topLevelItem(0))
            if "projects" in self._built:
                if rows:
                    payload = payloads[0]
                    self.pending_title.setText(
                        str(
                            payload.get(
                                "path",
                                payload.get(
                                    "filename",
                                    payload.get(
                                        "language",
                                        tr("Sandbox session", "Phiên Sandbox"),
                                    ),
                                ),
                            )
                        )
                    )
                    self.pending_hint.setText(
                        str(payload.get("project", ""))
                        + " · "
                        + self._request_kind(rows[0]["kind"])
                    )
                    self.pending_code.setPlainText(
                        str(
                            payload.get(
                                "diff", payload.get("script", payload.get("task", ""))
                            )
                        )[:8000]
                    )
                else:
                    self.pending_title.setText(
                        tr("No pending requests", "Không có yêu cầu chờ duyệt")
                    )
                    self.pending_hint.setText(
                        tr(
                            "Proposed changes that need your review appear here.",
                            "Các thay đổi cần bạn xem xét sẽ xuất hiện tại đây.",
                        )
                    )
                    self.pending_code.clear()
            self.last_pending = signature
        for index, request in enumerate(rows):
            seconds = max(0, int(request["created"] + 600 - time.time()))
            self.requests.topLevelItem(index).setText(
                2, tr(f"{seconds} sec", f"{seconds} giây")
            )
        self.requests.setVisible(bool(rows))
        self.approval_empty.setVisible(not rows)
        self.approval_review.setEnabled(bool(rows) and not self.busy)
        if "projects" in self._built:
            self.pending_code.setVisible(bool(rows))
            self.review_button.setEnabled(bool(rows) and not self.busy)
        self.approval_notice.hide()

    @staticmethod
    def _request_kind(kind):
        return {
            "write": tr("File change", "Sửa tệp"),
            "desktop": tr("Sandbox desktop", "Desktop Sandbox"),
            "media": tr("Video download", "Tải video"),
            "job": tr("Sandbox script", "Script Sandbox"),
        }.get(kind, tr("Unknown request type", "Loại yêu cầu chưa rõ"))

    def refresh_jobs(self):
        if "jobs" not in self._built:
            return
        try:
            self._refresh_jobs()
        except Exception:
            self._unavailable("jobs")

    def _refresh_jobs(self):
        with self.agent.connect() as db:
            all_jobs = [
                dict(row)
                for row in db.execute("SELECT * FROM jobs ORDER BY rowid DESC LIMIT 30")
            ]
        jobs = visible_jobs(
            all_jobs, self.job_search.text(), self.job_group_filter.currentData()
        )
        self.job_filter_feedback.setText(
            tr(
                f"Showing {len(jobs)} of {len(all_jobs)} recent jobs",
                f"Hiển thị {len(jobs)}/{len(all_jobs)} tác vụ gần đây",
            )
        )
        signature = tuple((job["id"], job["status"], job["info"]) for job in jobs)
        changed = signature != self.last_job_signature
        if changed:
            current = self.jobs.currentItem()
            selected = current.data(0, Qt.ItemDataRole.UserRole) if current else None
            with QSignalBlocker(self.jobs):
                self.jobs.clear()
                for job in jobs:
                    info = job_metadata(job)
                    item = QTreeWidgetItem(
                        [
                            str(info.get("project", "")),
                            str(
                                info.get(
                                    "language",
                                    "Desktop" if info.get("kind") == "desktop" else "",
                                )
                            ),
                            self._job_status(job["status"]),
                            job["id"],
                        ]
                    )
                    item.setData(0, Qt.ItemDataRole.UserRole, job["id"])
                    item.setToolTip(3, job["id"])
                    self.jobs.addTopLevelItem(item)
                    if job["id"] == selected:
                        self.jobs.setCurrentItem(item)
                if jobs and not self.jobs.selectedItems():
                    self.jobs.setCurrentItem(self.jobs.topLevelItem(0))
            self.last_job_signature = signature
        self.jobs.setVisible(bool(jobs))
        self.jobs_empty.setVisible(
            not jobs and self.activity_timeline.topLevelItemCount() == 0
        )
        self.job_tabs.setVisible(True)
        if not jobs:
            self.job_output.clear()
            self.job_script.clear()
            self.stop_desktop.setEnabled(False)
        elif current := self.jobs.currentItem():
            selected_id = current.data(0, Qt.ItemDataRole.UserRole)
            selected_status = next(
                (job["status"] for job in jobs if job["id"] == selected_id), None
            )
            if should_reload_job_details(changed, selected_status):
                self.show_job()
        self.jobs_notice.hide()

    @staticmethod
    def _job_status(status):
        return {
            "running": tr("Running", "Đang chạy"),
            "queued": tr("Queued", "Đang chờ"),
            "pending": tr("Pending", "Đang chờ"),
            "reviewing": tr("Finished · reviewing", "Đã xong · đang xem"),
            "completed": tr("Completed", "Hoàn tất"),
            "failed": tr("Failed", "Lỗi"),
            "timeout": tr("Timed out", "Hết thời gian"),
            "output_limit": tr("Output limit", "Log vượt giới hạn"),
            "stopping": tr("Stopping", "Đang dừng"),
            "stopped": tr("Stopped", "Đã dừng"),
        }.get(status, tr("Unknown state", "Trạng thái chưa rõ"))

    def _refresh_activity(self):
        events = self.activity_feed.poll()
        signature = (
            current_theme().name,
            tuple(
                (row.get("seq"), row.get("kind"), row.get("status"), row.get("tool"))
                for row in events
            ),
        )
        if signature != self.activity_signature:
            with QSignalBlocker(self.activity_timeline):
                render_timeline(self.activity_timeline, events)
            self.activity_signature = signature
        self.jobs_empty.setVisible(self.jobs.topLevelItemCount() == 0 and not events)
        self.activity_notice.hide()

    def _refresh_security(self):
        from .desktop_control import paused

        try:
            is_paused = paused(self.agent)
        except Exception:
            self._set_pill("security_pause_status", tr("Unverified", "Chưa xác minh"))
        else:
            self._set_pill(
                "security_pause_status",
                tr("Paused", "Đang tạm dừng")
                if is_paused
                else tr("Not paused", "Chưa tạm dừng"),
                "owner" if is_paused else "neutral",
                tr(
                    "This pauses Windows mouse and keyboard input; background jobs can continue.",
                    "Chỉ tạm dừng chuột và bàn phím Windows; tác vụ nền có thể tiếp tục.",
                ),
            )
        self._refresh_protection()
        self.security_observed.setText(
            tr("Checked locally: ", "Lần kiểm tra trên máy: ")
            + time.strftime("%H:%M:%S")
            + tr(
                " · Unavailable sections are marked separately.",
                " · Mục chưa đọc được có thông báo riêng.",
            )
        )

    def _refresh_protection(self):
        with self.agent.connect() as db:
            paths = tuple(
                row[0] for row in db.execute("SELECT root FROM protected ORDER BY root")
            )
        if paths != self._protected_signature:
            self.protected.clear()
            for path in paths:
                item = QTreeWidgetItem([path])
                item.setToolTip(0, path)
                self.protected.addTopLevelItem(item)
            self._protected_signature = paths
        self.protected.setVisible(bool(paths))
        self.protected_empty.setVisible(not paths)
        self.protection_notice.hide()

    def guarded(self, fn):
        try:
            return fn()
        except Exception as exc:
            QMessageBox.warning(
                self.owner,
                tr("Could not complete action", "Không thực hiện được"),
                str(exc),
            )
            return None

    def _refresh_owner(self):
        self.owner.refresh()

    def _same_project(self, selected):
        """Pin an attended action to the project shown before its dialog."""
        _, root = self.agent.project(selected["id"])
        if str(root) != selected["root"]:
            raise ValueError(
                tr(
                    "The project folder changed while this dialog was open. Review its current access and try again.",
                    "Thư mục dự án đã đổi khi hộp thoại đang mở. Hãy kiểm tra lại quyền hiện tại rồi thử lại.",
                )
            )
        return selected["id"]

    def set_sandbox_autonomy(self, enabled):
        if self.selected_project:
            selected = dict(self.selected_project)
            self.guarded(
                lambda: self.agent.set_sandbox_autonomy_local(
                    self._same_project(selected), enabled
                )
            )
        self.project_selected()
        self._refresh_owner()

    def set_source_autonomy(self, enabled):
        if not self.selected_project:
            return
        selected = dict(self.selected_project)
        if enabled:
            consent = QMessageBox.question(
                self.owner,
                tr("Enable automatic source edits", "Bật AI tự sửa mã nguồn"),
                tr(
                    f"Allow automatic source edits in {selected['id']}?\nIndividual files will not ask for approval. Important files remain blocked and changes keep backups.\nChoose No to keep current access.",
                    f"Cho AI tự sửa mã nguồn trong {selected['id']}?\nKhông duyệt riêng từng tệp. Tệp quan trọng vẫn bị chặn và mỗi thay đổi giữ bản sao.\nChọn No để giữ quyền hiện tại.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if consent != QMessageBox.StandardButton.Yes:
                self.project_selected()
                return
        self.guarded(
            lambda: self.agent.set_source_autonomy_local(
                self._same_project(selected), enabled
            )
        )
        self.project_selected()
        self._refresh_owner()

    def set_media_autonomy(self, enabled):
        if enabled:
            consent = QMessageBox.question(
                self.owner,
                tr("Allow automatic video downloads", "Cho phép tự tải video"),
                tr(
                    "Allow HTTPS HLS downloads from owner-allowed domains without reviewing each video?\nOnly MP4 files in Downloads are permitted. This may use bandwidth and disk space, and does not permit Windows commands.",
                    "Cho tải HLS HTTPS từ tên miền chủ máy cho phép mà không duyệt từng video?\nChỉ lưu MP4 trong Downloads. Có thể tốn băng thông, dung lượng; không cho phép chạy lệnh Windows.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if consent != QMessageBox.StandardButton.Yes:
                self._refresh_owner()
                return
        self.guarded(lambda: self.agent.set_media_autonomy_local(enabled))
        self._refresh_owner()

    def open_source(self):
        if self.selected_project:

            def show_source():
                dialog = SourceDialog(
                    self.agent, self.selected_project["id"], self.owner
                )
                try:
                    dialog.exec()
                finally:
                    dialog.deleteLater()

            self.guarded(show_source)

    def open_common_room(self):
        if not self.selected_project:
            QMessageBox.information(
                self.owner,
                "Common Room",
                tr(
                    "Select a project containing chatgpt-workspace.",
                    "Chọn dự án chứa chatgpt-workspace.",
                ),
            )
            return
        try:
            _, root = self.agent.project(self.selected_project["id"])
            from .common_room_gui import CommonRoomDialog

            dialog = CommonRoomDialog(root, self.owner)
            dialog.exec()
            dialog.deleteLater()
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self.owner, "Common Room", str(exc))

    def add_project(self):
        folder = QFileDialog.getExistingDirectory(
            self.owner,
            tr("Choose a source-only folder", "Chọn thư mục chỉ chứa mã nguồn"),
        )
        if not folder:
            return
        name, accepted = QInputDialog.getText(
            self.owner,
            tr("Project name", "Tên dự án"),
            tr(
                "Short ID: letters, digits, hyphens or underscores",
                "ID ngắn: chữ, số, gạch nối hoặc gạch dưới",
            ),
        )
        if not accepted or not name.strip():
            return
        writable = (
            QMessageBox.question(
                self.owner,
                tr("Project access", "Quyền dự án"),
                tr(
                    "Allow reviewed source changes in this project and the option to enable automatic edits?\nCheckpoints and important files remain protected. Choose No for read-only access.",
                    "Cho phép duyệt sửa mã nguồn trong dự án và tùy chọn bật tự sửa?\nCheckpoint và tệp quan trọng vẫn được bảo vệ. Chọn No để chỉ đọc.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )
        self.guarded(lambda: self.agent.register_local(name.strip(), folder, writable))
        self._refresh_owner()

    def revoke(self):
        if not self.selected_project:
            return
        selected = dict(self.selected_project)
        project_id = selected["id"]
        consent = QMessageBox.question(
            self.owner,
            tr("Remove project access", "Thu hồi quyền dự án"),
            tr(
                f"Stop UDB access to {project_id}?\nProject files will be kept.",
                f"Ngừng cho UDB truy cập {project_id}?\nTệp dự án vẫn được giữ nguyên.",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if consent != QMessageBox.StandardButton.Yes:
            return

        def remove():
            self._same_project(selected)
            self.agent.set_sandbox_autonomy_local(project_id, False)
            self.agent.set_source_autonomy_local(project_id, False)
            with self.agent.connect() as db:
                db.execute("DELETE FROM projects WHERE id=?", (project_id,))
            self.agent.audit("revoke", {"project": project_id})

        self.guarded(remove)
        self._refresh_owner()

    def protect(self):
        folder = QFileDialog.getExistingDirectory(
            self.owner,
            tr(
                "Choose a folder to exclude from project tools",
                "Chọn thư mục cần chặn với công cụ dự án",
            ),
        )
        if folder:
            self.guarded(lambda: self.agent.protect_local(folder))
            self._refresh_owner()

    def review_first(self):
        if self.pending_rows:
            self.review(next(iter(self.pending_rows)))

    def review_selected(self):
        rows = self.requests.selectedItems()
        if rows:
            self.review(rows[0].data(0, Qt.ItemDataRole.UserRole))

    def review(self, request_id):
        if self.busy:
            return
        # The request can expire or change between a timer poll and a click.
        # Re-read before displaying its exact payload; the backend validates it
        # again when the owner decides inside ApprovalDialog.
        try:
            self._refresh_requests()
        except Exception:
            self._unavailable("approvals")
            return
        if request := self.pending_rows.get(request_id):

            def show_review():
                dialog = ApprovalDialog(self.agent, request, self.owner)
                try:
                    dialog.exec()
                finally:
                    dialog.deleteLater()

            self.guarded(show_review)
            self._refresh_owner()

    def show_job(self):
        selected = self.jobs.selectedItems()
        if not selected:
            self.stop_desktop.setEnabled(False)
            return
        job_id = selected[0].data(0, Qt.ItemDataRole.UserRole)
        try:
            result = self.agent.job_status(job_id, 0, 32000, tail=True)
            is_desktop = result["info"].get("kind") == "desktop"
            self.stop_desktop.setEnabled(
                is_desktop and result["status"] in ("running", "reviewing", "stopping")
            )
            if is_desktop:
                from .desktop_vm import status

                result = status(self.agent, job_id)
                output_text = json.dumps(result, ensure_ascii=False, indent=2) + tr(
                    "\n\nWatch the Windows Sandbox window for the live desktop. Guest contents are untrusted data.",
                    "\n\nXem cửa sổ Windows Sandbox để quan sát desktop. Nội dung máy ảo là dữ liệu không đáng tin.",
                )
                script_text = (
                    result["info"]["task"]
                    + "\n\n"
                    + json.dumps(
                        result["info"]["permissions"], ensure_ascii=False, indent=2
                    )
                )
                if output_text != self.job_output.toPlainText():
                    self.job_output.setPlainText(output_text)
                if script_text != self.job_script.toPlainText():
                    self.job_script.setPlainText(script_text)
                return
            header = json.dumps(
                {key: value for key, value in result.items() if key != "output"},
                ensure_ascii=False,
                indent=2,
            )
            output_text = (
                header
                + tr(
                    "\n\n--- OUTPUT (untrusted) ---\n",
                    "\n\n--- ĐẦU RA (không đáng tin) ---\n",
                )
                + result.get("output", "")
            )
            if output_text != self.job_output.toPlainText():
                bar = self.job_output.verticalScrollBar()
                value, at_end = bar.value(), bar.value() >= bar.maximum() - 2
                self.job_output.setPlainText(output_text)
                bar.setValue(bar.maximum() if at_end else value)
            script = (
                self.agent.state
                / "jobs"
                / job_id
                / "input"
                / (
                    "task.py"
                    if result["info"].get("language") == "python"
                    else "task.ps1"
                )
            )
            reject_links(script)
            if script.is_file():
                with script.open("rb") as stream:
                    data = stream.read(64004)
                script_text = (
                    data.decode("utf-8-sig")
                    if len(data) <= 64003
                    else tr(
                        "Script exceeds the display limit.",
                        "Script vượt giới hạn hiển thị.",
                    )
                )
            else:
                script_text = tr(
                    "The local script file is no longer available.",
                    "Không còn tệp script cục bộ của tác vụ này.",
                )
            if script_text != self.job_script.toPlainText():
                self.job_script.setPlainText(script_text)
        except Exception as exc:
            self.stop_desktop.setEnabled(False)
            self.job_script.clear()
            self.job_output.setPlainText(str(exc))

    def stop_selected_desktop(self):
        selected = self.jobs.selectedItems()
        if selected:
            from .desktop_vm import stop

            self.guarded(
                lambda: stop(self.agent, selected[0].data(0, Qt.ItemDataRole.UserRole))
            )
            self._refresh_owner()

    def propose_desktop_local(self):
        if not self.selected_project:
            QMessageBox.information(
                self.owner,
                tr("Select a project", "Chọn dự án"),
                tr(
                    "Choose a source project on the Projects page first.",
                    "Hãy chọn dự án mã nguồn ở trang Dự án trước.",
                ),
            )
            self.owner.go("projects")
            return
        selected = dict(self.selected_project)
        task, accepted = QInputDialog.getMultiLineText(
            self.owner,
            tr("Task for the AI desktop", "Nhiệm vụ cho desktop AI"),
            tr(
                "What may AI do in Sandbox? 10 minutes, networking and clipboard off.",
                "AI được làm gì trong Sandbox? 10 phút, tắt mạng và clipboard.",
            ),
            tr(
                "Open UDB Sandbox Pad, type UDB_SANDBOX_INPUT_OK, click Confirm and take a screenshot to verify. Work only inside the Windows Sandbox guest.",
                "Mở UDB Sandbox Pad, gõ UDB_SANDBOX_INPUT_OK, bấm Confirm và chụp màn hình kiểm tra. Chỉ thao tác trong máy ảo Windows Sandbox.",
            ),
        )
        if accepted and task.strip():
            response = self.guarded(
                lambda: self.agent.propose_desktop(
                    self._same_project(selected),
                    task.strip(),
                    600,
                    owner_initiated=True,
                )
            )
            self._refresh_owner()
            if response:
                if response["status"] == "queued_sandbox":
                    self.owner.go("jobs")
                else:
                    self.owner.go("approvals")
                    self.review(response["request_id"])

    def focus_job_search(self):
        self.owner.go("jobs")
        self.job_search.setFocus()
        self.job_search.selectAll()

    def export_activity(self):
        # Only the known presentation vocabulary is exported. Never logs,
        # script contents, paths, request IDs, call IDs or arbitrary tool names.
        try:
            events = self.activity_feed.poll()
        except READ_ERRORS:
            QMessageBox.warning(
                self.owner,
                tr("Export unavailable", "Chưa xuất được"),
                tr(
                    "Could not read activity metadata.",
                    "Không đọc được metadata hoạt động.",
                ),
            )
            return
        if not events:
            QMessageBox.information(
                self.owner,
                tr("No activity", "Chưa có hoạt động"),
                tr(
                    "There are no activity records to export.",
                    "Chưa có hoạt động để xuất.",
                ),
            )
            return
        consent = QMessageBox.question(
            self.owner,
            tr("Export activity metadata", "Xuất metadata hoạt động"),
            tr(
                "Export up to 40 records containing only time, tool and state? File contents, scripts, secrets and session IDs are excluded.",
                "Xuất tối đa 40 bản ghi chỉ gồm thời gian, công cụ và trạng thái? Không xuất nội dung tệp, script, bí mật hay mã phiên.",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if consent != QMessageBox.StandardButton.Yes:
            return
        destination, _ = QFileDialog.getSaveFileName(
            self.owner,
            tr("Save UDB metadata", "Lưu metadata UDB"),
            "udb-activity-redacted.json",
            "JSON (*.json)",
        )
        if not destination:
            return
        records = [
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(event["at"]))
                if event.get("at") and event["at"] > 0
                else "unknown",
                "tool": event_title(event),
                "state": event_hint(event),
            }
            for event in events[:40]
        ]
        try:
            with Path(destination).open("x", encoding="utf-8") as stream:
                json.dump(records, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        except OSError:
            QMessageBox.warning(
                self.owner,
                tr("Export unavailable", "Chưa xuất được"),
                tr(
                    "Could not create a new file, or the file already exists.",
                    "Không tạo được tệp mới hoặc tệp đã tồn tại.",
                ),
            )
            return
        QMessageBox.information(
            self.owner,
            tr("Export saved", "Đã lưu bản xuất"),
            tr(
                "Sanitized activity metadata was saved.",
                "Đã lưu metadata hoạt động đã lọc.",
            ),
        )
