"""Start Faerie Art Lab at the Central Hub: python -m hub [project folder to add and select]"""

import argparse
import faulthandler
import logging
import logging.handlers
import sys

from app import APP_NAME, paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hub", description=APP_NAME)
    parser.add_argument("project", nargs="?", help="project folder to add and select")
    args = parser.parse_args(argv)

    log_file = paths.logs_dir() / "hub.log"
    handler = logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stdout is None or sys.stderr is None:  # pythonw has no console
        sys.stdout = sys.stderr = open(paths.logs_dir() / "hub_console.log", "a", encoding="utf-8", buffering=1)
    faulthandler.enable(all_threads=False)   # looking into other threads can itself crash on Windows

    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # the Hub hides while a workspace is open

    def report(kind, value, trace):
        logging.getLogger("hub").critical("Unexpected error", exc_info=(kind, value, trace))
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {value}\n\nDetails are in {log_file}")

    sys.excepthook = report

    from .main_window import HubWindow
    from .project_registry import Registry
    from .project_summary import HubError

    (paths.runtime_dir() / "hub").mkdir(parents=True, exist_ok=True)
    only_one = QLockFile(str(paths.runtime_dir() / "hub" / "hub.lock"))
    only_one.setStaleLockTime(0)
    if not only_one.tryLock(200):
        QMessageBox.information(None, APP_NAME, "Faerie Art Lab is already open. If you're in Art Studio, choose "
                                "Return to Hub there.")
        return 0
    try:
        window = HubWindow(Registry())
    except HubError as exc:
        QMessageBox.critical(None, APP_NAME, str(exc))
        return 1
    window.exiting.connect(app.quit)
    window.show()
    if args.project:
        window.add_project(args.project)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
