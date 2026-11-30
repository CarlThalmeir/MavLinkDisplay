"""Application bootstrap for MavLinkDisplay."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from mavlink_display import __app_name__
from mavlink_display.config import ensure_directories, load_settings
from mavlink_display.ui.main_window import MainWindow
from mavlink_display.ui.theme import apply_theme


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MavLinkDisplay — Customizable Always-on-Top MAVLink Telemetry Dashboard")
    parser.add_argument("--sim", action="store_true", help="Start immediately in built-in MAVLink simulator mode")
    parser.add_argument("--connect", action="store_true", help="Auto-connect to the saved MAVLink endpoint on launch")
    parser.add_argument("--port", type=int, default=None, help="Override UDP listen port (e.g. 14551)")
    parser.add_argument("--preset", type=str, default=None, help="Load a specific preset by name on startup")
    args = parser.parse_args(argv)

    ensure_directories()
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    apply_theme(app)

    settings = load_settings()
    if args.port is not None:
        settings.connection.mode = "udpin"
        settings.connection.port = args.port
    if args.preset:
        settings.last_preset = args.preset

    win = MainWindow(settings=settings)
    win.show()

    if args.sim:
        win.start_simulator_quick()
    elif args.connect:
        win.connect_active_source()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
