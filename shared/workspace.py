"""What every workspace window has in common: Return to Hub, background work, logging and start-up."""

import argparse
import faulthandler
import logging
import logging.handlers
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy,
                               QWidget)

from app import APP_NAME, paths
from app.core import hub_link
from app.core.settings import Settings
from hub.project_summary import HubError

from .catalog import Catalog, CatalogError

log = logging.getLogger(__name__)


def when(text: str | None) -> str:
    return text[:16].replace("T", " ") if text else "unknown"     # saved in local time


class Stopped(Exception):
    pass


class _Signals(QObject):
    progress = Signal(object, int, int)
    done = Signal(object, object, object)


class Task(QRunnable):
    """`function(task)` runs in the background with a catalog of its own in task.catalog."""

    def __init__(self, title: str, function, folder: Path, then=None):
        super().__init__()
        self.setAutoDelete(False)
        self.title, self.function, self.folder, self.then = title, function, folder, then
        self.catalog: Catalog | None = None
        self.signals = _Signals()
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def check(self, *_):
        if self._stop.is_set():
            raise Stopped

    def progress(self, done: int, total: int = 0):
        self.check()
        self.signals.progress.emit(self, done, total)

    def run(self):
        result = error = None
        try:
            self.catalog = Catalog(self.folder)
            result = self.function(self)
        except Stopped:
            error = Stopped()
        except (CatalogError, HubError, ValueError, OSError) as exc:
            log.warning("%s failed: %s", self.title, exc)
            error = exc
        except Exception as exc:
            log.exception("%s failed", self.title)
            error = exc
        finally:
            if self.catalog:
                self.catalog.close()
        self.signals.done.emit(self, result, error)


class WorkspaceWindow(QMainWindow):
    title = ""
    closed = Signal()

    def __init__(self, folder, from_hub: bool = False):
        super().__init__()
        self.folder = Path(folder)
        self.catalog = Catalog(self.folder)
        self.settings = Settings.load()
        self.from_hub = from_hub
        self.name = self.catalog.manifest["display_name"]
        self.setWindowTitle(f"{self.name} - {self.title} - {APP_NAME}")
        self.resize(1360, 860)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)     # tasks run in the order they were asked for
        self.tasks: list[Task] = []
        self.is_closed = False

        self.bar = self.addToolBar("Main")
        self.bar.setMovable(False)
        self.leave = QAction("← Return to Hub" if from_hub else f"Close {self.title}", self)
        self.leave.triggered.connect(lambda _checked=False: self.close())
        self.bar.addAction(self.leave)
        self.bar.addSeparator()

        self.progress_label = QLabel()
        self.progress_bar = QProgressBar(maximumWidth=180, visible=False)
        self.stop_button = QPushButton("Stop", visible=False)
        self.stop_button.clicked.connect(lambda _checked=False: self.stop_tasks())
        for widget in (self.progress_label, self.progress_bar, self.stop_button):
            self.statusBar().addPermanentWidget(widget)

    def add_action(self, text: str, handler, tip: str = "") -> QAction:
        action = QAction(text, self)
        action.setToolTip(tip or text)
        action.triggered.connect(lambda _checked=False: handler())
        self.bar.addAction(action)
        return action

    def finish_toolbar(self):
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.bar.addWidget(spacer)
        self.context = QLabel(f"{self.name}  /  {self.title}")
        self.context.setContentsMargins(0, 0, 9, 0)
        self.bar.addWidget(self.context)
        self.bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

    # ---- messages (overridden in tests) --------------------------------------------

    def warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def note(self, text: str) -> None:
        self.statusBar().showMessage(text, 10000)

    # ---- background work -----------------------------------------------------------

    def run_task(self, title: str, function, then=None) -> Task:
        task = Task(title, function, self.folder, then)
        task.signals.progress.connect(self._progress)
        task.signals.done.connect(self._task_done)
        self.tasks.append(task)
        self.progress_label.setText(f"{self.tasks[0].title}…")
        self.stop_button.show()
        self.pool.start(task)
        return task

    def stop_tasks(self):
        for task in self.tasks:
            task.stop()

    def _progress(self, task, done, total):
        self.progress_label.setText(f"{task.title}: {done} of {total}" if total else f"{task.title}: {done}")
        self.progress_bar.setVisible(bool(total))
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(done)

    def _task_done(self, task, result, error):
        self.tasks.remove(task)
        self.progress_label.setText(f"{self.tasks[0].title}…" if self.tasks else "")
        self.progress_bar.hide()
        self.stop_button.setVisible(bool(self.tasks))
        if isinstance(error, Stopped):
            self.note(f"{task.title}: stopped. What was finished is kept.")
        elif error:
            self.warn(task.title, str(error))
        if task.then:
            task.then(result)      # None if it stopped or failed

    # ---- closing -------------------------------------------------------------------

    def may_close(self) -> bool:
        return True

    def closeEvent(self, event):
        if not self.may_close():
            event.ignore()
            return
        for task in self.tasks:
            task.then = None
            task.stop()
        self.setEnabled(False)
        self.is_closed = True
        self.pool.waitForDone(30000)
        self.catalog.close()
        event.accept()
        self.closed.emit()


def run(window_class, module: str, log_name: str) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {module}", description=f"{APP_NAME}: {window_class.title}")
    parser.add_argument("project", nargs="?", help="project folder (default: the one used last)")
    parser.add_argument("--from-hub", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    log_file = paths.logs_dir() / f"{log_name}.log"
    handler = logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(paths.logs_dir() / f"{log_name}_console.log", "a", encoding="utf-8", buffering=1)
    if args.from_hub:
        hub_link.connect()
    faulthandler.enable(all_threads=False)   # looking into other threads can itself crash on Windows
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)

    def report(kind, value, trace):
        log.critical("Unexpected error", exc_info=(kind, value, trace))
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {value}\n\nDetails are in {log_file}")

    sys.excepthook = report
    folder = args.project or next(iter(Settings.load().recent_projects), None)
    if not folder:
        QMessageBox.information(None, APP_NAME, "There's no project yet. Double-click scripts\\Start_Art_Lab.bat to make one.")
        return hub_link.EXIT_NOT_OPENED
    try:
        window = window_class(folder, from_hub=args.from_hub)
    except (CatalogError, HubError) as exc:
        QMessageBox.warning(None, f"Can't open {window_class.title}", str(exc))
        return hub_link.EXIT_NOT_OPENED
    window.closed.connect(lambda: hub_link.send(hub_link.CLOSED))
    window.show()
    hub_link.send(hub_link.PROJECT, str(window.folder))
    hub_link.send(hub_link.READY)
    app.aboutToQuit.connect(hub_link.let_hub_take_focus)
    return app.exec()
