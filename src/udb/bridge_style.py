"""Vector artwork and components for the desktop workspace. All sizes are Qt units."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from .ui_theme import current_theme

# A pair of nested bridge spans. Icons share a 24-unit grid.
_MARK = """<rect width="40" height="40" rx="12" fill="#ed542d"/>
<path d="M8 11v10a12 12 0 0 0 24 0V11h-5v10a7 7 0 0 1-14 0V11Z" fill="#fff8ef"/>
<path d="M17 11h6v10a3 3 0 0 1-6 0Z" fill="#ffbd90"/>"""
_PATHS = {
    "overview": "M3 4h7v8H3z M14 4h7v4h-7z M3 16h7v4H3z M14 12h7v8h-7z",
    "live": "M2 12h5l3-9 4 18 3-9h5",
    "devices": "M3 4h15q2 0 2 2v3 M10 17H4q-2 0-2-2V5q0-1 1-1 M9 17v3 M6 20h6 M15 10h6q1 0 1 1v9q0 1-1 1h-6q-1 0-1-1v-9q0-1 1-1 M17 18h2",
    "shield": "M12 2 3.5 5.5v6C4 17 8 20 12 22c4-2 8-5 8.5-10.5v-6L12 2Z M8 12l3 3 5-6",
    "settings": "M4 7h9m5 0h2M4 17h2m5 0h9 M18 7a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0 M11 17a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0",
    "advanced": "M3 4h18v16H3z M7 9l3 3-3 3 M13 15h4",
    "arrow": "M4 12h16m-6-6 6 6-6 6",
    "out": "M5 19 19 5 M7 5h12v12",
    "down": "M6 9l6 6 6-6",
    "pc": "M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2 M12 17v4m-5 0h10",
    "bolt": "M14 2 4 14h7l-1 8 10-12h-7Z",
    "pause": "M7 5h2v14H7zM15 5h2v14h-2z",
    "play": "M6 4v16l13-8Z",
    "stop": "M5 5h14v14H5z",
    "launch": "M12 2v9 M6 5a9 9 0 1 0 12 0",
    "link": "M10 14a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2 M14 10a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
    "cloud": "M6 18a5 5 0 0 1 0-10 7 7 0 0 1 13 2 4 4 0 0 1-1 8Z",
    "copy": "M9 9h12v12H9z M5 16H3V3h13v2",
    "check": "M4 12l5 5L20 6",
    "globe": "M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0 M2 12h20 M12 2q-9 10 0 20 9-10 0-20",
    "cursor": "M4 3l16 8-7 2-3 7Z M13 13l7 7",
    "key": "M15 12a5.5 5.5 0 1 0-3-3L3 18v3h4v-3h3v-2Z M16 7h.5",
    "clock": "M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0 M12 6v6l4 2",
    "folder": "M2 7q0-2 2-2h5l3 3h8q2 0 2 2v8q0 2-2 2H4q-2 0-2-2Z",
    "file": "M5 2h9l5 5v15H5Z M14 2v6h5 M8 12h8m-8 4h8",
    "sun": "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
    "moon": "M21 14A10 10 0 0 1 10 3a9 9 0 1 0 11 11Z",
    "refresh": "M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5 M4 14a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
    "close": "M6 6l12 12M18 6 6 18",
    "info": "M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0 M12 11v6m0-10v.5",
}


@lru_cache(maxsize=120)
def vector(name, color="", size=20):
    if name == "brand":
        body, unit = _MARK, 40
    else:
        unit = 24
        body = f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {unit} {unit}">{body}</svg>'
    return render_svg(svg, size)


def render_svg(svg, size):
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(3)
    return pix


def box(parent=None, *, pad=0, gap=12, horizontal=False):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


def line(*widgets, gap=10):
    layout = box(horizontal=True, gap=gap)
    for item in widgets:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


class _WrappedLabel(QLabel):
    """Let prose reflow instead of imposing its longest word as a page width."""

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if self.wordWrap():
            hint.setWidth(0)
        return hint


def text(value="", role="Body", wrap=False):
    label = _WrappedLabel(value) if wrap else QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(role)
    label.setWordWrap(wrap)
    return label


def card(pad=22, gap=12):
    panel = QFrame()
    panel.setObjectName("Surface")
    return panel, box(panel, pad=pad, gap=gap)


class Glyph(QLabel):
    def __init__(self, name, size=20, *, tile=False):
        super().__init__()
        self.name, self.size_px = name, size
        self.setObjectName("Tile" if tile else "Glyph")
        self.setFixedSize(*([size + (18 if tile else 0)] * 2))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.refresh_theme()

    def refresh_theme(self):
        t = current_theme()
        self.setPixmap(
            vector(
                self.name,
                t.accent if self.objectName() == "Tile" else t.muted,
                self.size_px,
            )
        )


class Button(QPushButton):
    def __init__(self, label, icon="", slot=None, kind="Soft"):
        super().__init__(label)
        self.setObjectName(kind)
        self.glyph = icon
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        if slot:
            self.clicked.connect(slot)
        self.refresh_theme()

    def refresh_theme(self):
        if self.glyph:
            t = current_theme()
            color = {
                "Primary": t.accent_text,
                "Alert": t.danger,
                "Link": t.accent,
                "Navigation": t.accent if self.isChecked() else t.muted,
            }.get(self.objectName(), t.text)
            self.setIcon(QIcon(vector(self.glyph, color)))
            self.setIconSize(QSize(19, 19))


# The spans, treeline and sky are drawn at the current screen scale. No image
# downloads, textures, animation loop or persisted screenshots.
@lru_cache(maxsize=8)
def landscape(dark, width, height, scale):
    sky, haze, sun, far, middle, ridge, arch, edge, front, pine, ground = (
        (
            "#24243e",
            "#c36b66",
            "#ffd6a3",
            "#945e73",
            "#6f536c",
            "#48415f",
            "#282840",
            "#e7906d",
            "#252539",
            "#181923",
            "#24212b",
        )
        if dark
        else (
            "#ffc6a6",
            "#ffebc5",
            "#fff7d6",
            "#f4a288",
            "#e87c61",
            "#d1543c",
            "#863931",
            "#ffbd81",
            "#823539",
            "#502532",
            "#ffede0",
        )
    )
    trees = "".join(
        f'<path transform="translate({x} {y}) scale({s})" d="M0 0l-7 17h3l-7 15h5l-8 17h28L6 32h5L4 17h3Z"/>'
        for x, y, s in [
            (462, 217, 0.7),
            (492, 188, 1.2),
            (517, 180, 1.1),
            (535, 136, 1.55),
            (556, 158, 1.3),
            (580, 108, 1.8),
            (601, 106, 2),
            (197, 241, 0.85),
            (220, 236, 0.7),
            (250, 248, 0.55),
            (155, 218, 0.95),
        ]
    )
    stars = (
        "".join(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="#ffe8bf"/>'
            for x, y, r in [
                (224, 36, 1),
                (415, 27, 1.6),
                (290, 46, 1),
                (505, 69, 1.3),
                (532, 32, 1),
                (459, 53, 0.85),
                (377, 80, 0.8),
                (563, 84, 1),
                (353, 22, 0.8),
            ]
        )
        if dark
        else ""
    )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 280">
    <defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
    <stop stop-color="{sky}"/><stop offset=".7" stop-color="{haze}"/></linearGradient>
    <linearGradient id="fade"><stop stop-color="{ground}"/><stop offset=".22" stop-color="{ground}" stop-opacity=".98"/><stop offset=".55" stop-color="{ground}" stop-opacity="0"/></linearGradient></defs>
    <path fill="url(#sky)" d="M0 0H600V280H0Z"/>{stars}
    <g fill="{sun}"><circle cx="397" cy="113" r="86" opacity=".10"/><circle cx="397" cy="113" r="67" opacity=".18"/><circle cx="397" cy="113" r="51"/></g>
    <path fill="{far}" d="M0 132L220 98 259 112 302 96 320 99 359 122 386 117 430 144 488 108 510 113 558 78 600 70V280H0Z"/>
    <path fill="{middle}" d="M0 110L189 94Q250 123 309 138L361 146 386 161Q451 131 474 130L539 106 600 74V280H0Z"/>
    <path fill="{ridge}" d="M0 140L169 119Q220 124 301 169T415 194L476 167 534 140 600 120V280H0Z"/>
    <path fill="{haze}" opacity=".58" d="M254 206Q336 193 449 218L406 225 470 235 310 252Z"/>
    <path fill="{arch}" fill-rule="evenodd" d="M125 156Q355 161 600 100V123L550 137V237H529V155C529 116 474 133 474 169V238H458V171C458 133 397 146 397 188V252H383V189C383 146 318 151 318 199V248H306V197C306 153 250 160 250 203V236H237V196C237 160 201 160 201 194L125 185Z"/>
    <path fill="none" stroke="{edge}" stroke-width="3" d="M125 156Q355 161 600 100"/>
    <path fill="none" stroke="{arch}" stroke-width="1.5" d="M125 149Q355 154 600 93"/>
    <path fill="{front}" d="M600 136Q538 150 502 188T428 232L331 259 227 201 143 180 0 162V280H600Z"/>
    <g fill="{pine}">{trees}<path d="M0 204L171 245 232 257Q311 268 369 262T536 204L600 169V280H0Z"/></g>
    <path stroke="{arch}" stroke-width="2" fill="none" stroke-linecap="round" d="M291 69q7-2 12 4 2-7 9-9M327 50q5 0 8 5 1-4 6-6M308 85q4-1 8 3 1-4 5-5"/>
    <path d="M0 0H600V280H0Z" fill="url(#fade)"/></svg>"""
    pixmap = QPixmap(round(width * scale), round(height * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter, QRectF(0, 0, width, height))
    painter.end()
    return pixmap


class Vista(QFrame):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 20, 20)
        painter.setClipPath(path)
        dark = current_theme().name == "dark"
        painter.fillPath(path, QColor("#24212b" if dark else "#ffede0"))
        h = self.height()
        w = min(round(h * 600 / 280), int(self.width() * 0.75))
        h = round(w * 280 / 600)
        if w > 0 and h > 0:
            scene = landscape(dark, w, h, self.devicePixelRatioF())
            x = self.width() - w
            if h < self.height():
                # Extend the sky on narrow screens without stretching the sun.
                painter.drawPixmap(
                    QRectF(x, 0, w, self.height() - h),
                    scene,
                    QRectF(0, 0, scene.width(), 1),
                )
            painter.drawPixmap(x, self.height() - h, scene)
        painter.end()


def brand():
    return line(Glyph("brand", 36), text("UDB", "Wordmark"), None)


def language(settings):
    from PySide6.QtCore import QLocale

    chosen = settings.get("language")
    if chosen in ("vi", "en"):
        return chosen
    return "vi" if QLocale.system().language() == QLocale.Language.Vietnamese else "en"


def strings(en, vn):
    # Tests and embedded callers default to Vietnamese until settings are loaded.
    return en if QApplication.instance().property("udb_language") == "en" else vn


class Picker(QComboBox):
    def __init__(self):
        super().__init__()
        self.setObjectName("Pick")

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.drawPixmap(
            self.width() - 26,
            (self.height() - 16) // 2,
            vector("down", current_theme().muted, 16),
        )
        painter.end()


class Switch(QCheckBox):
    """Keyboard-accessible setting with a short, optional thumb transition."""

    def __init__(self, title, checked, slot):
        super().__init__()
        self.setFixedSize(46, 28)
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setChecked(checked)
        self.position = float(checked)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(130)
        self.animation.valueChanged.connect(self.move_thumb)
        self.toggled.connect(self.slide)
        self.clicked.connect(slot)

    def setChecked(self, checked):
        super().setChecked(checked)
        # A fresh status read may block Qt signals. Mirror the value visually
        # as well, without emitting clicked or persisting the setting again.
        if hasattr(self, "animation"):
            self.animation.stop()
        self.position = float(bool(checked))
        self.update()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def move_thumb(self, value):
        self.position = value
        self.update()

    def slide(self, on):
        self.animation.stop()
        if self.isVisible() and QApplication.instance().property("motion"):
            self.animation.setStartValue(self.position)
            self.animation.setEndValue(float(on))
            self.animation.start()
        else:
            self.move_thumb(float(on))

    def paintEvent(self, event):
        t = current_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent if self.isChecked() else t.muted))
        painter.drawRoundedRect(QRectF(2, 3, 42, 22), 11, 11)
        painter.setBrush(QColor(t.panel))
        painter.drawEllipse(QRectF(5 + 20 * self.position, 6, 16, 16))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor(t.focus))
            painter.drawRoundedRect(QRectF(0.5, 1, 45, 26), 13, 13)
        painter.end()


def entry(icon, title, detail="", end=None):
    row = box(horizontal=True, gap=14)
    row.addWidget(Glyph(icon, 19, tile=True))
    copy = box(gap=3)
    copy.addWidget(text(title, "Strong", True))
    if detail:
        copy.addWidget(text(detail, "Fine", True))
    row.addLayout(copy, 1)
    if end:
        row.addWidget(end)
    return row
