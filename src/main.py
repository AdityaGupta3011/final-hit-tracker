from __future__ import annotations

import argparse
import sys

from PyQt6.QtWidgets import QApplication

from src.paths import ensure_runtime_assets
from src.ui import theme
from src.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Final Hit Tracker")
    parser.parse_args(argv)

    ensure_runtime_assets()
    app = QApplication(sys.argv)
    app.setApplicationName("Final Hit Tracker")
    app.setOrganizationName("FinalHitTracker")

    family = theme.load_fonts()
    app.setStyleSheet(theme.app_stylesheet(family))

    window = MainWindow(family)
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
