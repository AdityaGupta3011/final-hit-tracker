from __future__ import annotations

from enum import Enum, auto
from typing import Callable

import cv2
import mss
import numpy as np
from PyQt6.QtCore import Qt, QEventLoop, QPoint, QRect, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.capture import NormalizedROI, resolve_capture_rect
from src.config import load_config, save_config
from src.ui import theme


HANDLE = 10
MIN_SIZE = 12


class DragMode(Enum):
    NONE = auto()
    CREATE = auto()
    MOVE = auto()
    RESIZE_NW = auto()
    RESIZE_N = auto()
    RESIZE_NE = auto()
    RESIZE_E = auto()
    RESIZE_SE = auto()
    RESIZE_S = auto()
    RESIZE_SW = auto()
    RESIZE_W = auto()


def _virtual_geometry() -> QRect:
    geo = QRect()
    for screen in QGuiApplication.screens():
        geo = geo.united(screen.geometry())
    return geo


def _freeze_desktop_pixmap(geo: QRect) -> QPixmap:
    """Capture the full virtual desktop once so calibration is frozen."""
    with mss.MSS() as sct:
        shot = np.asarray(
            sct.grab(
                {
                    "left": int(geo.left()),
                    "top": int(geo.top()),
                    "width": int(geo.width()),
                    "height": int(geo.height()),
                }
            )
        )
    # BGRA -> RGB
    rgb = cv2.cvtColor(shot[:, :, :3], cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    image = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(image)


def _hit_mode(rect: QRect, pos: QPoint) -> DragMode:
    if rect.isNull() or not rect.isValid():
        return DragMode.NONE
    x, y = pos.x(), pos.y()
    l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
    near_l = abs(x - l) <= HANDLE
    near_r = abs(x - r) <= HANDLE
    near_t = abs(y - t) <= HANDLE
    near_b = abs(y - b) <= HANDLE

    if near_t and near_l:
        return DragMode.RESIZE_NW
    if near_t and near_r:
        return DragMode.RESIZE_NE
    if near_b and near_l:
        return DragMode.RESIZE_SW
    if near_b and near_r:
        return DragMode.RESIZE_SE
    if near_t and l <= x <= r:
        return DragMode.RESIZE_N
    if near_b and l <= x <= r:
        return DragMode.RESIZE_S
    if near_l and t <= y <= b:
        return DragMode.RESIZE_W
    if near_r and t <= y <= b:
        return DragMode.RESIZE_E
    if rect.contains(pos):
        return DragMode.MOVE
    return DragMode.NONE


def _cursor_for(mode: DragMode) -> Qt.CursorShape:
    return {
        DragMode.CREATE: Qt.CursorShape.CrossCursor,
        DragMode.MOVE: Qt.CursorShape.SizeAllCursor,
        DragMode.RESIZE_N: Qt.CursorShape.SizeVerCursor,
        DragMode.RESIZE_S: Qt.CursorShape.SizeVerCursor,
        DragMode.RESIZE_E: Qt.CursorShape.SizeHorCursor,
        DragMode.RESIZE_W: Qt.CursorShape.SizeHorCursor,
        DragMode.RESIZE_NW: Qt.CursorShape.SizeFDiagCursor,
        DragMode.RESIZE_SE: Qt.CursorShape.SizeFDiagCursor,
        DragMode.RESIZE_NE: Qt.CursorShape.SizeBDiagCursor,
        DragMode.RESIZE_SW: Qt.CursorShape.SizeBDiagCursor,
    }.get(mode, Qt.CursorShape.CrossCursor)


class ConfirmBar(QWidget):
    """Separate always-on-top window so Save/Cancel clicks are reliable."""

    save_clicked = pyqtSignal()
    cancel_clicked = pyqtSignal()

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setStyleSheet(
            f"background-color: {theme.SURFACE};"
            f"border: 1px solid {theme.BORDER};"
            "border-radius: 14px;"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            f"background-color: transparent; color: {theme.TEXT};"
            f"border: 1px solid {theme.BORDER}; border-radius: 12px;"
            "padding: 10px 18px; font-weight: 600;"
        )
        cancel_btn.clicked.connect(self.cancel_clicked.emit)

        save_btn = QPushButton("Save zone")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setDefault(True)
        save_btn.setStyleSheet(
            f"background-color: {theme.ACCENT}; color: #04120E; border: none;"
            "border-radius: 12px; padding: 10px 18px; font-weight: 600;"
        )
        save_btn.clicked.connect(self.save_clicked.emit)

        layout.addWidget(cancel_btn)
        layout.addWidget(save_btn)
        self.adjustSize()


class ScreenRegionPicker(QWidget):
    """Frozen-desktop snip: drag/resize a box, then Save."""

    accepted_region = pyqtSignal(QRect)
    cancelled = pyqtSignal()

    def __init__(self, frozen: QPixmap, geo: QRect) -> None:
        super().__init__(None)
        self._frozen = frozen
        self._desktop_geo = geo
        self._origin = QPoint()
        self._rect = QRect()
        self._mode = DragMode.NONE
        self._press_pos = QPoint()
        self._press_rect = QRect()
        self._has_selection = False
        self._finished = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(geo)

        self._hint = QLabel(
            "Make a box around the kill icon near centre-right "
            "(2 crossed swords)  ·  snug with a little padding  ·  "
            "Save / Enter  ·  Esc cancel",
            self,
        )
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setStyleSheet(
            f"color: {theme.TEXT};"
            f"background-color: rgba(11, 13, 18, 220);"
            "border-radius: 14px;"
            "padding: 10px 18px;"
            "font-size: 13px;"
            "font-weight: 600;"
        )
        self._hint.adjustSize()
        self._hint.move(max(0, self.width() // 2 - self._hint.width() // 2), 28)

        self._bar = ConfirmBar()
        self._bar.save_clicked.connect(self._accept)
        self._bar.cancel_clicked.connect(self._cancel)
        self._bar.hide()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._bar.hide()
        self._bar.close()
        super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        if self._has_selection:
            mode = _hit_mode(self._rect, pos)
            if mode != DragMode.NONE:
                self._mode = mode
                self._press_pos = pos
                self._press_rect = QRect(self._rect)
                return
        self._mode = DragMode.CREATE
        self._origin = pos
        self._rect = QRect(pos, pos)
        self._has_selection = False
        self._bar.hide()
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._mode == DragMode.NONE:
            if self._has_selection:
                self.setCursor(_cursor_for(_hit_mode(self._rect, pos)))
            else:
                self.setCursor(Qt.CursorShape.CrossCursor)
            return

        if self._mode == DragMode.CREATE:
            self._rect = QRect(self._origin, pos).normalized()
        elif self._mode == DragMode.MOVE:
            delta = pos - self._press_pos
            self._rect = self._press_rect.translated(delta)
            self._clamp_rect()
        else:
            self._resize_from(pos)
            self._clamp_rect()

        self._reposition_bar()
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._mode == DragMode.CREATE:
            self._rect = self._rect.normalized()
            if self._rect.width() >= MIN_SIZE and self._rect.height() >= MIN_SIZE:
                self._has_selection = True
                self._reposition_bar()
                self._bar.show()
                self._bar.raise_()
            else:
                self._rect = QRect()
                self._has_selection = False
                self._bar.hide()
        self._mode = DragMode.NONE
        self.update()

    def _resize_from(self, pos: QPoint) -> None:
        r = QRect(self._press_rect)
        x, y = pos.x(), pos.y()
        mode = self._mode
        if mode in (DragMode.RESIZE_W, DragMode.RESIZE_NW, DragMode.RESIZE_SW):
            r.setLeft(min(x, r.right() - MIN_SIZE))
        if mode in (DragMode.RESIZE_E, DragMode.RESIZE_NE, DragMode.RESIZE_SE):
            r.setRight(max(x, r.left() + MIN_SIZE))
        if mode in (DragMode.RESIZE_N, DragMode.RESIZE_NW, DragMode.RESIZE_NE):
            r.setTop(min(y, r.bottom() - MIN_SIZE))
        if mode in (DragMode.RESIZE_S, DragMode.RESIZE_SW, DragMode.RESIZE_SE):
            r.setBottom(max(y, r.top() + MIN_SIZE))
        self._rect = r.normalized()

    def _clamp_rect(self) -> None:
        bounds = self.rect()
        r = self._rect.normalized()
        if r.width() < MIN_SIZE:
            r.setWidth(MIN_SIZE)
        if r.height() < MIN_SIZE:
            r.setHeight(MIN_SIZE)
        if r.left() < bounds.left():
            r.moveLeft(bounds.left())
        if r.top() < bounds.top():
            r.moveTop(bounds.top())
        if r.right() > bounds.right():
            r.moveRight(bounds.right())
        if r.bottom() > bounds.bottom():
            r.moveBottom(bounds.bottom())
        self._rect = r

    def _reposition_bar(self) -> None:
        if self._rect.isNull():
            return
        # Place confirm bar in global screen coords under the selection.
        global_bottom_left = self.mapToGlobal(self._rect.bottomLeft())
        x = global_bottom_left.x() + self._rect.width() // 2 - self._bar.width() // 2
        y = global_bottom_left.y() + 16
        desktop = self._desktop_geo
        if y + self._bar.height() > desktop.bottom() - 8:
            top_left = self.mapToGlobal(self._rect.topLeft())
            y = top_left.y() - self._bar.height() - 16
        x = max(desktop.left() + 8, min(x, desktop.right() - self._bar.width() - 8))
        y = max(desktop.top() + 8, min(y, desktop.bottom() - self._bar.height() - 8))
        self._bar.move(x, y)
        self._hint.move(max(0, self.width() // 2 - self._hint.width() // 2), 28)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        # Frozen desktop snapshot
        painter.drawPixmap(0, 0, self._frozen)
        # Dim everything
        painter.fillRect(self.rect(), QColor(0, 0, 0, 150))
        if self._rect.isValid() and self._rect.width() > 1 and self._rect.height() > 1:
            # Reveal frozen pixels inside the selection (undim)
            painter.drawPixmap(self._rect, self._frozen, self._rect)
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect.adjusted(0, 0, -1, -1))
            painter.setBrush(QColor(theme.ACCENT))
            painter.setPen(Qt.PenStyle.NoPen)
            for hx, hy in (
                (self._rect.left(), self._rect.top()),
                (self._rect.right(), self._rect.top()),
                (self._rect.left(), self._rect.bottom()),
                (self._rect.right(), self._rect.bottom()),
            ):
                painter.drawRect(hx - 4, hy - 4, 8, 8)

    def _screen_rect(self) -> QRect | None:
        if not self._has_selection or self._rect.width() < MIN_SIZE:
            return None
        top_left = self.mapToGlobal(self._rect.topLeft())
        return QRect(top_left, self._rect.size())

    def _accept(self) -> None:
        if self._finished:
            return
        screen_rect = self._screen_rect()
        if screen_rect is None:
            return
        self._finished = True
        self._bar.hide()
        self.accepted_region.emit(screen_rect)
        self.close()

    def _cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._bar.hide()
        self.cancelled.emit()
        self.close()


def save_client_pixel_roi(
    left: int,
    top: int,
    width: int,
    height: int,
    ref_width: int | None = None,
    ref_height: int | None = None,
) -> tuple[bool, str]:
    """
    Save ROI from pixels in the saved profile coordinate space
    (reference_resolution), which is what snip calibration writes.
    """
    config = load_config()
    ref = config.get("reference_resolution", {})
    rw = int(ref_width or ref.get("width") or 2560)
    rh = int(ref_height or ref.get("height") or 1440)
    rw = max(1, rw)
    rh = max(1, rh)

    width = max(1, width)
    height = max(1, height)
    left = max(0, min(left, rw - 1))
    top = max(0, min(top, rh - 1))
    width = min(width, rw - left)
    height = min(height, rh - top)

    roi = NormalizedROI(
        x=left / rw,
        y=top / rh,
        w=width / rw,
        h=height / rh,
    )
    config["reference_resolution"] = {"width": rw, "height": rh}
    config["roi"] = roi.to_dict()
    save_config(config)
    return (
        True,
        f"Saved {width}×{height} at ({left}, {top}) "
        f"on profile {rw}×{rh}.",
    )


def _save_screen_roi(screen_rect: QRect) -> tuple[bool, str]:
    config = load_config()
    title = config.get("window_title_substring", "Marvel Rivals")
    with mss.MSS() as sct:
        client, _source = resolve_capture_rect(sct, title)

    sel_left = screen_rect.left()
    sel_top = screen_rect.top()
    sel_right = screen_rect.x() + screen_rect.width()
    sel_bottom = screen_rect.y() + screen_rect.height()

    inter_left = max(sel_left, client.left)
    inter_top = max(sel_top, client.top)
    inter_right = min(sel_right, client.right)
    inter_bottom = min(sel_bottom, client.bottom)

    if inter_right - inter_left < MIN_SIZE or inter_bottom - inter_top < MIN_SIZE:
        return (
            False,
            "That box is outside the Marvel Rivals window. "
            "Select a region over the game, then try again.",
        )

    # Normalize against the live game client so the zone scales correctly.
    # Keep the user's chosen reference_resolution for template scaling.
    left = inter_left - client.left
    top = inter_top - client.top
    width = inter_right - inter_left
    height = inter_bottom - inter_top
    cw = max(1, client.width)
    ch = max(1, client.height)
    roi = NormalizedROI(
        x=left / cw,
        y=top / ch,
        w=width / cw,
        h=height / ch,
    )
    config["roi"] = roi.to_dict()
    save_config(config)
    ref = config.get("reference_resolution", {})
    rw = int(ref.get("width", cw))
    rh = int(ref.get("height", ch))
    return (
        True,
        f"Saved {width}×{height} at ({left}, {top}) on the game window. "
        f"Profile resolution stays {rw}×{rh}.",
    )


class PixelRoiDialog(QDialog):
    """Edit the saved detection zone as pixels (same profile snip calibration writes)."""

    def __init__(self, font_family: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Hardcode detection pixels")
        self.setModal(True)
        self.setStyleSheet(theme.app_stylesheet(font_family))
        self.setMinimumWidth(400)

        config = load_config()
        ref = config.get("reference_resolution", {"width": 2560, "height": 1440})
        rw = max(1, int(ref.get("width", 2560)))
        rh = max(1, int(ref.get("height", 1440)))
        roi = NormalizedROI.from_dict(config["roi"])

        cur_l = int(round(roi.x * rw))
        cur_t = int(round(roi.y * rh))
        cur_w = max(1, int(round(roi.w * rw)))
        cur_h = max(1, int(round(roi.h * rh)))

        title_lbl = QLabel("Hardcode pixels")
        title_lbl.setObjectName("brand")
        hint = QLabel(
            f"These match your saved snip profile ({rw}×{rh}), origin top-left of the "
            "game window. Closing and reopening the app keeps the same values "
            f"in config.json."
        )
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)

        self.left_spin = QSpinBox()
        self.top_spin = QSpinBox()
        self.width_spin = QSpinBox()
        self.height_spin = QSpinBox()
        for spin, value, maximum in (
            (self.left_spin, cur_l, max(0, rw - 1)),
            (self.top_spin, cur_t, max(0, rh - 1)),
            (self.width_spin, cur_w, rw),
            (self.height_spin, cur_h, rh),
        ):
            spin.setRange(0 if spin in (self.left_spin, self.top_spin) else 1, maximum)
            spin.setValue(value)

        form = QFormLayout()
        form.addRow("Left (px)", self.left_spin)
        form.addRow("Top (px)", self.top_spin)
        form.addRow("Width (px)", self.width_spin)
        form.addRow("Height (px)", self.height_spin)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("ghost")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(save_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(title_lbl)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addLayout(buttons)

        self._ref_w = rw
        self._ref_h = rh

    def _save(self) -> None:
        ok, message = save_client_pixel_roi(
            self.left_spin.value(),
            self.top_spin.value(),
            self.width_spin.value(),
            self.height_spin.value(),
            ref_width=self._ref_w,
            ref_height=self._ref_h,
        )
        if ok:
            QMessageBox.information(self, "Saved", message)
            self.accept()
        else:
            QMessageBox.warning(self, "Could not save", message)


class CalibrateIntroDialog(QDialog):
    """Short calibration guide before the frozen snip starts."""

    def __init__(self, font_family: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Calibrate detection zone")
        self.setModal(True)
        self.setStyleSheet(theme.app_stylesheet(font_family))
        self.setMinimumWidth(440)

        title = QLabel("Calibrate detection zone")
        title.setObjectName("brand")

        body = QLabel(
            "Make a box around the kill icon that shows up near the centre-right "
            "of your screen (the one with 2 crossed swords).\n\n"
            "Fit the box snug around the icon, but leave a little padding around it "
            "so the detector still works when the icon blooms or shifts slightly.\n\n"
            "Have Marvel Rivals visible, then click Continue to freeze the screen "
            "and draw the box."
        )
        body.setObjectName("subtitle")
        body.setWordWrap(True)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("ghost")
        cancel_btn.clicked.connect(self.reject)
        continue_btn = QPushButton("Continue")
        continue_btn.setObjectName("primary")
        continue_btn.clicked.connect(self.accept)
        continue_btn.setDefault(True)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(continue_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(title)
        layout.addWidget(body)
        layout.addLayout(buttons)


class CalibrateDialog:
    """Shows guidance, then launches a frozen-screen snip picker."""

    def __init__(
        self,
        font_family: str,
        parent: QWidget | None = None,
        on_saved: Callable[[], None] | None = None,
    ) -> None:
        self._font_family = font_family
        self._parent = parent
        self._on_saved = on_saved
        self._result = 0

    def exec(self) -> int:
        app = QApplication.instance()
        if app is None:
            return 0

        intro = CalibrateIntroDialog(self._font_family, parent=self._parent)
        if intro.exec() != QDialog.DialogCode.Accepted:
            return 0

        parent = self._parent
        was_visible = False
        if parent is not None:
            was_visible = parent.isVisible()
            parent.hide()
            QApplication.processEvents()

        geo = _virtual_geometry()
        try:
            frozen = _freeze_desktop_pixmap(geo)
        except Exception as exc:  # noqa: BLE001
            if parent is not None and was_visible:
                parent.show()
            QMessageBox.warning(parent, "Capture failed", str(exc))
            return 0

        picker = ScreenRegionPicker(frozen, geo)
        loop = QEventLoop()
        self._result = 0

        def restore_parent() -> None:
            if parent is not None and was_visible:
                parent.show()
                parent.raise_()

        def on_accept(rect: QRect) -> None:
            restore_parent()
            ok, message = _save_screen_roi(rect)
            if ok:
                if self._on_saved is not None:
                    self._on_saved()
                QMessageBox.information(parent, "Saved", message)
                self._result = 1
            else:
                QMessageBox.warning(parent, "Could not save zone", message)
                self._result = 0
            loop.quit()

        def on_cancel() -> None:
            restore_parent()
            self._result = 0
            loop.quit()

        picker.accepted_region.connect(on_accept)
        picker.cancelled.connect(on_cancel)
        picker.show()
        picker.raise_()
        picker.activateWindow()
        loop.exec()
        picker.deleteLater()
        return self._result
