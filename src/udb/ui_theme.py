"""Presentation-only theme tokens for the native UDB Qt manager.

No access policy, MCP control or credential state is derived from UI colors.
Qt is imported only when applying a theme, allowing pure token validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from string import Template


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    panel: str
    raised: str
    field: str
    line: str
    text: str
    muted: str
    accent: str
    accent_text: str
    hover: str
    selected: str
    focus: str
    warning: str
    danger: str
    success_bg: str
    warning_bg: str
    owner_bg: str
    hero: str
    hero_line: str
    disabled_bg: str
    disabled_text: str


DARK = Theme(
    name="dark",
    bg="#151618",
    panel="#1e2023",
    raised="#2b2d31",
    field="#18191c",
    line="#37393d",
    text="#f8f6f2",
    muted="#b2b3bc",
    accent="#ff996c",
    accent_text="#29160e",
    hover="#313337",
    selected="#432e27",
    focus="#ff996c",
    warning="#f8c476",
    danger="#ff9390",
    success_bg="#21362e",
    warning_bg="#3c3024",
    owner_bg="#392822",
    hero="#322629",
    hero_line="#54392f",
    disabled_bg="#28292c",
    disabled_text="#95979c",
)

LIGHT = Theme(
    name="light",
    bg="#f7f7f5",
    panel="#ffffff",
    raised="#f2f2ee",
    field="#ffffff",
    line="#e3e4df",
    text="#1d2025",
    muted="#62656e",
    accent="#b13717",
    accent_text="#ffffff",
    hover="#eeefea",
    selected="#ffe8dc",
    focus="#c44320",
    warning="#805201",
    danger="#b62e3b",
    success_bg="#e1f3ea",
    warning_bg="#fff0d9",
    owner_bg="#ffebdf",
    hero="#fff1e8",
    hero_line="#fad4bd",
    disabled_bg="#ecedea",
    disabled_text="#696c73",
)


def normalize_preference(preference: object) -> str:
    """Unknown or corrupted local settings cannot inject arbitrary CSS."""
    return (
        preference
        if type(preference) is str and preference in {"system", "light", "dark"}
        else "system"
    )


def pick_theme(preference: object, system_dark: bool = False) -> Theme:
    choice = normalize_preference(preference)
    return DARK if choice == "dark" or (choice == "system" and system_dark) else LIGHT


def _linear(rgb: int) -> float:
    c = rgb / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG relative luminance ratio, used as a regression check."""

    def lum(hex_color: str) -> float:
        channels = [_linear(int(hex_color[i : i + 2], 16)) for i in (1, 3, 5)]
        return sum(
            a * b for a, b in zip(channels, (0.2126, 0.7152, 0.0722), strict=True)
        )

    top, bottom = sorted((lum(foreground), lum(background)), reverse=True)
    return (top + 0.05) / (bottom + 0.05)


_QSS = Template("""
QWidget { color:$text; font-family:"Segoe UI Variable Text","Segoe UI","Inter","Noto Sans",sans-serif; font-size:14px; }
QMainWindow, QDialog { background:$bg; }
QWidget#Root, QWidget#Page, QWidget#PageHeader, QStackedWidget { background:$bg; }
QFrame#Sidebar { background:$panel; border-right:1px solid $line; }
QFrame#AppHeader { background:$panel; border-bottom:1px solid $line; }
QFrame#Panel { background:$panel; border:1px solid $line; border-radius:14px; }
QFrame#Hero { background:$hero; border:1px solid $hero_line; border-radius:14px; }
QFrame#Footer { background:$bg; border-top:1px solid $line; }
QLabel { background:transparent; border:0; }
QLabel#H1 { font-size:26px; font-weight:600; }
QLabel#H2 { font-size:18px; font-weight:600; }
QLabel#EmptyTitle { font-size:20px; font-weight:600; }
QLabel#EmptyIcon { color:$accent; font-size:32px; }
QLabel#Subtitle, QLabel#Muted { color:$muted; font-size:14px; }
QLabel#Brand { font-size:27px; font-weight:600; }
QLabel#Eyebrow { color:$muted; font-size:12px; letter-spacing:1px; }
QLabel#Fine { color:$muted; font-size:13px; }
QLabel#Warning { color:$warning; font-size:12px; }
QLabel#Badge { color:$accent; background:$raised; border-radius:8px; padding:3px 8px; }
QLineEdit, QPlainTextEdit, QListWidget, QTreeWidget, QComboBox {
  background:$field; color:$text; border:1px solid $line; border-radius:8px;
  selection-background-color:$selected; selection-color:$text;
}
QLineEdit, QComboBox { padding:9px 11px; min-height:20px; }
QLineEdit#ProjectPath { background:transparent; border:0; padding:0; color:$muted; font-size:12px; }
QLineEdit:focus, QPlainTextEdit:focus, QTreeWidget:focus, QListWidget:focus,
QComboBox:focus, QCheckBox:focus { border:2px solid $focus; }
QComboBox::drop-down { border:0; width:24px; }
QComboBox QAbstractItemView { background:$panel; color:$text; selection-background-color:$selected; }
QPlainTextEdit { padding:12px; font-family:"Cascadia Code",Consolas,monospace; font-size:13px; }
QTreeWidget { border:0; outline:0; background:transparent; alternate-background-color:$panel; }
QTreeWidget::item { padding:10px 8px; border-bottom:1px solid $line; }
QTreeWidget::item:selected, QListWidget::item:selected { background:$selected; color:$text; }
QTreeWidget::item:hover { background:$hover; }
QHeaderView::section { background:$bg; color:$muted; border:0; border-bottom:1px solid $line; padding:10px 7px; font-size:12px; }
QListWidget::item { padding:10px; }
QScrollArea { background:transparent; border:0; }
QScrollBar:vertical { background:$bg; width:10px; margin:0; }
QScrollBar::handle:vertical { background:$line; min-height:28px; border-radius:5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar:horizontal { background:$bg; height:10px; margin:0; }
QScrollBar::handle:horizontal { background:$line; min-width:28px; border-radius:5px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }
QTabWidget::pane { border:1px solid $line; border-radius:8px; }
QTabBar::tab { background:$panel; color:$muted; padding:10px 16px; border-bottom:2px solid transparent; }
QTabBar::tab:selected { color:$text; border-bottom:2px solid $accent; }
QCheckBox { spacing:10px; padding:7px 0; }
QCheckBox::indicator { width:17px; height:17px; background:$field; border:1px solid $line; border-radius:4px; }
QCheckBox::indicator:checked { background:$accent; border:4px solid $selected; }
QToolButton { color:$muted; background:transparent; border:0; padding:8px 0; text-align:left; }
QToolButton:hover { color:$text; }
QToolButton:focus { border:2px solid $focus; border-radius:6px; }
QToolTip { background:$raised; color:$text; border:1px solid $line; padding:7px; }
QMessageBox { background:$bg; }
QMessageBox QPushButton, QInputDialog QPushButton {
 background:$raised; color:$text; border:1px solid $line;
 border-radius:7px; padding:8px 18px; min-width:75px;
}
QMessageBox QPushButton:hover, QInputDialog QPushButton:hover { background:$hover; }
QMessageBox QPushButton:focus, QInputDialog QPushButton:focus { border:2px solid $focus; }

QFrame#Rail {background:$panel;border-right:1px solid $line;}
QWidget#RailContent {background:$panel;}
QFrame#Surface {background:$panel;border:1px solid $line;border-radius:18px;}
QWidget#Stage, QDialog#Setup {background:$bg;}
QLabel#Wordmark {font-weight:800;font-size:25px;letter-spacing:-1px;}
QLabel#Heading {font-weight:700;font-size:29px;letter-spacing:-0.7px;}
QLabel#Display {font-weight:700;font-size:32px;letter-spacing:-1px;}
QLabel#Title {font-size:18px;font-weight:650;letter-spacing:-0.3px;}
QLabel#Body {font-size:14px;font-weight:500;}
QLabel#Strong {font-weight:650;font-size:14px;}
QLabel#Kicker {font-size:11px;font-weight:700;letter-spacing:1.4px;color:$muted;}
QLabel#Tile {background:$selected;color:$accent;border-radius:12px;}
QLabel#Ray {background:$line;min-height:1px;max-height:1px;}
QLabel#Note {background:$warning_bg;color:$warning;border-radius:10px;padding:12px;}
QLabel#Accent {color:$accent;font-weight:600;font-size:13px;}
QLabel#State {background:$raised;color:$muted;font-size:12px;font-weight:600;border-radius:11px;padding:4px 10px;}
QLabel#State[active="true"] {background:$success_bg;color:$text;}
QLabel#State[alert="true"] {background:$warning_bg;color:$warning;}
QPushButton#Soft,QPushButton#Alert,QPushButton#Primary,QPushButton#Link,QPushButton#Navigation,QPushButton#Choice,QPushButton#Tab {
    border:1px solid $line; border-radius:10px; color:$text; background:$panel;
    padding:9px 14px; font-weight:600; font-size:13px;
}
QPushButton#Soft:hover, QPushButton#Choice:hover {background:$hover;}
QPushButton#Primary {background:$accent;color:$accent_text;border:1px solid $accent;}
QPushButton#Primary:hover {border:1px solid $accent_text;}
QPushButton#Alert {color:$danger;background:$panel;}
QPushButton#Alert:hover {border-color:$danger;}
QPushButton#Link {color:$accent;border:1px solid transparent;background:transparent;padding:6px;}
QPushButton#Link:hover {background:$selected;}
QPushButton#Navigation {font-weight:500;font-size:14px;text-align:left;border:1px solid transparent;background:transparent;padding:12px;}
QPushButton#Navigation:hover, QPushButton#Tab:hover {background:$raised;}
QPushButton#Navigation:checked {color:$accent;background:$selected;font-weight:650;}
QPushButton#Tab {color:$muted;background:$raised;border:1px solid transparent;padding:7px 11px;}
QPushButton#Tab:checked, QPushButton#Choice:checked {color:$accent;border-color:$accent;background:$selected;}
QPushButton#Soft:focus,QPushButton#Choice:focus,QPushButton#Link:focus,QPushButton#Navigation:focus,QPushButton#Tab:focus,QPushButton#Alert:focus {border:1px solid $focus;}
QPushButton#Primary:focus {border:1px solid $text;}
QPushButton#Soft:disabled,QPushButton#Primary:disabled,QPushButton#Alert:disabled,QPushButton#Link:disabled {background:$disabled_bg;color:$disabled_text;border-color:transparent;}
QComboBox#Pick::down-arrow {image:none;}
QComboBox#Pick {background:$raised;border:1px solid $line;border-radius:9px;padding:6px 10px;min-width:112px;font-size:13px;}
QTreeWidget#Stream {font-size:13px;}
QTreeWidget#Stream::item {padding:11px 4px;}
QMenu {background:$panel; color:$text;border:1px solid $line;padding:5px;}
QMenu::item {padding:8px 20px;border-radius:6px;}
QMenu::item:selected {background:$selected;}
QSplitter::handle { background:transparent; width:1px; }
""")


def stylesheet(theme: Theme) -> str:
    return _QSS.substitute(vars(theme))


def current_theme(app=None) -> Theme:
    if app is None:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
    return LIGHT if app and app.property("udb_theme") == "light" else DARK


def apply_theme(app, preference: object = "system") -> Theme:
    """Apply presentation preferences only; this never touches UDB grants."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPalette

    dark_system = False
    try:
        dark_system = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except (AttributeError, RuntimeError):
        pass
    theme = pick_theme(preference, dark_system)
    app.setProperty("udb_theme_preference", normalize_preference(preference))
    if app.property("udb_theme") == theme.name and app.styleSheet() == stylesheet(
        theme
    ):
        return theme
    app.setProperty("udb_theme", theme.name)
    p = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, theme.bg),
        (QPalette.ColorRole.Base, theme.field),
        (QPalette.ColorRole.AlternateBase, theme.panel),
        (QPalette.ColorRole.Text, theme.text),
        (QPalette.ColorRole.WindowText, theme.text),
        (QPalette.ColorRole.Button, theme.panel),
        (QPalette.ColorRole.ButtonText, theme.text),
        (QPalette.ColorRole.Highlight, theme.selected),
        (QPalette.ColorRole.HighlightedText, theme.text),
        (QPalette.ColorRole.PlaceholderText, theme.muted),
    ):
        p.setColor(role, QColor(color))
    app.setPalette(p)
    app.setStyleSheet(stylesheet(theme))
    if not getattr(app, "_udb_theme_hook_installed", False):
        try:

            def on_color_scheme_changed(*_):
                if app.property("udb_theme_preference") != "system":
                    return
                apply_theme(app, "system")
                for window in app.topLevelWidgets():
                    refresh_titlebar = getattr(window, "_update_window_chrome", None)
                    if callable(refresh_titlebar):
                        refresh_titlebar()

            QGuiApplication.styleHints().colorSchemeChanged.connect(
                on_color_scheme_changed
            )
            app._udb_theme_hook_installed = True
            app._udb_color_scheme_callback = on_color_scheme_changed
        except (AttributeError, RuntimeError):
            # Older/unavailable native platforms still use startup detection.
            pass
    # Custom painted buttons, badges and status components use the same palette.
    for widget in app.allWidgets():
        refresh = getattr(widget, "refresh_theme", None)
        if callable(refresh):
            refresh()
        else:
            widget.update()
    return theme
