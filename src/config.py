from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.paths import resource_root, writable_root

ROOT_DIR = writable_root()
DEFAULT_CONFIG_PATH = ROOT_DIR / "config.json"
EXAMPLE_CONFIG_PATH = resource_root() / "config.example.json"
# Prefer example next to exe if present
_LOCAL_EXAMPLE = ROOT_DIR / "config.example.json"
if _LOCAL_EXAMPLE.exists():
    EXAMPLE_CONFIG_PATH = _LOCAL_EXAMPLE

DEFAULT_CONFIG: dict[str, Any] = {
    "window_title_substring": "Marvel Rivals",
    "template_paths": [
        "templates/final_hit_red.png",
        "templates/final_hit_white.png",
    ],
    "reference_resolution": {"width": 2560, "height": 1440},
    "roi": {"x": 0.40, "y": 0.15, "w": 0.20, "h": 0.20},
    "match_threshold": 0.88,
    "red_match_threshold": 0.85,
    "white_match_threshold": 0.90,
    "poll_hz": 60,
    "cooldown_ms": 250,
    "rearm_below_score": 0.50,
    "rearm_gap_ms": 0,
    "overlay": {"x": 40, "y": 40, "click_through": True},
}


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def resolve_path(path_str: str, base: Path | None = None) -> Path:
    path = Path(path_str)
    if path.is_absolute():
        return path
    return (base or writable_root()) / path


def get_template_paths(config: dict[str, Any]) -> list[Path]:
    paths = config.get("template_paths")
    if isinstance(paths, list) and paths:
        resolved = [resolve_path(str(p)) for p in paths]
    elif config.get("template_path"):
        resolved = [resolve_path(str(config["template_path"]))]
    else:
        resolved = [resolve_path(p) for p in DEFAULT_CONFIG["template_paths"]]

    # Fall back to bundled resources if user copy is missing (fresh install).
    fixed: list[Path] = []
    for path in resolved:
        if path.exists():
            fixed.append(path)
            continue
        bundled = resource_root() / "templates" / path.name
        fixed.append(bundled if bundled.exists() else path)
    return fixed


def load_config(path: Path | None = None) -> dict[str, Any]:
    config_path = path or DEFAULT_CONFIG_PATH
    if not config_path.exists():
        if EXAMPLE_CONFIG_PATH.exists():
            with EXAMPLE_CONFIG_PATH.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            return _deep_merge(DEFAULT_CONFIG, data)
        return deepcopy(DEFAULT_CONFIG)

    with config_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return _deep_merge(DEFAULT_CONFIG, data)


def save_config(config: dict[str, Any], path: Path | None = None) -> Path:
    config_path = path or DEFAULT_CONFIG_PATH
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
        fh.write("\n")
    return config_path
