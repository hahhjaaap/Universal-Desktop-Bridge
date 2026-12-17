"""Native Orbit entry point and verified single-instance GUI handoff."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMessageBox,
    QProgressBar,
    QStyleFactory,
    QVBoxLayout,
)

from .desktop import DesktopController
from .manager_dialogs import ApprovalDialog as ApprovalDialog
from .manager_dialogs import ConnectionDialog as ConnectionDialog
from .manager_dialogs import SourceDialog as SourceDialog
from .manager_widgets import Worker
from .ui_theme import apply_theme
from .workspace_connection import PLUGIN_URL as PLUGIN_URL
from .workspace_window import Workspace


class MainWindow(Workspace):
    """Compatibility constructor: every entry point opens the same Orbit UI."""

    def __init__(self, home, controller=None):
        super().__init__(controller or DesktopController(Path(home)))


def make_app():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Universal Desktop Bridge")
    app.setOrganizationName("UniversalDesktopBridge")
    if not app.property("udb_initialized"):
        app.setStyle(QStyleFactory.create("Fusion"))
        app.setFont(QFont("Segoe UI", 10))
        app.setProperty("udb_initialized", True)
    app.setProperty("motion", True)
    # Deterministic default for synthetic Qt tests; run() applies user settings.
    apply_theme(app, "dark")
    return app


def _lock_owner(lock):
    # PySide returns (pid, host, app) or a tuple prefixed with a success bool.
    info = lock.getLockInfo()
    if not info:
        return None
    if len(info) == 4 and info[0] is True:
        info = info[1:]
    if len(info) == 3 and type(info[0]) is int and info[0] > 0:
        return info[0]
    return None


def _show_existing(lock):
    """Raise only this profile's Manager window. No secondary command channel."""
    if os.name != "nt":
        return False
    try:
        import win32con
        import win32gui
        import win32process

        pid = _lock_owner(lock)
        if pid is None:
            return False
        found = []

        def visit(hwnd, _):
            if (
                win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and win32gui.GetWindowText(hwnd) == "UDB · Universal Desktop Bridge"
            ):
                found.append(hwnd)
            return True

        win32gui.EnumWindows(visit, None)
        if found:
            hwnd = found[0]
            win32gui.ShowWindow(
                hwnd,
                win32con.SW_RESTORE if win32gui.IsIconic(hwnd) else win32con.SW_SHOW,
            )
            win32gui.BringWindowToTop(hwnd)
            return True
    except Exception:
        pass
    return False


class _GuiHandoff(QDialog):
    """Keep the UI responsive until a requested graceful stop has a known outcome."""

    def __init__(self, operation):
        super().__init__()
        from .bridge_style import strings as tr
        from .bridge_style import text

        self.report = None
        self.pending = True
        self.setWindowTitle("UDB")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(
            text(
                tr("Opening the full UDB window…", "Đang mở giao diện UDB đầy đủ…"),
                "Title",
                True,
            )
        )
        layout.addWidget(
            text(
                tr(
                    "Waiting for the current background session to stop safely.",
                    "Đang chờ phiên chạy nền hiện tại dừng an toàn.",
                ),
                "Muted",
                True,
            )
        )
        progress = QProgressBar()
        progress.setRange(0, 0)
        progress.setTextVisible(False)
        layout.addWidget(progress)
        self.worker = Worker(operation)
        QTimer.singleShot(0, lambda: self.worker.start(self.complete, self.failed))

    def complete(self, report):
        self.report = report
        self.pending = False
        self.accept()

    def failed(self, _message):
        # Child errors may contain paths or other private state.
        self.complete(None)

    def reject(self):
        if not self.pending:
            super().reject()

    def closeEvent(self, event):
        if self.pending:
            event.ignore()
        else:
            super().closeEvent(event)


def _handoff_to_gui(home, lock):
    """Explicitly replace this profile's headless owner, using its existing stop IPC."""
    from . import owner_command
    from .bridge_style import strings as tr

    state = owner_command.headless_state(home)
    pid = _lock_owner(lock)
    if not state or pid is None or state.get("pid") != pid:
        QMessageBox.information(
            None,
            "UDB",
            tr(
                "The current UDB session could not be verified. "
                "Check its status, then try opening UDB again.",
                "Chưa xác minh được phiên UDB hiện tại. "
                "Hãy kiểm tra trạng thái rồi thử mở UDB lại.",
            ),
        )
        return False
    choice = QMessageBox()
    choice.setWindowTitle("UDB")
    choice.setIcon(QMessageBox.Icon.Question)
    choice.setText(tr("UDB is running in the background.", "UDB đang chạy nền."))
    choice.setInformativeText(
        tr(
            "Opening the full window restarts the local manager and stops the "
            "tasks it owns. Your saved reconnect preference stays unchanged.",
            "Mở giao diện đầy đủ sẽ khởi động lại trình quản lý và dừng các tác vụ "
            "do trình quản lý này điều hành. "
            "Tùy chọn tự kết nối đã lưu vẫn được giữ nguyên.",
        )
    )
    open_button = choice.addButton(
        tr("Open UDB", "Mở UDB"), QMessageBox.ButtonRole.AcceptRole
    )
    keep_button = choice.addButton(
        tr("Keep running", "Tiếp tục chạy nền"), QMessageBox.ButtonRole.RejectRole
    )
    choice.setDefaultButton(keep_button)
    choice.setEscapeButton(keep_button)
    choice.exec()
    if choice.clickedButton() is not open_button:
        return False

    def stop_current():
        current = owner_command.headless_state(home)
        if not current or any(
            current.get(key) != state.get(key) for key in ("instance", "pid")
        ):
            raise owner_command.CommandError("The background session changed.")
        return owner_command.stop(home, owner_command.executable(home), wait=15)

    progress = _GuiHandoff(stop_current)
    progress.exec()
    report = progress.report
    progress.deleteLater()
    if (
        isinstance(report, dict)
        and report.get("manager_running") is False
        and lock.tryLock(1000)
    ):
        return True
    QMessageBox.warning(
        None,
        "UDB",
        tr(
            "UDB could not confirm that the background session released the window. "
            "Check its status, then try opening UDB again.",
            "UDB chưa xác nhận được phiên chạy nền đã dừng và nhường quyền điều khiển. "
            "Hãy kiểm tra trạng thái rồi thử mở UDB lại.",
        ),
    )
    return False


def run(home: Path, start_cloud=False, screenshot=None):
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.FreeConsole()
    app = make_app()
    from . import autostart
    from .bridge_style import language
    from .core import prepare_state
    from .desktop import read_gui_settings
    from .workspace_window import Workspace

    def present(settings):
        app.setProperty("motion", settings.get("motion", True))
        app.setProperty("udb_language", language(settings))
        apply_theme(app, settings.get("theme", "system"))

    fresh = autostart.fresh_profile(home)
    state = prepare_state(home)
    lock = QLockFile(str(state / "manager.lock"))
    lock.setStaleLockTime(30000)
    if not lock.tryLock(50):
        from .headless import manager_status

        if not screenshot and _show_existing(lock):
            return
        present(read_gui_settings(state))
        headless = manager_status(state)["mode"] == "headless"
        if headless and not screenshot:
            if not _handoff_to_gui(home, lock):
                return
        else:
            QMessageBox.information(
                None,
                "UDB",
                "UDB is open in the system tray. UDB đang mở ở khay hệ thống.",
            )
            return
    controller = DesktopController(home)
    present(controller.settings())
    controller.start_host()
    window = Workspace(controller)
    from .manager_quick import QuickControls

    window.quick_controls = QuickControls(window)
    if not screenshot:
        window.quick_controls.install_tray()
    window.show()
    if start_cloud:
        QTimer.singleShot(350, window.toggle_connection)
    elif not screenshot:
        from .setup_gui import startup_action

        try:
            action = startup_action(home)
        except Exception:
            action = "resume"
        if (
            fresh
            and action == "welcome"
            and getattr(sys, "frozen", False)
            and os.name == "nt"
        ):
            try:
                autostart.enable_new_gui(window.settings)
            except Exception:
                window.warn(
                    "Check Windows startup in Settings. Kiểm tra khởi động Windows trong Cài đặt."
                )
        if action == "reconnect":
            window.run_background(
                lambda: controller.start_cloud(
                    safe_settings=window.settings, reconnect=True
                )
            )
        elif action == "resume" or (action == "welcome" and fresh):
            QTimer.singleShot(0, window.cloud_pair)
    if screenshot:
        dest = Path(screenshot)

        def capture():
            if not window.grab().save(str(dest)):
                raise OSError("GUI screenshot failed")
            app.quit()

        QTimer.singleShot(7000 if start_cloud else 550, capture)
    try:
        return app.exec()
    finally:
        if not controller.closed.is_set():
            controller.close()
        lock.unlock()


def self_test(preview_dir=None):
    """Run the disposable Qt GUI self-test while preserving the public API."""
    from .manager_selftest import self_test as run_self_test

    return run_self_test(preview_dir)
