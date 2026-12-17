"""Compact Orbit pages scroll natural-height text instead of compressing labels."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_page_header_does_not_compress_wrapped_subtitle_into_title():
    pytest.importorskip("PySide6.QtWidgets")
    from udb.bridge_style import card, text
    from udb.manager import make_app
    from udb.workspace_components import page

    app = make_app()
    scroll, layout = page()
    group, body = card()
    title = text("Kết nối", "Title", True)
    subtitle = text(
        "Trạng thái Cloud Agent, OAuth và quyền đọc từng project phải "
        "được kiểm tra độc lập, kể cả khi cửa sổ bị thu nhỏ.",
        "Muted",
        True,
    )
    body.addWidget(title)
    body.addWidget(subtitle)
    layout.addWidget(group)
    for _ in range(4):
        more, fields = card()
        fields.addWidget(
            text(
                "Nội dung bổ sung phải cuộn, không ép các nhãn phía trên.",
                "Muted",
                True,
            )
        )
        layout.addWidget(more)
    try:
        for width, height in ((760, 583), (400, 180), (968, 723)):
            scroll.resize(width, height)
            scroll.show()
            app.processEvents()
            assert title.geometry().bottom() < subtitle.geometry().top()
            assert subtitle.height() >= subtitle.heightForWidth(subtitle.width())
            assert scroll.horizontalScrollBar().maximum() == 0
            if height == 180:
                assert scroll.verticalScrollBar().maximum() > 0
    finally:
        scroll.close()
        scroll.deleteLater()
        app.processEvents()


def test_action_row_reflows_when_labels_change_without_window_resize():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QBoxLayout

    from udb.bridge_style import Button, card
    from udb.manager import make_app
    from udb.workspace_components import actions, page

    app = make_app()
    scroll, layout = page()
    group, body = card()
    first = Button("Open")
    second = Button("Stop")
    toolbar = actions(first, second)
    body.addWidget(toolbar)
    layout.addWidget(group)
    try:
        first.setText("Open the browser session")
        second.setText("Stop the background session")
        scroll.show()
        QTest.qWait(20)
        width = max(first.sizeHint().width(), second.sizeHint().width()) + 90
        first.setText("Open")
        second.setText("Stop")
        scroll.resize(width, 220)
        QTest.qWait(20)
        assert toolbar.row.direction() == QBoxLayout.Direction.LeftToRight
        first.setText("Open the browser session")
        second.setText("Stop the background session")
        QTest.qWait(20)
        assert toolbar.row.direction() == QBoxLayout.Direction.TopToBottom
        assert scroll.horizontalScrollBar().maximum() == 0
        for button in (first, second):
            assert button.width() >= button.minimumSizeHint().width()
        assert first.geometry().bottom() < second.geometry().top()
        first.setText("Open")
        second.setText("Stop")
        QTest.qWait(20)
        assert toolbar.row.direction() == QBoxLayout.Direction.LeftToRight
    finally:
        scroll.close()
        scroll.deleteLater()
        app.processEvents()
