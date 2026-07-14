from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def writable_root() -> Path:
    """Directory for config.json (next to the .exe when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    """Bundled read-only assets (PyInstaller _MEIPASS or project root)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def ensure_runtime_assets() -> None:
    """
    Copy bundled templates/example into the writable root on first run
    so the user can keep templates next to the exe.
    """
    import shutil

    out = writable_root()
    src = resource_root()
    templates_out = out / "templates"
    templates_out.mkdir(parents=True, exist_ok=True)
    bundled = src / "templates"
    if bundled.exists():
        for path in bundled.glob("*.png"):
            dest = templates_out / path.name
            if not dest.exists():
                shutil.copy2(path, dest)
    example_src = src / "config.example.json"
    example_dst = out / "config.example.json"
    if example_src.exists() and not example_dst.exists():
        shutil.copy2(example_src, example_dst)
