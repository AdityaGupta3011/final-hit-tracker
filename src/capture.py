from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mss import MSS
import numpy as np

try:
    import win32gui
except ImportError:  # pragma: no cover - Windows-only project
    win32gui = None


@dataclass(frozen=True)
class ClientRect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def to_mss(self) -> dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class NormalizedROI:
    x: float
    y: float
    w: float
    h: float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NormalizedROI":
        return cls(
            x=float(data["x"]),
            y=float(data["y"]),
            w=float(data["w"]),
            h=float(data["h"]),
        )

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    def to_pixel_rect(self, client: ClientRect) -> ClientRect:
        left = client.left + int(round(self.x * client.width))
        top = client.top + int(round(self.y * client.height))
        width = max(1, int(round(self.w * client.width)))
        height = max(1, int(round(self.h * client.height)))

        # Clamp inside client bounds.
        left = min(max(left, client.left), client.right - 1)
        top = min(max(top, client.top), client.bottom - 1)
        width = min(width, client.right - left)
        height = min(height, client.bottom - top)
        return ClientRect(left=left, top=top, width=width, height=height)


def _enum_windows() -> list[tuple[int, str]]:
    if win32gui is None:
        raise RuntimeError("pywin32 is required on Windows to locate the game window")

    results: list[tuple[int, str]] = []

    def callback(hwnd: int, _: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if title:
            results.append((hwnd, title))
        return True

    win32gui.EnumWindows(callback, None)
    return results


def find_game_hwnd(title_substring: str) -> int | None:
    needle = title_substring.casefold()
    matches = [
        (hwnd, title)
        for hwnd, title in _enum_windows()
        if needle in title.casefold()
    ]
    if not matches:
        return None

    # Prefer the longest title match (usually the real game window).
    matches.sort(key=lambda item: len(item[1]), reverse=True)
    return matches[0][0]


def get_client_rect(hwnd: int) -> ClientRect:
    if win32gui is None:
        raise RuntimeError("pywin32 is required on Windows")

    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    width = right - left
    height = bottom - top
    screen_left, screen_top = win32gui.ClientToScreen(hwnd, (0, 0))
    return ClientRect(
        left=screen_left,
        top=screen_top,
        width=max(1, width),
        height=max(1, height),
    )


def get_primary_monitor_rect(sct: MSS) -> ClientRect:
    mon = sct.monitors[1]
    return ClientRect(
        left=int(mon["left"]),
        top=int(mon["top"]),
        width=int(mon["width"]),
        height=int(mon["height"]),
    )


def resolve_capture_rect(
    sct: MSS,
    title_substring: str,
) -> tuple[ClientRect, str]:
    """
    Return (rect, source) where source is 'window' or 'primary_monitor'.
    Falls back to the primary monitor if the game window cannot be found
    or has an unusable size (common with some exclusive-fullscreen setups).
    """
    hwnd = find_game_hwnd(title_substring)
    if hwnd is not None:
        try:
            rect = get_client_rect(hwnd)
            if rect.width >= 200 and rect.height >= 200:
                return rect, "window"
        except Exception:
            pass
    return get_primary_monitor_rect(sct), "primary_monitor"


def grab_bgr(sct: MSS, rect: ClientRect) -> np.ndarray:
    shot = np.asarray(sct.grab(rect.to_mss()))
    # mss returns BGRA
    return shot[:, :, :3].copy()


def grab_roi_bgr(
    sct: MSS,
    client: ClientRect,
    roi: NormalizedROI,
) -> np.ndarray:
    pixel_roi = roi.to_pixel_rect(client)
    return grab_bgr(sct, pixel_roi)


def is_likely_protected_frame(frame: np.ndarray) -> bool:
    """
    Exclusive fullscreen / capture protection often yields near-black frames.
    """
    if frame.size == 0:
        return True
    return float(frame.mean()) < 2.0
