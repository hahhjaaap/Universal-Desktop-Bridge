"""Connection diagnostics and invitation pairing inside the Orbit Devices page."""

from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMessageBox

from .bridge_style import Button, card, entry, text
from .bridge_style import strings as tr
from .manager_widgets import StatusPill
from .workspace_components import actions

PLUGIN_URL = "https://chatgpt.com/plugins"


class ConnectionTools(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.agent = owner.agent

    def build(self):
        widget, body = card(gap=16)
        body.addWidget(
            text(tr("Connection details", "Chi tiết kết nối"), "Title", True)
        )
        self.worker = StatusPill()
        self.cloud = StatusPill()
        self.mcp = StatusPill()
        for glyph, title, detail, status in (
            (
                "pc",
                tr("Local worker", "Tác nhân trên máy"),
                tr(
                    "Read from this computer's local worker.",
                    "Đọc từ tác nhân đang chạy trên máy này.",
                ),
                self.worker,
            ),
            (
                "cloud",
                "Cloud Agent",
                tr(
                    "A running agent is the transport connection to this PC.",
                    "Agent đang chạy là cầu nối đến máy tính này.",
                ),
                self.cloud,
            ),
            (
                "link",
                tr("ChatGPT tool call", "Lời gọi từ ChatGPT"),
                tr(
                    "Ask ChatGPT to run bridge_status, then check the connection above.",
                    "Yêu cầu ChatGPT gọi bridge_status rồi kiểm tra kết nối ở trên.",
                ),
                self.mcp,
            ),
        ):
            body.addLayout(entry(glyph, title, detail, status))
        body.addWidget(text("", "Ray"))
        self.doctor_copy = Button(
            tr("Copy diagnostic command", "Sao chép lệnh kiểm tra"),
            "copy",
            self.copy_doctor,
        )
        self.doctor_copy.setAccessibleName(
            tr(
                "Copy command udb doctor --cloud --json",
                "Sao chép lệnh udb doctor --cloud --json",
            )
        )
        self.probe_button = Button(
            tr("Check public service", "Kiểm tra dịch vụ công khai"),
            "refresh",
            self.check_public,
        )
        self.probe_button.setAccessibleDescription(
            tr(
                "Checks public Cloudflare HTTP and OAuth only; sends no device token.",
                "Chỉ kiểm tra HTTP và OAuth công khai của Cloudflare; không gửi token thiết bị.",
            )
        )
        body.addWidget(actions(self.doctor_copy, self.probe_button, None))
        self.probe_status = text(
            tr(
                "Public service checks do not confirm a ChatGPT tool call or grant access.",
                "Kiểm tra dịch vụ công khai không xác nhận lời gọi ChatGPT hay cấp quyền.",
            ),
            "Fine",
            True,
        )
        body.addWidget(self.probe_status)
        body.addWidget(text("", "Ray"))
        body.addWidget(
            text(tr("Have an invitation?", "Bạn có mã mời?"), "Strong", True)
        )
        body.addWidget(
            text(
                tr(
                    "Use a one-time invitation from your service owner, or manage the connection in ChatGPT.",
                    "Dùng mã mời một lần từ chủ hệ thống hoặc quản lý kết nối trong ChatGPT.",
                ),
                "Fine",
                True,
            )
        )
        self.invite_button = Button(
            tr("Enter invitation", "Nhập mã mời"), "key", self.invite_pair
        )
        self.plugin_button = Button(
            tr("Manage in ChatGPT", "Quản lý trong ChatGPT"),
            "out",
            lambda: self.owner.open_url(PLUGIN_URL),
        )
        body.addWidget(actions(self.invite_button, self.plugin_button, None))
        return widget

    def refresh(self):
        ready = self.owner.host.get("worker_ready")
        self.worker.set_status(
            tr("Ready", "Sẵn sàng")
            if ready is True
            else tr("Unavailable", "Chưa sẵn sàng")
            if ready is False
            else tr("Unknown", "Chưa xác định"),
            "ready" if ready is True else "neutral",
        )
        self.cloud.set_status(
            tr("Unknown", "Chưa xác định")
            if self.owner.cloud_unknown
            else tr("Running", "Đang chạy")
            if self.owner.active
            else tr("Stopped", "Đã dừng")
            if self.owner.pairing
            else tr("Unpaired", "Chưa ghép nối"),
            "paused" if self.owner.active else "neutral",
        )
        self.mcp.set_status(
            tr("Recent call verified", "Đã xác minh lời gọi gần đây")
            if getattr(self.owner, "mcp_verified", False)
            else tr("Not verified", "Chưa xác minh"),
            "ready" if getattr(self.owner, "mcp_verified", False) else "neutral",
        )
        self.probe_button.setEnabled(not self.owner.busy)
        self.invite_button.setEnabled(not self.owner.busy and not self.owner.pairing)

    def copy_doctor(self):
        QApplication.clipboard().setText("udb doctor --cloud --json")
        self.doctor_copy.setText(tr("Copied", "Đã sao chép"))
        QTimer.singleShot(
            1400,
            self,
            lambda: self.doctor_copy.setText(
                tr("Copy diagnostic command", "Sao chép lệnh kiểm tra")
            ),
        )

    def check_public(self):
        if self.owner.busy:
            return
        from .cloud_preflight import paired_report, recovery

        self.probe_status.setText(
            tr(
                "Checking public HTTP and OAuth…",
                "Đang kiểm tra HTTP và OAuth công khai…",
            )
        )

        def show(report):
            report = report if isinstance(report, dict) else {}
            passed = report.get("result") == "passed_public_preflight"
            stage = recovery(report.get("reason", ""))["stage"]
            advice = {
                "pairing": tr(
                    "Review the device pairing in Setup.",
                    "Kiểm tra ghép nối trong Thiết lập.",
                ),
                "worker": tr(
                    "Ask your service owner to check the deployed Worker.",
                    "Nhờ chủ hệ thống kiểm tra Worker đã triển khai.",
                ),
                "access": tr(
                    "Ask your service owner to check Cloudflare OAuth settings.",
                    "Nhờ chủ hệ thống kiểm tra cấu hình OAuth Cloudflare.",
                ),
            }.get(
                stage,
                tr(
                    "Check your network and Cloudflare service.",
                    "Kiểm tra mạng và dịch vụ Cloudflare.",
                ),
            )
            self.probe_status.setText(
                tr(
                    "Public HTTP/OAuth checks passed. Verify a permitted UDB call in ChatGPT.",
                    "HTTP/OAuth công khai đã đạt. Hãy xác minh bằng lời gọi UDB được phép trong ChatGPT.",
                )
                if passed
                else tr(
                    "Public check needs attention. ", "Cần kiểm tra dịch vụ công khai. "
                )
                + advice
            )

        self.owner.run_background(
            lambda: paired_report(Path(self.agent.home)), done=show
        )

    def invite_pair(self):
        if self.owner.busy or self.owner.pairing:
            return
        title = tr("Pair with an invitation", "Ghép nối bằng mã mời")
        relay, ok = QInputDialog.getText(
            self.owner,
            title,
            tr("Cloudflare HTTPS address:", "Địa chỉ Cloudflare HTTPS:"),
        )
        if not ok or not relay.strip():
            return
        device_id, ok = QInputDialog.getText(
            self.owner,
            title,
            tr("Device ID in the invitation:", "Mã thiết bị trong lời mời:"),
        )
        if not ok or not device_id.strip():
            return
        invitation, ok = QInputDialog.getText(
            self.owner,
            title,
            tr("One-time invitation (hidden):", "Mã mời một lần (ẩn):"),
            QLineEdit.EchoMode.Password,
        )
        if not ok or not invitation.strip():
            return
        if (
            QMessageBox.question(
                self.owner,
                title,
                tr(
                    "Register this Windows device with the invited Cloudflare service? Continue only if you trust the service owner. Pairing does not grant computer access or install a ChatGPT connection.",
                    "Đăng ký máy Windows này với dịch vụ Cloudflare trong lời mời? Chỉ tiếp tục nếu bạn tin tưởng chủ hệ thống. Ghép nối không cấp quyền máy tính hay cài kết nối ChatGPT.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def claim():
            from .cloud_pair import claim_device

            claim_device(
                Path(self.agent.home),
                relay.strip(),
                device_id.strip(),
                invitation.strip(),
            )
            return True

        def complete(success):
            if success:
                QMessageBox.information(
                    self.owner,
                    "UDB",
                    tr(
                        "Device paired. Review the connection and permissions separately.",
                        "Đã ghép nối thiết bị. Kiểm tra kết nối và quyền máy ở các mục tương ứng.",
                    ),
                )

        self.owner.run_background(claim, done=complete)
