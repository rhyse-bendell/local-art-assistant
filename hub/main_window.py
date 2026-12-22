"""The Hub window: the current project, the workspaces and recent projects."""

import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from app import APP_NAME
from app.backends.comfy_runtime import find_installation
from app.core.projects import MAX_IMAGES, list_projects
from app.core.settings import Settings
from app.widgets.dialogs import NewProjectDialog, OpenProjectDialog, show_in_file_manager

from .dialogs import HelpDialog, HubSettingsDialog, ManageDialog
from .project_registry import COPY, MOVED, Entry, NeedsDecision, Registry
from .project_summary import OK, HubError, Summary, summarize
from .workspace_launcher import ART, LIBRARY, TRAINING, Result, Workspace, WorkspaceLauncher

log = logging.getLogger(__name__)
RECENT = 6
PLANNED = (
    ("Dreamscape Studio", "A creative world built from your art.", "Planned", "An idea for the future. Nothing to open yet."),
)


@dataclass
class Snapshot:
    """What a background look at the disk found."""

    number: int
    active_id: str
    summary: Summary | None = None
    missing: set = field(default_factory=set)
    found: list = field(default_factory=list)     # folders of projects the Hub doesn't list yet
    ai: str = ""


class _Signals(QObject):
    ready = Signal(object)


class _Look(QRunnable):
    def __init__(self, signals, number, active: Entry | None, entries: list[Entry]):
        super().__init__()
        self.signals, self.number, self.active = signals, number, active
        self.entries = [(e.hub_project_id, e.folder) for e in entries]

    def run(self):
        shot = Snapshot(self.number, self.active.hub_project_id if self.active else "")
        try:
            settings = Settings.load()
            shot.missing = {i for i, folder in self.entries if not (Path(folder) / "project.json").is_file()}
            if self.active:
                shot.summary = summarize(Path(self.active.folder))
            if not self.entries:
                recent = [Path(f) for f in settings.recent_projects if (Path(f) / "project.json").is_file()]
                shot.found = list(dict.fromkeys(recent + [p[0] for p in list_projects(Path(settings.projects_root))]))
            installed = find_installation(settings.comfy_dir, settings.comfy_python)
            shot.ai = "installed, starts with Art Studio" if installed else "not set up (optional)"
        except Exception as exc:
            log.exception("Could not look at the projects")
            shot.summary = shot.summary or Summary("damaged", f"The project can't be read: {exc}")
        try:
            self.signals.ready.emit(shot)
        except RuntimeError:
            pass  # the window closed meanwhile


def _heading(text: str, scale: float) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() * scale)
    label.setFont(font)
    return label


class HubWindow(QMainWindow):
    updated = Signal()
    exiting = Signal()

    def __init__(self, registry: Registry, launcher: WorkspaceLauncher | None = None):
        super().__init__()
        self.registry = registry
        self.launcher = launcher or WorkspaceLauncher(self)
        self.launcher.ready.connect(self._workspace_ready)
        self.launcher.finished.connect(self._workspace_finished)
        self.missing: set[str] = set()
        self.summary: Summary | None = None
        self._summary_of = ""         # the project that summary describes
        self.found: list[Path] = []
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._signals = _Signals()
        self._signals.ready.connect(self._looked)
        self._look_number = 0
        self.setWindowTitle(APP_NAME)
        self.resize(1060, 760)
        self._build()
        if registry.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(registry.window_geometry.encode()))
        if registry.problem:
            self.show_message(registry.problem)
        self.refresh()

    # ---- layout --------------------------------------------------------------------

    def _build(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(12)

        row = QHBoxLayout()
        row.addWidget(_heading(APP_NAME, 1.8))
        row.addStretch(1)
        row.addWidget(self._button("Settings", self.settings_dialog))
        row.addWidget(self._button("Help", lambda: HelpDialog(self).exec()))
        layout.addLayout(row)

        self.message = QFrame(frameShape=QFrame.Shape.StyledPanel, visible=False)
        row = QHBoxLayout(self.message)
        self.message_text = QLabel(wordWrap=True)
        self.message_text.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.message_text, 1)
        self.message_log = self._button("Show Log", lambda: show_in_file_manager(self.launcher.log_file))
        row.addWidget(self.message_log)
        row.addWidget(self._button("Dismiss", self.message.hide))
        layout.addWidget(self.message)

        layout.addWidget(_heading("Current project", 1.25))
        row = QHBoxLayout()
        self.chooser = QComboBox()
        self.chooser.setAccessibleName("Current project")
        self.chooser.setMinimumWidth(280)
        self.chooser.activated.connect(lambda _i: self.choose_project(self.chooser.currentData()))
        row.addWidget(self.chooser, 1)
        self.new_button = self._button("New…", self.new_project_dialog)
        self.open_button = self._button("Open Existing…", self.open_project_dialog)
        self.manage_button = self._button("Manage…", lambda: ManageDialog(self).exec())
        for button in (self.new_button, self.open_button, self.manage_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.details = QLabel(wordWrap=True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        row = QHBoxLayout()
        self.add_found_button = self._button("", self.add_found_projects)
        self.locate_button = self._button("Locate…", lambda: self.locate_project(self.registry.active_id))
        self.forget_button = self._button("Remove from List", lambda: self.forget_project(self.registry.active_id))
        for button in (self.add_found_button, self.locate_button, self.forget_button):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        layout.addWidget(_heading("What would you like to do?", 1.25))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.art_button = self._button("Open Art Studio", lambda: self.open_workspace(ART))
        self.art_button.setMinimumHeight(38)
        self.art_button.setDefault(True)
        self.art_note = QLabel(wordWrap=True)
        grid.addWidget(self._card("Art Studio", "Make Cricut stencils, impressionist paintings and AI art from your photos.",
                                  self.art_button, self.art_note), 0, 0)
        self.library_button = self._button("Open Project Library", lambda: self.open_workspace(LIBRARY))
        self.library_button.setMinimumHeight(38)
        grid.addWidget(self._card("Project Library", "Browse photos and results, and see where each one came from.",
                                  self.library_button), 0, 1)
        self.training_button = self._button("Open Training Studio", lambda: self.open_workspace(TRAINING))
        self.training_button.setMinimumHeight(38)
        grid.addWidget(self._card("Training Studio", "Sort, tag and caption photos, make datasets and train LoRAs. "
                                  "Only training itself needs an NVIDIA graphics card.", self.training_button), 1, 0)
        self.workspace_buttons = {ART: self.art_button, LIBRARY: self.library_button, TRAINING: self.training_button}
        self.planned_buttons = []
        for index, (title, text, state, tip) in enumerate(PLANNED, len(self.workspace_buttons)):
            button = QPushButton(state, enabled=False)
            button.setMinimumHeight(38)
            card = self._card(title, text, button)
            card.setToolTip(tip)
            self.planned_buttons.append(button)
            grid.addWidget(card, index // 2, index % 2)
        layout.addLayout(grid)

        self.recent_heading = _heading("Recent projects", 1.25)
        layout.addWidget(self.recent_heading)
        self.recent_row = QGridLayout()
        layout.addLayout(self.recent_row)
        layout.addStretch(1)

        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        self.setCentralWidget(scroll)
        self.ai_label = QLabel()
        self.statusBar().addWidget(QLabel("Stencils and painting: ready"))
        self.statusBar().addWidget(self.ai_label)
        self.statusBar().addPermanentWidget(QLabel("Everything stays on this computer"))

    @staticmethod
    def _button(text, handler) -> QPushButton:
        button = QPushButton(text)
        button.setAutoDefault(True)  # Enter works on the focused button
        button.clicked.connect(lambda _checked=False: handler())
        return button

    @staticmethod
    def _card(title, text, button, note=None) -> QFrame:
        card = QFrame(frameShape=QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(_heading(title, 1.15))
        layout.addWidget(QLabel(text, wordWrap=True))
        if note:
            layout.addWidget(note)
        layout.addStretch(1)
        layout.addWidget(button)
        return card

    # ---- messages (overridden in tests) --------------------------------------------

    def warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def show_message(self, text: str, with_log: bool = False) -> None:
        self.message_text.setText(text)
        self.message_log.setVisible(with_log)
        self.message.show()

    # ---- what's on screen ----------------------------------------------------------

    def refresh(self):
        """Show what is known, then look at the disk in the background."""
        self._look_number += 1
        if self._summary_of != self.registry.active_id:
            self.summary = None
        self._show()
        self.pool.start(_Look(self._signals, self._look_number, self.registry.active, self.registry.entries))

    def _looked(self, shot: Snapshot):
        if shot.number != self._look_number:
            return
        self.missing, self.found, self.summary = shot.missing, shot.found, shot.summary
        self._summary_of = shot.active_id
        self.ai_label.setText(f"AI engine: {shot.ai}")
        active = self.registry.active
        if active and shot.summary and shot.summary.state == OK:
            active.name = shot.summary.name   # it may have been changed outside the Hub
        self._show()

    def labels(self) -> dict[str, str]:
        """Names for the chooser. Projects with the same name also show their folder."""
        counts = Counter(e.name for e in self.registry.entries)
        return {e.hub_project_id: e.name + (f"  ({Path(e.folder).name})" if counts[e.name] > 1 else "")
                + ("  (folder missing)" if e.hub_project_id in self.missing else "") for e in self.registry.entries}

    def _show(self):
        active, labels = self.registry.active, self.labels()
        entries = self.registry.by_recent_use()
        self.chooser.clear()
        for entry in entries:
            self.chooser.addItem(labels[entry.hub_project_id], entry.hub_project_id)
            self.chooser.setItemData(self.chooser.count() - 1, entry.folder, Qt.ItemDataRole.ToolTipRole)
        self.chooser.setPlaceholderText("Choose a project" if entries else "No projects yet")
        self.chooser.setCurrentIndex(self.chooser.findData(self.registry.active_id) if active else -1)
        self.chooser.setEnabled(bool(entries) and not self.launcher.running)
        for button in (self.new_button, self.open_button):
            button.setEnabled(not self.launcher.running)
        self.manage_button.setEnabled(bool(entries) and not self.launcher.running)

        summary = self.summary
        self.details.setText(self._describe(active, summary))
        self.details.setToolTip(active.folder if active else "")
        problem = bool(active and summary and summary.state != OK)
        self.locate_button.setVisible(problem and active.hub_project_id in self.missing)
        self.forget_button.setVisible(problem)
        self.add_found_button.setVisible(not entries and bool(self.found))
        self.add_found_button.setText(f"Add the {len(self.found)} Projects Found" if len(self.found) > 1
                                      else "Add the Project Found")

        usable = bool(active and summary and summary.state == OK)
        for workspace, button in self.workspace_buttons.items():
            opening = self.launcher.running and self.launcher.workspace == workspace
            button.setEnabled(usable and not self.launcher.running)
            button.setText(f"Opening {workspace.title}…" if opening else f"Open {workspace.title}")
        self.art_note.setText("" if usable or (active and not summary) else "Choose a project first." if not active
                              else "This project can't be opened right now.")
        self.art_note.setVisible(bool(self.art_note.text()))

        while self.recent_row.count():
            self.recent_row.takeAt(0).widget().deleteLater()
        self.recent_buttons = []
        for index, entry in enumerate([e for e in entries if e is not active][:RECENT]):
            button = self._button(labels[entry.hub_project_id].replace("&", "&&"),
                                  lambda i=entry.hub_project_id: self.choose_project(i))
            button.setToolTip(entry.folder)
            button.setEnabled(not self.launcher.running)
            self.recent_row.addWidget(button, index // 3, index % 3)
            self.recent_buttons.append(button)
        self.recent_heading.setVisible(bool(self.recent_buttons))
        self.updated.emit()

    def _describe(self, active: Entry | None, summary: Summary | None) -> str:
        if not active:
            if self.registry.entries:
                return "Choose a project above, create a new one, or open an existing one."
            found = (f"\n\n{len(self.found)} existing Art Studio project{'s were' if len(self.found) > 1 else ' was'} "
                     "found on this computer. Adding them doesn't move or change your work.") if self.found else ""
            return ("Welcome. A project holds the photos and artwork that belong together, such as Faerie or Ironwood. "
                    "Create a new one, or open one you already have." + found)
        if summary is None:
            return f"{active.folder}\nChecking the project…"
        if active.hub_project_id in self.missing:
            return (f"{active.name} was last in this folder, which can't be found now:\n{active.folder}\n"
                    "If it's on a drive that isn't connected, connect it and come back to this window. "
                    "If you moved the folder, use Locate. No other project was opened in its place.")
        if summary.state != OK:
            return f"{active.folder}\n{summary.problem}"
        parts = [f"Photos in Art Studio: {summary.photos} of {MAX_IMAGES}", f"Finished results: {summary.completed}"]
        for count, text in ((summary.unfinished, "unfinished"), (summary.unreadable, "unreadable results"),
                            (summary.photos_missing, "photo files missing")):
            if count:
                parts.append(f"{count} {text}")
        return f"{active.folder}\n{'     '.join(parts)}\n{summary.studio_line}"

    def changeEvent(self, event):
        super().changeEvent(event)
        # A drive may have been connected, or a project changed, while the Hub was in the background.
        if (event.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and not self.launcher.running):
            self.refresh()

    # ---- projects ------------------------------------------------------------------

    def _try(self, title: str, action, *args):
        """Run a registry change; show problems instead of raising. Returns None if it failed."""
        try:
            result = action(*args)
        except NeedsDecision:
            raise
        except HubError as exc:
            self.warn(title, str(exc))
            self.refresh()
            return None
        self.refresh()
        return result

    def choose_project(self, hub_id: str) -> None:
        if self.launcher.running or not self.registry.get(hub_id):
            return
        self.message.hide()
        self._try("Can't switch projects", self.registry.activate, hub_id)

    def new_project_dialog(self):
        dialog = NewProjectDialog(self, Settings.load().projects_root)
        dialog.name.setPlaceholderText("Faerie")
        if dialog.exec():
            self.create_project(dialog.name.text(), dialog.root.text().strip())

    def create_project(self, name: str, root) -> Entry | None:
        return self._try("Can't create the project", self.registry.create, name, root)

    def open_project_dialog(self):
        dialog = OpenProjectDialog(self, Settings.load())
        if dialog.exec() and dialog.chosen:
            self.add_project(dialog.chosen)

    def add_project(self, folder, activate: bool = True) -> Entry | None:
        title = "Can't open the project"
        try:
            entry = self._try(title, self.registry.register, folder)
        except NeedsDecision as need:
            if need.kind == COPY:
                question = (f"This folder is a copy of {need.entry.name}, which is still in\n{need.entry.folder}\n\n"
                            "Add the copy as a separate project?")
            else:
                question = (f"{need.entry.name} was last in\n{need.entry.folder}\nwhich can't be found now.\n\n"
                            "Did it move to the folder you just chose?")
            if not self.confirm("Project already listed", question):
                return None
            entry = self._try(title, self.registry.register, folder, COPY if need.kind == COPY else MOVED)
        if entry and activate:
            self.choose_project(entry.hub_project_id)
        return entry

    def add_found_projects(self):
        added = [entry for folder in reversed(self.found) if (entry := self.add_project(folder, activate=False))]
        if added:
            self.choose_project(added[-1].hub_project_id)

    def locate_project(self, hub_id: str):
        entry = self.registry.get(hub_id)
        folder = QFileDialog.getExistingDirectory(self, f"Where is {entry.name} now?")
        if folder:
            self._try("Can't use that folder", self.registry.locate, hub_id, folder)

    def rename_project(self, hub_id: str, name: str):
        self._try("Can't rename the project", self.registry.rename, hub_id, name)

    def forget_project(self, hub_id: str):
        entry = self.registry.get(hub_id)
        if self.confirm("Remove from list", f"Take {entry.name} off this list? Its folder, photos and results stay "
                        "where they are, and you can add it again with Open Existing."):
            self._try("Can't change the list", self.registry.forget, hub_id)

    def settings_dialog(self):
        if HubSettingsDialog(self).exec():
            self.refresh()

    # ---- workspaces ----------------------------------------------------------------

    def open_workspace(self, workspace: Workspace):
        active = self.registry.active
        if not active or self.launcher.running:
            return
        self.message.hide()
        if self.launcher.start(active.folder, workspace):
            self.registry.note_opened(active.hub_project_id, workspace.key)
            self._show()

    def _workspace_ready(self):
        self.hide()

    def _workspace_finished(self, result: Result):
        note = ""
        if result.folder:
            active = self.registry.active
            if not active or self.registry.at(result.folder) is not active:
                entry = self.add_project(result.folder)
                if entry:
                    note = f"You changed to {entry.name} in Art Studio, so it's now the current project."
        self.refresh()
        if result.problem or note:
            self.show_message(result.problem or note, with_log=bool(result.problem))
        self.show()
        self.raise_()
        self.activateWindow()
        self.workspace_buttons[self.launcher.workspace].setFocus()

    def closeEvent(self, event):
        if self.launcher.running:
            if not self.isVisible():
                event.ignore()       # a workspace is in use; the Hub comes back when it closes
                return
            if not self.confirm(f"{self.launcher.workspace.title} is still opening", "Stop it and close the Hub?"):
                event.ignore()
                return
            self.launcher.finished.disconnect(self._workspace_finished)
            self.launcher.stop()
        self._look_number += 1
        self.pool.waitForDone(5000)
        self.registry.window_geometry = self.saveGeometry().toBase64().data().decode()
        try:
            self.registry.save()
        except HubError as exc:
            log.warning("%s", exc)
        event.accept()
        self.exiting.emit()
