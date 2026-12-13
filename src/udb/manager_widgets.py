"""Shared visual theme and reusable Qt widgets for the UDB manager."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .bridge_style import line, render_svg
from .bridge_style import text as plain_text
from .ui_identity import ICON_SVG
from .ui_theme import DARK, current_theme, stylesheet

# Legacy constants remain for source compatibility. New painting is theme-aware.
BG = DARK.bg
PANEL = DARK.panel
RAISED = DARK.raised
LINE = DARK.line
TEXT = DARK.text
MUTED = DARK.muted
ACCENT = DARK.accent
WARNING = DARK.warning
DANGER = DARK.danger

STYLE = stylesheet(DARK)


def label(text="", name="", wrap=False):
    w = plain_text(text, name, wrap)
    w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    w.setMinimumHeight(22)
    return w


def row(*widgets):
    return line(*widgets, gap=12)


def panel():
    w = QFrame()
    w.setObjectName("Panel")
    return w


def empty_state(title, description, glyph="check"):
    card = panel()
    lay = QVBoxLayout(card)
    lay.setContentsMargins(28, 24, 28, 24)
    lay.setSpacing(12)
    lay.addStretch()
    mark = QLabel()
    mark.setPixmap(icon(glyph, current_theme().accent, 40).pixmap(40, 40))
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    mark.setMinimumHeight(48)
    lay.addWidget(mark)
    heading = label(title, "EmptyTitle", True)
    heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(heading)
    body = label(description, "Muted", True)
    body.setAlignment(Qt.AlignmentFlag.AlignCenter)
    body.setMinimumHeight(64)
    lay.addWidget(body)
    lay.addStretch()
    return card


# Retain the advanced panel's original 24-unit geometry and stroke weight.
_ADVANCED_PATHS = {
    "folder": "M3 6H9L11 9H21V20H3Z",
    "shield": "M12 3L20 6L19 14Q17 19 12 22Q7 19 5 14L4 6Z M8 12L11 15L16 10",
    "browser": "M6 4H18Q21 4 21 7V17Q21 20 18 20H6Q3 20 3 17V7Q3 4 6 4Z M3 9H21M6 6h.01M9 6h.01",
    "pause": "M9 5V19M15 5V19",
    "play": "M8 5L19 12L8 19Z",
    "cursor": "M5 3L6 20L11 15H19Z",
    "power": "M18.13 6.86A8 8 0 1 1 5.87 6.86M12 2V11",
    "plus": "M12 5V19M5 12H19",
    "arrow": "M5 12H19M14 7L19 12L14 17",
    "activity": "M2 12H7L10 5L14 19L17 12H22",
    "review": "M7 8V20M7 12H17V20M17 8V12M4 5.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0M14.5 5.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0",
    "settings": "M3 6H6M10 6H21M3 12H14M18 12H21M3 18H8M12 18H21M6 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M14 12a2 2 0 1 0 4 0a2 2 0 1 0-4 0M8 18a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    "file": "M6 3H14L19 8V21H6Z M14 3V8H19M9 13H16M9 17H15",
    "external": "M13 4H20V11M20 4L10 14M10 5H4V20H19V14",
    "check": "M5 12L10 17L20 6",
}


def icon(name, color=None, size=20):
    return _advanced_icon(name, color or current_theme().text, size)


@lru_cache(maxsize=96)
def _advanced_icon(name, color, size):
    if name == "brand":
        return QIcon(render_svg(ICON_SVG, size))
    path = _ADVANCED_PATHS.get(
        "folder" if name == "projects" else name, "M4 5H20V19H4Z M8 10H16M8 14H14"
    )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{path}" fill="none" stroke="{QColor(color).name()}" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.6"/></svg>'
    return QIcon(render_svg(svg, size))


class ResponsiveRow(QWidget):
    """Use viewport width, not a card's minimum width, to choose the layout."""

    def __init__(self, *widgets):
        super().__init__()
        self.viewport = None
        self.box = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(14)
        for index, widget in enumerate(widgets):
            self.box.addWidget(widget, 3 if index == 0 else 2)

    def _arrange(self, width):
        direction = (
            QBoxLayout.Direction.LeftToRight
            if width >= 850
            else QBoxLayout.Direction.TopToBottom
        )
        if self.box.direction() != direction:
            self.box.setDirection(direction)
            self.box.activate()
            self.updateGeometry()

    def showEvent(self, event):
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            self.viewport = parent.viewport()
            self.viewport.installEventFilter(self)
            self._arrange(self.viewport.width())
        super().showEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.viewport and event.type() == QEvent.Type.Resize:
            self._arrange(event.size().width())
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        self._arrange(
            self.viewport.width() if self.viewport is not None else self.width()
        )
        super().resizeEvent(event)


class StatusPill(QLabel):
    """Compact, accessible state indicator; avoid implying activity from a connection."""

    def __init__(self, text="", tone="neutral"):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(28)
        self.set_status(text, tone)

    def set_status(self, text, tone="neutral"):
        if getattr(self, "_status", None) == (text, tone):
            return
        self._status = (text, tone)
        theme = current_theme()
        colors = {
            "ready": (theme.success_bg, theme.accent),
            "paused": (theme.warning_bg, theme.warning),
            "owner": (theme.owner_bg, theme.accent),
            "neutral": (theme.raised, theme.muted),
        }
        background, foreground = colors.get(tone, colors["neutral"])
        self.setText("●  " + text)
        self.setAccessibleName(text)
        self.setStyleSheet(
            f"background:{background};color:{foreground};border:0;border-radius:13px;"
            "padding:5px 11px;font-size:12px;font-weight:600;"
        )

    def refresh_theme(self):
        text, tone = getattr(self, "_status", ("", "neutral"))
        self._status = None
        self.set_status(text, tone)


class MotionButton(QPushButton):
    def __init__(self, text="", glyph="", kind="quiet", parent=None):
        super().__init__(text, parent)
        self.glyph = glyph
        self.kind = kind
        self._hover = 0.0
        self._selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(42)
        self.setAccessibleName(text)
        self.anim = QPropertyAnimation(self, b"hover", self)
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def setText(self, text):
        super().setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def get_hover(self):
        return self._hover

    def set_hover(self, v):
        self._hover = v
        self.update()

    hover = Property(float, get_hover, set_hover)

    def selected(self, v):
        self._selected = v
        self.update()

    def enterEvent(self, e):
        self.animate(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.animate(0.0)
        super().leaveEvent(e)

    def animate(self, v):
        if not QApplication.instance().property("motion"):
            self.set_hover(v)
            return
        self.anim.stop()
        self.anim.setStartValue(self._hover)
        self.anim.setEndValue(v)
        self.anim.start()

    def refresh_theme(self):
        self.update()

    def sizeHint(self):
        return QSize(
            max(
                88,
                self.fontMetrics().horizontalAdvance(self.text())
                + 44
                + (24 if self.glyph else 0),
            ),
            42,
        )

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = current_theme()
        base = QColor(
            theme.accent
            if self.kind == "primary"
            else (theme.selected if self._selected else theme.panel)
        )
        over = QColor(theme.accent if self.kind == "primary" else theme.hover)
        bg = QColor(
            *[
                round(
                    base.getRgb()[i] * (1 - self._hover)
                    + over.getRgb()[i] * self._hover
                )
                for i in range(3)
            ]
        )
        fg = QColor(
            theme.accent_text
            if self.kind == "primary"
            else (theme.danger if self.kind == "danger" else theme.text)
        )
        if not self.isEnabled():
            bg = QColor(theme.disabled_bg)
            fg = QColor(theme.disabled_text)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(bg)
        p.setPen(
            QPen(
                QColor(
                    theme.focus
                    if self.hasFocus()
                    else (theme.line if self.kind != "primary" else theme.accent)
                ),
                1,
            )
        )
        if self.kind == "nav" and not self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, 11, 11)
        offset = 1 if self.isDown() else 0
        width = self.fontMetrics().horizontalAdvance(self.text()) + (
            25 if self.glyph else 0
        )
        x = 16 if self.kind == "nav" else (self.width() - width) / 2
        if self.glyph:
            icon(self.glyph, fg.name()).paint(
                p, int(x), int((self.height() - 18) / 2) + offset, 18, 18
            )
            x += 26
        p.setPen(fg)
        p.setFont(self.font())
        p.drawText(
            QRectF(x, offset, self.width() - x - 9, self.height()),
            Qt.AlignmentFlag.AlignVCenter,
            self.text(),
        )
        p.end()


class StatusBand(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Panel")
        self._progress = 1.0
        self.anim = QPropertyAnimation(self, b"progress", self)
        self.anim.setDuration(1050)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

    def get_progress(self):
        return self._progress

    def set_progress(self, v):
        self._progress = v
        self.update()

    progress = Property(float, get_progress, set_progress)

    def flash(self):
        if not QApplication.instance().property("motion"):
            return
        self.anim.stop()
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()

    def paintEvent(self, e):
        super().paintEvent(e)
        if 0 < self._progress < 1:
            p = QPainter(self)
            x = (self.width() + 220) * self._progress - 220
            g = QLinearGradient(x, 0, x + 220, 0)
            c = QColor(current_theme().accent)
            c.setAlpha(0)
            g.setColorAt(0, c)
            g.setColorAt(0.5, QColor(current_theme().accent))
            g.setColorAt(1, c)
            p.fillRect(QRectF(x, self.height() - 2, 220, 2), g)
            p.end()


class DiffHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text):
        if text.startswith("+") and not text.startswith("+++"):
            color = ACCENT
            background = "#193b31"
        elif text.startswith("-") and not text.startswith("---"):
            color = DANGER
            background = "#3d252b"
        elif text.startswith("@@"):
            color = WARNING
            background = None
        else:
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        if background:
            fmt.setBackground(QColor(background))
        self.setFormat(0, len(text), fmt)


class WorkerSignals(QObject):
    done = Signal(object)
    error = Signal(str)


class Worker(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()

    def start(self, done, failed):
        self.signals.done.connect(done, Qt.ConnectionType.QueuedConnection)
        self.signals.error.connect(failed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self)

    def run(self):
        try:
            self.signals.done.emit(self.fn())
        except Exception as e:
            self.signals.error.emit(str(e))
