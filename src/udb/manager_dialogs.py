"""Native Qt dialogs for source browsing, connection and local approvals.

These dialogs deliberately run only on the owner's desktop. No approval
endpoint is exposed through the MCP server.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
)

from .bridge_style import Button, box, vector
from .bridge_style import strings as tr
from .bridge_style import text as label
from .manager_widgets import DiffHighlighter, Worker
from .ui_theme import current_theme
from .workspace_components import actions, fit_dialog, page


def _literal_field(value, name):
    # A path or digest is a single exact token. Keep it selectable, with
    # native horizontal text scrolling, rather than widening the whole page.
    field = QLineEdit(value)
    field.setReadOnly(True)
    field.setAccessibleName(name)
    field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return field


class SourceDialog(QDialog):
    def __init__(self, agent, project, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.project = project
        self.path = "."
        self.setWindowTitle(tr("Project source · ", "Nguồn dự án · ") + project)
        fit_dialog(self)
        outer = box(self, pad=20, gap=12)
        scroll, lay = page()
        outer.addWidget(scroll, 1)
        lay.addWidget(
            label(tr("Project source / ", "Nguồn dự án / ") + project, "Title", True)
        )
        lay.addWidget(
            label(
                tr(
                    "Read only the source files allowed for this project. Checkpoints and datasets are hidden.",
                    "Chỉ xem mã nguồn đã được cấp quyền. Checkpoint và dữ liệu được ẩn.",
                ),
                "Muted",
                True,
            )
        )
        self.breadcrumb = _literal_field(".", tr("Folder path", "Đường dẫn thư mục"))
        lay.addWidget(self.breadcrumb)
        split = QSplitter()
        self.split = split
        split.setChildrenCollapsible(False)
        split.setMinimumHeight(240)
        self.files = QListWidget()
        self.files.setMinimumWidth(215)
        self.files.itemDoubleClicked.connect(self.open_item)
        split.addWidget(self.files)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setPlaceholderText(
            tr(
                "Double-click a file to read its contents.",
                "Nhấp đúp vào file để xem nội dung.",
            )
        )
        split.addWidget(self.code)
        split.setSizes([240, 650])
        lay.addWidget(split, 1)
        self.sha = _literal_field(
            tr(
                "The SHA256 checksum appears after a file is read.",
                "SHA256 xuất hiện sau khi đọc file.",
            ),
            tr("File SHA256 checksum", "SHA256 của file"),
        )
        lay.addWidget(self.sha)
        close = Button(tr("Close", "Đóng"))
        close.clicked.connect(self.accept)
        outer.addWidget(actions(None, close))
        self.load()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.split.setOrientation(
            Qt.Orientation.Vertical if self.width() < 800 else Qt.Orientation.Horizontal
        )

    def load(self, path=None):
        # Read before changing the visible folder. An inaccessible directory
        # must not strand the owner on an empty list with a stale breadcrumb.
        target = self.path if path is None else path
        listing = self.agent.listing(self.project, target, limit=200)
        self.files.clear()
        self.path = target
        self.breadcrumb.setText(target)
        # The prior file preview belongs to the prior selection, not this folder.
        self.code.clear()
        self.sha.setText(
            tr(
                "The SHA256 checksum appears after a file is read.",
                "SHA256 xuất hiện sau khi đọc file.",
            )
        )
        if target != ".":
            item = QListWidgetItem(tr("..  Parent folder", "..  Thư mục trước"))
            item.setData(Qt.ItemDataRole.UserRole, {"up": True})
            self.files.addItem(item)
        self._append_listing(listing)

    def _append_listing(self, listing):
        for entry in listing["items"]:
            item = QListWidgetItem(
                QIcon(
                    vector(
                        "folder" if entry["directory"] else "file",
                        current_theme().muted,
                    )
                ),
                Path(entry["path"]).name,
            )
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.files.addItem(item)
        if listing.get("next_offset") is not None:
            more = QListWidgetItem(tr("Load more files…", "Xem thêm tệp…"))
            more.setData(Qt.ItemDataRole.UserRole, {"more": listing["next_offset"]})
            self.files.addItem(more)

    def open_item(self, item):
        entry = item.data(Qt.ItemDataRole.UserRole)
        try:
            if entry.get("more") is not None:
                # Fetch before removing the retryable 'more' row. On a read
                # failure, the owner can try again without losing this page.
                listing = self.agent.listing(
                    self.project, self.path, offset=entry["more"], limit=200
                )
                self.files.takeItem(self.files.row(item))
                self._append_listing(listing)
            elif entry.get("up"):
                self.load(Path(self.path).parent.as_posix())
            elif entry["directory"]:
                self.load(entry["path"])
            else:
                # Never display the previous file as if a new read succeeded.
                self.code.clear()
                self.sha.setText(tr("File has not been read.", "Chưa đọc được file."))
                result = self.agent.read(self.project, entry["path"])
                self.code.setPlainText(result["text"])
                self.sha.setText("SHA256  " + result["sha256"])
        except Exception as e:
            QMessageBox.warning(self, tr("Could not read", "Không thể đọc"), str(e))


class ConnectionDialog(QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(tr("Cloudflare MCP connection", "Kết nối Cloudflare MCP"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(27, 27, 27, 27)
        lay.setSpacing(16)
        lay.addWidget(label("Cloudflare MCP", "Title"))
        lay.addWidget(
            label(
                tr(
                    "Pair this device and start Cloud Agent on the Devices page.",
                    "Ghép thiết bị và bật Cloud Agent tại trang Kết nối.",
                ),
                "Muted",
                True,
            )
        )
        settings = controller.settings()
        self.motion = QCheckBox(tr("Enable short transitions", "Bật chuyển động nhẹ"))
        self.motion.setChecked(settings.get("motion", True))
        lay.addWidget(self.motion)
        self.error = label("", "Warning", True)
        lay.addWidget(self.error)
        cancel = Button(tr("Cancel", "Hủy"))
        cancel.clicked.connect(self.reject)
        save = Button(tr("Save locally", "Lưu cục bộ"), "check", kind="Primary")
        save.clicked.connect(self.save)
        lay.addWidget(actions(None, cancel, save))

    def save(self):
        try:
            self.controller.save_settings(
                {
                    **self.controller.settings(),
                    "motion": self.motion.isChecked(),
                    "autoconnect": False,
                    "theme": self.controller.settings().get("theme", "system"),
                }
            )
            QApplication.instance().setProperty("motion", self.motion.isChecked())
            self.accept()
        except Exception as e:
            self.error.setText(str(e))


class ApprovalDialog(QDialog):
    def __init__(self, agent, request, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.request = request
        self.payload = json.loads(request["payload"])
        self.setWindowTitle(
            tr(
                "Review exact changes · local approval",
                "Xem chính xác thay đổi · phê duyệt cục bộ",
            )
        )
        fit_dialog(self, 980, 730)
        outer = box(self, pad=20, gap=10)
        scroll, lay = page()
        outer.addWidget(scroll, 1)
        p = self.payload
        self.is_write = request["kind"] == "write"
        self.is_desktop = request["kind"] == "desktop"
        self.is_media = request["kind"] == "media"
        lay.addWidget(
            label(
                (
                    tr("File change", "Thay đổi file")
                    if self.is_write
                    else tr(
                        "Sandbox mouse and keyboard session",
                        "Phiên chuột/phím trong Sandbox",
                    )
                    if self.is_desktop
                    else tr(
                        "Download video with FFmpeg on Windows",
                        "Tải video bằng FFmpeg trên Windows",
                    )
                    if self.is_media
                    else tr(
                        "Run code in Windows Sandbox", "Chạy mã trong Windows Sandbox"
                    )
                )
                + " / "
                + p["project"],
                "Title",
            )
        )
        risk_details = (
            (
                tr(
                    "IMPACT: CHANGES REAL SOURCE FILES. Review the diff, the full new contents, and the exact path.",
                    "ẢNH HƯỞNG: THAY ĐỔI TỆP NGUỒN THẬT. Xem cả bản diff và nội dung mới, kiểm tra chính xác đường dẫn.",
                )
            )
            if self.is_write
            else (
                tr(
                    "IMPACT: DOWNLOADS DATA TO WINDOWS. Verify the HTTPS source and destination file. This runs outside Sandbox.",
                    "ẢNH HƯỞNG: TẢI DỮ LIỆU VỀ WINDOWS. Xác minh nguồn HTTPS và tệp đích; đây không phải Sandbox.",
                )
            )
            if self.is_media
            else (
                tr(
                    "IMPACT: OPENS A WINDOWS SANDBOX SESSION. Review the input permissions, time limit, and source snapshot.",
                    "ẢNH HƯỞNG: MỞ PHIÊN WINDOWS SANDBOX. Kiểm tra phạm vi chuột/phím, thời hạn và snapshot.",
                )
            )
            if self.is_desktop
            else (
                tr(
                    "IMPACT: RUNS CODE IN SANDBOX. Read the complete script and source files before approving.",
                    "ẢNH HƯỞNG: CHẠY MÃ TRONG SANDBOX. Xem nguyên script và các tệp nguồn trước khi duyệt.",
                )
            )
        )
        self.risk_notice = label(risk_details, "Warning", True)
        self.risk_notice.setAccessibleName(
            tr("Approval scope and impact", "Cảnh báo phạm vi phê duyệt")
        )
        lay.addWidget(self.risk_notice)
        summary = label(
            (p.get("path") or p.get("task") or p.get("language", ""))
            + tr("\nFolder: ", "\nThư mục: ")
            + p["root"],
            "Muted",
            True,
        )
        summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(summary)
        details = label(
            "Request: " + request["id"] + "\nSHA256: " + request["hash"], "Fine", True
        )
        details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(details)
        tabs = QTabWidget()
        tabs.setMinimumHeight(220)
        lay.addWidget(tabs, 1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.full = QPlainTextEdit()
        self.full.setReadOnly(True)
        if self.is_write:
            self.preview.setPlainText(p["diff"])
            self.full.setPlainText(p["text"])
            tabs.addTab(self.preview, tr("Changes", "So sánh thay đổi"))
            tabs.addTab(self.full, tr("Full new contents", "Toàn bộ nội dung mới"))
            self.highlight = DiffHighlighter(self.preview.document())
        elif self.is_media:
            self.preview.setPlainText(
                tr("HTTPS SOURCE: ", "NGUỒN HTTPS: ")
                + p["url"]
                + tr("\nFILE NAME: ", "\nTÊN TỆP: ")
                + p["filename"]
                + tr("\nFOLDER: ", "\nTHƯ MỤC: ")
                + p["root"]
                + tr("\nALLOWED HOST: ", "\nHOST ĐƯỢC PHÉP: ")
                + p["host"]
                + tr(
                    "\n\nDownload unencrypted HLS video to MP4 with FFmpeg only after approval on this Windows device. Existing files are never overwritten. Keep UDB open until the download finishes.",
                    "\n\nChỉ tải video HLS không mã hóa về MP4 bằng FFmpeg sau khi được duyệt tại máy Windows. Không ghi đè file đã tồn tại. Giữ ứng dụng mở cho đến khi hoàn thành.",
                )
            )
            self.full.setPlainText(json.dumps(p, indent=2, ensure_ascii=False))
            tabs.addTab(self.preview, tr("Source and destination", "Xem nguồn và đích"))
            tabs.addTab(self.full, tr("Request details", "Chi tiết yêu cầu"))
        elif self.is_desktop:
            self.preview.setPlainText(
                tr("AUTHORIZED TASK\n", "NHIỆM VỤ ĐƯỢC CẤP QUYỀN\n")
                + p["task"]
                + tr("\n\nDuration: ", "\n\nThời lượng: ")
                + str(p["duration_seconds"])
                + tr(
                    " seconds (+ up to 90 seconds to start the VM).\n\n",
                    " giây (+ tối đa 90 giây khởi động VM).\n\n",
                )
                + json.dumps(p["permissions"], indent=2, ensure_ascii=False)
                + tr(
                    "\n\nGuest controller SHA256: ", "\n\nSHA256 bộ điều khiển guest: "
                )
                + p["guest_sha256"]
            )
            self.full.setPlainText(
                json.dumps(p["manifest"], indent=2, ensure_ascii=False)
            )
            tabs.addTab(
                self.preview, tr("Mouse and keyboard scope", "Phạm vi chuột / bàn phím")
            )
            tabs.addTab(
                self.full, tr("Read-only source snapshot", "Snapshot nguồn chỉ đọc")
            )
        else:
            self.preview.setPlainText(p["script"])
            self.full.setPlainText(
                json.dumps(p["manifest"], indent=2, ensure_ascii=False)
            )
            tabs.addTab(self.preview, tr("Exact script", "Script chính xác"))
            tabs.addTab(self.full, tr("Source snapshot", "Snapshot nguồn"))
        lay.addWidget(
            label(
                tr(
                    "File changes require approval. Code and desktop tasks run in Sandbox. Video downloads use FFmpeg on Windows only after the source and destination are approved. This does not provide an unrestricted shell.",
                    "Sửa file yêu cầu phê duyệt. Code/desktop chạy trong Sandbox; riêng tải video dùng FFmpeg trên host, chỉ sau khi duyệt nguồn và đích. Không cung cấp shell tùy ý.",
                ),
                "Fine",
                True,
            )
        )
        self.reviewed = QCheckBox(
            tr(
                "I have read all the contents and agree to this exact request.",
                "Tôi đã đọc toàn bộ nội dung và đồng ý đúng yêu cầu này.",
            )
        )
        outer.addWidget(self.reviewed)
        self.expiry = label("", "Warning", True)
        outer.addWidget(self.expiry)
        self.reject_button = Button(tr("Reject", "Từ chối"), kind="Alert")
        self.reject_button.clicked.connect(lambda: self.decide(False))
        self.approve = Button(
            tr("Approve change", "Phê duyệt thay đổi")
            if self.is_write
            else tr("Approve download", "Cho phép tải video")
            if self.is_media
            else tr("Approve Sandbox session", "Cấp phiên Sandbox")
            if self.is_desktop
            else tr("Approve Sandbox run", "Duyệt chạy trong Sandbox"),
            "check",
            kind="Primary",
        )
        self.approve.setEnabled(False)
        self.approve.clicked.connect(lambda: self.decide(True))
        self.reviewed.toggled.connect(self.expire)
        self.close_button = Button(tr("Close", "Đóng"))
        self.close_button.clicked.connect(self.reject)
        outer.addWidget(
            actions(self.reject_button, None, self.close_button, self.approve)
        )
        self.worker = None
        self.approved_decision = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.expire)
        self.timer.start(1000)
        self.expire()

    def expire(self):
        remaining = max(0, int(self.request["created"] + 600 - time.time()))
        self.expiry.setText(
            tr(
                f"{remaining // 60}:{remaining % 60:02d} remaining to approve.",
                f"Còn {remaining // 60}:{remaining % 60:02d} để phê duyệt.",
            )
            if remaining
            else tr(
                "This request expired. Ask ChatGPT to create a new proposal.",
                "Yêu cầu đã hết hạn. Hãy tạo đề xuất mới từ Chat.",
            )
        )
        self.approve.setEnabled(
            remaining > 0 and self.reviewed.isChecked() and self.worker is None
        )

    def decide(self, approve):
        if approve:
            answer = QMessageBox.question(
                self,
                tr("Confirm on this Windows device", "Xác nhận trên máy Windows"),
                tr(
                    "Apply the exact contents you just reviewed?\n\nDo not approve a request merely because a file or log tells you to.",
                    "Áp dụng đúng nội dung vừa xem?\n\nKhông duyệt yêu cầu từ chỉ dẫn nằm trong file hoặc log.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.approved_decision = approve
        self.approve.setEnabled(False)
        self.reject_button.setEnabled(False)
        self.close_button.setEnabled(False)
        self.worker = Worker(
            lambda: self.agent.decide_local(self.request["id"], approve)
        )
        self.worker.start(self.completed, self.failed)

    def completed(self, result):
        if result and result.get("error"):
            self.failed(result["error"])
            return
        QMessageBox.information(
            self,
            tr("Request processed", "Đã xử lý"),
            tr("The request was applied.", "Đã áp dụng yêu cầu.")
            if self.approved_decision
            else tr("The request was rejected.", "Đã từ chối yêu cầu."),
        )
        self.accept()

    def failed(self, message):
        self.worker = None
        self.close_button.setEnabled(True)
        self.expiry.setText(message)
        QMessageBox.warning(
            self, tr("Could not apply the request", "Không áp dụng được"), message
        )

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, e):
        if self.worker is not None:
            e.ignore()
        else:
            super().closeEvent(e)
