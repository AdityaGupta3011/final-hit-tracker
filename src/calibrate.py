from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import mss
import numpy as np

from src.capture import (
    NormalizedROI,
    grab_bgr,
    resolve_capture_rect,
)
from src.config import (
    DEFAULT_CONFIG_PATH,
    get_template_paths,
    load_config,
    resolve_path,
    save_config,
)


WINDOW_NAME = "Final Hit Calibrator"


class DragSelector:
    def __init__(self, frame: np.ndarray, prompt: str) -> None:
        self.frame = frame
        self.prompt = prompt
        self.start: tuple[int, int] | None = None
        self.end: tuple[int, int] | None = None
        self.dragging = False
        self.finished = False
        self.cancelled = False

    def _on_mouse(self, event: int, x: int, y: int, _flags: int, _param) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            self.dragging = True
            self.start = (x, y)
            self.end = (x, y)
        elif event == cv2.EVENT_MOUSEMOVE and self.dragging:
            self.end = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and self.dragging:
            self.dragging = False
            self.end = (x, y)
            self.finished = True

    def _normalized_rect(self) -> tuple[int, int, int, int] | None:
        if self.start is None or self.end is None:
            return None
        x1, y1 = self.start
        x2, y2 = self.end
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        if right - left < 2 or bottom - top < 2:
            return None
        return left, top, right, bottom

    def run(self) -> tuple[int, int, int, int] | None:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
        cv2.setMouseCallback(WINDOW_NAME, self._on_mouse)

        while True:
            display = self.frame.copy()
            rect = self._normalized_rect()
            if rect is not None:
                left, top, right, bottom = rect
                cv2.rectangle(display, (left, top), (right, bottom), (0, 220, 255), 2)

            cv2.putText(
                display,
                self.prompt,
                (20, 36),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (240, 240, 240),
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                display,
                "Drag to select | Enter confirm | R reset | Esc cancel",
                (20, 68),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (180, 180, 180),
                1,
                cv2.LINE_AA,
            )
            cv2.imshow(WINDOW_NAME, display)
            key = cv2.waitKey(16) & 0xFF

            if key in (27,):  # Esc
                self.cancelled = True
                break
            if key in (ord("r"), ord("R")):
                self.start = None
                self.end = None
                self.finished = False
            if key in (13, 32) and rect is not None:  # Enter / Space
                cv2.destroyWindow(WINDOW_NAME)
                return rect

        cv2.destroyWindow(WINDOW_NAME)
        return None


def _load_frame_from_image(path: Path) -> np.ndarray:
    frame = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if frame is None:
        raise FileNotFoundError(f"Could not read image: {path}")
    return frame


def _capture_live_frame(title_substring: str) -> tuple[np.ndarray, str]:
    with mss.MSS() as sct:
        rect, source = resolve_capture_rect(sct, title_substring)
        frame = grab_bgr(sct, rect)
        return frame, source


def _to_normalized(rect: tuple[int, int, int, int], width: int, height: int) -> NormalizedROI:
    left, top, right, bottom = rect
    return NormalizedROI(
        x=left / width,
        y=top / height,
        w=(right - left) / width,
        h=(bottom - top) / height,
    )


def _expand_roi_around_template(
    template_rect: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
    pad_ratio: float = 1.5,
) -> tuple[int, int, int, int]:
    left, top, right, bottom = template_rect
    tw = right - left
    th = bottom - top
    pad_x = int(tw * pad_ratio)
    pad_y = int(th * pad_ratio)
    roi_left = max(0, left - pad_x)
    roi_top = max(0, top - pad_y)
    roi_right = min(frame_w, right + pad_x)
    roi_bottom = min(frame_h, bottom + pad_y)
    return roi_left, roi_top, roi_right, roi_bottom


def _select_roi(frame: np.ndarray, prompt: str) -> tuple[int, int, int, int] | None:
    selector = DragSelector(frame, prompt)
    return selector.run()


def run_calibrate(args: argparse.Namespace) -> int:
    config = load_config()
    title = config.get("window_title_substring", "Marvel Rivals")

    if args.image:
        frame = _load_frame_from_image(Path(args.image))
        source = f"image:{args.image}"
    else:
        print("Capturing frame from game window / primary monitor…")
        frame, source = _capture_live_frame(title)

    h, w = frame.shape[:2]
    print(f"Frame source={source} size={w}x{h}")

    if args.roi_only:
        roi_rect = _select_roi(
            frame,
            "Select SEARCH ROI (where final-hit icons appear)",
        )
        if roi_rect is None:
            print("Calibration cancelled.")
            return 1
        config["reference_resolution"] = {"width": w, "height": h}
        config["roi"] = _to_normalized(roi_rect, w, h).to_dict()
        config["template_paths"] = [
            "templates/final_hit_red.png",
            "templates/final_hit_white.png",
        ]
        if args.threshold is not None:
            config["match_threshold"] = float(args.threshold)
        out_path = save_config(config, Path(args.config) if args.config else DEFAULT_CONFIG_PATH)
        print(f"Saved ROI config -> {out_path}")
        print(f"ROI normalized   -> {config['roi']}")
        print("Templates remain: final_hit_red.png + final_hit_white.png")
        print("Next: python -m src.main")
        return 0

    template_selector = DragSelector(
        frame,
        "Select the FINAL HIT ICON (tight crop)",
    )
    template_rect = template_selector.run()
    if template_rect is None:
        print("Calibration cancelled.")
        return 1

    left, top, right, bottom = template_rect
    template = frame[top:bottom, left:right].copy()
    if template.size == 0:
        print("Empty template selection.")
        return 1

    if args.auto_roi:
        roi_rect = _expand_roi_around_template(template_rect, w, h)
        print(f"Auto ROI from template pad: {roi_rect}")
    else:
        roi_frame = frame.copy()
        cv2.rectangle(roi_frame, (left, top), (right, bottom), (0, 255, 120), 2)
        roi_rect = _select_roi(
            roi_frame,
            "Select SEARCH ROI (larger area around icon)",
        )
        if roi_rect is None:
            print("Calibration cancelled.")
            return 1

    roi = _to_normalized(roi_rect, w, h)

    template_rel = args.save_as or "templates/final_hit.png"
    template_path = resolve_path(template_rel)
    template_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(template_path), template)

    paths = [str(p) for p in config.get("template_paths", [])]
    if template_rel not in paths:
        paths.append(template_rel)
    config["template_paths"] = paths
    config["reference_resolution"] = {"width": w, "height": h}
    config["roi"] = roi.to_dict()
    if args.threshold is not None:
        config["match_threshold"] = float(args.threshold)

    out_path = save_config(config, Path(args.config) if args.config else DEFAULT_CONFIG_PATH)
    print(f"Saved template -> {template_path}")
    print(f"Saved config   -> {out_path}")
    print(f"ROI normalized -> {roi.to_dict()}")
    print("Next: python -m src.main")
    return 0


def run_dry_run(args: argparse.Namespace) -> int:
    from src.detector import FinalHitDetector

    config = load_config(Path(args.config) if args.config else None)
    paths = get_template_paths(config)
    roi = NormalizedROI.from_dict(config["roi"])
    detector = FinalHitDetector.from_config_paths(
        paths=paths,
        reference_width=int(config["reference_resolution"]["width"]),
        reference_height=int(config["reference_resolution"]["height"]),
        match_threshold=float(config["match_threshold"]),
        cooldown_ms=int(config["cooldown_ms"]),
        red_match_threshold=float(config.get("red_match_threshold", config["match_threshold"])),
        white_match_threshold=float(
            config.get("white_match_threshold", config["match_threshold"])
        ),
        rearm_below_score=float(config.get("rearm_below_score", 0.50)),
        rearm_gap_ms=int(config.get("rearm_gap_ms", 0)),
    )

    title = config.get("window_title_substring", "Marvel Rivals")
    print("Dry-run: showing live match score inside ROI. Press Esc to quit.")

    with mss.MSS() as sct:
        while True:
            client, source = resolve_capture_rect(sct, title)
            full = grab_bgr(sct, client)
            pixel = roi.to_pixel_rect(client)
            x0 = pixel.left - client.left
            y0 = pixel.top - client.top
            roi_bgr = full[y0 : y0 + pixel.height, x0 : x0 + pixel.width]
            result = detector.process_frame(roi_bgr, client.width, client.height)

            display = full.copy()
            cv2.rectangle(
                display,
                (x0, y0),
                (x0 + pixel.width, y0 + pixel.height),
                (0, 220, 255),
                2,
            )
            status = (
                f"{source} score={result.score:.3f} "
                f"matched={result.matched} tpl={result.template_name or '-'} "
                f"count={result.count} thr={detector.match_threshold:.2f}"
            )
            cv2.putText(
                display,
                status,
                (20, 36),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (240, 240, 240),
                2,
                cv2.LINE_AA,
            )
            max_w = 1280
            if display.shape[1] > max_w:
                scale = max_w / display.shape[1]
                display = cv2.resize(
                    display,
                    (int(display.shape[1] * scale), int(display.shape[0] * scale)),
                    interpolation=cv2.INTER_AREA,
                )
            cv2.imshow("Final Hit Dry Run", display)
            if cv2.waitKey(max(1, int(1000 / max(1, config.get("poll_hz", 20))))) & 0xFF == 27:
                break

    cv2.destroyAllWindows()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calibrate final-hit ROI (and optional extra templates).",
    )
    parser.add_argument(
        "--image",
        help="Optional full-window screenshot instead of live capture",
    )
    parser.add_argument(
        "--config",
        help=f"Config output path (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--roi-only",
        action="store_true",
        help="Only set the search ROI; keep existing red/white templates",
    )
    parser.add_argument(
        "--auto-roi",
        action="store_true",
        help="Automatically build search ROI by padding around a template crop",
    )
    parser.add_argument(
        "--save-as",
        help="Relative path for a newly cropped template (non --roi-only)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        help="Optional match_threshold to write into config",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip calibration and show live match scores using existing config/templates",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            return run_dry_run(args)
        return run_calibrate(args)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
