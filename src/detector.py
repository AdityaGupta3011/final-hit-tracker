from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np


OnFinalHit = Callable[[int], None]

# Relative scales around the reference-size estimate.
# Keep bands tight so similar-but-wrong icons at odd sizes don't sneak through.
RED_SCALES = (0.90, 0.95, 1.0, 1.05, 1.10)
WHITE_SCALES = (0.95, 1.0, 1.05)


@dataclass
class MatchResult:
    score: float
    matched: bool
    counted: bool
    count: int
    template_name: str = ""


class FinalHitDetector:
    """
    Matches any of several templates inside an ROI crop only.

    White: high-contrast binary isolation (works well already).
    Red: soft R-max(G,B) redness map + multi-scale matching — more tolerant of
    bloom, orange shift, and changing UI behind the icon.
    """

    def __init__(
        self,
        template_paths: list[Path],
        reference_width: int,
        reference_height: int,
        match_threshold: float = 0.88,
        cooldown_ms: int = 1200,
        on_final_hit: OnFinalHit | None = None,
        red_match_threshold: float | None = None,
        white_match_threshold: float | None = None,
        rearm_below_score: float = 0.50,
        rearm_gap_ms: int = 0,
    ) -> None:
        if not template_paths:
            raise ValueError("At least one template path is required")

        self.template_paths = list(template_paths)
        self.reference_width = max(1, reference_width)
        self.reference_height = max(1, reference_height)
        self.match_threshold = match_threshold
        self.red_match_threshold = (
            match_threshold if red_match_threshold is None else red_match_threshold
        )
        self.white_match_threshold = (
            match_threshold if white_match_threshold is None else white_match_threshold
        )
        self.cooldown_ms = cooldown_ms
        self.on_final_hit = on_final_hit
        # Obscured icons often still score ~0.7; require a deep dip before re-arming.
        self.rearm_below_score = float(rearm_below_score)
        self.rearm_gap_ms = max(0, int(rearm_gap_ms))

        self._templates = [self._load_template(path) for path in self.template_paths]
        self._last_matched = False
        self._cooldown_until = 0.0
        self._armed = True
        self._low_since: float | None = None
        self._counting_paused = False
        self.count = 0

    @classmethod
    def from_config_paths(
        cls,
        paths: list[Path],
        reference_width: int,
        reference_height: int,
        match_threshold: float = 0.88,
        cooldown_ms: int = 1200,
        on_final_hit: OnFinalHit | None = None,
        red_match_threshold: float | None = None,
        white_match_threshold: float | None = None,
        rearm_below_score: float = 0.50,
        rearm_gap_ms: int = 0,
    ) -> "FinalHitDetector":
        missing = [p for p in paths if not p.exists()]
        if missing:
            listed = "\n".join(f"  - {p}" for p in missing)
            raise FileNotFoundError(
                f"Template(s) not found:\n{listed}\n"
                "Place icons in templates/ or run: python -m src.calibrate"
            )
        return cls(
            template_paths=paths,
            reference_width=reference_width,
            reference_height=reference_height,
            match_threshold=match_threshold,
            cooldown_ms=cooldown_ms,
            on_final_hit=on_final_hit,
            red_match_threshold=red_match_threshold,
            white_match_threshold=white_match_threshold,
            rearm_below_score=rearm_below_score,
            rearm_gap_ms=rearm_gap_ms,
        )

    @staticmethod
    def _load_template(path: Path) -> dict:
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise ValueError(f"Failed to load template image: {path}")
        kind = FinalHitDetector._infer_kind(path, image)
        return {"path": path, "name": path.stem, "bgr": image, "kind": kind}

    @staticmethod
    def _infer_kind(path: Path, bgr: np.ndarray) -> str:
        name = path.stem.casefold()
        if "red" in name:
            return "red"
        if "white" in name:
            return "white"

        b, g, r = cv2.split(bgr)
        redness = np.clip(
            r.astype(np.int16) - np.maximum(g, b).astype(np.int16), 0, 255
        )
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        white = FinalHitDetector._white_mask(hsv)
        if int(redness.sum()) >= int(white.sum()):
            return "red"
        return "white"

    @staticmethod
    def _white_mask(hsv: np.ndarray) -> np.ndarray:
        return cv2.inRange(hsv, (0, 0, 170), (180, 70, 255))

    @staticmethod
    def _redness_map(bgr: np.ndarray) -> np.ndarray:
        """Soft red prominence: how much R exceeds G and B."""
        b, g, r = cv2.split(bgr)
        redness = np.clip(
            r.astype(np.int16) - np.maximum(g, b).astype(np.int16), 0, 255
        ).astype(np.uint8)
        return cv2.GaussianBlur(redness, (3, 3), 0)

    @staticmethod
    def _white_feature(bgr: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        return FinalHitDetector._white_mask(hsv)

    def _threshold_for(self, kind: str) -> float:
        if kind == "red":
            return self.red_match_threshold
        if kind == "white":
            return self.white_match_threshold
        return self.match_threshold

    def reload_templates(self) -> None:
        self._templates = [self._load_template(path) for path in self.template_paths]

    def reset(self) -> None:
        self.count = 0
        self._last_matched = False
        self._cooldown_until = 0.0
        self._armed = True
        self._low_since = None

    def set_counting_paused(self, paused: bool) -> None:
        self._counting_paused = bool(paused)
        if paused:
            self._last_matched = True
            self._armed = False
            self._low_since = None

    @property
    def counting_paused(self) -> bool:
        return getattr(self, "_counting_paused", False)

    def _base_scale(self, client_width: int, client_height: int) -> float:
        return min(
            client_width / self.reference_width,
            client_height / self.reference_height,
        )

    def _resize(self, image: np.ndarray, scale: float) -> np.ndarray:
        if abs(scale - 1.0) < 0.01:
            return image
        new_w = max(1, int(round(image.shape[1] * scale)))
        new_h = max(1, int(round(image.shape[0] * scale)))
        interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        return cv2.resize(image, (new_w, new_h), interpolation=interpolation)

    def _score_one(
        self,
        roi_bgr: np.ndarray,
        template_bgr: np.ndarray,
        kind: str,
        client_width: int,
        client_height: int,
    ) -> float:
        base = self._base_scale(client_width, client_height)
        scales = RED_SCALES if kind == "red" else WHITE_SCALES
        best = 0.0

        if kind == "red":
            feature_roi = self._redness_map(roi_bgr)
            feature_tpl_src = self._redness_map(template_bgr)
        else:
            feature_roi = self._white_feature(roi_bgr)
            feature_tpl_src = self._white_feature(template_bgr)

        rh, rw = feature_roi.shape[:2]
        fit_cap = 1.0
        src_h, src_w = feature_tpl_src.shape[:2]
        if src_w > 0 and src_h > 0:
            fit_cap = min(1.0, (rw * 0.95) / (src_w * base), (rh * 0.95) / (src_h * base))

        for rel in scales:
            scale = base * rel * fit_cap
            feature_tpl = self._resize(feature_tpl_src, scale)
            th, tw = feature_tpl.shape[:2]
            if rh < th or rw < tw or th < 4 or tw < 4:
                continue
            if float(feature_tpl.max()) < 8:
                continue

            result = cv2.matchTemplate(feature_roi, feature_tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(result)
            score = float(max_val)
            if score > best:
                best = score

        return best

    def match_best(
        self,
        roi_bgr: np.ndarray,
        client_width: int,
        client_height: int,
    ) -> tuple[float, str, str]:
        """Returns (score, template_name, kind)."""
        if roi_bgr.size == 0:
            return 0.0, "", ""

        best_score = -1.0
        best_name = ""
        best_kind = ""
        best_margin = -1.0

        for entry in self._templates:
            kind = entry["kind"]
            score = self._score_one(
                roi_bgr, entry["bgr"], kind, client_width, client_height
            )
            thr = self._threshold_for(kind)
            margin = score - thr
            better = False
            if best_score < 0:
                better = True
            elif margin >= 0 and best_margin < 0:
                better = True
            elif margin >= 0 and best_margin >= 0 and score > best_score:
                better = True
            elif margin < 0 and best_margin < 0 and score > best_score:
                better = True

            if better:
                best_score = score
                best_name = entry["name"]
                best_kind = kind
                best_margin = margin

        return max(0.0, best_score), best_name, best_kind

    def process_frame(
        self,
        roi_bgr: np.ndarray,
        client_width: int,
        client_height: int,
        now: float | None = None,
    ) -> MatchResult:
        now = time.monotonic() if now is None else now
        score, template_name, kind = self.match_best(
            roi_bgr, client_width, client_height
        )
        thr = self._threshold_for(kind) if kind else self.match_threshold
        matched = score >= thr
        counted = False

        if self._counting_paused:
            self._last_matched = matched
            return MatchResult(
                score=score,
                matched=matched,
                counted=False,
                count=self.count,
                template_name=template_name if matched else "",
            )

        # Re-arm only after score has been deeply low (not just below match thr).
        # Obscured finals often sit around ~0.7; real clear is much lower.
        if score < self.rearm_below_score:
            if self._low_since is None:
                self._low_since = now
            if (now - self._low_since) * 1000.0 >= self.rearm_gap_ms:
                self._armed = True
        else:
            self._low_since = None

        if (
            matched
            and not self._last_matched
            and self._armed
            and now >= self._cooldown_until
        ):
            self.count += 1
            counted = True
            self._armed = False
            self._low_since = None
            self._cooldown_until = now + (self.cooldown_ms / 1000.0)
            if self.on_final_hit is not None:
                self.on_final_hit(self.count)

        self._last_matched = matched
        return MatchResult(
            score=score,
            matched=matched,
            counted=counted,
            count=self.count,
            template_name=template_name if matched else "",
        )
