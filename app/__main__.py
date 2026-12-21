"""Start the desktop app: python -m app [project folder]"""

import faulthandler
import logging
import logging.handlers
import sys

from . import APP_NAME, paths


def main() -> int:
    log_file = paths.logs_dir() / "app.log"
    handler = logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if sys.stdout is None or sys.stderr is None:  # pythonw has no console
        sys.stdout = sys.stderr = open(paths.logs_dir() / "console.log", "a", encoding="utf-8", buffering=1)
    faulthandler.enable()

    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)

    def report(kind, value, trace):
        logging.getLogger("app").critical("Unexpected error", exc_info=(kind, value, trace))
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {value}\n\nDetails are in {log_file}")

    sys.excepthook = report

    from .main_window import MainWindow

    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.open_project(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
