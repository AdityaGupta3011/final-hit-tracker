from __future__ import annotations

import threading
import time
from enum import Enum, auto
from typing import Any

import mss
from PyQt6.QtCore import Qt, pyqtSignal, QObject
from PyQt6.QtGui import QFont, QFontMetrics
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.capture import (
    NormalizedROI,
    grab_bgr,
    is_likely_protected_frame,
    resolve_capture_rect,
)
from src.config import get_template_paths, load_config, save_config
from src.detector import FinalHitDetector
from src.overlay import FinalHitOverlay, OverlayBridge
from src.ui import theme
from src.ui.calibrate_dialog import CalibrateDialog, PixelRoiDialog


RESOLUTION_PRESETS: list[tuple[str, int, int]] = [
    ("1080p (1920 x 1080)", 1920, 1080),
    ("1440p (2560 x 1440)", 2560, 1440),
    ("2160p (3840 x 2160)", 3840, 2160),
]


class TrackerState(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()


class TrackerController(QObject):
    count_changed = pyqtSignal(int)
    state_changed = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._detector: FinalHitDetector | None = None
        self._state = TrackerState.IDLE

    @property
    def state(self) -> TrackerState:
        return self._state

    @property
    def detector(self) -> FinalHitDetector | None:
        return self._detector

    def start(self, config: dict[str, Any]) -> None:
        if self._thread and self._thread.is_alive():
            return
        paths = get_template_paths(config)
        missing = [p for p in paths if not p.exists()]
        if missing:
            listed = "\n".join(str(p) for p in missing)
            self.error.emit(f"Missing templates:\n{listed}")
            return

        self._stop.clear()
        self._detector = FinalHitDetector.from_config_paths(
            paths=paths,
            reference_width=int(config["reference_resolution"]["width"]),
            reference_height=int(config["reference_resolution"]["height"]),
            match_threshold=float(config["match_threshold"]),
            cooldown_ms=int(config["cooldown_ms"]),
            red_match_threshold=float(
                config.get("red_match_threshold", config["match_threshold"])
            ),
            white_match_threshold=float(
                config.get("white_match_threshold", config["match_threshold"])
            ),
            rearm_below_score=float(config.get("rearm_below_score", 0.50)),
            rearm_gap_ms=int(config.get("rearm_gap_ms", 0)),
            on_final_hit=lambda n: self.count_changed.emit(n),
        )
        self._set_state(TrackerState.RUNNING)
        self._thread = threading.Thread(
            target=self._loop,
            args=(config,),
            name="tracker",
            daemon=True,
        )
        self._thread.start()

    def pause(self) -> None:
        if self._detector is None or self._state != TrackerState.RUNNING:
            return
        self._detector.set_counting_paused(True)
        self._set_state(TrackerState.PAUSED)

    def resume(self) -> None:
        if self._detector is None or self._state != TrackerState.PAUSED:
            return
        self._detector.set_counting_paused(False)
        self._set_state(TrackerState.RUNNING)

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._detector = None
        self._set_state(TrackerState.IDLE)

    def reset_count(self) -> None:
        if self._detector is not None:
            self._detector.reset()
            self.count_changed.emit(0)

    def _set_state(self, state: TrackerState) -> None:
        self._state = state
        labels = {
            TrackerState.IDLE: "Idle",
            TrackerState.RUNNING: "Tracking",
            TrackerState.PAUSED: "Paused",
        }
        self.state_changed.emit(labels[state])

    def _loop(self, config: dict[str, Any]) -> None:
        title = config.get("window_title_substring", "Marvel Rivals")
        roi = NormalizedROI.from_dict(config["roi"])
        poll_hz = max(1, int(config.get("poll_hz", 60)))
        interval = 1.0 / poll_hz
        assert self._detector is not None

        try:
            with mss.MSS() as sct:
                while not self._stop.is_set():
                    started = time.monotonic()
                    try:
                        client, _source = resolve_capture_rect(sct, title)
                        full = grab_bgr(sct, client)
                        if is_likely_protected_frame(full):
                            time.sleep(interval)
                            continue
                        pixel = roi.to_pixel_rect(client)
                        x0 = pixel.left - client.left
                        y0 = pixel.top - client.top
                        roi_bgr = full[y0 : y0 + pixel.height, x0 : x0 + pixel.width]
                        result = self._detector.process_frame(
                            roi_bgr, client.width, client.height
                        )
                        self.count_changed.emit(result.count)
                    except Exception as exc:  # noqa: BLE001
                        self.error.emit(str(exc))
                    remaining = interval - (time.monotonic() - started)
                    if remaining > 0:
                        self._stop.wait(remaining)
        finally:
            self._set_state(TrackerState.IDLE)


class MainWindow(QMainWindow):
    def __init__(self, font_family: str) -> None:
        super().__init__()
        self._font_family = font_family
        self.setWindowTitle("Final Hit Tracker")
        self.setMinimumSize(420, 760)
        self.resize(440, 820)
        self.setStyleSheet(theme.app_stylesheet(font_family))

        self.bridge = OverlayBridge()
        self.controller = TrackerController()
        self.overlay: FinalHitOverlay | None = None
        self._count = 0

        self.controller.count_changed.connect(self._on_count)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self._on_error)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 32, 28, 28)
        layout.setSpacing(18)

        brand = QLabel("Final Hits")
        brand.setObjectName("brand")
        brand.setFont(theme.font(font_family, 26, QFont.Weight.Bold))
        subtitle = QLabel("Marvel Rivals · final tracker")
        subtitle.setObjectName("subtitle")

        layout.addWidget(brand)
        layout.addWidget(subtitle)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 8, 0, 8)
        card_layout.setSpacing(6)

        label = QLabel("THIS SESSION")
        label.setObjectName("statLabel")
        self.count_label = QLabel("0")
        self.count_label.setObjectName("statValue")
        self.count_label.setFont(theme.font(font_family, 56, QFont.Weight.Bold))
        self.count_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.count_label.setMinimumHeight(64)
        self.count_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        self.status_pill = QLabel("Idle")
        self.status_pill.setObjectName("statusPill")
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setMaximumWidth(140)

        card_layout.addWidget(label)
        card_layout.addWidget(self.count_label)
        card_layout.addSpacing(8)
        card_layout.addWidget(self.status_pill, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)

        res_label = QLabel("GAME RESOLUTION")
        res_label.setObjectName("statLabel")
        layout.addWidget(res_label)

        self.resolution_combo = QComboBox()
        for label, width, height in RESOLUTION_PRESETS:
            self.resolution_combo.addItem(label, (width, height))
        self._sync_resolution_combo()
        self.resolution_combo.currentIndexChanged.connect(self._on_resolution_changed)
        layout.addWidget(self.resolution_combo)

        res_hint = QLabel(
            "Pick the resolution Marvel Rivals is running at. "
            "Recalibrate after changing this."
        )
        res_hint.setObjectName("subtitle")
        res_hint.setWordWrap(True)
        layout.addWidget(res_hint)

        self.start_btn = QPushButton("Start tracking")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._start)

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._pause_or_resume)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop)

        self.reset_btn = QPushButton("Reset count")
        self.reset_btn.setObjectName("ghost")
        self.reset_btn.clicked.connect(self._reset)

        self.calibrate_btn = QPushButton("Recalibrate detection zone")
        self.calibrate_btn.setObjectName("ghost")
        self.calibrate_btn.clicked.connect(self._calibrate)

        cal_hint = QLabel(
            "Make a box around the kill icon near centre-right "
            "(2 crossed swords). Keep it snug, with a little padding around the icon."
        )
        cal_hint.setObjectName("subtitle")
        cal_hint.setWordWrap(True)

        self.pixel_btn = QPushButton("Hardcode pixel values")
        self.pixel_btn.setObjectName("ghost")
        self.pixel_btn.clicked.connect(self._pixel_roi)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)

        layout.addWidget(self.start_btn)
        layout.addLayout(row)
        layout.addWidget(self.reset_btn)
        layout.addWidget(self.calibrate_btn)
        layout.addWidget(cal_hint)
        layout.addWidget(self.pixel_btn)

        self.lock_overlay = QCheckBox("Lock overlay position (click-through)")
        self.lock_overlay.setChecked(True)
        self.lock_overlay.toggled.connect(self._toggle_overlay_lock)
        layout.addWidget(self.lock_overlay)

        self.overlay_hint = QLabel(
            "Uncheck lock, then drag the overlay anywhere on screen. Position is saved."
        )
        self.overlay_hint.setObjectName("subtitle")
        self.overlay_hint.setWordWrap(True)
        layout.addWidget(self.overlay_hint)

        tip = QLabel(
            "Tip: use borderless windowed mode. Recalibrate if you change resolution "
            "or HUD scale."
        )
        tip.setObjectName("subtitle")
        tip.setWordWrap(True)
        layout.addStretch(1)
        layout.addWidget(tip)

        footer = QLabel("Made by Dirac")
        footer.setObjectName("subtitle")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setStyleSheet("color: #5C6478; font-size: 12px; padding-top: 8px;")
        layout.addWidget(footer)

    def _fit_count_font(self, text: str) -> None:
        """Shrink the session count so large numbers stay inside the window."""
        margins = 56  # window left/right padding
        available = max(80, self.width() - margins)
        if self.count_label.width() > 40:
            available = max(80, self.count_label.width())

        size = 56
        while size >= 22:
            font = theme.font(self._font_family, size, QFont.Weight.Bold)
            if QFontMetrics(font).horizontalAdvance(text) <= available:
                self.count_label.setFont(font)
                return
            size -= 2
        self.count_label.setFont(theme.font(self._font_family, 22, QFont.Weight.Bold))

    def _on_count(self, count: int) -> None:
        self._count = count
        text = str(count)
        self.count_label.setText(text)
        self._fit_count_font(text)
        self.bridge.count_changed.emit(count)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_count_font(str(self._count))

    def _on_state(self, label: str) -> None:
        self.status_pill.setText(label)
        running = label == "Tracking"
        paused = label == "Paused"
        idle = label == "Idle"

        self.start_btn.setEnabled(idle)
        self.stop_btn.setEnabled(not idle)
        self.pause_btn.setEnabled(running or paused)
        self.pause_btn.setText("Resume" if paused else "Pause")
        self.calibrate_btn.setEnabled(idle)
        self.pixel_btn.setEnabled(idle)
        self.resolution_combo.setEnabled(idle)

        accent = theme.ACCENT if running else (
            theme.WARNING if paused else theme.TEXT_MUTED
        )
        self.status_pill.setStyleSheet(
            f"background-color: {theme.SURFACE_RAISED};"
            f"color: {accent};"
            "border-radius: 14px;"
            "padding: 6px 14px;"
            "font-size: 12px;"
            "font-weight: 600;"
        )

    def _on_error(self, message: str) -> None:
        QMessageBox.warning(self, "Tracker", message)

    def _ensure_overlay(self) -> None:
        if self.overlay is not None:
            return
        cfg = load_config().get("overlay", {})
        self.overlay = FinalHitOverlay(
            bridge=self.bridge,
            font_family=self._font_family,
            initial_x=int(cfg.get("x", 40)),
            initial_y=int(cfg.get("y", 40)),
            click_through=bool(cfg.get("click_through", True)),
            on_moved=self._save_overlay_pos,
        )
        self.lock_overlay.setChecked(bool(cfg.get("click_through", True)))
        self.overlay.show()

    def _save_overlay_pos(self, x: int, y: int) -> None:
        config = load_config()
        overlay = config.setdefault("overlay", {})
        overlay["x"] = x
        overlay["y"] = y
        save_config(config)

    def _toggle_overlay_lock(self, locked: bool) -> None:
        config = load_config()
        overlay = config.setdefault("overlay", {})
        overlay["click_through"] = locked
        save_config(config)
        if self.overlay is not None:
            self.overlay.set_click_through(locked)

    def _sync_resolution_combo(self) -> None:
        config = load_config()
        ref = config.get("reference_resolution", {})
        width = int(ref.get("width", 2560))
        height = int(ref.get("height", 1440))
        match = 1  # default 1440p
        for index, (_label, preset_w, preset_h) in enumerate(RESOLUTION_PRESETS):
            if preset_w == width and preset_h == height:
                match = index
                break
        self.resolution_combo.blockSignals(True)
        self.resolution_combo.setCurrentIndex(match)
        self.resolution_combo.blockSignals(False)

    def _on_resolution_changed(self, index: int) -> None:
        if index < 0:
            return
        width, height = self.resolution_combo.itemData(index)
        config = load_config()
        current = config.get("reference_resolution", {})
        if int(current.get("width", 0)) == width and int(current.get("height", 0)) == height:
            return
        config["reference_resolution"] = {"width": width, "height": height}
        save_config(config)
        QMessageBox.information(
            self,
            "Resolution updated",
            f"Profile set to {width}×{height}.\n\n"
            "Recalibrate the detection zone while the game is at this resolution.",
        )

    def _start(self) -> None:
        config = load_config()
        self._ensure_overlay()
        self.controller.start(config)
        if self.overlay is not None:
            self.overlay.set_count(self._count)

    def _pause_or_resume(self) -> None:
        if self.controller.state == TrackerState.RUNNING:
            self.controller.pause()
        elif self.controller.state == TrackerState.PAUSED:
            self.controller.resume()

    def _stop(self) -> None:
        self.controller.stop()
        if self.overlay is not None:
            self.overlay.hide()
            self.overlay.deleteLater()
            self.overlay = None

    def _reset(self) -> None:
        self.controller.reset_count()
        self._on_count(0)

    def _calibrate(self) -> None:
        if self.controller.state != TrackerState.IDLE:
            QMessageBox.information(
                self,
                "Stop tracking first",
                "Stop tracking before recalibrating the detection zone.",
            )
            return
        dialog = CalibrateDialog(self._font_family, parent=self)
        dialog.exec()

    def _pixel_roi(self) -> None:
        if self.controller.state != TrackerState.IDLE:
            QMessageBox.information(
                self,
                "Stop tracking first",
                "Stop tracking before editing pixel values.",
            )
            return
        dialog = PixelRoiDialog(self._font_family, parent=self)
        dialog.exec()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.controller.stop()
        if self.overlay is not None:
            self.overlay.close()
        super().closeEvent(event)
