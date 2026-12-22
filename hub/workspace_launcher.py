"""Runs one workspace at a time as a separate process and reports how it went."""

import logging
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, Signal

from app import paths
from app.core import hub_link

log = logging.getLogger(__name__)
KEPT = "Everything finished is safe."
MAX_LOG = 1_000_000


@dataclass(frozen=True)
class Workspace:
    key: str
    title: str
    module: str
    after_crash: str = KEPT


ART = Workspace("art", "Art Studio", "app", "Finished results are safe. Anything that was still being made will be marked "
                "as interrupted when you open the project again.")
LIBRARY = Workspace("library", "Project Library", "project_library")
TRAINING = Workspace("training", "Training Studio", "training_studio")


@dataclass(frozen=True)
class Result:
    ok: bool
    problem: str = ""
    folder: str = ""      # the project that was open last


class WorkspaceLauncher(QObject):
    ready = Signal()
    finished = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.command: tuple = ()     # tests put their own program here
        self.workspace = ART
        self._process: QProcess | None = None
        self._folder, self._closed, self._pending = "", False, b""

    @property
    def log_file(self):
        return paths.logs_dir() / f"{self.workspace.module}_output.log"

    @property
    def running(self) -> bool:
        return self._process is not None

    def start(self, folder: str, workspace: Workspace = ART) -> bool:
        if self.running:
            return False
        self.workspace = workspace
        self._folder, self._closed, self._pending = "", False, b""
        try:
            if self.log_file.stat().st_size > MAX_LOG:
                self.log_file.replace(self.log_file.with_suffix(".old.log"))
        except OSError:
            pass
        process = QProcess(self)
        # An argument list, never a command line, so any folder name is safe.
        process.setProgram(sys.executable)
        process.setArguments([*(self.command or ("-m", workspace.module, "--from-hub")), str(folder)])
        process.setWorkingDirectory(str(paths.REPO_ROOT))
        process.setStandardErrorFile(str(self.log_file), QProcess.OpenModeFlag.Append)
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        self._process = process
        log.info("Opening %s for %s", workspace.title, folder)
        process.start()
        return True

    def stop(self) -> None:
        """End the workspace without letting it save. Only for one that never finished starting."""
        if self._process:
            self._process.kill()
            self._process.waitForFinished(5000)

    def _read(self):
        self._pending += bytes(self._process.readAllStandardOutput())
        *lines, self._pending = self._pending.split(b"\n")
        for line in lines:
            event = hub_link.parse(line.decode("utf-8", "replace").strip())
            if event is None:
                continue
            name, value = event
            if name == hub_link.READY:
                self.ready.emit()
            elif name == hub_link.PROJECT:
                self._folder = value
            elif name == hub_link.CLOSED:
                self._closed = True

    def _error(self, error):
        # Every other error is followed by finished().
        if error == QProcess.ProcessError.FailedToStart:
            self._done(Result(False, f"{self.workspace.title} couldn't be started: {self._process.errorString()}"))

    def _finished(self, code, status):
        self._read()
        log.info("%s ended: code %s, %s, saved: %s", self.workspace.title, code, status, self._closed)
        if self._closed or code == hub_link.EXIT_NOT_OPENED:
            self._done(Result(True, folder=self._folder))
        else:
            self._done(Result(False, f"{self.workspace.title} stopped unexpectedly. {self.workspace.after_crash}",
                              self._folder))

    def _done(self, result: Result):
        process, self._process = self._process, None
        process.deleteLater()
        self.finished.emit(result)
