"""Everyday UDB workspace. Advanced project tools share the same local controller."""

from __future__ import annotations

import platform
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from . import autostart, computer_access, desktop_control, host_client, setup, setup_gui
from ._version import VERSION
from .activity import event_status
from .activity_gui import READ_ERRORS, LiveWindow, event_title
from .activity_presenter import ActivityFeed
from .bridge_style import (
    Button,
    Glyph,
    Picker,
    Switch,
    Vista,
    box,
    brand,
    card,
    entry,
    line,
    text,
    vector,
)
from .bridge_style import strings as tr
from .config import effective
from .connection import cloud_mcp_url, connection_options, remember_route
from .manager_widgets import StatusPill, Worker
from .onboarding import paired_cloud
from .ui_theme import apply_theme, normalize_preference


def _page():
    page = QWidget()
    page.setObjectName("Stage")
    layout = box(page, gap=18)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    layout.setContentsMargins(0, 0, 4, 4)
    return scroll, layout


def _choice(labels, selected, slot):
    choices = Picker()
    for value, title in labels:
        choices.addItem(title, value)
    choices.setCurrentIndex(max(0, choices.findData(selected)))
    choices.activated.connect(lambda i: slot(choices.itemData(i)))
    return choices


def _section(layout, title, rows):
    group, body = card(gap=16)
    body.addWidget(text(title, "Title"))
    for icon, label, detail, control in rows:
        body.addWidget(text("", "Ray"))
        body.addLayout(entry(icon, label, detail, control))
    layout.addWidget(group)


class Workspace(QMainWindow):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.agent = controller.agent
        self.settings = effective(self.agent.home)
        self.setWindowTitle("UDB · Universal Desktop Bridge")
        self.setWindowIcon(QIcon(vector("brand", size=40)))
        self.feed = ActivityFeed(self.agent.home)
        self.advanced = None
        self.quick_controls = None
        self.worker = None
        self._closing = False
        self._browser_handed_off = False
        self.diagnostics = None
        self.probe = None
        self.machine = platform.node() or tr("This PC", "Máy này")
        self.setMinimumSize(710, 490)
        screen = self.screen().availableGeometry()
        self.resize(min(1170, screen.width() - 24), min(790, screen.height() - 56))
        self.build()
        for i in range(5):
            QShortcut(
                QKeySequence(f"Ctrl+{i + 1}"),
                self,
                activated=lambda index=i: self.navigate(index),
            )
        QShortcut(QKeySequence("Ctrl+Shift+L"), self, activated=self.open_live)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1700)

    @property
    def busy(self):
        return self.worker is not None

    def build(self, index=0):
        self.navigation = [
            ("overview", tr("Overview", "Tổng quan")),
            ("live", "UDB Live"),
            ("devices", tr("Devices", "Thiết bị")),
            ("shield", tr("Permissions", "Quyền truy cập")),
            ("settings", tr("Settings", "Cài đặt")),
        ]
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        layout = box(central, horizontal=True, gap=0)
        self.rail = QFrame()
        self.rail.setObjectName("Rail")
        sidebar = box(self.rail, pad=15, gap=6)
        self.logo = brand()
        self.logo.setContentsMargins(8, 11, 0, 26)
        sidebar.addLayout(self.logo)
        self.group = text(tr("WORKSPACE", "KHÔNG GIAN"), "Kicker")
        self.group.setContentsMargins(12, 0, 0, 7)
        sidebar.addWidget(self.group)
        self.nav = []
        for i, (icon, title) in enumerate(self.navigation):
            if i == 4:
                sidebar.addStretch()
            nav = Button(title, icon, kind="Navigation")
            nav.setCheckable(True)
            nav.setAccessibleName(title)
            nav.setToolTip(f"{title}    Ctrl+{i + 1}")
            nav.clicked.connect(lambda _, pos=i: self.navigate(pos))
            sidebar.addWidget(nav)
            self.nav.append(nav)
        self.more = Button(
            tr("Advanced", "Nâng cao"),
            "advanced",
            lambda: self.open_advanced(0),
            "Navigation",
        )
        self.more.setAccessibleName(self.more.text())
        self.more.setToolTip(
            tr("Project tools and approvals", "Công cụ dự án và phê duyệt")
        )
        sidebar.addWidget(self.more)
        sidebar.addSpacing(12)
        sidebar.addWidget(text("", "Ray"))
        sidebar.addSpacing(10)
        self.machine_name = text(self.machine, "Strong")
        self.machine_name.setToolTip(self.machine)
        self.machine_name.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.side_status = text("", "Fine")
        self.side_info = QWidget()
        info = box(self.side_info, gap=2)
        info.addWidget(self.machine_name)
        info.addWidget(self.side_status)
        sidebar.addLayout(line(Glyph("pc", 20, tile=True), self.side_info))
        sidebar.addSpacing(5)
        layout.addWidget(self.rail)
        self.body = box(gap=18)
        layout.addLayout(self.body, 1)
        self.heading = text("", "Heading")
        self.quick = Button(
            tr("Quick controls", "Thao tác nhanh"), "bolt", self.show_quick
        )
        self.quick.setAccessibleName(self.quick.text())
        self.cut = Button(
            tr("Disconnect", "Ngắt kết nối"), "launch", self.toggle_connection
        )
        self.cut.setAccessibleName(self.cut.text())
        self.cut.setToolTip(self.cut.text())
        self.pause = Button("", "pause", self.toggle_pause, "Alert")
        self.body.addLayout(line(self.heading, None, self.quick, self.cut, self.pause))
        self.notice = text("", "Note", True)
        self.notice.hide()
        self.body.addWidget(self.notice)
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        self.stack.addWidget(self.overview())
        self.live = LiveWindow(self.agent.home, embedded=True)
        self.stack.addWidget(self.live)
        self.stack.addWidget(self.devices())
        self.stack.addWidget(self.permissions())
        self.stack.addWidget(self.preferences())
        self.fit()
        self.navigate(index)

    def overview(self):
        page, layout = _page()
        hero = Vista()
        outer = box(hero, horizontal=True, pad=30)
        left = box(gap=10)
        self.badge = StatusPill()
        left.addWidget(self.badge)
        self.hero_title = text("", "Display", True)
        self.hero_copy = text("", "Muted", True)
        left.addWidget(self.hero_title)
        left.addWidget(self.hero_copy)
        left.addSpacing(9)
        self.action = Button("", "link", self.primary, "Primary")
        left.addLayout(line(self.action, None))
        outer.addLayout(left, 53)
        outer.addStretch(47)
        layout.addWidget(hero)
        self.pair_cards = box(horizontal=True, gap=18)
        layout.addLayout(self.pair_cards)
        recent, items = card(gap=13)
        items.addLayout(
            line(
                text(tr("Recent activity", "Hoạt động gần đây"), "Title", True),
                None,
                Button(tr("Open Live", "Xem Live"), "out", self.open_live, "Link"),
            )
        )
        items.addWidget(text("", "Ray"))
        self.event_rows = []
        for _ in range(3):
            row = QWidget()
            bits = box(row, horizontal=True, gap=11)
            title = text("", "Strong", True)
            stamp = text("", "Fine")
            state = StatusPill()
            bits.addWidget(Glyph("live", 18, tile=True))
            names = box(gap=3)
            names.addWidget(title)
            names.addWidget(stamp)
            bits.addLayout(names, 1)
            bits.addWidget(state)
            items.addWidget(row)
            self.event_rows.append((row, title, stamp, state))
        self.no_events = QWidget()
        empty = box(self.no_events, gap=9, pad=12)
        empty.addStretch()
        empty.addWidget(Glyph("live", 27, tile=True), 0, Qt.AlignmentFlag.AlignCenter)
        self.empty_heading = text("", "Strong", True)
        self.empty_detail = text("", "Fine", True)
        for label in (self.empty_heading, self.empty_detail):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.addWidget(label)
        empty.addStretch()
        items.addWidget(self.no_events, 1)
        items.addStretch()
        self.pair_cards.addWidget(recent, 11)
        access, rows = card(gap=14)
        rows.addLayout(
            line(
                text(tr("Access", "Quyền"), "Title"),
                None,
                Button(
                    tr("Manage", "Quản lý"),
                    "settings",
                    lambda: self.navigate(3),
                    "Link",
                ),
            )
        )
        rows.addWidget(text("", "Ray"))
        self.glances = []
        for icon, title in (
            ("cursor", tr("Desktop input", "Chuột và phím")),
            ("shield", tr("Full access", "Toàn quyền")),
            ("globe", tr("Background", "Phiên nền")),
        ):
            status = text("", "Fine")
            self.glances.append(status)
            rows.addLayout(entry(icon, title, end=status))
        rows.addStretch()
        self.pair_cards.addWidget(access, 9)
        self.pending = Button("", "shield", lambda: self.open_advanced(1))
        self.pending.hide()
        layout.addWidget(self.pending)
        safety, notes = card(18)
        self.safety_hint = text("", "Fine", True)
        note = box(gap=3)
        note.addWidget(text(tr("Emergency pause", "Tạm dừng khẩn cấp"), "Strong"))
        note.addWidget(self.safety_hint)
        controls = box(horizontal=True, gap=14)
        controls.addWidget(Glyph("pause", 19, tile=True))
        controls.addLayout(note, 1)
        controls.addWidget(
            Button(
                tr("Quick controls", "Thao tác nhanh"), "bolt", self.show_quick, "Link"
            )
        )
        notes.addLayout(controls)
        layout.addWidget(safety)
        layout.addStretch()
        return page

    def devices(self):
        page, layout = _page()
        self.device_status = StatusPill()
        panel, body = card(gap=18)
        body.addLayout(
            entry(
                "pc",
                self.machine,
                tr("This computer", "Máy tính này"),
                self.device_status,
            )
        )
        self.device_id = text("", "Fine", True)
        self.device_id.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        body.addWidget(self.device_id)
        body.addWidget(text("", "Ray"))
        self.pairing_info = text("", "Muted", True)
        body.addWidget(self.pairing_info)
        self.verify = Button(
            tr("Check connection", "Kiểm tra"), "refresh", self.check_connection
        )
        self.device_connect = Button("", "link", self.toggle_connection, "Primary")
        self.setup_button = Button(tr("Setup", "Thiết lập"), "", self.cloud_pair)
        self.device_actions = line(
            self.device_connect, self.verify, self.setup_button, None
        )
        body.addLayout(self.device_actions)
        self.evidence = text("", "Fine", True)
        body.addWidget(self.evidence)
        layout.addWidget(panel)
        panel, body = card(gap=14)
        body.addWidget(
            text(tr("Your ChatGPT connection", "Kết nối ChatGPT"), "Title", True)
        )
        self.fleet_info = text("", "Muted", True)
        body.addWidget(self.fleet_info)
        self.copy = Button(
            tr("Copy MCP address", "Sao chép địa chỉ MCP"), "copy", self.copy_address
        )
        body.addLayout(
            line(
                self.copy,
                Button(tr("Open ChatGPT", "Mở ChatGPT"), "out", self.open_chatgpt),
                None,
            )
        )
        layout.addWidget(panel)
        layout.addStretch()
        return page

    def permissions(self):
        page, layout = _page()
        self.grant = Button("", "key", self.review_access)
        self.grant_detail = text("", "Muted", True)
        self.grant_state = StatusPill()
        panel, body = card(gap=16)
        body.addLayout(
            line(
                Glyph("shield", 21, tile=True),
                text(tr("Full computer access", "Toàn quyền máy tính"), "Title", True),
                None,
                self.grant_state,
            )
        )
        body.addWidget(self.grant_detail)
        body.addLayout(line(self.grant, None))
        layout.addWidget(panel)
        self.input_control = Button("", "cursor", self.toggle_pause)
        self.background = Button("", "globe", self.background_change)
        self.requests = Button("", "folder", lambda: self.open_advanced(1))
        _section(
            layout,
            tr("Local safeguards", "Bảo vệ trên máy"),
            [
                (
                    "cursor",
                    tr("Desktop input", "Chuột và bàn phím"),
                    tr(
                        "Pause mouse and keyboard actions. Background sessions are separate.",
                        "Tạm dừng chuột và phím. Phiên nền hoạt động độc lập.",
                    ),
                    self.input_control,
                ),
                (
                    "globe",
                    tr("Background sessions", "Phiên nền"),
                    tr(
                        "Manage private browser and workspace sessions on this PC.",
                        "Quản lý phiên trình duyệt và không gian riêng trên máy này.",
                    ),
                    self.background,
                ),
                (
                    "folder",
                    tr("Project approvals", "Phê duyệt dự án"),
                    tr(
                        "Inspect each proposed change before you decide.",
                        "Xem từng đề xuất thay đổi trước khi quyết định.",
                    ),
                    self.requests,
                ),
            ],
        )
        layout.addStretch()
        return page

    def preferences(self):
        page, layout = _page()
        prefs = self.controller.settings()
        self.appearance = _choice(
            [
                ("system", tr("System", "Hệ thống")),
                ("light", tr("Light", "Sáng")),
                ("dark", tr("Dark", "Tối")),
            ],
            normalize_preference(prefs.get("theme")),
            lambda value: self.preference("theme", value),
        )
        self.locale_picker = _choice(
            [("en", "English"), ("vi", "Tiếng Việt")],
            QApplication.instance().property("udb_language"),
            lambda value: self.preference("language", value),
        )
        self.locale_picker.setAccessibleName(tr("Language", "Ngôn ngữ"))
        self.appearance.setAccessibleName(tr("Theme", "Chủ đề"))
        self.motion = Switch(
            tr("Motion", "Chuyển động"),
            prefs.get("motion", True) is not False,
            lambda value: self.preference("motion", value),
        )
        _section(
            layout,
            tr("Appearance", "Giao diện"),
            [
                (
                    "sun",
                    tr("Theme", "Chủ đề"),
                    tr(
                        "Follow Windows or choose a style.",
                        "Theo Windows hoặc chọn giao diện.",
                    ),
                    self.appearance,
                ),
                (
                    "globe",
                    tr("Language", "Ngôn ngữ"),
                    tr("Use English or Vietnamese.", "Chọn tiếng Anh hoặc tiếng Việt."),
                    self.locale_picker,
                ),
                (
                    "live",
                    tr("Motion", "Chuyển động"),
                    tr(
                        "Short transitions when you use controls.",
                        "Hiệu ứng ngắn khi thao tác.",
                    ),
                    self.motion,
                ),
            ],
        )
        self.startup = Switch(
            tr("Open at sign-in", "Mở khi đăng nhập"), False, self.change_startup
        )
        self.reconnect = Switch(
            tr("Reconnect", "Tự kết nối"), False, self.change_reconnect
        )
        _section(
            layout,
            tr("On startup", "Khi khởi động"),
            [
                (
                    "launch",
                    tr("Open UDB at sign-in", "Mở UDB khi đăng nhập"),
                    tr(
                        "Show this window when you sign in to Windows.",
                        "Hiển thị cửa sổ khi bạn đăng nhập Windows.",
                    ),
                    self.startup,
                ),
                (
                    "refresh",
                    tr("Reconnect automatically", "Tự động kết nối"),
                    tr(
                        "Use the approved pairing when UDB opens. Permissions stay separate.",
                        "Dùng ghép nối đã duyệt khi mở UDB. Quyền máy được quản lý riêng.",
                    ),
                    self.reconnect,
                ),
            ],
        )
        self.startup_note = text("", "Fine", True)
        layout.addWidget(self.startup_note)
        layout.addLayout(
            line(
                text("Universal Desktop Bridge   ·   " + VERSION, "Fine", True),
                None,
                Button(
                    tr("Advanced tools", "Công cụ nâng cao"),
                    "out",
                    lambda: self.open_advanced(4),
                    "Link",
                ),
            )
        )
        layout.addStretch()
        return page

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "pair_cards"):
            self.fit()

    def fit(self):
        compact = self.width() < 980
        self.rail.setFixedWidth(86 if compact else 214)
        margin = 18 if compact else 30
        self.body.setContentsMargins(margin, 22, margin, 20)
        for i, item in enumerate(self.nav):
            item.setText("" if compact else "  " + self.navigation[i][1])
        self.more.setText("" if compact else "  " + tr("Advanced", "Nâng cao"))
        self.logo.itemAt(1).widget().setVisible(not compact)
        self.group.setVisible(not compact)
        self.side_info.setVisible(not compact)
        self.quick.setText("" if compact else tr("Quick controls", "Thao tác nhanh"))
        self.quick.setToolTip(tr("Quick controls", "Thao tác nhanh"))
        self.cut.setText("" if compact else tr("Disconnect", "Ngắt kết nối"))
        content_width = self.width() - self.rail.width() - 2 * margin
        self.pair_cards.setDirection(
            QBoxLayout.Direction.TopToBottom
            if content_width < 800
            else QBoxLayout.Direction.LeftToRight
        )
        self.device_actions.setDirection(
            QBoxLayout.Direction.TopToBottom
            if content_width < 650
            else QBoxLayout.Direction.LeftToRight
        )

    def navigate(self, index):
        self.stack.setCurrentIndex(index)
        self.heading.setText(self.navigation[index][1])
        for i, item in enumerate(self.nav):
            item.setChecked(i == index)
            item.refresh_theme()
        if index == 4:
            self.startup_state()
        self.refresh()

    def preference(self, key, value):
        prefs = self.controller.settings()
        app = QApplication.instance()
        previous = {
            "theme": normalize_preference(prefs.get("theme")),
            "language": prefs.get("language", app.property("udb_language")),
            "motion": prefs.get("motion", app.property("motion")),
        }[key]
        prefs.setdefault("motion", True)
        prefs[key] = value
        try:
            self.controller.save_settings(prefs)
        except Exception:
            if key == "motion":
                self.motion.setChecked(previous is not False)
            else:
                picker = self.appearance if key == "theme" else self.locale_picker
                picker.setCurrentIndex(picker.findData(previous))
            self.warn()
            return
        self.notice.hide()
        if key == "theme":
            apply_theme(app, value)
            self._update_window_chrome()
        elif key == "language":
            app.setProperty("udb_language", value)
            QTimer.singleShot(0, self.translate)
        else:
            app.setProperty("motion", value)

    def translate(self):
        if self._closing:
            return
        self.diagnostics = None
        self.build(self.stack.currentIndex())
        if self.quick_controls:
            self.quick_controls.translate()
            self.quick_controls.sync()

    def startup_state(self):
        try:
            data = autostart.status(self.settings)
            owned = data.get("matches_current")
            self.startup.setChecked(bool(owned and data.get("gui_enabled")))
            self.startup.setEnabled(
                bool(data["supported"] and (not data["enabled"] or owned))
            )
            note = (
                tr(
                    "UDB currently starts in the background. Turn this on to open the full window. Automatic connection follows the preference below.",
                    "UDB đang khởi động ở chế độ nền. Bật mục này để mở cửa sổ đầy đủ. Tự kết nối được điều khiển bởi tùy chọn bên dưới.",
                )
                if owned and not data.get("gui_enabled")
                else ""
                if self.startup.isEnabled()
                else tr(
                    "Windows startup is unavailable or managed by an existing entry.",
                    "Khởi động cùng Windows không khả dụng hoặc đã được cấu hình riêng.",
                )
            )
        except Exception:
            self.startup.setEnabled(False)
            note = tr(
                "Could not check Windows startup. Check your sign-in settings.",
                "Chưa kiểm tra được cài đặt đăng nhập Windows.",
            )
        self.startup_note.setText(note)
        self.startup_note.setVisible(bool(note))

    def change_startup(self, value):
        try:
            autostart.set_gui_startup(self.settings, value, replace_owned=value)
        except Exception:
            self.warn()
        self.startup_state()

    def change_reconnect(self, value):
        try:
            if not self.pairing:
                raise ValueError
            remember_route(
                self.agent.home, self.pairing, self.options["fleet"], reconnect=value
            )
        except Exception:
            self.warn()
        self.refresh()

    def warn(self, message=""):
        self.notice.setText(
            message
            or tr(
                "Could not save the change. Check this Windows account and try again.",
                "Chưa lưu được. Kiểm tra tài khoản Windows rồi thử lại.",
            )
        )
        self.notice.show()

    def refresh(self):
        if self._closing:
            return
        try:
            self.pairing = paired_cloud(self.agent.home)
            self.options = connection_options(self.agent.home, self.pairing)
            invalid = False
        except Exception:
            self.pairing, self.options, invalid = None, {}, True
        try:
            self.paused = desktop_control.paused(self.agent)
        except Exception:
            self.paused = None
        try:
            self.host = host_client.status(self.agent)
        except Exception:
            self.host = {}
        try:
            grant = computer_access.summary(self.agent)
        except Exception:
            grant = {}
        try:
            count = len(self.agent.pending_local())
        except Exception:
            count = None
        active = self.controller.alive("cloud")
        if getattr(self, "active", False) != active:
            self.diagnostics = None
        self.active = active
        child = self.controller.children.get("cloud")
        refused = child is not None and child.poll() == 2
        self._connection(invalid, refused)
        self._access(grant, count)
        if self.stack.currentIndex() == 0:
            self._recent()
        if self.quick_controls:
            self.quick_controls.sync()

    def _connection(self, invalid, refused):
        paired = bool(self.pairing)
        agent = tr("Agent running", "Agent đang chạy")
        status = (
            agent
            if self.active
            else tr("Agent stopped", "Agent đã dừng")
            if paired
            else tr("Unpaired", "Chưa ghép nối")
        )
        if invalid or refused:
            status = tr("Check setup", "Kiểm tra thiết lập")
        self.side_status.setText(status)
        self.badge.set_status(status, "paused" if refused or invalid else "neutral")
        self.device_status.set_status(tr("Paired", "Đã ghép nối") if paired else status)
        if self.active:
            title = tr("Your bridge is running", "Cầu nối đang chạy")
            detail = tr(
                "Check the connection to verify this PC with ChatGPT.",
                "Kiểm tra kết nối để xác minh máy này với ChatGPT.",
            )
            action = tr("Check connection", "Kiểm tra kết nối")
        elif invalid or refused:
            title = tr("Connection needs attention", "Cần kiểm tra kết nối")
            detail = tr(
                "Review this pairing and check for another running agent.",
                "Kiểm tra ghép nối và phiên Agent khác đang chạy.",
            )
            action = tr("Review setup", "Xem thiết lập")
        elif paired:
            title = tr("Reconnect this PC", "Kết nối lại máy này")
            detail = tr(
                "Your pairing is saved. Reconnect without changing permissions.",
                "Ghép nối đã lưu. Kết nối lại và giữ nguyên các quyền.",
            )
            action = tr("Reconnect", "Kết nối lại")
        else:
            title = tr("Connect to ChatGPT", "Kết nối ChatGPT")
            detail = tr(
                "Pair this PC, then choose what ChatGPT can do. You stay in control.",
                "Ghép nối máy này rồi chọn những gì ChatGPT được phép làm.",
            )
            action = tr("Set up connection", "Thiết lập kết nối")
        self.hero_title.setText(title)
        self.hero_copy.setText(detail)
        self.action.setText(action)
        self.action.setEnabled(not self.busy)
        self.review_needed = invalid or refused
        self.device_id.setVisible(paired)
        self.device_id.setText(("ID    " + self.pairing[1]) if paired else "")
        self.pairing_info.setText(status + "  ·  " + detail)
        self.device_connect.setText(
            tr("Disconnect", "Ngắt kết nối")
            if self.active
            else tr("Reconnect", "Kết nối lại")
            if paired
            else tr("Pair device", "Ghép thiết bị")
        )
        self.device_connect.setEnabled(not self.busy)
        self.cut.setVisible(self.active)
        self.cut.setEnabled(not self.busy)
        self.verify.setVisible(paired)
        self.verify.setEnabled(not self.busy and not self.probe)
        self.setup_button.setVisible(paired)
        self.setup_button.setEnabled(not self.busy)
        self.reconnect.setChecked(self.options.get("reconnect") is True)
        self.reconnect.setEnabled(bool(self.options) and not self.busy)
        self.copy.setVisible(paired)
        if self.options.get("fleet"):
            detail = tr(
                "All approved devices share one account address. In ChatGPT, ask UDB to list your devices and choose the PC to use.",
                "Các máy đã duyệt dùng chung địa chỉ tài khoản. Trong ChatGPT, yêu cầu UDB liệt kê thiết bị rồi chọn máy.",
            )
        elif paired:
            detail = tr(
                "This pairing has a device address. Run Setup to check whether your account supports multiple PCs.",
                "Máy đang dùng địa chỉ riêng. Chọn Thiết lập để kiểm tra hỗ trợ nhiều máy.",
            )
        else:
            detail = tr(
                "Run setup on each PC. Approve each device in your browser and reuse the same account connection when available.",
                "Thiết lập từng máy. Duyệt từng thiết bị trong trình duyệt và dùng lại kết nối tài khoản khi có thể.",
            )
        self.fleet_info.setText(detail)
        if self.diagnostics and (
            self.diagnostics[0] != self.pairing
            or time.monotonic() - self.checked_at > 60
        ):
            self.diagnostics = None
        self.evidence.setText(
            self.diagnostics[1]
            if self.diagnostics
            else tr(
                "MCP activity has not been verified here.",
                "Chưa xác minh hoạt động MCP tại đây.",
            )
        )

    def _access(self, grant, count):
        pause = tr("Pause desktop", "Tạm dừng")
        resume = tr("Resume desktop", "Tiếp tục")
        label = resume if self.paused is True else pause
        if self.pause.text() != label:
            self.pause.setText(label)
            self.pause.glyph = "play" if self.paused is True else "pause"
            self.pause.refresh_theme()
        self.input_control.setText(label)
        shortcut = desktop_control.HOTKEY.replace("+", " + ")
        self.safety_hint.setText(
            tr(
                f"Press {shortcut} to stop mouse and keyboard actions.",
                f"Nhấn {shortcut} để dừng chuột và bàn phím.",
            )
            if self.host.get("emergency_hotkey_available")
            else tr(
                "Use the button at the top of any page. The Windows shortcut is unavailable.",
                "Dùng nút ở đầu mỗi trang. Phím tắt Windows chưa sẵn sàng.",
            )
        )
        self.pause.setToolTip(
            tr(
                "Pause desktop input only. Background sessions stay separate.",
                "Chỉ tạm dừng chuột và phím. Phiên nền vẫn hoạt động riêng.",
            )
        )
        enabled = grant.get("enabled")
        unknown = tr("Unknown", "Chưa rõ")
        on, off = tr("On", "Bật"), tr("Off", "Tắt")
        self.glances[0].setText(
            unknown
            if self.paused is None
            else tr("Paused", "Đã dừng")
            if self.paused
            else tr("Not paused", "Chưa dừng")
        )
        self.glances[1].setText(unknown if enabled is None else on if enabled else off)
        self.glances[2].setText(
            unknown
            if "enabled" not in self.host
            else on
            if self.host["enabled"]
            else off
        )
        self.grant.setText(
            tr("Revoke access", "Thu hồi quyền")
            if enabled
            else tr("Review access", "Xem quyền")
        )
        self.grant.setEnabled(enabled is not None)
        self.grant_state.set_status(
            self.glances[1].text(), "paused" if enabled else "neutral"
        )
        if enabled:
            expires = time.strftime("%H:%M", time.localtime(grant["expires_at"]))
            detail = tr(
                f"Active until {expires}. Files, commands, screenshots and desktop input are available within your Windows account.",
                f"Đến {expires}. Cho phép dùng tệp, lệnh, ảnh chụp và chuột, phím trong tài khoản Windows.",
            )
        elif enabled is False:
            detail = tr(
                "Full access allows file changes, commands outside the sandbox, screenshots and input. Pairing alone grants none of these.",
                "Toàn quyền cho phép sửa tệp, chạy lệnh ngoài Sandbox, chụp màn hình và điều khiển. Ghép nối không cấp các quyền này.",
            )
        else:
            detail = tr(
                "Unable to check access. Check your Windows profile.",
                "Không thể kiểm tra quyền. Kiểm tra hồ sơ Windows.",
            )
        self.grant_detail.setText(detail)
        self.background.setText(
            tr("Turn off", "Tắt")
            if self.host.get("enabled")
            else tr("Manage", "Quản lý")
        )
        self.requests.setText(
            tr("Review", "Xem xét") + (f" ({count})" if count is not None else "")
        )
        self.pending.setVisible(bool(count) or count is None)
        self.pending.setText(
            tr(
                f"Review pending requests ({count})",
                f"Duyệt yêu cầu đang chờ ({count})",
            )
            if count is not None
            else tr("Check local approvals", "Kiểm tra phê duyệt")
        )

    def _recent(self):
        try:
            events = self.feed.poll()
            error = False
        except READ_ERRORS:
            events, error = [], True
        self.empty_heading.setText(
            tr("Activity unavailable", "Không đọc được nhật ký")
            if error
            else tr("No activity yet", "Chưa có hoạt động")
        )
        self.empty_detail.setText(
            tr("UDB will try again shortly.", "UDB sẽ sớm thử lại.")
            if error
            else tr(
                "Tool calls on this PC will appear here.",
                "Lời gọi trên máy này sẽ xuất hiện ở đây.",
            )
        )
        self.no_events.setVisible(not events)
        for i, (row, name, stamp, chip) in enumerate(self.event_rows):
            row.setVisible(i < len(events))
            if i < len(events):
                event = events[i]
                name.setText(event_title(event))
                stamp.setText(
                    time.strftime("%H:%M:%S", time.localtime(event["at"]))
                    if event["at"]
                    else "—"
                )
                state = event_status(event)
                chip.set_status(
                    state, {"PASS": "ready", "ERROR": "paused"}.get(state, "neutral")
                )

    def primary(self):
        if self.active:
            self.navigate(2)
            self.check_connection()
        elif self.review_needed:
            self.cloud_pair()
        else:
            self.toggle_connection()

    def check_connection(self):
        if not self.pairing or self.probe:
            return
        pair = self.pairing
        self.checked_at = time.monotonic()
        self.diagnostics = (pair, tr("Checking connection…", "Đang kiểm tra kết nối…"))

        def finish(report):
            self.probe = None
            if self._closing or not self.diagnostics or self.diagnostics[0] != pair:
                return
            if report.get("failure") == "credential_denied":
                detail = tr(
                    "Access was refused. Check this device with the account owner.",
                    "Bị từ chối truy cập. Kiểm tra thiết bị với chủ tài khoản.",
                )
            elif not report.get("credential_valid") or report.get("failure"):
                detail = tr(
                    "Could not verify this pairing. Check the network and open Setup.",
                    "Chưa xác minh ghép nối. Kiểm tra mạng và mở Thiết lập.",
                )
            elif not report.get("cloud_agent_online"):
                detail = tr(
                    "Agent offline. Reconnect this PC.",
                    "Agent ngoại tuyến. Kết nối lại máy này.",
                )
            elif report.get("account_fleet") and not report.get("fleet_linked"):
                detail = tr(
                    "Account link pending. Open Setup to continue.",
                    "Chờ liên kết tài khoản. Mở Thiết lập để tiếp tục.",
                )
            elif report.get("authenticated_mcp_verified"):
                detail = tr(
                    "Agent online · Recent authenticated MCP call verified",
                    "Agent trực tuyến · Đã xác minh lời gọi MCP gần đây",
                )
            else:
                detail = tr(
                    "Agent online. Ask ChatGPT to run bridge_status to verify MCP.",
                    "Agent trực tuyến. Yêu cầu ChatGPT chạy bridge_status để xác minh MCP.",
                )
            self.diagnostics = (pair, time.strftime("%H:%M") + "   " + detail)
            self.refresh()

        self.probe = Worker(lambda: setup.inspect(self.settings))
        self.probe.signals.done.connect(finish, Qt.ConnectionType.QueuedConnection)
        self.probe.signals.error.connect(
            lambda _: finish({}), Qt.ConnectionType.QueuedConnection
        )
        QThreadPool.globalInstance().start(self.probe)
        self.refresh()

    def run_background(self, job):
        if self.busy:
            return
        self.notice.hide()
        self.worker = Worker(job)

        def finish(failed):
            self.worker = None
            if failed:
                self.warn(
                    tr(
                        "Action failed. Check the device pairing and Windows permissions.",
                        "Thao tác thất bại. Kiểm tra ghép nối và quyền Windows.",
                    )
                )
            self.refresh()

        self.worker.signals.done.connect(
            lambda _: finish(False), Qt.ConnectionType.QueuedConnection
        )
        self.worker.signals.error.connect(
            lambda _: finish(True), Qt.ConnectionType.QueuedConnection
        )
        QThreadPool.globalInstance().start(self.worker)
        self.refresh()

    def toggle_connection(self):
        if self.busy:
            return
        self.diagnostics = None
        if self.controller.alive("cloud"):
            self.run_background(lambda: setup_gui.disconnect(self.controller))
        elif not self.pairing:
            self.cloud_pair()
        elif (
            QMessageBox.question(
                self,
                "UDB",
                tr(
                    "Connect this PC to Cloud Agent for this session? Existing Windows permissions still apply.",
                    "Kết nối máy này với Cloud Agent cho phiên này? Giữ nguyên quyền Windows hiện có.",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.run_background(
                lambda: self.controller.start_cloud(safe_settings=self.settings)
            )

    def toggle_pause(self):
        self.pause_desktop_local(self.paused is not True)

    def pause_desktop_local(self, value):
        try:
            desktop_control.pause_local(self.agent, value)
        except Exception:
            self.warn(
                tr(
                    "Could not change desktop pause. Disconnect the agent to stop remote requests.",
                    "Không đổi được trạng thái tạm dừng. Ngắt Agent để dừng yêu cầu từ xa.",
                )
            )
        self.refresh()

    def background_change(self):
        if self.host.get("enabled"):
            self.stop_host_local()
        else:
            self.open_advanced(5)

    def stop_host_local(self):
        try:
            host_client.atomic_json(
                self.agent.state / "host-settings.json", {"enabled": False}
            )
            self.refresh()
            if self.host.get("sessions"):
                self.run_background(lambda: host_client.command(self.agent, "stop_all"))
        except Exception:
            self.warn()

    def browser_presentation_local(self, visible):
        self.run_background(
            lambda: host_client.command(
                self.agent, "browser_presentation", visible=visible
            )
        )

    def copy_address(self):
        try:
            QApplication.clipboard().setText(cloud_mcp_url(self.agent.home))
            self.copy.setText(tr("Copied", "Đã sao chép"))
            QTimer.singleShot(
                1400,
                self,
                lambda: self.copy.setText(
                    tr("Copy MCP address", "Sao chép địa chỉ MCP")
                ),
            )
        except Exception:
            self.warn()

    def open_chatgpt(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from .onboarding import CHATGPT_URL

        if not QDesktopServices.openUrl(QUrl(CHATGPT_URL)):
            self.warn(
                tr("Check your default web browser.", "Kiểm tra trình duyệt mặc định.")
            )

    def cloud_pair(self):
        if self.busy:
            return
        self.notice.hide()
        dialog = setup_gui.SetupDialog(self.agent, self.controller, self)
        dialog.exec()
        locale = "vi" if dialog.language.currentIndex() else "en"
        if QApplication.instance().property("udb_language") != locale:
            self.preference("language", locale)
        dialog.deleteLater()
        self.diagnostics = None
        self.startup_state()
        self.refresh()

    def review_access(self):
        try:
            setup_gui.permissions(
                self.agent,
                self,
                QApplication.instance().property("udb_language") == "vi",
            )
        except Exception:
            self.warn()
        self.refresh()

    def open_advanced(self, page):
        if self.advanced is None:
            from .manager import MainWindow

            self.advanced = MainWindow(self.agent.home, self.controller)
            self.advanced.workspace = self
        self.advanced.timer.start(1500)
        self.advanced.refresh()
        self.advanced.navigate(page)
        self.advanced.showNormal()
        self.advanced.raise_()
        self.advanced.activateWindow()

    def show_quick(self):
        from .manager_quick import QuickControls

        if not self.quick_controls:
            self.quick_controls = QuickControls(self)
        self.quick_controls.show_panel()

    def show_manager(self, page=0):
        self.navigate(page)
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self.quick_controls:
            self.quick_controls.hide()

    def configure(self):
        self.show_manager(4)

    def open_live(self):
        self.show_manager(1)

    def sync_quick(self, q):
        q.connection.set_status(self.side_status.text())
        q.connect_button.setText(self.device_connect.text())
        q.connect_button.setEnabled(not self.busy)
        q.settings_button.setEnabled(not self.busy)
        q.setup_button.setEnabled(not self.busy)
        q.control_state.set_status(
            self.glances[0].text(), "paused" if self.paused else "neutral"
        )
        q.control_hint.setText(self.pause.toolTip())
        q.pause_button.setEnabled(self.paused is not True)
        q.resume_button.setEnabled(self.paused is True)
        sessions = self.host.get("sessions", [])
        self._browser_handed_off = any(
            s.get("presentation") == "visible" for s in sessions
        )
        q.handoff_button.setText(
            tr("Return to AI", "Trả về AI")
            if self._browser_handed_off
            else tr("Browser sign-in", "Đăng nhập")
        )
        q.handoff_button.setEnabled(
            bool(
                not self.busy
                and self.host.get("enabled")
                and self.host.get("worker_ready")
                and self.host.get("resources", {}).get("admission_ready")
                and not any(s.get("closing") for s in sessions)
            )
        )
        q.stop_button.setEnabled(bool(self.host.get("enabled") or sessions))

    def _update_window_chrome(self):
        from .manager import MainWindow

        MainWindow._update_window_chrome(self)

    def showEvent(self, event):
        super().showEvent(event)
        self._update_window_chrome()
        self.timer.start(1700)
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        if not self._closing:
            if self.quick_controls and self.quick_controls.tray:
                self.timer.start(3500)
            else:
                self.timer.stop()

    def closeEvent(self, event):
        if getattr(self, "_keep_in_tray", False) and not getattr(
            self, "_quit_requested", False
        ):
            self.hide()
            event.ignore()
            return
        if self.busy or (self.advanced and self.advanced.busy):
            event.ignore()
            return
        self._closing = True
        self.timer.stop()
        if self.advanced:
            self.advanced.timer.stop()
            self.advanced.hide()
        try:
            self.controller.close()
        except Exception:
            self._closing = False
            self.timer.start(1700)
            self.warn(
                tr(
                    "Close running sessions before quitting.",
                    "Đóng phiên đang chạy trước khi thoát.",
                )
            )
            event.ignore()
            return
        if self.quick_controls:
            self.quick_controls.hide()
        event.accept()
