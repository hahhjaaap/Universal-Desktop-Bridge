"""Read-only Qt view of the tool activity recorded by the Windows agent."""

import os
import sqlite3
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from .activity import event_status
from .activity_presenter import (
    ACTION_LABELS,
    TOOL_LABELS,
    ActivityFeed,
    describe,
    event_state,
)
from .bridge_style import Button, Glyph, box, card, language, line, text, vector
from .bridge_style import strings as tr_text
from .core import PolicyError
from .ui_theme import current_theme
from .workspace_components import page

COLUMNS = ["Lúc", "Công cụ", "Trạng thái", "Thời gian", "Mã gọi"]
READ_ERRORS = (OSError, ValueError, PolicyError, sqlite3.Error)


def configure_timeline(tree):
    tree.setHeaderLabels(COLUMNS)
    tree.setAccessibleName("Nhật ký trực tiếp UDB Live")
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    for column, width in enumerate((90, 270, 110, 105)):
        tree.setColumnWidth(column, width)


def event_title(event):
    if QApplication.instance().property("udb_language") != "en":
        return describe(event)
    # Display only labels backed by the approved metadata vocabulary.
    tool = event.get("tool")
    if not isinstance(tool, str) or tool not in TOOL_LABELS:
        return "Other UDB tool"
    labels = {
        "computer_desktop": "Desktop control",
        "host_browser": "Private browser",
        "computer_process": "Processes",
        "computer_files": "Files",
        "computer_status": "Access check",
        "read_file": "Read project file",
        "propose_file_write": "Propose file change",
        "open_chatgpt": "Open ChatGPT",
        "host_screenshot": "Browser snapshot",
    }
    name = labels.get(
        tool,
        tool
        if tool in {"bridge_status", "list_projects"}
        else tool.replace("_", " ").capitalize(),
    )
    details = event.get("details")
    action = details.get("action") if isinstance(details, dict) else None
    return name + (
        " · " + action.replace("_", " ")
        if isinstance(action, str) and action in ACTION_LABELS
        else ""
    )


def event_hint(event):
    return tr_text(
        {
            "CALLING": "Waiting for a result",
            "PASS": "Result returned",
            "ERROR": "Needs review",
            "RUNNING": "Background job started",
        }.get(event_status(event), "Unconfirmed"),
        event_state(event),
    )


def render_timeline(tree, events):
    tree.clear()
    theme = current_theme()
    colors = {"CALLING": theme.accent, "RUNNING": theme.warning, "ERROR": theme.danger}
    for event in events:
        stamp = event.get("at", 0)
        clock = time.strftime("%H:%M:%S", time.localtime(stamp)) if stamp else "—"
        status = event_status(event)
        elapsed = event.get("elapsed_ms")
        duration = f"{elapsed} ms" if type(elapsed) is int and elapsed >= 0 else ""
        item = QTreeWidgetItem(
            [clock, event_title(event), status, duration, event.get("call_id", "")]
        )
        item.setToolTip(2, event_hint(event))
        if status == "PASS":
            item.setBackground(2, QBrush(QColor(theme.success_bg)))
        elif status in colors:
            item.setForeground(2, QBrush(QColor(colors[status])))
        tree.addTopLevelItem(item)


class LiveWindow(QWidget):
    def __init__(self, home, *, embedded=False):
        super().__init__()
        self.setWindowTitle("UDB Live")
        self.setObjectName("Stage")
        self.setWindowIcon(QIcon(vector("brand", size=40)))
        self.resize(870, 530)
        self.feed = ActivityFeed(home, retain_transitions=True)
        self.previous = None
        self.filter = ""
        outer = box(self, pad=0 if embedded else 24, gap=16)
        scroll, layout = page()
        outer.addWidget(scroll)
        if not embedded:
            layout.addLayout(
                line(Glyph("brand", 34), text("UDB Live", "Heading"), None)
            )
        panel, body = card()
        layout.addWidget(panel, 1)
        tabs = line()
        self.filters = QButtonGroup(self)
        for key, title in (
            ("", tr_text("All events", "Tất cả")),
            ("CALLING", tr_text("Calls", "Lời gọi")),
            ("PASS", tr_text("Passed", "Thành công")),
            ("ERROR", tr_text("Errors", "Lỗi")),
            ("RUNNING", tr_text("Background", "Chạy nền")),
        ):
            tab = Button(title, kind="Tab")
            tab.setCheckable(True)
            self.filters.addButton(tab)
            tab.setChecked(key == "")
            tab.clicked.connect(lambda _, k=key: self.select(k))
            tabs.addWidget(tab)
        tabs.addStretch()
        body.addLayout(tabs)
        self.notice = text("", "Muted", True)
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.blank = Glyph("live", 30, tile=True)
        self.timeline = QTreeWidget()
        self.timeline.setObjectName("Stream")
        configure_timeline(self.timeline)
        self.timeline.setAccessibleName(
            tr_text("Tool calls and results", "Lời gọi và kết quả")
        )
        self.timeline.setHeaderLabels(
            tr_text(["Time", "Tool", "Result", "Duration", "Call ID"], COLUMNS)
        )
        self.timeline.setMinimumHeight(265)
        self.timeline.setColumnWidth(1, 218)
        self.timeline.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        body.addWidget(self.timeline, 1)
        body.addStretch()
        body.addWidget(self.blank, 0, Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.notice)
        body.addStretch()
        body.addWidget(
            text(
                tr_text(
                    "Recent tool events on this PC. Background jobs may continue after the call returns.",
                    "Lời gọi gần đây trên máy này. Tác vụ nền có thể tiếp tục sau khi trả kết quả.",
                ),
                "Fine",
                True,
            )
        )
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

    def showEvent(self, event):
        super().showEvent(event)
        self.poll()
        self.timer.start(450)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def select(self, key):
        self.filter = key
        self.refresh_theme()

    def refresh_theme(self):
        if self.previous is None:
            return
        events = [
            e
            for e in self.previous
            if not self.filter or event_status(e) == self.filter
        ]
        render_timeline(self.timeline, events)
        self.timeline.setVisible(bool(events))
        self.blank.setVisible(not events)
        self.notice.setVisible(not events)
        self.notice.setText(
            tr_text("No events match this filter.", "Không có sự kiện phù hợp.")
            if self.filter
            else tr_text(
                "No activity yet. Tool calls will appear here.",
                "Chưa có hoạt động. Các lời gọi sẽ xuất hiện ở đây.",
            )
        )

    def poll(self):
        try:
            events = self.feed.poll()
        except READ_ERRORS:
            self.previous = None
            self.notice.setText(
                tr_text(
                    "Could not read the log. Retrying…",
                    "Chưa đọc được nhật ký. Đang thử lại…",
                )
            )
            self.notice.show()
            self.timeline.hide()
            self.blank.hide()
            return
        if events != self.previous:
            self.previous = events
            self.refresh_theme()


def run(home):
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.FreeConsole()
    from .manager import make_app

    app = make_app()
    from pathlib import Path

    from .desktop import read_gui_settings
    from .ui_theme import apply_theme

    settings = read_gui_settings(Path(home) / "state")
    app.setProperty("udb_language", language(settings))
    apply_theme(app, settings.get("theme", "system"))
    window = LiveWindow(home)
    window.show()
    return app.exec()
