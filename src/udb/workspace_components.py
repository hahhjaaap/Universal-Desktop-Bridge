"""Layout primitives shared by every page in the native Orbit workspace.

Content keeps its natural height and scrolls. Toolbars stack before their
controls would be squeezed, including after font or display-scale changes.
"""

from PySide6.QtCore import QEvent, QSize, Qt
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
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.items = [widget for widget in widgets if widget is not None]
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        # A horizontal layout must not impose its summed minimum width on
        # this widget before resizeEvent can switch it to a vertical layout.
        self.row.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(10)
        for widget in widgets:
            if widget is None:
                self.row.addStretch()
            else:
                self.row.addWidget(widget)
                widget.installEventFilter(self)

    def minimumSizeHint(self):
        # The minimum width is that of the largest individual control, not
        # the sum of the currently horizontal controls.
        widths = [
            max(
                item.minimumWidth(),
                0
                if item.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
                else item.minimumSizeHint().width(),
            )
            for item in self.items
            if not item.isHidden()
        ]
        return QSize(max(widths, default=0), super().minimumSizeHint().height())

    def fit(self):
        visible = [item for item in self.items if not item.isHidden()]
        width = sum(
            max(item.sizeHint().width(), item.minimumSizeHint().width())
            for item in visible
        )
        width += max(0, len(visible) - 1) * self.row.spacing()
        direction = (
            QBoxLayout.Direction.TopToBottom
            if self.width() < width
            else QBoxLayout.Direction.LeftToRight
        )
        if direction != self.row.direction():
            self.row.setDirection(direction)
            self.row.invalidate()
            self.updateGeometry()

    def event(self, event):
        result = super().event(event)
        # Text changes and stylesheet updates can change size hints without
        # resizing this widget (for example, after the owner pauses input).
        if event.type() == QEvent.Type.LayoutRequest and hasattr(self, "row"):
            self.fit()
        return result

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def eventFilter(self, watched, event):
        if event.type() in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
        ):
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
