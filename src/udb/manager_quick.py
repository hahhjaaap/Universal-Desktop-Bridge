"""Compact local controls and a discoverable tray entry; no new permissions."""

import html
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHeaderView,
    QLayout,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QTreeWidget,
    QTreeWidgetItem,
)
from shiboken6 import isValid

from .activity import event_status
from .activity_gui import event_hint, event_title
from .activity_presenter import ActivityFeed, summary
from .bridge_style import Button, box, brand, card, text, vector
from .bridge_style import strings as tr_text
from .manager_widgets import StatusPill, Worker
from .ui_theme import current_theme
from .workspace_components import actions


class QuickControls(QDialog):
    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Window)
        self.owner = owner
        self.tray = None
        self._tray_menu = None
        self.worker = None
        self.feed = ActivityFeed(owner.agent.home)
        self.events = []
        self.setWindowIcon(QIcon(vector("brand", size=40)))
        available = self.screen().availableGeometry()
        self.setMinimumSize(
            min(410, available.width() - 24), min(370, available.height() - 48)
        )
        layout = box(self, pad=12, gap=8)
        self.connection = StatusPill()
        self.control_state = StatusPill()
        header = brand()
        header.addWidget(self.control_state)
        layout.addLayout(header)

        # These four controls and Open UDB never scroll away. Status details,
        # setup and activity can use natural height within the scroll body.
        panel, controls = card(10, 8)
        self.pause_button = Button(
            "", "pause", lambda: owner.pause_desktop_local(True), "Alert"
        )
        self.resume_button = Button(
            "", "play", lambda: owner.pause_desktop_local(False)
        )
        controls.addWidget(actions(self.pause_button, self.resume_button))
        self.handoff_button = Button("", "globe", self.handoff)
        self.stop_button = Button("", "stop", owner.stop_host_local)
        controls.addWidget(actions(self.handoff_button, self.stop_button))
        layout.addWidget(panel)

        self.activity_scroll = QScrollArea()
        self.activity_scroll.setWidgetResizable(True)
        self.activity_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.activity_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.activity_scroll.setMinimumHeight(38)
        activity_body, activity_box = card(14, 10)
        activity_box.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.caption = text("", "Title", True)
        activity_box.addWidget(actions(self.caption, None, self.connection))
        self.control_hint = text("", "Fine", True)
        activity_box.addWidget(self.control_hint)
        self.connect_button = Button("", "link", owner.toggle_connection)
        self.settings_button = Button("", "settings", owner.configure)
        self.live = Button("UDB Live", "live", owner.open_live)
        activity_box.addWidget(
            actions(self.connect_button, self.live, None, self.settings_button)
        )
        activity_box.addWidget(text("", "Ray"))
        self.activity_title = text("", "Strong", True)
        self.activity_detail = text("", "Muted", True)
        activity_box.addWidget(self.activity_title)
        activity_box.addWidget(self.activity_detail)
        self.history = QTreeWidget()
        self.history.setRootIsDecorated(False)
        self.history.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.history.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.history.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.history.setMinimumHeight(100)
        self.history.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        activity_box.addWidget(self.history, 1)
        self.activity_note = text("", "Fine", True)
        activity_box.addWidget(self.activity_note)
        self.visibility_hint = text("", "Fine", True)
        activity_box.addWidget(self.visibility_hint)
        self.activity_scroll.setWidget(activity_body)
        layout.addWidget(self.activity_scroll, 1)
        self.setup_button = Button("", "link", owner.cloud_pair, "Link")
        self.expand_button = Button("", "out", lambda: self.show_manager(0), "Primary")
        layout.addWidget(actions(self.setup_button, None, self.expand_button))
        self.translate()
        self.sync()
        available = self.screen().availableGeometry()
        self.resize(min(466, available.width() - 24), min(600, available.height() - 48))

    def translate(self):
        self.setWindowTitle(tr_text("UDB · Quick controls", "UDB · Điều khiển nhanh"))
        self.caption.setText(tr_text("Connection", "Kết nối"))
        self.settings_button.setToolTip(tr_text("Settings", "Cài đặt"))
        self.settings_button.setAccessibleName(self.settings_button.toolTip())
        self.pause_button.setText(tr_text("Pause desktop", "Tạm dừng"))
        self.resume_button.setText(tr_text("Resume", "Tiếp tục"))
        self.stop_button.setText(tr_text("Stop sessions", "Tắt phiên"))
        self.stop_button.setAccessibleName(
            tr_text("Stop background sessions", "Tắt các phiên nền")
        )
        self.stop_button.setToolTip(self.stop_button.accessibleName())
        self.setup_button.setText(tr_text("ChatGPT setup", "Thiết lập ChatGPT"))
        self.expand_button.setText(tr_text("Open UDB", "Mở UDB"))
        self.history.setHeaderLabels(
            tr_text(["Recent activity", "Result"], ["Gần đây", "Kết quả"])
        )
        self.visibility_hint.setText(
            tr_text(
                "Close to return to the system tray.", "Đóng để thu về khay hệ thống."
            )
            if self.tray
            else tr_text("Close to return to UDB.", "Đóng để trở lại UDB.")
        )
        self.note = tr_text(
            "Tool calls on this PC. Jobs may continue in the background.",
            "Lời gọi trên máy này. Tác vụ có thể tiếp tục chạy nền.",
        )
        self.activity_note.setText(self.note)
        self._history_signature = None
        if self.tray:
            self.tray_menu()
        self.render_activity()

    def tray_menu(self):
        menu = QMenu(self)
        menu.addAction(tr_text("Quick controls", "Điều khiển nhanh"), self.show_panel)
        menu.addAction(tr_text("Open UDB", "Mở UDB"), lambda: self.show_manager(0))
        menu.addSeparator()
        menu.addAction(
            tr_text("Pause desktop", "Tạm dừng Windows"),
            lambda: self.owner.pause_desktop_local(True),
        )
        menu.addAction(
            tr_text("Stop background sessions", "Đóng phiên nền"),
            self.owner.stop_host_local,
        )
        menu.addSeparator()
        menu.addAction(tr_text("Quit UDB", "Thoát UDB"), self.request_quit)
        self.tray.setContextMenu(menu)
        old, self._tray_menu = self._tray_menu, menu
        if old:
            old.deleteLater()

    def install_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.translate()
        self.tray.activated.connect(self.activated)
        self.tray.show()
        self.owner._keep_in_tray = True
        QApplication.instance().setQuitOnLastWindowClosed(False)
        self.sync()
        return True

    def activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_panel()

    def show_panel(self):
        self.sync()
        available = self.screen().availableGeometry()
        self.resize(
            min(self.width(), available.width() - 24),
            min(self.height(), available.height() - 48),
        )
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.poll_activity()

    def show_manager(self, page):
        if hasattr(self.owner, "show_manager"):
            self.owner.show_manager(page)
            return
        self.owner.navigate(page)
        self.owner.showNormal()
        self.owner.raise_()
        self.owner.activateWindow()
        self.hide()

    def handoff(self):
        self.owner.browser_presentation_local(not self.owner._browser_handed_off)

    def sync(self, status_error=False):
        self.owner.sync_quick(self)
        if self.tray:
            self.tray.setToolTip(
                "UDB · " + self.control_state.text().removeprefix("●  ")
            )
        self.render_activity()
        if self.isVisible():
            self.poll_activity()

    def poll_activity(self):
        if self.worker is not None or self.owner._closing or not isValid(self):
            return
        worker = Worker(self.feed.poll)
        self.worker = worker

        def done(events):
            self.worker = None
            if not isValid(self) or not isValid(self.owner) or self.owner._closing:
                return
            self._activity_unavailable = False
            self.events = events
            self.activity_note.setText(self.note)
            self.render_activity()

        def failed(_message):
            self.worker = None
            if not isValid(self) or not isValid(self.owner) or self.owner._closing:
                return
            self._activity_unavailable = True
            self.activity_note.setText(
                tr_text(
                    "Retrying activity log. Controls are available.",
                    "Đang thử đọc lại nhật ký. Các nút điều khiển vẫn dùng được.",
                )
            )
            self.render_activity()

        try:
            worker.start(done, failed)
        except Exception:
            failed("")

    def render_activity(self):
        title, detail, tone = summary(self.events)
        if getattr(self, "_activity_unavailable", False):
            title, detail = (
                "Nhật ký chưa cập nhật",
                "Chưa xác nhận được hoạt động mới nhất.",
            )
            tone = "paused"
        if QApplication.instance().property("udb_language") == "en":
            if getattr(self, "_activity_unavailable", False):
                title, detail = (
                    "Activity unavailable",
                    "Unable to verify recent actions.",
                )
            elif self.events:
                recent = next(
                    (e for e in self.events if e.get("kind") == "call"), self.events[0]
                )
                title = {
                    "CALLING": "Waiting for a result",
                    "ERROR": "Check the last call",
                    "PASS": "Result returned",
                    "RUNNING": "Background job started",
                }.get(event_status(recent), "Last activity")
                detail = event_title(recent)
            else:
                title, detail = "No activity yet", "Tool calls will appear here."
        self.activity_title.setText(title)
        theme = current_theme()
        self.activity_title.setStyleSheet(
            "color:" + (theme.warning if tone == "paused" else theme.text)
        )
        self.activity_detail.setText(detail)
        signature = tuple((x["seq"], x.get("status")) for x in self.events)
        if signature == getattr(self, "_history_signature", None):
            return
        self._history_signature = signature
        self.history.clear()
        self.history.setVisible(bool(self.events))
        for event in self.events[:8]:
            item = QTreeWidgetItem([event_title(event), event_status(event)])
            item.setToolTip(1, event_hint(event))
            item.setToolTip(
                0,
                "<qt>"
                + html.escape(
                    time.strftime("%H:%M:%S", time.localtime(event["at"]))
                    + " · "
                    + event_title(event)
                )
                + "</qt>",
            )
            self.history.addTopLevelItem(item)

    def refresh_theme(self):
        # The activity signature may be unchanged, but colors are not.
        self._history_signature = None
        self.render_activity()

    def request_quit(self):
        self.owner._quit_requested = True
        if not self.owner.close():
            self.owner._quit_requested = False
            self.show_panel()
            self.visibility_hint.setText(
                tr_text(
                    "Wait for the current action to finish and try again.",
                    "Chưa thể thoát. Chờ thao tác hoàn tất rồi thử lại.",
                )
            )
            return False
        if self.tray:
            self.tray.hide()
        self.hide()
        QApplication.instance().quit()
        return True

    def reject(self):
        self.close()

    def closeEvent(self, event):
        if self.tray and not self.owner._closing:
            self.hide()
            event.ignore()
        else:
            if not self.owner._closing:
                self.owner.showNormal()
            event.accept()
