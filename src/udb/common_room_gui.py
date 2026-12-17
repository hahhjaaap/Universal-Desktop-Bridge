"""Local Qt view of the existing Common Room database in a registered project.

No external Python interpreter, project script, browser process, or AI permission
is started by this UI. The owner must explicitly choose the project and actions.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QTabWidget,
    QTreeWidgetItem,
)

from .bridge_style import Button, Picker, box, card, line, text
from .core import reject_links
from .workspace_components import actions, page, tree


def tr(en, vi):
    # Database helpers are also used without a QApplication in headless tests.
    app = QApplication.instance()
    return en if app and app.property("udb_language") == "en" else vi


STATES = ("todo", "doing", "blocked", "done")
KINDS = ("message", "proposal", "question", "review", "decision", "summary")


def kind_title(kind):
    names = {
        "message": ("Message", "Tin nhắn"),
        "proposal": ("Proposal", "Đề xuất"),
        "question": ("Question", "Câu hỏi"),
        "review": ("Review", "Đánh giá"),
        "decision": ("Decision", "Quyết định"),
        "summary": ("Summary", "Tóm tắt"),
    }
    return tr(*names[kind]) if kind in names else kind


def state_title(state):
    names = {
        "todo": ("To do", "Cần làm"),
        "doing": ("In progress", "Đang làm"),
        "blocked": ("Blocked", "Bị chặn"),
        "done": ("Done", "Hoàn tất"),
    }
    return tr(*names[state]) if state in names else state


def database_for_project(root: str | Path) -> Path:
    """Find the existing Common Room in a chosen registered project only."""
    project = Path(root).absolute()
    reject_links(project)
    if not project.is_dir() or project.resolve() != project:
        raise ValueError(
            tr("The project folder has changed.", "Thư mục dự án đã thay đổi.")
        )
    # Common Room can be registered as its own root, a standalone child,
    # or the example included in the canonical UDB source checkout.
    candidates = (
        [project]
        if project.name == "chatgpt-workspace"
        else [
            project / "chatgpt-workspace",
            project / "examples" / "chatgpt-workspace",
        ]
    )
    for room in candidates:
        path = room / "workspace.sqlite3"
        reject_links(room)
        reject_links(path)
        if path.is_file():
            return path
    raise FileNotFoundError(
        tr(
            "No workspace.sqlite3 found in chatgpt-workspace/ or examples/chatgpt-workspace/ of the registered project. UDB does not create a new database automatically.",
            "Không thấy workspace.sqlite3 trong chatgpt-workspace/ hoặc examples/chatgpt-workspace/ của dự án đã đăng ký. UDB không tự tạo cơ sở dữ liệu mới.",
        )
    )


@contextmanager
def open_room(path: Path):
    """Open an existing database, commit/rollback and ALWAYS release its file lock.

    sqlite3.Connection.__exit__ manages transactions but does not close the
    connection. That leaves workspace.sqlite3 locked on Windows after reloads.
    """
    reject_links(path)
    if not path.is_file():
        raise FileNotFoundError(
            tr(
                "The Common Room database no longer exists.",
                "Dữ liệu Common Room không còn tồn tại.",
            )
        )
    connection = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        if connection.execute("PRAGMA user_version").fetchone()[0] < 3:
            raise ValueError(
                tr(
                    "Common Room needs schema v3. Open Workspace v2 to upgrade it.",
                    "Common Room chưa có schema v3; hãy mở Workspace v2 để nâng cấp.",
                )
            )
        with connection:
            yield connection
    finally:
        connection.close()


def checked_text(value: str, length: int, field: str):
    value = value.strip()
    if not value or len(value) > length:
        raise ValueError(
            tr(
                f"{field} must contain 1–{length} characters.",
                f"{field} phải có 1–{length} ký tự.",
            )
        )
    return value


class CommonRoomDialog(QDialog):
    """Work on the same SQLite/WAL database used by workspace.py and chain.py."""

    def __init__(self, project_root, parent=None):
        super().__init__(parent)
        self.room_path = database_for_project(project_root)
        self.room_dir = self.room_path.parent
        self._browser_pixmap = QPixmap()
        self.setWindowTitle("UDB · Common Room")
        available = self.screen().availableGeometry()
        self.setMinimumSize(
            min(560, available.width() - 32), min(330, available.height() - 48)
        )
        self.resize(min(960, available.width() - 32), min(720, available.height() - 48))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        layout = box(self, pad=18, gap=12)
        self.identity_notice = text(
            tr(
                "Your project's shared room. Member names are self-declared labels, not verified identities.",
                "Phòng chung trong dự án. Tên thành viên là nhãn tự khai, không xác thực danh tính.",
            ),
            "Fine",
            True,
        )
        layout.addWidget(self.identity_notice)
        self.topic = Picker()
        self.topic.setMinimumWidth(0)
        self.topic.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.topic.setAccessibleName(tr("Common Room topic", "Chủ đề Common Room"))
        self.topic.currentTextChanged.connect(self.load_content)
        self.refresh_button = Button(
            tr("Refresh", "Làm mới"), "refresh", lambda: self.action(self.reload)
        )
        layout.addLayout(
            line(text(tr("Topic", "Chủ đề"), "Strong"), self.topic, self.refresh_button)
        )
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        layout.addWidget(self.tabs, 1)
        self._build_discussion()
        self._build_tasks()
        self._build_browser()
        self.reload()

    def _page(self, title):
        scroll, area = page()
        self.tabs.addTab(scroll, title)
        return area

    def _build_discussion(self):
        area = self._page(tr("Discussion", "Thảo luận"))
        messages, content = card(pad=16)
        content.addWidget(text(tr("Recent messages", "Tin gần đây"), "Title", True))
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            tr(
                "Filter the latest 200 messages by text or author",
                "Lọc nội dung hoặc tác giả trong 200 tin gần nhất",
            )
        )
        self.search.setAccessibleName(
            tr("Filter Common Room messages", "Lọc tin Common Room")
        )
        self.search.textChanged.connect(self.load_content)
        content.addWidget(self.search)
        self.messages = tree(
            [
                "#",
                tr("Author", "Tác giả"),
                tr("Kind", "Loại"),
                tr("Message", "Nội dung"),
            ]
        )
        self.messages.setAccessibleName(tr("Common Room messages", "Tin Common Room"))
        self.messages.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.messages.itemSelectionChanged.connect(self.message_selected)
        content.addWidget(self.messages)
        self.message_detail = QPlainTextEdit()
        self.message_detail.setReadOnly(True)
        self.message_detail.setMinimumHeight(100)
        self.message_detail.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.message_detail.setPlaceholderText(
            tr(
                "Select a message to read its full text",
                "Chọn một tin để xem toàn bộ nội dung",
            )
        )
        self.message_detail.setAccessibleName(tr("Selected message", "Tin đang chọn"))
        content.addWidget(self.message_detail)
        area.addWidget(messages)

        compose, content = card(pad=16)
        content.addWidget(text(tr("Write a message", "Viết tin"), "Title", True))
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText(tr("Your member name", "Tên thành viên"))
        self.name.setAccessibleName(tr("Participant name", "Tên người tham gia"))
        self.join_button = Button(
            tr("Join room", "Tham gia"), "link", lambda: self.action(self.join)
        )
        content.addLayout(line(self.name, self.join_button))
        self.kind = Picker()
        self.kind.setAccessibleName(tr("Message kind", "Loại tin"))
        for kind in KINDS:
            self.kind.addItem(kind_title(kind), kind)
        content.addLayout(line(text(tr("Kind", "Loại tin"), "Strong"), self.kind, None))
        self.composer = QPlainTextEdit()
        self.composer.setPlaceholderText(
            tr("Write what you want to post…", "Nhập nội dung muốn đăng…")
        )
        self.composer.setAccessibleName(tr("Message to post", "Nội dung muốn đăng"))
        self.composer.setMinimumHeight(110)
        self.composer.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        content.addWidget(self.composer)
        self.send_button = Button(
            tr("Post message", "Gửi tin"),
            "arrow",
            lambda: self.action(self.post),
            "Primary",
        )
        content.addWidget(actions(None, self.send_button))
        area.addWidget(compose)
        area.addStretch()

    def _build_tasks(self):
        area = self._page(tr("Tasks", "Công việc"))
        tasks, content = card(pad=16)
        self.tasks = tree(
            [
                "#",
                tr("Task", "Công việc"),
                tr("Assignee", "Phụ trách"),
                tr("State", "Trạng thái"),
                tr("Revision", "Bản"),
            ]
        )
        self.tasks.setAccessibleName(tr("Common Room tasks", "Công việc Common Room"))
        self.tasks.setMinimumHeight(220)
        self.tasks.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tasks.setColumnHidden(4, True)
        content.addWidget(self.tasks)
        self.new_task_button = Button(
            tr("New task", "Tạo việc"),
            "folder",
            lambda: self.action(self.add_task),
            "Primary",
        )
        self.state = Picker()
        self.state.setAccessibleName(tr("New task state", "Trạng thái mới"))
        for state in STATES:
            self.state.addItem(state_title(state), state)
        self.update_task_button = Button(
            tr("Update state", "Cập nhật"),
            "check",
            lambda: self.action(self.update_task),
        )
        content.addWidget(
            actions(self.new_task_button, None, self.state, self.update_task_button)
        )
        content.addWidget(
            text(
                tr(
                    "Changes are checked against the latest task to avoid overwriting another participant. Done is a status label; it does not verify the result.",
                    "Mỗi thay đổi được đối chiếu với bản mới nhất để tránh ghi đè việc người khác vừa cập nhật. Hoàn tất là nhãn trạng thái, không chứng minh kết quả đã được kiểm tra.",
                ),
                "Fine",
                True,
            )
        )
        area.addWidget(tasks)
        area.addStretch()

    def _build_browser(self):
        area = self._page(tr("Browser", "Trình duyệt"))
        browser, content = card(pad=16)
        self.browser_status = text(
            tr(
                "Checking saved browser preview", "Đang kiểm tra ảnh trình duyệt đã lưu"
            ),
            "Muted",
            True,
        )
        content.addWidget(self.browser_status)
        self.browser_image = text(tr("No preview yet", "Chưa có ảnh"), "Fine", True)
        self.browser_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.browser_image.setMinimumHeight(180)
        self.browser_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.browser_image.installEventFilter(self)
        content.addWidget(self.browser_image)
        content.addWidget(
            text(
                tr(
                    "This view only reads Common Room's saved preview. It does not open a browser or use your personal Chrome profile.",
                    "Trang này chỉ xem ảnh Common Room đã lưu, không mở trình duyệt hoặc sử dụng hồ sơ Chrome cá nhân.",
                ),
                "Fine",
                True,
            )
        )
        area.addWidget(browser)
        area.addStretch()

    def eventFilter(self, watched, event):
        if watched is self.browser_image and event.type() == QEvent.Type.Resize:
            self._fit_browser_image()
        return super().eventFilter(watched, event)

    def _fit_browser_image(self):
        if not self._browser_pixmap.isNull():
            self.browser_image.setPixmap(
                self._browser_pixmap.scaled(
                    max(1, self.browser_image.width()),
                    max(1, self.browser_image.height()),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def action(self, callback):
        try:
            callback()
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Common Room", str(exc))

    def reload(self):
        try:
            with open_room(self.room_path) as db:
                topics = [
                    r["name"]
                    for r in db.execute(
                        "SELECT name FROM topics ORDER BY name LIMIT 200"
                    )
                ]
        except (OSError, ValueError, sqlite3.Error) as exc:
            # Refresh button errors otherwise left a previous topic and
            # previously read messages visible even after the DB disappeared.
            self._clear_content(
                tr("Could not read Common Room: ", "Không đọc được Common Room: ")
                + str(exc)
            )
            was_blocked = self.topic.blockSignals(True)
            try:
                self.topic.clear()
            finally:
                self.topic.blockSignals(was_blocked)
            raise
        selected = self.topic.currentText()
        self.topic.blockSignals(True)
        self.topic.clear()
        self.topic.addItems(topics)
        self.topic.setCurrentIndex(topics.index(selected) if selected in topics else 0)
        self.topic.blockSignals(False)
        self.load_content()

    def _clear_content(self, status: str):
        """Fail closed visually: never show stale rows from another topic/read."""
        self.messages.clear()
        self.message_detail.clear()
        self.tasks.clear()
        self._browser_pixmap = QPixmap()
        self.browser_image.clear()
        self.browser_image.setText(
            tr("No browser preview yet", "Chưa có ảnh trình duyệt")
        )
        self.browser_status.setText(status)

    def load_content(self, *_):
        current = self.topic.currentText()
        if not current:
            self._clear_content(
                tr("No Common Room topics yet.", "Chưa có chủ đề Common Room.")
            )
            return
        try:
            with open_room(self.room_path) as db:
                term = self.search.text().casefold()
                rows = db.execute(
                    "SELECT id, author, kind, body, created_at FROM messages "
                    "WHERE topic=? ORDER BY id DESC LIMIT 200",
                    (current,),
                ).fetchall()
                tasks = db.execute(
                    "SELECT id,title,assignee,state,revision FROM tasks "
                    "WHERE topic=? ORDER BY id DESC LIMIT 200",
                    (current,),
                ).fetchall()
            self.messages.clear()
            self.message_detail.clear()
            for row in reversed(rows):
                if term and term not in (row["body"] + " " + row["author"]).casefold():
                    continue
                item = QTreeWidgetItem(
                    [
                        str(row["id"]),
                        row["author"],
                        kind_title(row["kind"]),
                        row["body"][:180],
                    ]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, row["body"])
                self.messages.addTopLevelItem(item)
            self.tasks.clear()
            for item in tasks:
                entry = QTreeWidgetItem(
                    [
                        str(item["id"]),
                        item["title"],
                        item["assignee"] or tr("Unassigned", "Chưa giao"),
                        state_title(item["state"]),
                        str(item["revision"]),
                    ]
                )
                self.tasks.addTopLevelItem(entry)
            self.load_browser()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._clear_content(
                tr("Could not read Common Room: ", "Không đọc được Common Room: ")
                + str(exc)
            )

    def message_selected(self):
        selected = self.messages.selectedItems()
        self.message_detail.setPlainText(
            selected[0].data(0, Qt.ItemDataRole.UserRole) if selected else ""
        )

    def join(self):
        member = checked_text(self.name.text(), 80, tr("Member name", "Tên thành viên"))
        with open_room(self.room_path) as db:
            db.execute(
                "INSERT INTO participants(name,role,last_seen) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET last_seen=excluded.last_seen",
                (
                    member,
                    tr("UDB GUI user", "Người dùng UDB GUI"),
                    datetime.datetime.now(datetime.timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                ),
            )
        self.reload()

    def post(self):
        author = checked_text(self.name.text(), 80, tr("Member name", "Tên thành viên"))
        body = checked_text(
            self.composer.toPlainText(), 32000, tr("Message", "Nội dung")
        )
        topic = self.topic.currentText()
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        )
        with open_room(self.room_path) as db:
            if not db.execute(
                "SELECT 1 FROM participants WHERE name=?", (author,)
            ).fetchone():
                raise ValueError(
                    tr(
                        "Choose Join room before posting a message.",
                        "Hãy bấm Tham gia trước khi gửi tin.",
                    )
                )
            db.execute(
                "INSERT INTO messages(request_id,topic,author,kind,body,reply_to,created_at) "
                "VALUES(?,?,?,?,?,NULL,?)",
                (
                    str(uuid.uuid4()),
                    topic,
                    author,
                    self.kind.currentData(),
                    body,
                    stamp,
                ),
            )
            db.execute(
                "UPDATE participants SET last_seen=? WHERE name=?", (stamp, author)
            )
        self.composer.clear()
        self.reload()

    def add_task(self):
        title, ok = QInputDialog.getText(
            self,
            tr("New task", "Tạo công việc"),
            tr("Task description", "Nội dung công việc"),
        )
        if not ok:
            return
        title = checked_text(title, 1000, tr("Task", "Công việc"))
        with open_room(self.room_path) as db:
            db.execute(
                "INSERT INTO tasks(request_id,topic,title,assignee,initial_assignee,"
                "state,revision,created_at,updated_at) VALUES(?,?,?,NULL,NULL,'todo',1,?,?)",
                (
                    str(uuid.uuid4()),
                    self.topic.currentText(),
                    title,
                    datetime.datetime.now(datetime.timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                    datetime.datetime.now(datetime.timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                ),
            )
        self.reload()

    def update_task(self):
        selected = self.tasks.selectedItems()
        if not selected:
            raise ValueError(
                tr("Select the task to update.", "Hãy chọn công việc cần cập nhật.")
            )
        item = selected[0]
        task_id, revision = int(item.text(0)), int(item.text(4))
        new_state = self.state.currentData()
        with open_room(self.room_path) as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute(
                "SELECT revision,state FROM tasks WHERE id=? AND topic=?",
                (task_id, self.topic.currentText()),
            ).fetchone()
            if not before or before["revision"] != revision:
                raise ValueError(
                    tr(
                        "The task has changed. Refresh before trying again.",
                        "Công việc đã thay đổi. Bấm Làm mới rồi thử lại.",
                    )
                )
            if before["state"] != new_state:
                db.execute(
                    "UPDATE tasks SET state=?,revision=revision+1,updated_at=? "
                    "WHERE id=? AND revision=?",
                    (
                        new_state,
                        datetime.datetime.now(datetime.timezone.utc).isoformat(
                            timespec="seconds"
                        ),
                        task_id,
                        revision,
                    ),
                )
        self.reload()

    def load_browser(self):
        cache = self.room_dir / "browser-cache"
        try:
            health_path, meta_path = cache / "health.json", cache / "latest.json"
            reject_links(cache)
            reject_links(health_path)
            reject_links(meta_path)
            if health_path.stat().st_size > 32768 or meta_path.stat().st_size > 32768:
                raise ValueError(
                    tr(
                        "Preview metadata exceeds the size limit",
                        "Thông tin ảnh xem trước vượt giới hạn",
                    )
                )
            health = json.loads(health_path.read_text(encoding="utf-8"))
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            image = (self.room_dir / meta["file"]).absolute()
            reject_links(image)
            if image.parent != cache or image.suffix.lower() != ".jpg":
                raise ValueError(
                    tr("The preview is outside the cache", "Ảnh nằm ngoài vùng lưu tạm")
                )
            if image.stat().st_size > 4 * 1024 * 1024:
                raise ValueError(
                    tr("The preview is too large", "Ảnh xem trước quá lớn")
                )
            raw = image.read_bytes()
            if hashlib.sha256(raw).hexdigest() != meta["sha256"]:
                raise ValueError(
                    tr(
                        "The preview checksum does not match",
                        "Mã kiểm tra ảnh không khớp",
                    )
                )
            age = max(0, time.time() - int(meta["captured_unix_ms"]) / 1000)
            heartbeat = max(0, time.time() - int(health["heartbeat_unix_ms"]) / 1000)
            live = health.get("running") is True and heartbeat < 10
            self.browser_status.setText(
                (
                    tr("Browser running", "Trình duyệt đang chạy")
                    if live
                    else tr(
                        "Browser running state unverified",
                        "Chưa xác minh trình duyệt đang chạy",
                    )
                )
                + tr(f" · preview from {age:.0f}s ago", f" · ảnh cách đây {age:.0f}s")
            )
            pixmap = QPixmap()
            if (
                not pixmap.loadFromData(raw, "JPG")
                or pixmap.width() > 4096
                or pixmap.height() > 4096
            ):
                raise ValueError(
                    tr("The preview image is invalid", "Ảnh xem trước không hợp lệ")
                )
            self._browser_pixmap = pixmap
            self._fit_browser_image()
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self.browser_status.setText(
                tr("No valid browser preview: ", "Không có ảnh trình duyệt hợp lệ: ")
                + str(exc)
            )
            self._browser_pixmap = QPixmap()
            self.browser_image.clear()
            self.browser_image.setText(
                tr("No browser preview yet", "Chưa có ảnh trình duyệt")
            )
