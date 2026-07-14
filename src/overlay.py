from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QPoint
from PyQt6.QtGui import QFont, QMouseEvent, QPainter, QColor, QPen, QPaintEvent
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from src.ui import theme

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

user32 = ctypes.windll.user32
GetWindowLong = user32.GetWindowLongW
SetWindowLong = user32.SetWindowLongW
GetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int]
GetWindowLong.restype = ctypes.c_long
SetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
SetWindowLong.restype = ctypes.c_long


class OverlayBridge(QObject):
    count_changed = pyqtSignal(int)
    status_changed = pyqtSignal(str)


class FinalHitOverlay(QWidget):
    """Clean floating count HUD — drag when unlocked."""

    def __init__(
        self,
        bridge: OverlayBridge,
        font_family: str,
        initial_x: int = 40,
        initial_y: int = 40,
        click_through: bool = True,
        on_moved: Callable[[int, int], None] | None = None,
    ) -> None:
        super().__init__()
        self.bridge = bridge
        self._font_family = font_family
        self._click_through = click_through
        self._on_moved = on_moved
        self._drag_offset: QPoint | None = None
        self._count = 0

        self.setWindowTitle("Final Hits")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumWidth(140)

        self.caption = QLabel("FINAL HITS")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setFont(theme.font(font_family, 9, QFont.Weight.DemiBold))
        self.caption.setStyleSheet(
            f"color: {theme.ACCENT};"
            "background: transparent;"
            "letter-spacing: 3px;"
            "padding: 0;"
        )

        self.count_label = QLabel("0")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setFont(theme.font(font_family, 48, QFont.Weight.Bold))
        self.count_label.setStyleSheet(
            f"color: {theme.TEXT};"
            "background: transparent;"
            "padding: 0;"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(2)
        layout.addWidget(self.caption)
        layout.addWidget(self.count_label)

        self.move(initial_x, initial_y)
        self.bridge.count_changed.connect(self.set_count)
        QTimer.singleShot(0, self._apply_click_through)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(42, 49, 68, 200), 1))
        painter.setBrush(QColor(11, 13, 18, 215))
        painter.drawRoundedRect(rect, 20, 20)
        super().paintEvent(event)

    def set_count(self, count: int) -> None:
        self._count = count
        self.count_label.setText(str(count))

    def set_click_through(self, enabled: bool) -> None:
        self._click_through = enabled
        self._apply_click_through()

    def _hwnd(self) -> int:
        return int(self.winId())

    def _apply_click_through(self) -> None:
        hwnd = self._hwnd()
        style = GetWindowLong(hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self._click_through:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        SetWindowLong(hwnd, GWL_EXSTYLE, style)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._click_through:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._click_through or self._drag_offset is None:
            return
        if event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(pos)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._on_moved is not None:
            self._on_moved(self.x(), self.y())
        self._drag_offset = None
