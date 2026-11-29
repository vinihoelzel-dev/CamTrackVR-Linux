"""Reusable widgets: status pill, tracker table, metric tiles, OSC log."""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import types as T
from .theme import (
    ACCENT,
    BORDER,
    ERROR,
    IDLE,
    OK,
    PANEL_ALT,
    SEVERITY_COLORS,
    TEXT,
    TEXT_DIM,
    WARN,
    mono_font,
    tracker_color,
)


class StatusPill(QLabel):
    """Coloured pill showing the primary status flag."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("OFFLINE", parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(190)
        self.set_status(None)

    def set_status(self, flag: T.StatusFlag | None) -> None:
        if flag is None:
            text, color = "OFFLINE", IDLE
        else:
            text, color = flag.label.upper(), SEVERITY_COLORS.get(flag.severity, IDLE)
        self.setText(f"  {text}  ")
        self.setStyleSheet(
            f"background: {color}22; color: {color}; border: 1px solid {color}66;"
            "border-radius: 11px; padding: 4px 12px; font-weight: 700;"
            "font-size: 11px; letter-spacing: 0.6px;"
        )


class MetricTile(QFrame):
    """Small caption + monospace value tile."""

    def __init__(self, caption: str, value: str = "--", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricTile")
        self.setStyleSheet(
            f"#metricTile {{ background: {PANEL_ALT}; border: 1px solid {BORDER};"
            "border-radius: 7px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 7)
        layout.setSpacing(1)
        self._caption = QLabel(caption.upper())
        self._caption.setStyleSheet(
            f"color: {TEXT_DIM}; font-size: 9px; letter-spacing: 0.9px; font-weight: 600;"
        )
        self._value = QLabel(value)
        self._value.setFont(mono_font(11, bold=True))
        self._value.setStyleSheet(f"color: {TEXT};")
        layout.addWidget(self._caption)
        layout.addWidget(self._value)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: str, color: str | None = None) -> None:
        self._value.setText(value)
        self._value.setStyleSheet(f"color: {color or TEXT};")


class MetricStrip(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(7)
        self._tiles: dict[str, MetricTile] = {}

    def add(self, key: str, caption: str) -> MetricTile:
        tile = MetricTile(caption)
        self._tiles[key] = tile
        self._layout.addWidget(tile)
        return tile

    def set(self, key: str, value: str, color: str | None = None) -> None:
        tile = self._tiles.get(key)
        if tile is not None:
            tile.set_value(value, color)


class KeyValueGrid(QWidget):
    """Two-column key/value readout with stable row positions."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(14)
        self._grid.setVerticalSpacing(4)
        self._grid.setColumnStretch(1, 1)
        self._rows: dict[str, QLabel] = {}
        self._row = 0

    def add(self, key: str, label: str | None = None) -> QLabel:
        name = QLabel(label or key)
        name.setStyleSheet(f"color: {TEXT_DIM};")
        value = QLabel("--")
        value.setFont(mono_font(9))
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._grid.addWidget(name, self._row, 0)
        self._grid.addWidget(value, self._row, 1)
        self._rows[key] = value
        self._row += 1
        return value

    def set(self, key: str, text: str, color: str | None = None) -> None:
        value = self._rows.get(key)
        if value is None:
            return
        value.setText(text)
        value.setStyleSheet(f"color: {color or TEXT};")


class TrackerTable(QTableWidget):
    HEADERS = ("#", "Tracker", "X (m)", "Y (m)", "Z (m)", "Pitch", "Yaw", "Roll", "Conf", "State")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(len(self.HEADERS) - 1, QHeaderView.ResizeMode.Stretch)
        self.setFont(mono_font(9))
        self.verticalHeader().setDefaultSectionSize(26)

    def update_from(self, trackers: T.TrackerSet | None) -> None:
        if trackers is None or not trackers.samples:
            self.setRowCount(0)
            return
        samples = sorted(trackers.samples.values(), key=lambda s: s.tracker_id)
        if self.rowCount() != len(samples):
            self.setRowCount(len(samples))
        for row, sample in enumerate(samples):
            role_color = tracker_color(sample.role.value).name()
            values = (
                str(sample.tracker_id),
                sample.role.label,
                f"{sample.position[0]:+.3f}",
                f"{sample.position[1]:+.3f}",
                f"{sample.position[2]:+.3f}",
                f"{sample.euler_deg[0]:+.1f}",
                f"{sample.euler_deg[1]:+.1f}",
                f"{sample.euler_deg[2]:+.1f}",
                f"{sample.confidence:.2f}",
                self._state_text(sample),
            )
            for col, text in enumerate(values):
                item = self.item(row, col)
                if item is None:
                    item = QTableWidgetItem()
                    self.setItem(row, col, item)
                item.setText(text)
                if col in (0, 1):
                    item.setForeground(QBrush(QColor(role_color)))
                elif col == 8:
                    color = OK if sample.confidence >= 0.5 else WARN if sample.confidence >= 0.3 else ERROR
                    item.setForeground(QBrush(QColor(color)))
                elif col == 9:
                    color = OK if sample.valid and not sample.stale else WARN if sample.valid else ERROR
                    item.setForeground(QBrush(QColor(color)))
                else:
                    item.setForeground(QBrush(QColor(TEXT)))

    @staticmethod
    def _state_text(sample: T.TrackerSample) -> str:
        if not sample.valid:
            return "dropped"
        if sample.stale:
            return f"stale {sample.age_s * 1000:.0f}ms"
        if sample.note:
            return sample.note[:38]
        return "live"


class OscLogTable(QTableWidget):
    HEADERS = ("Time", "Address", "X", "Y", "Z", "Status")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setFont(mono_font(9))
        self.verticalHeader().setDefaultSectionSize(22)

    def update_from(self, rows: Iterable[dict], clock_start: float = 0.0) -> None:
        rows = list(rows)[-12:][::-1]
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            t = float(row.get("time", 0.0))
            stamp = f"{t - clock_start:8.2f}" if clock_start else f"{t:8.2f}"
            values = (
                stamp,
                str(row.get("address", "")),
                f"{float(row.get('x', 0.0)):+.3f}",
                f"{float(row.get('y', 0.0)):+.3f}",
                f"{float(row.get('z', 0.0)):+.3f}",
                "test" if row.get("test_mode") else ("ok" if row.get("ok") else "error"),
            )
            for c, text in enumerate(values):
                item = self.item(r, c)
                if item is None:
                    item = QTableWidgetItem()
                    self.setItem(r, c, item)
                item.setText(text)
                if c == 5:
                    color = ACCENT if row.get("test_mode") else (OK if row.get("ok") else ERROR)
                    item.setForeground(QBrush(QColor(color)))
                elif c == 1:
                    item.setForeground(QBrush(QColor(TEXT)))
                else:
                    item.setForeground(QBrush(QColor(TEXT_DIM)))


class CheckTable(QTableWidget):
    HEADERS = ("Check", "Result", "Detail")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.setFont(mono_font(9))
        self.verticalHeader().setDefaultSectionSize(24)

    def set_checks(self, checks: Iterable) -> None:
        checks = list(checks)
        self.setRowCount(len(checks))
        for r, check in enumerate(checks):
            values = (str(getattr(check, "name", "")), "PASS" if check.passed else "FAIL",
                      str(getattr(check, "message", "")))
            for c, text in enumerate(values):
                item = self.item(r, c)
                if item is None:
                    item = QTableWidgetItem()
                    self.setItem(r, c, item)
                item.setText(text)
                if c == 1:
                    color = OK if check.passed else (ERROR if getattr(check, "critical", True) else WARN)
                    item.setForeground(QBrush(QColor(color)))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                else:
                    item.setForeground(QBrush(QColor(TEXT if c == 0 else TEXT_DIM)))


def divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet(f"color: {BORDER}; background: {BORDER}; max-height: 1px;")
    return line


def section_label(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setStyleSheet(
        f"color: {TEXT_DIM}; font-size: 10px; font-weight: 700; letter-spacing: 1px;"
    )
    return label


def bold_label(text: str, color: str = TEXT, size: int = 13) -> QLabel:
    label = QLabel(text)
    font = QFont("Segoe UI", size)
    font.setBold(True)
    label.setFont(font)
    label.setStyleSheet(f"color: {color};")
    return label
