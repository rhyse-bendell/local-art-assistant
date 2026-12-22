"""Start Art Studio: python -m app [project folder]

The Hub adds --from-hub, which turns "Close Art Studio" into "Return to Hub" and reports back (core/hub_link.py).
"""

import argparse
import faulthandler
import logging
import logging.handlers
import sys

from . import APP_NAME, paths
from .core import hub_link


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="Faerie Art Lab: Art Studio")
    parser.add_argument("project", nargs="?", help="project folder to open")
    parser.add_argument("--from-hub", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    log_file = paths.logs_dir() / "app.log"
    handler = logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if sys.stdout is None or sys.stderr is None:  # pythonw has no console
        sys.stdout = sys.stderr = open(paths.logs_dir() / "console.log", "a", encoding="utf-8", buffering=1)
    if args.from_hub:
        hub_link.connect()
    faulthandler.enable()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)

    def report(kind, value, trace):
        logging.getLogger("app").critical("Unexpected error", exc_info=(kind, value, trace))
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {value}\n\nDetails are in {log_file}")

    sys.excepthook = report

    from .main_window import MainWindow

    window = MainWindow(from_hub=args.from_hub)
    window.project_opened.connect(lambda folder: hub_link.send(hub_link.PROJECT, folder))
    window.closed.connect(lambda: hub_link.send(hub_link.CLOSED))
    if args.from_hub and args.project:
        # Opened before the window shows, so a project that can't be opened leads straight back to the Hub.
        if not window.open_project(args.project):
            window.close()
            return hub_link.EXIT_NOT_OPENED
        window.show()
        QTimer.singleShot(0, lambda: hub_link.send(hub_link.READY))
        app.aboutToQuit.connect(_let_hub_take_focus)
        return app.exec()
    window.show()
    if args.project:
        window.open_project(args.project)
    return app.exec()


def _let_hub_take_focus() -> None:
    """Windows only lets another program come to the front if the one in use agrees."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # any process


if __name__ == "__main__":
    sys.exit(main())
