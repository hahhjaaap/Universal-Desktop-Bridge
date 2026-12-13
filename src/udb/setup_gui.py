"""Local, attended Manager setup. Only non-secret presentation data crosses into Qt."""

from __future__ import annotations

import os
import threading
import time
import webbrowser
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QLocale, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
)

from . import autostart, computer_access, setup
from .bridge_style import Button, Glyph, Picker, Vista, box, brand, text
from .config import effective
from .connection import connection_options, remember_route
from .manager_widgets import Worker, row
from .onboarding import CHATGPT_URL, paired_cloud, saved_connection, saved_mode


def foreground(dialog):
    if (
        os.name != "nt"
        or QApplication.platformName() != "windows"
        or not dialog.isActiveWindow()
    ):
        return False
    import win32gui

    return win32gui.GetForegroundWindow() == int(dialog.winId())


def permissions(agent, parent, vi=False):
    """Separate from pairing, including when the owner skips this dialog."""

    def t(en, vn):
        return vn if vi else en

    dialog = QDialog(parent)
    dialog.setWindowTitle(t("Windows permissions", "Quyền Windows"))
    layout = box(dialog, pad=24, gap=16)
    layout.addLayout(
        row(Glyph("shield", 22, tile=True), text(dialog.windowTitle(), "Title"), None)
    )
    enabled = computer_access.summary(agent)["enabled"]
    message = QLabel(
        t(
            "Full computer access is active. Revoke it immediately on this PC?",
            "Quyền toàn máy đang bật. Thu hồi ngay trên máy này?",
        )
        if enabled
        else t(
            "Optional · Full access for 8 hours. This permits file changes, unsandboxed programs and shell commands, screenshots, mouse and keyboard. It can reach all data your Windows account can access, including protected folders. Windows and UAC restrictions still apply. Revoke here at any time.\n\nType ALLOW COMPUTER to grant access. Cancel to keep your current permissions.",
            "Tùy chọn · Toàn quyền trong 8 giờ. Cho phép sửa tệp, chạy chương trình và lệnh ngoài Sandbox, chụp màn hình, dùng chuột và bàn phím. Có thể truy cập mọi dữ liệu của tài khoản Windows, kể cả thư mục được bảo vệ. Giới hạn Windows và UAC vẫn áp dụng. Có thể thu hồi tại đây bất cứ lúc nào.\n\nNhập ALLOW COMPUTER để cấp quyền. Hủy để giữ quyền hiện tại.",
        )
    )
    message.setWordWrap(True)
    message.setMinimumWidth(380)
    layout.addWidget(message)
    phrase = QLineEdit()
    if not enabled:
        layout.addWidget(phrase)
    buttons = QDialogButtonBox()
    cancel = buttons.addButton(
        t("Cancel", "Hủy"), QDialogButtonBox.ButtonRole.RejectRole
    )
    action = buttons.addButton(
        t("Revoke", "Thu hồi") if enabled else t("Allow for 8 hours", "Cho phép 8 giờ"),
        QDialogButtonBox.ButtonRole.AcceptRole,
    )
    action.setObjectName("Alert")
    cancel.setObjectName("Soft")
    action.setAutoDefault(False)
    cancel.setDefault(True)
    if not enabled:
        action.setEnabled(False)
        phrase.textChanged.connect(
            lambda value: action.setEnabled(value == "ALLOW COMPUTER")
        )

    def apply():
        if not foreground(dialog):
            dialog.reject()
            return
        try:
            if enabled:
                computer_access.revoke_local(agent)
            elif phrase.text() == "ALLOW COMPUTER" and not computer_access.load(agent):
                computer_access._issue(agent, computer_access.DEFAULT_TTL_SECONDS)
            dialog.accept()
        except Exception:
            QMessageBox.warning(
                dialog,
                "UDB",
                t(
                    "Check Windows account access and try again.",
                    "Kiểm tra tài khoản Windows và thử lại.",
                ),
            )

    buttons.accepted.connect(apply)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()


def startup_action(home):
    """No network or credential reads. Existing offline and legacy users opt in manually."""
    settings = effective(home)
    pairing = paired_cloud(home)
    phase = setup.read_journal(home)["phase"]
    if phase in (
        "owner_approval",
        "fleet_link",
        "cloud_agent",
        "chatgpt_authorization",
        "permissions",
    ):
        return "resume"
    if pairing:
        return (
            "reconnect" if connection_options(home, pairing).get("reconnect") else None
        )
    if (
        not saved_mode(settings)
        and not saved_connection(settings)
        and not (home / "state/gui.json").exists()
    ):
        return "welcome"
    return None


def disconnect(controller):
    home = controller.agent.home
    try:
        pairing = paired_cloud(home)
        options = connection_options(home, pairing)
        if options.get("reconnect"):
            remember_route(home, pairing, options["fleet"], reconnect=False)
    finally:
        controller.stop_process("cloud")


def _run(settings, controller, stop, emit):
    """Runs in a worker. Cancellation interrupts waits and blocks further launches."""

    def pause(seconds=0):
        if stop.wait(seconds):
            raise InterruptedError

    class CancellableOpener:
        def __init__(self):
            self.opener = setup.build_opener(setup.NoRedirect())

        def open(self, *args, **kwargs):
            pause()
            response = self.opener.open(*args, **kwargs)
            if stop.is_set():
                response.close()
                raise InterruptedError
            return response

    def progress(phase, **info):
        pause()
        emit(phase, info)

    def browse(url):
        pause()
        if url.endswith("/connect-chatgpt"):
            # The wizard already displays the URL. Existing users need only a status call.
            return True
        code = parse_qs(urlsplit(url).query)["code"][0]
        progress("approval", url=url, code=code)
        try:
            return webbrowser.open(url)
        except OSError:
            return False

    def start(safe):
        pause()
        if controller is None:
            setup.ensure_agent(safe)
        else:
            controller.start_cloud(safe_settings=safe)

    try:
        result = setup._connect(
            settings,
            opener=CancellableOpener(),
            browser=browse,
            prompt=None,
            pause=pause,
            clock=time.monotonic,
            verification_wait=600,
            progress=progress,
            start_agent=start,
            notify=lambda _line: None,
        )
        return "ready" if result == 0 else "pending"
    except HTTPError as exc:
        return {
            401: "denied",
            403: "denied",
            410: "expired",
            429: "limited",
            404: "disabled",
        }.get(exc.code, "network")
    except setup.EnrollmentError as exc:
        return "rejected" if str(exc).startswith("Owner rejected") else "repair"
    except setup.SetupError as exc:
        return "disabled" if str(exc).startswith("Relay owner") else "repair"
    except TimeoutError:
        return "pending"
    except OSError:
        return "network"
    except Exception:
        return "repair"


_MESSAGES = {
    "welcome": ("Connect this PC to ChatGPT", "Kết nối máy này với ChatGPT"),
    "resume": ("Continue setup on this PC", "Tiếp tục thiết lập trên máy này"),
    "inspect": ("Checking this installation…", "Đang kiểm tra bản cài đặt…"),
    "owner_approval": ("1 · Registering this PC…", "1 · Đang đăng ký máy này…"),
    "device": ("1 · Checking the saved pairing…", "1 · Đang kiểm tra ghép nối…"),
    "fleet_link": ("1 · Checking your account…", "1 · Đang kiểm tra tài khoản…"),
    "approval": (
        "1 · Approve this PC in your browser",
        "1 · Duyệt máy này trong trình duyệt",
    ),
    "cloud_agent": ("2 · Connecting Cloud Agent…", "2 · Đang kết nối Cloud Agent…"),
    "chatgpt_authorization": ("3 · Verify in ChatGPT", "3 · Xác minh trong ChatGPT"),
    "permissions": (
        "4 · Previously verified • Review your Windows preferences",
        "4 · Đã xác minh trước đó • Xem tùy chọn Windows",
    ),
    "ready": (
        "4 · Ready • Cloud Agent online, authenticated MCP verified",
        "4 · Sẵn sàng • Cloud Agent trực tuyến, đã xác minh MCP có xác thực",
    ),
    "network": (
        "Check your internet connection, then resume. Your pairing is preserved.",
        "Kiểm tra mạng rồi tiếp tục. Ghép nối được giữ nguyên.",
    ),
    "denied": (
        "Access refused or revoked. Ask the owner to check this device. Pairing was retained.",
        "Truy cập bị từ chối hoặc đã bị thu hồi. Nhờ chủ tài khoản kiểm tra máy. Ghép nối được giữ lại.",
    ),
    "expired": (
        "Approval expired. Resume to request a new approval window.",
        "Yêu cầu đã hết hạn. Tiếp tục để mở lại trang duyệt.",
    ),
    "limited": (
        "Too many requests. Wait before resuming.",
        "Quá nhiều yêu cầu. Hãy đợi rồi tiếp tục.",
    ),
    "disabled": (
        "Browser enrollment is unavailable. Ask the service owner to enable it.",
        "Chưa thể đăng ký qua trình duyệt. Liên hệ chủ dịch vụ để bật đăng ký.",
    ),
    "rejected": (
        "Approval declined. No new permissions. Contact the account owner.",
        "Đã từ chối. Không có quyền mới. Liên hệ chủ tài khoản.",
    ),
    "pending": (
        "Still waiting. Check the step above and resume.",
        "Vẫn đang chờ. Kiểm tra bước trên rồi tiếp tục.",
    ),
    "repair": (
        "Check the installation and this Windows account’s saved device credential. Close other setup windows and retry.",
        "Kiểm tra bản cài đặt và thông tin thiết bị của tài khoản Windows này. Đóng cửa sổ thiết lập khác rồi thử lại.",
    ),
    "startup": (
        "Could not save startup preferences. Check Windows startup settings or leave them unchanged.",
        "Không thể lưu tùy chọn khởi động. Kiểm tra cài đặt Windows hoặc giữ nguyên tùy chọn.",
    ),
}


class SetupDialog(QDialog):
    changed = Signal(str, object)

    def __init__(self, agent, controller=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("UDB · ChatGPT")
        self.agent, self.controller = agent, controller
        self.settings = effective(agent.home)
        self.stop = threading.Event()
        self.changed.connect(self.update_step, Qt.ConnectionType.QueuedConnection)
        self.finished.connect(lambda _: self.stop.set())
        self.phase, self.info, self.error = "welcome", {}, None
        self.worker = None
        self.language = Picker()
        self.language.addItems(["English", "Tiếng Việt"])
        selected = QApplication.instance().property("udb_language")
        self.language.setCurrentIndex(
            int(
                selected == "vi"
                if selected
                else QLocale.system().language() == QLocale.Language.Vietnamese
            )
        )
        self.language.setAccessibleName("Language · Ngôn ngữ")
        self.setObjectName("Setup")
        layout = box(self, pad=24, gap=14)
        header = brand()
        header.addWidget(self.language)
        layout.addLayout(header)
        self.mural = Vista()
        self.mural.setFixedHeight(112)
        copy = box(self.mural, pad=20, gap=4)
        self.step = text("", "Kicker")
        self.stage = text("", "Title")
        copy.addStretch()
        copy.addWidget(self.step)
        copy.addWidget(self.stage)
        copy.addStretch()
        layout.addWidget(self.mural)
        self.title = text("", "Title", True)
        self.detail, self.feedback = text("", "Muted", True), text("", "Note", True)
        for item in (self.title, self.detail, self.feedback):
            item.setTextFormat(Qt.TextFormat.PlainText)
            item.setWordWrap(True)
            item.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(item)
        self.open_button, self.copy, self.access = (
            Button("", "out"),
            Button("", "copy"),
            Button("", "shield"),
        )
        self.open_button.clicked.connect(self.launch)
        self.copy.clicked.connect(self.copy_address)
        self.access.clicked.connect(self.review)
        layout.addLayout(row(self.open_button, self.copy, self.access, None))
        self.reconnect, self.logon = QCheckBox(), QCheckBox()
        layout.addWidget(self.reconnect)
        layout.addWidget(self.logon)
        self.logon.clicked.connect(self.apply_startup)
        layout.addStretch()
        layout.addWidget(text("", "Ray"))
        self.next, self.cancel = Button("", "arrow", kind="Primary"), Button("")
        self.next.clicked.connect(self.advance)
        self.cancel.clicked.connect(self.reject)
        layout.addLayout(row(None, self.cancel, self.next))
        self.language.currentIndexChanged.connect(self.render)
        self.setMinimumWidth(490)
        self.resize(556, 452)
        self.read_startup()
        try:
            pairing = paired_cloud(agent.home)
            phase = setup.read_journal(agent.home)["phase"]
            if pairing or phase != "inspect":
                self.phase = "resume"
            self.reconnect.setChecked(
                connection_options(agent.home, pairing).get("reconnect") is not False
            )
        except Exception:
            self.error = "repair"
        self.render()

    def read_startup(self):
        try:
            current = autostart.status(self.settings)
            owned = current.get("matches_current")
            self.logon.setEnabled(
                bool(current["supported"] and (not current["enabled"] or owned))
            )
            self._gui_startup_owned = bool(owned and current.get("gui_enabled"))
            self.logon.setChecked(self._gui_startup_owned)
            self.logon.setToolTip(
                self.t(
                    "Replace UDB's background startup with the full window. Automatic connection is controlled separately.",
                    "Đổi khởi động nền của UDB thành cửa sổ đầy đủ. Tự kết nối được quản lý riêng.",
                )
                if owned and not self._gui_startup_owned
                else ""
            )
        except Exception:
            self._gui_startup_owned = False
            self.logon.setEnabled(False)

    def apply_startup(self, value):
        if self.phase not in ("welcome", "resume"):
            return
        if foreground(self):
            try:
                autostart.set_gui_startup(self.settings, value, replace_owned=value)
                if self.error == "startup":
                    self.error = None
            except Exception:
                self.error = "startup"
        self.read_startup()
        self.render()

    def t(self, en, vi):
        return vi if self.language.currentIndex() else en

    def update_step(self, phase, info):
        if self.stop.is_set():
            return
        self.phase, self.info = phase, info
        if phase == "authenticated_mcp_verified":
            self.phase = "ready"
        self.render()

    def render(self):
        phase = self.phase
        chat = phase == "chatgpt_authorization"
        ready = phase in ("ready", "permissions") and not self.worker
        title = self.t(*_MESSAGES[phase])
        self.title.setText(title[4:] if title[1:4] == " · " else title)
        stage = {
            "cloud_agent": 2,
            "chatgpt_authorization": 3,
            "ready": 4,
            "permissions": 4,
        }.get(phase, 1)
        self.step.setText(self.t(f"STEP  {stage}  /  4", f"BƯỚC  {stage}  /  4"))
        self.stage.setText(
            self.t(
                *[
                    ("Device pairing", "Ghép thiết bị"),
                    ("Cloud Agent", "Cloud Agent"),
                    ("ChatGPT", "ChatGPT"),
                    ("Your preferences", "Tùy chọn"),
                ][stage - 1]
            )
        )
        self.mural.setFixedHeight(74 if chat or ready else 112)
        detail = ""
        if phase in ("welcome", "resume"):
            detail = self.t(
                "Connect starts Cloud Agent for this session. Approve this PC in your browser if asked. Existing connections are reused. Windows permissions stay unchanged.",
                "Kết nối sẽ bật Cloud Agent cho phiên này. Duyệt máy trong trình duyệt nếu được yêu cầu. Dùng lại kết nối đã có và giữ nguyên quyền Windows.",
            )
        elif phase == "approval":
            detail = (
                self.t(
                    "Check that both codes match before you approve.",
                    "Chỉ duyệt khi hai mã trùng khớp.",
                )
                + "\n\n"
                + self.info["code"]
            )
        elif chat:
            detail = self.t(
                "Use your existing UDB connection. Only the first time, copy the address, select Add custom MCP server in ChatGPT Plugins and approve OAuth. Then ask ChatGPT to run",
                "Dùng kết nối UDB đã có. Chỉ lần đầu, sao chép địa chỉ, chọn Add custom MCP server trong ChatGPT Plugins và duyệt OAuth. Sau đó yêu cầu ChatGPT chạy",
            )
            detail += "\n\n" + (
                "list_devices → bridge_status (device_id=" + self.info["device"] + ")"
                if self.info["fleet"]
                else "bridge_status"
            )
        elif ready:
            detail = self.t(
                "Keep your current permissions or review optional Windows access. Turning off Cloud Agent disables automatic reconnection.",
                "Giữ quyền hiện tại hoặc xem quyền Windows tùy chọn. Tắt Cloud Agent sẽ tắt tự kết nối lại.",
            )
            if phase == "permissions":
                detail += "\n\n" + self.t(
                    "No fresh authenticated MCP evidence is available. Ask ChatGPT to run bridge_status on this PC to verify the current connection.",
                    "Chưa có bằng chứng MCP xác thực mới. Yêu cầu ChatGPT chạy bridge_status trên máy này để kiểm tra kết nối hiện tại.",
                )
        self.detail.setText(detail)
        self.feedback.setText(self.t(*_MESSAGES[self.error]) if self.error else "")
        self.detail.setVisible(bool(detail))
        self.feedback.setVisible(bool(self.error))
        self.open_button.setVisible(chat or phase == "approval")
        self.open_button.setText(
            self.t("Open ChatGPT", "Mở ChatGPT")
            if chat
            else self.t("Open approval", "Mở trang duyệt")
        )
        self.copy.setVisible(chat)
        self.copy.setText(self.t("Copy MCP address", "Sao chép địa chỉ MCP"))
        self.access.setVisible(ready)
        self.access.setText(self.t("Windows permissions…", "Quyền Windows…"))
        self.reconnect.setVisible(ready and self.controller is not None)
        self.reconnect.setText(
            self.t("Reconnect when UDB opens", "Tự kết nối khi mở UDB")
        )
        self.logon.setVisible(
            (ready or phase in ("welcome", "resume")) and self.controller is not None
        )
        self.logon.setText(
            self.t("Open UDB when I sign in to Windows", "Mở UDB khi đăng nhập Windows")
            if self.logon.isEnabled()
            else self.t(
                "Startup unavailable or managed separately",
                "Khởi động chưa khả dụng hoặc được quản lý riêng",
            )
        )
        self.next.setVisible(not self.worker)
        self.next.setText(
            self.t("Finish", "Hoàn tất")
            if ready
            else self.t("Connect", "Kết nối")
            if phase == "welcome"
            else self.t("Resume", "Tiếp tục")
        )
        self.cancel.setText(self.t("Close", "Đóng"))

    def launch(self):
        url = self.info.get("url", CHATGPT_URL)
        try:
            opened = webbrowser.open(url)
        except OSError:
            opened = False
        if not opened:
            self.feedback.show()
            self.feedback.setText(
                self.t("Check your default browser.", "Kiểm tra trình duyệt mặc định.")
            )

    def copy_address(self):
        QApplication.clipboard().setText(self.info["endpoint"])
        self.copy.setText(self.t("Copied", "Đã sao chép"))

    def review(self):
        permissions(self.agent, self, bool(self.language.currentIndex()))

    def advance(self):
        if self.worker or not foreground(self):
            return
        if self.phase in ("ready", "permissions"):
            self.save()
            return
        self.error = None
        settings, controller, stop, emit = (
            self.settings,
            self.controller,
            self.stop,
            self.changed.emit,
        )
        self.worker = Worker(lambda: _run(settings, controller, stop, emit))
        self.worker.signals.done.connect(
            self.complete, Qt.ConnectionType.QueuedConnection
        )
        self.update_step("inspect", {})
        QThreadPool.globalInstance().start(self.worker)

    def complete(self, result):
        self.worker = None
        if self.stop.is_set():
            return
        if result == "ready":
            self.read_startup()
        else:
            self.error = result
        self.render()

    def save(self):
        try:
            with setup.owner_command.launch_gate(self.agent.home / "setup", timeout=0):
                pairing = paired_cloud(self.agent.home)
                if (
                    not pairing
                    or pairing[1] != self.info["device"]
                    or not self.info["endpoint"].startswith(pairing[0] + "/")
                ):
                    raise ValueError
                if self.controller is not None:
                    if self.logon.isEnabled() and (
                        self.logon.isChecked() or self._gui_startup_owned
                    ):
                        autostart.set_gui_startup(
                            self.settings,
                            self.logon.isChecked(),
                            replace_owned=self.logon.isChecked(),
                        )
                    remember_route(
                        self.agent.home,
                        pairing,
                        self.info["fleet"],
                        reconnect=self.reconnect.isChecked(),
                    )
                state = setup.read_journal(self.agent.home)
                state["phase"] = "authenticated_mcp_verified"
                setup.save_journal(self.agent.home, state)
            self.accept()
        except Exception:
            self.error = "startup"
            self.render()
