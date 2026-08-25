"""Palette, fonts and stylesheet, transcribed from the Figma design.

Colour names and values come from design/figma_index.css; the surface and
border alphas come from the inline styles in design/figma_App.tsx.
"""

from __future__ import annotations

from PyQt5.QtGui import QColor, QFontDatabase

from bpmon_shared.core import ASSET_DIR

# @theme block of design/figma_index.css
NAVY_950 = "#050c1a"
NAVY_900 = "#0a1628"
SLATE_300 = "#b0c4d8"
SLATE_200 = "#d4e2ef"
SLATE_100 = "#eaf2f8"

CRIMSON = "#e8375a"
AMBER = "#f5a623"
EMERALD = "#2ec99e"
BLUE_SOFT = "#4a9eff"

# Card surfaces: rgba(255,255,255,0.03) on a #050c1a background, with a
# rgba(255,255,255,0.07) hairline border.
SURFACE = "rgba(255, 255, 255, 0.03)"
SURFACE_STRONG = "rgba(255, 255, 255, 0.06)"
BORDER = "rgba(255, 255, 255, 0.07)"
BORDER_STRONG = "rgba(255, 255, 255, 0.12)"

FONT_SANS = "DM Sans"
FONT_MONO = "DM Mono"
FONT_SANS_FALLBACK = "DejaVu Sans"
FONT_MONO_FALLBACK = "DejaVu Sans Mono"


def muted(alpha: float) -> str:
    """The design tints #b0c4d8 by alpha for every secondary label."""

    return f"rgba(176, 196, 216, {alpha})"


def tint(hex_color: str, alpha: float) -> str:
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"


def load_fonts() -> tuple[str, str]:
    """Register the bundled DM fonts. Returns the (sans, mono) families.

    The design calls for DM Sans and DM Mono, which are not system fonts here,
    so they ship in assets/fonts and are loaded into Qt at runtime — no
    system-wide install and no sudo. Falls back to DejaVu if a file is
    missing, which changes the typography but not the layout.
    """

    for filename in ("DMSans.ttf", "DMMono-Regular.ttf", "DMMono-Medium.ttf"):
        path = ASSET_DIR / "fonts" / filename
        if path.exists():
            QFontDatabase.addApplicationFont(str(path))

    families = set(QFontDatabase().families())
    sans = FONT_SANS if FONT_SANS in families else FONT_SANS_FALLBACK
    mono = FONT_MONO if FONT_MONO in families else FONT_MONO_FALLBACK

    return sans, mono


def stylesheet(sans: str, mono: str) -> str:
    return f"""
    QWidget {{
        background: transparent;
        color: {SLATE_200};
        font-family: "{sans}";
        font-size: 12px;
    }}

    QMainWindow, #root {{
        background: {NAVY_950};
    }}

    #sidebar {{
        background: rgba(255, 255, 255, 0.015);
        border-right: 1px solid {BORDER};
    }}

    #sidebarHeader, #topBar {{
        border-bottom: 1px solid {BORDER};
    }}

    #card {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}

    #pill {{
        background: {SURFACE_STRONG};
        border: 1px solid {BORDER};
        border-radius: 8px;
    }}

    QLabel#sectionLabel {{
        font-family: "{mono}";
        font-size: 11px;
        letter-spacing: 2px;
        color: {muted(0.45)};
    }}

    QLabel#mutedLabel {{
        font-family: "{mono}";
        font-size: 11px;
        color: {muted(0.35)};
    }}

    QLabel#fieldLabel {{
        font-family: "{mono}";
        font-size: 11px;
        letter-spacing: 1px;
        color: {muted(0.5)};
    }}

    QLabel#logoText {{
        font-size: 13px;
        font-weight: 600;
        color: {SLATE_100};
    }}

    QPushButton#navButton {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 9px 12px;
        text-align: left;
        font-family: "{mono}";
        font-size: 12px;
        color: {muted(0.4)};
    }}

    QPushButton#navButton:hover {{
        background: rgba(255, 255, 255, 0.04);
        color: {SLATE_200};
    }}

    QPushButton#navButton:checked {{
        background: {tint(CRIMSON, 0.12)};
        border: 1px solid {tint(CRIMSON, 0.25)};
        color: {SLATE_100};
    }}

    QPushButton#primaryButton {{
        background: {CRIMSON};
        border: none;
        border-radius: 12px;
        padding: 12px 18px;
        font-family: "{mono}";
        font-size: 13px;
        font-weight: 500;
        color: white;
    }}

    QPushButton#primaryButton:hover {{
        background: #f26080;
    }}

    QPushButton#primaryButton:disabled {{
        background: rgba(232, 55, 90, 0.25);
        color: {muted(0.35)};
    }}

    QPushButton#ghostButton {{
        background: {SURFACE_STRONG};
        border: 1px solid {BORDER_STRONG};
        border-radius: 12px;
        padding: 12px 18px;
        font-family: "{mono}";
        font-size: 13px;
        color: {SLATE_200};
    }}

    QPushButton#ghostButton:hover {{
        background: rgba(255, 255, 255, 0.1);
    }}

    QPushButton#ghostButton:disabled {{
        color: {muted(0.3)};
        border-color: {BORDER};
    }}

    QLineEdit, QComboBox {{
        background: {SURFACE_STRONG};
        border: 1px solid {BORDER_STRONG};
        border-radius: 8px;
        padding: 8px 10px;
        font-family: "{mono}";
        font-size: 13px;
        color: {SLATE_100};
        selection-background-color: {tint(CRIMSON, 0.5)};
    }}

    QLineEdit:focus, QComboBox:focus {{
        border: 1px solid {tint(CRIMSON, 0.5)};
    }}

    QLineEdit:disabled, QComboBox:disabled {{
        color: {muted(0.35)};
    }}

    QComboBox::drop-down {{
        border: none;
        width: 22px;
    }}

    QComboBox QAbstractItemView {{
        background: {NAVY_900};
        border: 1px solid {BORDER_STRONG};
        selection-background-color: {tint(CRIMSON, 0.25)};
        color: {SLATE_200};
        outline: none;
    }}

    QCheckBox {{
        font-family: "{mono}";
        font-size: 12px;
        color: {muted(0.6)};
        spacing: 8px;
    }}

    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 4px;
        border: 1px solid {BORDER_STRONG};
        background: {SURFACE_STRONG};
    }}

    QCheckBox::indicator:checked {{
        background: {CRIMSON};
        border: 1px solid {CRIMSON};
    }}

    QPlainTextEdit#logPane {{
        background: rgba(0, 0, 0, 0.25);
        border: 1px solid {BORDER};
        border-radius: 12px;
        padding: 8px;
        font-family: "{mono}";
        font-size: 11px;
        color: {muted(0.55)};
    }}

    QScrollArea {{
        border: none;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 0;
    }}

    QScrollBar::handle:vertical {{
        background: rgba(255, 255, 255, 0.12);
        border-radius: 3px;
        min-height: 30px;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0;
    }}
    """
