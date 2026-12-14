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
