"""Owner-only computer controls embedded in the Orbit workspace.

This presenter owns widgets, never a second window, timer, worker or controller.
All background operations use the workspace's single process owner. The host
service continues to enforce live permission and resource checks on each request.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QSignalBlocker, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QHeaderView,
    QMessageBox,
    QToolButton,
    QTreeWidgetItem,
    QWidget,
)

from . import browser_settings, desktop_control, host_client
from .bridge_style import Button, Switch, box, card, entry, line, text, vector
from .bridge_style import strings as tr
from .desktop import host_controls
from .manager_widgets import ResponsiveRow, StatusPill
from .ui_theme import current_theme
from .workspace_components import actions, page, tree

_UNREAD = object()


class ComputerPage(QObject):
    """One responsive page for private sessions and local emergency controls."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.agent = owner.agent
        self.controller = owner.controller
        self._host_sessions_signature = None
        self.widget = None

    def build(self):
        self.widget = QWidget()
        self.widget.setObjectName("Stage")
        layout = box(self.widget, gap=12)

        # Emergency controls stay outside the scroll area. Long explanations
        # belong in the body so they cannot push these controls off a small
        # screen or force the page's height above the available desktop.
        self.desktop_pause_button = Button(
            tr("Pause desktop", "Tạm dừng"),
            "pause",
            lambda: self.owner.pause_desktop_local(True),
            "Alert",
        )
        self.desktop_resume_button = Button(
            tr("Resume", "Tiếp tục"),
            "play",
            lambda: self.owner.pause_desktop_local(False),
        )
        self.host_stop_button = Button(
            tr("Stop background", "Tắt phiên nền"),
            "stop",
            self.stop_host_local,
            "Alert",
        )
        self.host_stop_button.setToolTip(
            tr(
                "Disable new background work and close UDB's existing sessions.",
                "Tắt cho phép chạy nền và đóng các phiên UDB đang mở.",
            )
        )
        self.desktop_pause_button.setAccessibleName(
            tr(
                "Pause Windows mouse and keyboard input",
                "Tạm dừng chuột và bàn phím Windows",
            )
        )
        self.desktop_resume_button.setAccessibleName(
            tr(
                "Resume Windows mouse and keyboard input",
                "Tiếp tục chuột và bàn phím Windows",
            )
        )
        layout.addWidget(
            actions(
                self.desktop_pause_button,
                self.desktop_resume_button,
                self.host_stop_button,
            )
        )
        self.desktop_hotkey_hint = text("", "Fine", True)
        layout.addWidget(self.desktop_hotkey_hint)

        self.scroll, body = page()
        layout.addWidget(self.scroll, 1)
        status, state = card()
        self.desktop_state_pill = StatusPill(tr("Checking", "Đang kiểm tra"))
        state.addLayout(
            line(
                text(tr("YOUR COMPUTER", "MÁY TÍNH CỦA BẠN"), "Kicker", True),
                None,
                self.desktop_state_pill,
            )
        )
        self.desktop_state_title = text("", "Title", True)
        self.desktop_pause_status = text("", "Muted", True)
        state.addWidget(self.desktop_state_title)
        state.addWidget(self.desktop_pause_status)
        body.addWidget(status)

        self.browser_card, browser = card()
        browser.addWidget(
            text(tr("Private browser", "Trình duyệt riêng"), "Title", True)
        )
        browser.addWidget(
            text(
                tr(
                    "AI works in UDB's browser, separate from your personal tabs.",
                    "AI làm việc trong trình duyệt UDB, tách biệt với các tab cá nhân.",
                ),
                "Muted",
                True,
            )
        )
        self.host_enabled = Switch(
            tr("Allow background sessions", "Cho phép mở phiên nền"),
            False,
            self.set_host_enabled,
        )
        browser.addLayout(
            entry(
                "globe",
                tr("Background sessions", "Phiên nền"),
                tr(
                    "Allow AI to open a private browser or notes when you give it work.",
                    "Cho phép AI mở trình duyệt riêng hoặc ghi chú khi bạn giao việc.",
                ),
                self.host_enabled,
            )
        )
        self.browser_start_button = Button(
            tr("Open browser", "Mở trình duyệt"),
            "globe",
            lambda: self.start_host_local("browser"),
            "Primary",
        )
        self.browser_login_button = Button(
            tr("Let me sign in", "Tôi đăng nhập"),
            "out",
            lambda: self.owner.browser_presentation_local(True),
        )
        self.browser_background_button = Button(
            tr("Return to AI", "Trả về cho AI"),
            "arrow",
            lambda: self.owner.browser_presentation_local(False),
        )
        browser.addWidget(actions(self.browser_start_button))
        browser.addWidget(
            actions(self.browser_login_button, self.browser_background_button)
        )
        browser.addWidget(text("", "Ray"))
        self.browser_remember = Switch(
            tr("Remember UDB browser sign-in", "Nhớ đăng nhập trình duyệt UDB"),
            False,
            self.set_browser_remember_local,
        )
        browser.addLayout(
            entry(
                "key",
                tr("Remember sign-in", "Nhớ đăng nhập"),
                tr(
                    "Only for UDB's private browser. Close it before changing this setting.",
                    "Chỉ áp dụng cho trình duyệt UDB. Đóng trình duyệt trước khi thay đổi.",
                ),
                self.browser_remember,
            )
        )
        browser.addWidget(
            text(
                tr(
                    "AI yields control while you sign in. Switching control reloads the page; save any form first. Turning off Remember sign-in removes UDB's saved login.",
                    "AI nhường quyền khi bạn đăng nhập. Đổi quyền điều khiển sẽ tải lại trang; hãy lưu biểu mẫu trước. Tắt Nhớ đăng nhập sẽ xóa đăng nhập UDB đã lưu.",
                ),
                "Fine",
                True,
            )
        )

        self.sessions_card, sessions = card()
        sessions.addWidget(text(tr("Open sessions", "Phiên đang mở"), "Title", True))
        self.workspace_start_button = Button(
            tr("Open notes", "Mở ghi chú"),
            "folder",
            lambda: self.start_host_local("workspace"),
        )
        sessions.addWidget(actions(self.workspace_start_button))
        self.host_sessions = tree(
            [tr("Session", "Phiên"), tr("Control", "Điều khiển"), tr("Tabs", "Tab")]
        )
        self.host_sessions.setAccessibleName(
            tr("UDB private sessions", "Các phiên riêng UDB")
        )
        self.host_sessions.setMinimumHeight(140)
        self.host_sessions.header().setStretchLastSection(False)
        self.host_sessions.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.host_sessions.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.host_sessions.header().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.host_sessions_empty = text(
            tr(
                "No open sessions. Enable background sessions, then open a browser or give ChatGPT a task.",
                "Chưa có phiên đang mở. Bật cho phép chạy nền rồi mở trình duyệt hoặc giao việc trong ChatGPT.",
            ),
            "Muted",
            True,
        )
        sessions.addWidget(self.host_sessions_empty)
        sessions.addWidget(self.host_sessions)
        sessions.addStretch()
        body.addWidget(ResponsiveRow(self.browser_card, self.sessions_card))

        resources, resources_body = card()
        self.resource_details = QToolButton()
        self.resource_details.setText(tr("Resource details", "Chi tiết tài nguyên"))
        self.resource_details.setAccessibleName(self.resource_details.text())
        self.resource_details.setCheckable(True)
        self.resource_details.setArrowType(Qt.ArrowType.RightArrow)
        self.resource_details.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.resource_details.setCursor(Qt.CursorShape.PointingHandCursor)
        resources_body.addWidget(self.resource_details)
        self.resource_body = QWidget()
        detail = box(self.resource_body, gap=8)
        self.host_resource = text("", "Fine", True)
        self.host_pressure = text("", "Fine", True)
        detail.addWidget(self.host_resource)
        detail.addWidget(self.host_pressure)
        detail.addWidget(
            text(
                tr(
                    "Up to 2 private sessions and 4 browser tabs. UDB waits when resources are limited.",
                    "Tối đa 2 phiên riêng và 4 tab trình duyệt. UDB chờ khi máy thiếu tài nguyên.",
                ),
                "Fine",
                True,
            )
        )
        self.resource_body.hide()
        self.resource_details.toggled.connect(self.toggle_details)
        resources_body.addWidget(self.resource_body)
        body.addWidget(resources)
        body.addStretch()
        self.refresh()
        return self.widget

    def toggle_details(self, checked):
        self.resource_body.setVisible(checked)
        self.resource_details.setArrowType(
            Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow
        )

    def _warning(self, message):
        QMessageBox.warning(
            self.owner,
            tr("Could not apply the change", "Chưa thể thay đổi"),
            str(message),
        )

    def set_browser_remember_local(self, value):
        try:
            browser_settings.set_remember_login_local(self.agent, bool(value))
        except Exception as exc:
            self._warning(exc)
        self.refresh()

    def set_host_enabled(self, value):
        try:
            host_client.atomic_json(
                self.agent.state / "host-settings.json", {"enabled": bool(value)}
            )
        except Exception as exc:
            self._warning(exc)
        self.owner.refresh()

    def start_host_local(self, kind):
        # These controls are local owner actions. A stale enabled button cannot
        # bypass HostService's current admission/permission checks.
        task = tr(
            "Private session opened by the owner in UDB",
            "Phiên riêng do chủ máy mở trong UDB",
        )
        self.owner.run_background(
            lambda: host_client.command(
                self.agent, "start", kind=kind, task=task, duration_seconds=900
            )
        )

    def stop_host_local(self):
        # The workspace revokes new work immediately, even during another
        # action, and then closes only sessions owned by its host worker.
        self.owner.stop_host_local()

    def refresh(self, host=None, paused=_UNREAD):
        if self.widget is None:
            return
        unavailable = False
        if host is None:
            try:
                host = host_client.status(self.agent)
            except Exception:
                unavailable = True
                host = {"resources": {}, "sessions": []}
        # The workspace passes an empty snapshot when its shared status read
        # failed. Do not turn that into an ordinary, actionable "off" state.
        unavailable = unavailable or "worker_ready" not in host
        if paused is _UNREAD:
            try:
                paused = desktop_control.paused(self.agent)
            except Exception:
                paused = None
        resources = host.get("resources", {})
        sessions = host.get("sessions", [])
        can_start, closing, handed_off = host_controls(host, self.owner.busy)
        ready = host.get("worker_ready") is True
        enabled = host.get("enabled") is True
        self._browser_handed_off = handed_off

        if paused is True:
            tone, state = "paused", tr("Paused", "Đã tạm dừng")
            title = tr("Windows input is paused", "Điều khiển Windows đang tạm dừng")
            hint = tr(
                "Resume whenever you are ready. Background sessions keep their separate permissions.",
                "Bạn có thể tiếp tục bất cứ lúc nào. Các phiên nền vẫn theo quyền đã cấp riêng.",
            )
        elif paused is None:
            tone, state = "neutral", tr("Unknown", "Chưa xác định")
            title = tr(
                "Could not verify desktop pause", "Chưa xác minh tạm dừng desktop"
            )
            hint = tr(
                "Use Pause desktop to request a local pause. Resume stays unavailable until the saved state can be read.",
                "Bấm Tạm dừng để yêu cầu tạm dừng cục bộ. Chỉ cho phép Tiếp tục khi đọc lại được trạng thái đã lưu.",
            )
        elif closing:
            tone, state = "neutral", tr("Closing sessions", "Đang đóng phiên")
            title = tr(
                "UDB is closing its private sessions", "UDB đang thu dọn phiên riêng"
            )
            hint = tr(
                "Closing sessions accept no new actions. Use Stop background to try cleanup again if needed.",
                "Phiên đang đóng không nhận thao tác mới. Bấm Tắt phiên nền để thử thu dọn lại nếu cần.",
            )
        elif handed_off:
            tone, state = "owner", tr("You're in control", "Bạn điều khiển")
            title = tr("The browser is yours", "Trình duyệt đang được nhường cho bạn")
            hint = tr(
                "Sign in directly in UDB's browser, then choose Return to AI when you are done.",
                "Đăng nhập trực tiếp trong trình duyệt UDB. Bấm Trả về cho AI khi bạn đã xong.",
            )
        elif unavailable:
            tone, state = "neutral", tr("Unknown", "Chưa xác định")
            title = tr(
                "Could not read the latest computer status",
                "Chưa đọc được trạng thái máy tính mới nhất",
            )
            hint = tr(
                "New session actions are unavailable until status recovers. You can still pause Windows input or stop background work.",
                "Chưa thể mở phiên mới đến khi đọc lại được trạng thái. Bạn vẫn có thể tạm dừng Windows hoặc tắt phiên nền.",
            )
        elif not ready:
            tone, state = "neutral", tr("Not ready", "Chưa sẵn sàng")
            title = tr("Waiting for the local UDB worker", "Đang chờ tác nhân UDB")
            hint = tr(
                "Status updates when the local worker is ready. You can still pause Windows input.",
                "Trạng thái sẽ cập nhật khi tác nhân cục bộ sẵn sàng. Bạn vẫn có thể tạm dừng Windows.",
            )
        elif not enabled:
            tone, state = "neutral", tr("Background off", "Chưa bật phiên nền")
            title = tr(
                "You decide when AI can work in the background",
                "Bạn chọn khi nào AI được chạy nền",
            )
            hint = tr(
                "Enable Background sessions below to let AI open a private browser when you give it a task.",
                "Bật Phiên nền bên dưới để AI mở trình duyệt riêng khi bạn giao việc.",
            )
        elif not resources.get("admission_ready"):
            tone, state = "paused", tr("Waiting for resources", "Đang chờ tài nguyên")
            title = tr(
                "UDB is waiting for your PC to be less busy", "UDB đang chờ máy bớt bận"
            )
            hint = tr(
                "No new sessions will open yet. Pause and Stop background remain available.",
                "Chưa mở thêm phiên mới. Các nút Tạm dừng và Tắt phiên nền vẫn dùng được.",
            )
        else:
            tone, state = "ready", tr("Background ready", "Sẵn sàng chạy nền")
            title = tr("You stay in control", "Bạn luôn nắm quyền điều khiển")
            hint = tr(
                "AI prefers its private sessions. On the desktop, UDB yields when you interact.",
                "AI ưu tiên các phiên riêng. Khi dùng desktop, UDB nhường nếu bạn thao tác.",
            )
        self.desktop_state_pill.set_status(state, tone)
        self.desktop_state_title.setText(title)
        self.desktop_pause_status.setText(hint)
        self.desktop_pause_button.setEnabled(paused is not True)
        self.desktop_resume_button.setEnabled(paused is True)
        self.desktop_hotkey_hint.setText(
            tr("Quick pause", "Tạm dừng nhanh") + " · Ctrl + Alt + Shift + Backspace"
            if host.get("emergency_hotkey_available")
            else tr(
                "Use Pause desktop above · Emergency shortcut unavailable",
                "Tạm dừng bằng nút ở trên · Phím tắt chưa sẵn sàng",
            )
        )
        with QSignalBlocker(self.host_enabled):
            self.host_enabled.setChecked(enabled)
        self.host_enabled.setEnabled(not unavailable)
        kinds = {session.get("kind") for session in sessions}
        browser_open = "browser" in kinds
        self.browser_start_button.setEnabled(
            can_start and not closing and not browser_open
        )
        self.workspace_start_button.setEnabled(
            can_start and not closing and "workspace" not in kinds
        )
        self.browser_login_button.setEnabled(
            can_start and not closing and not handed_off
        )
        self.browser_background_button.setEnabled(
            can_start and not closing and handed_off
        )
        try:
            remember = browser_settings.remember_login(self.agent)
        except Exception:
            remember = None
        with QSignalBlocker(self.browser_remember):
            self.browser_remember.setChecked(remember is True)
        self.browser_remember.setEnabled(
            ready and not browser_open and remember is not None
        )
        self.browser_remember.setToolTip(
            tr(
                "Close the browser before changing saved-login preferences.",
                "Đóng trình duyệt trước khi đổi lựa chọn nhớ đăng nhập.",
            )
            if browser_open
            else tr(
                "Only remembers sign-in in UDB's private browser.",
                "Chỉ nhớ đăng nhập trong trình duyệt riêng UDB.",
            )
        )
        # Unknown health must not prevent immediate local revocation.
        self.host_stop_button.setEnabled(enabled or bool(sessions) or unavailable)
        cpu, ram = resources.get("cpu_percent"), resources.get("ram_percent")
        available = resources.get("available_mib")
        self.host_resource.setText(
            f"CPU {cpu if cpu is not None else '—'}% · RAM {ram if ram is not None else '—'}% · "
            + tr("Available", "Trống")
            + f" {available if available is not None else '—'} MB"
        )
        self.host_pressure.setText(
            tr("Enough resources to open a session.", "Đủ tài nguyên để mở phiên.")
            if resources.get("admission_ready")
            else tr(
                "The PC is busy or fresh metrics are unavailable; UDB is waiting.",
                "Máy đang bận hoặc chưa có số liệu mới; UDB đang chờ.",
            )
        )
        self._render_sessions(sessions)

    def _render_sessions(self, sessions):
        signature = tuple(
            (
                row.get("session_id"),
                row.get("kind"),
                row.get("presentation"),
                row.get("tabs"),
                row.get("closing", False),
            )
            for row in sessions
        )
        if signature != self._host_sessions_signature:
            self._host_sessions_signature = signature
            self.host_sessions.clear()
            for session in sessions:
                browser = session.get("kind") == "browser"
                name = (
                    tr("Private browser", "Trình duyệt riêng")
                    if browser
                    else tr("Notes workspace", "Không gian ghi chú")
                )
                state = (
                    tr("Closing", "Đang đóng")
                    if session.get("closing")
                    else tr("You're in control", "Bạn điều khiển")
                    if session.get("presentation") == "visible"
                    else tr("Background", "Chạy nền")
                )
                item = QTreeWidgetItem(
                    [name, state, str(session.get("tabs", 0)) if browser else "—"]
                )
                item.setIcon(
                    0,
                    QIcon(
                        vector("globe" if browser else "folder", current_theme().accent)
                    ),
                )
                # Tasks and session identifiers can contain private work data;
                # display only the session type, control state and tab count.
                item.setToolTip(0, name)
                item.setToolTip(1, state)
                self.host_sessions.addTopLevelItem(item)
        self.host_sessions.setVisible(bool(sessions))
        self.host_sessions_empty.setVisible(not sessions)
