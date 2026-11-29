"""Dark theme, colours and small drawing helpers shared by the UI."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

# Palette -------------------------------------------------------------------
BG = "#0e1116"
PANEL = "#161b22"
PANEL_ALT = "#1c232c"
BORDER = "#2b3440"
TEXT = "#d7dee8"
TEXT_DIM = "#8b98a9"
ACCENT = "#4cc2ff"
OK = "#3ecf8e"
WARN = "#f5b544"
ERROR = "#ff6b6b"
IDLE = "#5c6b7d"

TRACKER_COLORS = {
    "hip": "#f5b544",
    "left_foot": "#4cc2ff",
    "right_foot": "#c792ea",
    "chest": "#3ecf8e",
    "left_knee": "#ff9f43",
    "right_knee": "#ff7ab6",
    "left_elbow": "#8fd3ff",
    "right_elbow": "#b8a1ff",
}

SEVERITY_COLORS = {
    "ok": OK,
    "warn": WARN,
    "error": ERROR,
    "busy": ACCENT,
    "idle": IDLE,
}

STYLESHEET = f"""
QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: "Inter", "Noto Sans", "DejaVu Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}}
QMainWindow, QDialog {{ background: {BG}; }}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    background: {PANEL};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_DIM};
    padding: 8px 16px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background: {PANEL};
    color: {TEXT};
    border-color: {BORDER};
    border-bottom-color: {PANEL};
}}
QTabBar::tab:hover {{ color: {TEXT}; }}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    margin-top: 18px;
    padding: 12px 10px 10px 10px;
    background: {PANEL_ALT};
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {TEXT_DIM};
    text-transform: uppercase;
    font-size: 11px;
    letter-spacing: 1px;
}}
QPushButton {{
    background: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 7px 14px;
    color: {TEXT};
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #10151b; }}
QPushButton:disabled {{ color: #55606e; border-color: #232a33; }}
QPushButton#primary {{
    background: {ACCENT};
    border-color: {ACCENT};
    color: #04121c;
    font-weight: 700;
}}
QPushButton#primary:hover {{ background: #6fd0ff; }}
QPushButton#danger {{
    background: #3a1418;
    border-color: {ERROR};
    color: #ffb3b3;
    font-weight: 700;
}}
QPushButton#danger:hover {{ background: #4d1a20; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: #0b0f14;
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 5px 7px;
    selection-background-color: {ACCENT};
    selection-color: #04121c;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {ACCENT};
}}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background: {PANEL};
    border: 1px solid {BORDER};
    selection-background-color: {PANEL_ALT};
}}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{
    width: 15px; height: 15px;
    border: 1px solid {BORDER};
    border-radius: 3px;
    background: #0b0f14;
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QSlider::groove:horizontal {{
    height: 4px; background: #0b0f14; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 13px; margin: -6px 0; border-radius: 6px;
}}
QTableWidget {{
    background: #0b0f14;
    alternate-background-color: #10151c;
    gridline-color: #222a34;
    border: 1px solid {BORDER};
    border-radius: 6px;
    selection-background-color: #1d3446;
    selection-color: {TEXT};
}}
QHeaderView::section {{
    background: {PANEL_ALT};
    color: {TEXT_DIM};
    border: none;
    border-right: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 600;
}}
QListWidget {{
    background: #0b0f14;
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 8px 10px;
    border-radius: 5px;
    color: {TEXT_DIM};
}}
QListWidget::item:selected {{
    background: #1d3446;
    color: {TEXT};
}}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2b3440; border-radius: 5px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: #3b4757; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; color: {TEXT_DIM}; }}
QSplitter::handle {{ background: {BORDER}; }}
QToolTip {{
    background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {BORDER};
    padding: 4px 6px;
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    font = QFont()
    font.setFamilies(["Inter", "Noto Sans", "DejaVu Sans", "Segoe UI"])
    font.setPointSize(9)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)


def color(value: str) -> QColor:
    return QColor(value)


def mono_font(size: int = 9, bold: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", "Consolas"])
    font.setPointSize(size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setBold(bold)
    return font


def tracker_color(role: str) -> QColor:
    return QColor(TRACKER_COLORS.get(role, ACCENT))
