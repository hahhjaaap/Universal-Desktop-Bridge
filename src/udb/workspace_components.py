"""Layout primitives shared by every page in the native Orbit workspace.

Content keeps its natural height and scrolls. Toolbars stack before their
controls would be squeezed, including after font or display-scale changes.
"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QHeaderView,
    QLayout,
    QScrollArea,
    QSizePolicy,
    QTreeWidget,
    QWidget,
)

from .bridge_style import box


def page():
    content = QWidget()
    content.setObjectName("Stage")
    layout = box(content, gap=18)
    layout.setContentsMargins(0, 0, 4, 4)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(content)
    return scroll, layout


class Actions(QWidget):
    """A toolbar that uses vertical space instead of clipping action labels."""

    def __init__(self, *widgets):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.items = [widget for widget in widgets if widget is not None]
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(10)
        for widget in widgets:
            if widget is None:
                self.row.addStretch()
            else:
                self.row.addWidget(widget)
                widget.installEventFilter(self)

    def fit(self):
        visible = [item for item in self.items if not item.isHidden()]
        width = sum(item.sizeHint().width() for item in visible)
        width += max(0, len(visible) - 1) * self.row.spacing()
        direction = (
            QBoxLayout.Direction.TopToBottom
            if self.width() < width
            else QBoxLayout.Direction.LeftToRight
        )
        if direction != self.row.direction():
            self.row.setDirection(direction)
            self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.FontChange):
            self.fit()
        return super().eventFilter(watched, event)


def actions(*widgets):
    return Actions(*widgets)


def tree(headers):
    view = QTreeWidget()
    view.setHeaderLabels(headers)
    view.setRootIsDecorated(False)
    view.setAlternatingRowColors(False)
    view.setUniformRowHeights(True)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    view.setMinimumHeight(160)
    view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    view.header().setMinimumSectionSize(64)
    view.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return view


def fit_dialog(dialog, width=950, height=650):
    """Choose logical dimensions that fit the current screen at its real DPI."""
    available = dialog.screen().availableGeometry()
    dialog.setMinimumSize(480, 320)
    dialog.resize(
        min(width, available.width() - 32), min(height, available.height() - 48)
    )
