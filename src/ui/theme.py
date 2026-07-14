from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QColor, QFont, QFontDatabase

from src.paths import resource_root

# Revolut-inspired: deep charcoal base, bright surfacing, teal money accent.
BG = "#0B0D12"
SURFACE = "#151821"
SURFACE_RAISED = "#1C2030"
BORDER = "#2A3144"
TEXT = "#F4F6FB"
TEXT_MUTED = "#8B93A7"
ACCENT = "#00D4A1"
ACCENT_DIM = "#00A87F"
DANGER = "#FF5A5F"
WARNING = "#F5A524"


def load_fonts() -> str:
    """Load Outfit if present; otherwise fall back to a clean Windows face."""
    fonts_dir = resource_root() / "assets" / "fonts"
    loaded = []
    if fonts_dir.exists():
        for name in ("Outfit-Medium.ttf", "Outfit-SemiBold.ttf", "Outfit-Bold.ttf"):
            path = fonts_dir / name
            if path.exists():
                fid = QFontDatabase.addApplicationFont(str(path))
                if fid >= 0:
                    families = QFontDatabase.applicationFontFamilies(fid)
                    if families:
                        loaded.append(families[0])
    if loaded:
        return loaded[0]
    # Bahnschrift is geometric / Revolut-adjacent on modern Windows.
    return "Bahnschrift"


def font(family: str, size: int, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    f = QFont(family, size)
    f.setWeight(weight)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def qcolor(hex_color: str) -> QColor:
    return QColor(hex_color)


def app_stylesheet(family: str) -> str:
    return f"""
    QWidget {{
        background-color: {BG};
        color: {TEXT};
        font-family: "{family}";
        font-size: 14px;
    }}
    QMainWindow, QDialog {{
        background-color: {BG};
    }}
    QLabel#brand {{
        color: {TEXT};
        font-size: 22px;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}
    QLabel#subtitle {{
        color: {TEXT_MUTED};
        font-size: 13px;
    }}
    QLabel#statValue {{
        color: {TEXT};
        font-size: 56px;
        font-weight: 700;
    }}
    QLabel#statLabel {{
        color: {TEXT_MUTED};
        font-size: 12px;
        font-weight: 600;
        letter-spacing: 1px;
        text-transform: uppercase;
    }}
    QLabel#statusPill {{
        background-color: {SURFACE_RAISED};
        color: {TEXT_MUTED};
        border-radius: 14px;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: 600;
    }}
    QFrame#card {{
        background-color: {BG};
        border: none;
        border-radius: 0px;
    }}
    QPushButton {{
        background-color: {SURFACE_RAISED};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 14px;
        padding: 14px 18px;
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: #24293A;
    }}
    QPushButton:pressed {{
        background-color: #1A1F2E;
    }}
    QPushButton:disabled {{
        color: #565E73;
        background-color: #12151E;
        border-color: #1E2433;
    }}
    QPushButton#primary {{
        background-color: {ACCENT};
        color: #04120E;
        border: none;
    }}
    QPushButton#primary:hover {{
        background-color: #2BE0B2;
    }}
    QPushButton#primary:disabled {{
        background-color: #1A4F42;
        color: #6A9A8D;
    }}
    QPushButton#danger {{
        background-color: transparent;
        color: {DANGER};
        border: 1px solid {DANGER};
    }}
    QPushButton#danger:hover {{
        background-color: rgba(255, 90, 95, 0.12);
    }}
    QPushButton#ghost {{
        background-color: transparent;
        border: 1px solid {BORDER};
    }}
    QComboBox {{
        background-color: {SURFACE_RAISED};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 14px;
        padding: 12px 14px;
        font-size: 14px;
        font-weight: 600;
    }}
    QComboBox:hover {{
        background-color: #24293A;
    }}
    QComboBox:disabled {{
        color: #565E73;
        background-color: #12151E;
        border-color: #1E2433;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 28px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {SURFACE};
        color: {TEXT};
        border: 1px solid {BORDER};
        selection-background-color: {SURFACE_RAISED};
        outline: none;
    }}
    """
