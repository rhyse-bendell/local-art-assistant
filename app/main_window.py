"""The main window: ties the project, the job queues and the widgets together."""

import logging
import random
from itertools import zip_longest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QByteArray, QLockFile, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout,
                               QWidget)

from shared import lora_registry

from . import APP_NAME, styles
from .backends.comfy_runtime import AIStatus, ComfyRuntime
from .core import health
from .core.export import ExportOptions, export_run
from .core import imaging, masks, pictures, things, variations
from .core.jobs import MAX_SEED, SETTINGS, SOURCE_SIDE, Job, JobCanceled, check_parameters
from .core.projects import ARCHIVED, COMPLETED, CURRENT, FAILED, MAX_IMAGES, ImportReport, Project, ProjectError
from .core.scheduler import FINISHED, RunScheduler
from .core.settings import Settings
from .faces import store as faces
from .pipelines import charcoal, oil, scene, stencil, subject
from .widgets.controls import SUBJECTS, ControlsPanel, default_stencil
from .widgets.dialogs import (ArtifactsDialog, ExportDialog, NewProjectDialog, OpenProjectDialog, SettingsDialog,
                              TextDialog, describe_run, show_in_file_manager)
from .widgets.faces import FaceDialog
from .widgets.gallery import Gallery
from .widgets.history import HistoryPanel, SaveChoiceDialog, TargetDialog, summary, title, when
from .widgets.mask_editor import MaskEditor
from .widgets.picker import PickDialog
from .widgets.viewer import CompareView

log = logging.getLogger(__name__)
QUICK_SIDE = 800          # stencil previews are drawn at this size first, then at full size
IMAGE_FILTER = "Photos (*.jpg *.jpeg *.png *.webp)"
VIEWS = {"original": "Original", "latest": "Original | Latest", "divider": "Before / After",
         "classical": "Classical", "ai": "AI", "both": "Compare Both"}


class _Bridge(QObject):
    """Carries events from worker threads to the GUI thread."""

    job_changed = Signal(object)
    ai_status = Signal(object)
    import_progress = Signal(int, int, str)
    import_done = Signal(object, object)
    export_done = Signal(int, str, str)
    health_ready = Signal(str)
    preview_ready = Signal(int, object, str, str)     # number, picture, problem, title


class _Task(QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function = function

    def run(self):
        try:
            self.function()
        except RuntimeError:
            log.debug("Background task ended after the window closed", exc_info=True)
        except Exception:
            log.exception("Background task failed")


class MainWindow(QMainWindow):
    project_opened = Signal(str)     # folder
    closed = Signal()                # everything is saved and the project is released

    def __init__(self, settings: Settings | None = None, from_hub: bool = False):
        super().__init__()
        self.from_hub = from_hub
        self.settings = settings or Settings.load()
        self.project: Project | None = None
        self._project_lock: QLockFile | None = None
        self.ai = AIStatus("not_configured", "Checking the AI engine…")
        self.runtime = ComfyRuntime(self.settings)
        self.bridge = _Bridge()
        self.scheduler = RunScheduler(self.runtime, self.bridge.job_changed.emit)
        self.pool = QThreadPool(self)
        self.preview_pool = QThreadPool(self)
        self.preview_pool.setMaxThreadCount(1)
        self._preview_number = 0       # the newest request; older ones give up
        self._preview = None           # name of the preview on screen
        self._preview_title = ""
        self._preview_problem = ""
        self._batches: dict[str, str] = {}     # photo -> the folder of its latest variations
        self._targets: dict[tuple, str] = {}   # (photo, style, method) -> the result the user chose to replace
        self._session_saving = ""      # the answer to 'Ask every time', if it is to be remembered
        self._comparing: list = []     # results picked for comparison
        self._focus = ""               # method of the result picked last
        self._preview_source = None    # (photo path, pixels), so dragging a slider doesn't reload the photo
        self._preview_timer = QTimer(self, interval=200, singleShot=True)
        self._preview_timer.timeout.connect(self._start_preview)
        self._importing = False
        self._checking_ai = False
        self._rows: dict[str, int] = {}
        self._settings_dialog: SettingsDialog | None = None
        self.shown_runs: list = []

        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self._build()
        self._connect()
        self._restore_window()
        self._show_project()
        self._start_ai(self.settings.comfy_autostart)
        self._ai_timer = QTimer(self, interval=8000)
        self._ai_timer.timeout.connect(lambda: self._start_ai(False))
        self._ai_timer.start()

    # ---- layout --------------------------------------------------------------------

    def _build(self):
        bar = self.addToolBar("Main")
        bar.setObjectName("main")
        bar.setMovable(False)
        self.actions_by_name = {}
        leave = QAction("← Return to Hub" if self.from_hub else "Close Art Studio", self)
        leave.setToolTip("Save, close Art Studio and go back to the Hub" if self.from_hub
                         else "Save and close. Art Studio was started without the Hub.")
        leave.triggered.connect(lambda _checked=False: self.close())
        bar.addAction(leave)
        bar.addSeparator()
        self.actions_by_name["leave"] = leave
        for name, text, key, handler in (
                ("new", "New", QKeySequence.StandardKey.New, self.new_project_dialog),
                ("open", "Open", QKeySequence.StandardKey.Open, self.open_project_dialog),
                ("save", "Save", QKeySequence.StandardKey.Save, self.save_project),
                ("add", "Add Images", "Ctrl+I", self.add_images_dialog),
                ("folder", "Add Folder", "Ctrl+Shift+I", self.add_folder_dialog),
                ("settings", "Settings", "Ctrl+,", self.settings_dialog)):
            action = QAction(text, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda _checked=False, h=handler: h())
            bar.addAction(action)
            self.actions_by_name[name] = action
        self.recent_menu = QMenu(self)
        recent = QToolButton(text="Recent", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        recent.setMenu(self.recent_menu)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        bar.insertWidget(self.actions_by_name["save"], recent)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        self.context_label = QLabel()
        self.context_label.setContentsMargins(0, 0, 9, 0)
        bar.addWidget(self.context_label)

        # Left: photos
        left = QWidget()
        layout = QVBoxLayout(left)
        self.project_label = QLabel(wordWrap=True)
        font = self.project_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.project_label.setFont(font)
        self.count_label = QLabel()
        self.gallery = Gallery()
        row = QHBoxLayout()
        self.check_all = QPushButton("Select All")
        self.check_none = QPushButton("None")
        row.addWidget(self.check_all)
        row.addWidget(self.check_none)
        layout.addWidget(self.project_label)
        layout.addWidget(self.count_label)
        layout.addWidget(self.gallery, 1)
        layout.addLayout(row)

        # Centre: comparison
        centre = QWidget()
        layout = QVBoxLayout(centre)
        row = QHBoxLayout()
        self.view_group = QButtonGroup(self)
        self.view_buttons = {}
        for key, label in VIEWS.items():
            button = QPushButton(label, checkable=True)
            self.view_group.addButton(button)
            self.view_buttons[key] = button
            row.addWidget(button)
        self.view_buttons["latest"].setChecked(True)
        row.addStretch(1)
        self.live = QCheckBox("Live preview", checked=True)
        self.live.setToolTip("Shows Classical changes as you move the sliders. Press Process to keep a result.")
        row.addWidget(self.live)
        self.fit_button = QPushButton("Fit")
        self.actual_button = QPushButton("1:1")
        for button in (self.fit_button, self.actual_button):
            button.setMaximumWidth(56)
            row.addWidget(button)
        layout.addLayout(row)
        self.compare = CompareView()
        layout.addWidget(self.compare, 1)
        row = QHBoxLayout()
        self.history = {}
        for method, label in ((styles.CLASSICAL, "Classical:"), (styles.AI, "AI:")):
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(16)
            combo.setAccessibleName(f"{label} result history")
            self.history[method] = combo
            row.addWidget(QLabel(label))
            row.addWidget(combo, 1)
        self.artifact = QComboBox()
        self.artifact.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.artifact.setMinimumContentsLength(14)
        row.addWidget(QLabel("Show:"))
        row.addWidget(self.artifact, 1)
        layout.addLayout(row)

        # Right: controls
        self.controls = ControlsPanel(self.settings.units)

        self.columns = QSplitter(Qt.Orientation.Horizontal)
        for widget in (left, centre, self.controls):
            self.columns.addWidget(widget)
        self.columns.setStretchFactor(1, 1)
        self.columns.setSizes([260, 840, 340])

        # Bottom: jobs, details, log
        self.jobs = QTableWidget(0, 4)
        self.jobs.setHorizontalHeaderLabels(["Photo", "Result", "Status", "Message"])
        self.jobs.verticalHeader().hide()
        self.jobs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.jobs.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((220, 200, 170)):
            self.jobs.setColumnWidth(column, width)
        self.details = QPlainTextEdit(readOnly=True)
        self.log_view = QPlainTextEdit(readOnly=True, maximumBlockCount=1000)
        self.tabs = QTabWidget()
        self.results = HistoryPanel()
        self.tabs.addTab(self.jobs, "Jobs")
        self.tabs.addTab(self.results, "Results")
        self.tabs.addTab(self.details, "Details")
        self.tabs.addTab(self.log_view, "Log")
        bottom = QWidget()
        layout = QVBoxLayout(bottom)
        layout.setContentsMargins(9, 0, 9, 4)
        layout.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        self.bottom_buttons = {}
        for name, text, handler in (
                ("export", "Export Selected…", lambda: self.export_dialog(ExportDialog.SHOWN)),
                ("export_all", "Export All…", lambda: self.export_dialog(ExportDialog.ALL)),
                ("artifacts", "Open Artifacts", self.artifacts_dialog),
                ("project_folder", "Open Project Folder", lambda: show_in_file_manager(self.project.folder)),
                ("pictures", "Open Pictures Folder", self.open_pictures),
                ("reuse", "Reuse These Settings", self.reuse_settings),
                ("load", "Load Settings from Picture…", self.load_settings),
                ("log", "View Log", self.view_run_log)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, h=handler: h())
            row.addWidget(button)
            self.bottom_buttons[name] = button
        row.addStretch(1)
        layout.addLayout(row)

        self.rows = QSplitter(Qt.Orientation.Vertical)
        self.rows.addWidget(self.columns)
        self.rows.addWidget(bottom)
        self.rows.setStretchFactor(0, 1)
        self.rows.setSizes([600, 260])
        self.setCentralWidget(self.rows)

        self.status_ai = QLabel()
        self.status_jobs = QLabel("Jobs: 0")
        self.statusBar().addPermanentWidget(QLabel("Classical: Ready"))
        self.statusBar().addPermanentWidget(self.status_ai)
        self.statusBar().addPermanentWidget(self.status_jobs)

    def _connect(self):
        self.bridge.job_changed.connect(self._job_changed)
        self.bridge.ai_status.connect(self._ai_changed)
        self.bridge.import_progress.connect(
            lambda i, n, name: self.statusBar().showMessage(f"Importing {i + 1} of {n}: {name}"))
        self.bridge.import_done.connect(self._import_done)
        self.bridge.export_done.connect(self._export_done)
        self.bridge.health_ready.connect(self._health_ready)
        self.bridge.preview_ready.connect(self._preview_ready)
        self.controls.look_changed.connect(self._settings_edited)
        self.controls.subject_edited.connect(self._subject_edited)
        self.live.toggled.connect(lambda on: self._settings_edited() if on else self._drop_preview(render=True))
        self.gallery.files_dropped.connect(self.import_files)
        self.gallery.image_selected.connect(lambda _id: self._photo_selected())
        self.gallery.image_selected.connect(lambda _id: self._update_counts())
        self.gallery.checks_changed.connect(self._update_counts)
        self.check_all.clicked.connect(lambda: self.gallery.check_all(True))
        self.check_none.clicked.connect(lambda: self.gallery.check_all(False))
        self.view_group.buttonClicked.connect(lambda _b: self._view_chosen())
        self.fit_button.clicked.connect(self.compare.fit)
        self.actual_button.clicked.connect(self.compare.actual_pixels)
        for combo in self.history.values():
            combo.activated.connect(lambda _i: self._view_chosen(runs=True))
        self.artifact.activated.connect(lambda _i: self._render())
        self.controls.process_requested.connect(self.process_selected)
        self.controls.variations_requested.connect(self.make_variations)
        self.controls.folder_requested.connect(self.open_pictures)
        self.controls.cancel_requested.connect(self.cancel_jobs)
        self.controls.configure_ai.connect(lambda: self.settings_dialog(1))
        self.controls.style_changed.connect(lambda _s: self.refresh_view())
        self.controls.style_changed.connect(lambda _s: self._update_saving())
        self.controls.method_buttons.idToggled.connect(lambda _id, _on: self._update_saving())
        self.controls.three.toggled.connect(lambda _on: self._update_saving())
        self.controls.saving_changed.connect(self._saving_edited)
        self.controls.choose_target.connect(self.choose_targets)
        self.controls.edit_mask.connect(self.edit_mask)
        self.controls.pick.connect(self.pick_what_matters)
        self.controls.identity_chosen.connect(self._identity_chosen)
        self.controls.version_chosen.connect(self._version_chosen)
        self.controls.change_face.connect(self.change_face)
        self.controls.subject_mode.activated.connect(lambda _i: self._subject_mode_chosen())
        self.results.picked.connect(self.show_run)
        self.results.action.connect(self._result_action)
        self.jobs.itemSelectionChanged.connect(self._job_row_selected)

    def _restore_window(self):
        if self.settings.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.window_geometry.encode()))
        for name, splitter in (("columns", self.columns), ("rows", self.rows)):
            state = self.settings.splitters.get(name)
            if state:
                splitter.restoreState(QByteArray.fromBase64(state.encode()))

    # ---- messages (overridden in tests) --------------------------------------------

    def warn(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def ask_text(self, title: str, label: str, value: str, long: bool = False) -> str | None:
        ask = QInputDialog.getMultiLineText if long else QInputDialog.getText
        text, ok = ask(self, title, label, text=value)
        return text if ok else None

    def ask_targets(self, slots: list, chosen: dict) -> dict | None:
        dialog = TargetDialog(self, slots, chosen)
        return dialog.targets() if dialog.exec() else None

    def ask_saving(self, text: str) -> tuple[str, bool] | None:
        """('new' or 'replace', remember it for this session), or None to cancel."""
        dialog = SaveChoiceDialog(self, text)
        return (dialog.choice, dialog.remember.isChecked()) if dialog.exec() and dialog.choice else None

    def note(self, text: str) -> None:
        self.statusBar().showMessage(text, 8000)
        self.log_view.appendPlainText(text)

    # ---- projects ------------------------------------------------------------------

    def _may_switch(self) -> bool:
        if self._importing or self.scheduler.active():
            self.warn("Still working", "Wait for the current work to finish, or cancel it, before changing projects.")
            return False
        return True

    def new_project_dialog(self):
        if not self._may_switch():
            return
        dialog = NewProjectDialog(self, self.settings.projects_root)
        if dialog.exec():
            self.create_project(dialog.name.text(), Path(dialog.root.text().strip()))

    def create_project(self, name: str, root: Path) -> bool:
        try:
            project = Project.create(name, root)
        except ProjectError as exc:
            self.warn("Can't create the project", str(exc))
            return False
        return self._use_project(project)

    def open_project_dialog(self):
        if not self._may_switch():
            return
        dialog = OpenProjectDialog(self, self.settings)
        if dialog.exec():
            self.open_project(dialog.chosen)

    def open_project(self, folder) -> bool:
        folder = Path(folder)
        if not self._may_switch():
            return False
        if self.project and self.project.folder == folder:
            return True
        # Lock first: opening marks unfinished runs as interrupted, which must not
        # happen to a project that another window is still working on.
        lock = self._lock(folder)
        if lock is None:
            return False
        try:
            project = Project.open(folder)
        except ProjectError as exc:
            lock.unlock()
            self.warn("Can't open the project", str(exc))
            return False
        return self._use_project(project, lock)

    def _lock(self, folder: Path) -> QLockFile | None:
        if not folder.is_dir():
            self.warn("Can't open the project", f"The folder no longer exists: {folder}")
            return None
        lock = QLockFile(str(folder / ".in_use.lock"))
        lock.setStaleLockTime(0)  # only a crashed owner makes a lock stale
        if not lock.tryLock(200):
            self.warn("Project in use", "This project is already open in another Faerie Art Lab window.")
            return None
        return lock

    def _use_project(self, project: Project, lock: QLockFile | None = None) -> bool:
        lock = lock or self._lock(project.folder)
        if lock is None:
            return False
        self._close_project()
        self.gallery.clear()        # while no project is open, so nothing looks for the old photos in the new project
        self.project, self._project_lock = project, lock
        self._file_log = logging.FileHandler(project.folder / "logs" / "app.log", encoding="utf-8", delay=True)
        self._file_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger("app").addHandler(self._file_log)
        self.settings.remember_project(project.folder)
        self.controls.set_loras(lora_registry.available(project.folder))
        if project.data["ui_state"]:
            saved_oil = project.data["ui_state"].get("oil", {})
            if "stroke_size" not in saved_oil:   # saved before the brushstroke painter existed
                project.data["ui_state"].pop("oil", None)
                project.data["ui_state"].get("ai", {}).pop(styles.OIL, None)
            drawing = project.data["ui_state"].get("stencil", {})
            if drawing and "mode" not in drawing:   # saved before the subject finder existed
                project.data["ui_state"]["stencil"] = {
                    **default_stencil(), **{k: drawing[k] for k in ("width_mm", "background") if k in drawing}}
                project.data["ui_state"].get("ai", {}).pop(styles.STENCIL, None)
            try:
                self.controls.restore(project.data["ui_state"])
            except (KeyError, ValueError, TypeError) as exc:
                log.warning("Saved panel settings could not be restored: %s", exc)
        self._show_project()
        self.note(f"Opened {project.name}")
        self.project_opened.emit(str(project.folder))
        return True

    def _close_project(self):
        if self.project:
            self._remember_controls()
            logging.getLogger("app").removeHandler(self._file_log)
            self._file_log.close()
            self._project_lock.unlock()
            self.project = None

    def _remember_controls(self):
        try:
            self.project.data["ui_state"] = self.controls.state()
            self.project.save()
        except OSError as exc:
            self.warn("Can't save the project", str(exc))

    def save_project(self):
        if self.project:
            self._remember_controls()
            self.note("Project saved. Photos and results are always saved as you work.")

    def _fill_recent(self):
        self.recent_menu.clear()
        for folder in self.settings.recent_projects:
            if (Path(folder) / "project.json").is_file():
                self.recent_menu.addAction(Path(folder).name, lambda f=folder: self.open_project(f))
        if self.recent_menu.isEmpty():
            self.recent_menu.addAction("No recent projects").setEnabled(False)

    def _show_project(self):
        project = self.project
        self.setWindowTitle(f"{project.name} - Art Studio - {APP_NAME}" if project else f"Art Studio - {APP_NAME}")
        self.context_label.setText(f"{project.name}  /  Art Studio" if project else "Art Studio")
        self.project_label.setText(project.name if project else "No project open")
        self._targets.clear()
        self._batches.clear()
        self.controls.save_here.setChecked(bool(project and project.data.get("save_mode")))
        self.controls.save_mode.setCurrentIndex(max(0, self.controls.save_mode.findData(self.save_mode())))
        self.gallery.clear()
        self.jobs.setRowCount(0)
        self._rows.clear()
        for name in ("save", "add", "folder"):
            self.actions_by_name[name].setEnabled(project is not None)
        if project:
            for image in project.images:
                self.gallery.add_image(image, project.thumbnail_path(image["image_id"]), checked=False)
                self._update_image_status(image["image_id"])
            if project.images:
                self.gallery.setCurrentRow(0)
        self._update_counts()
        self.refresh_view()

    # ---- import --------------------------------------------------------------------

    def add_images_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add photos", "", IMAGE_FILTER)
        if files:
            self.import_files(files)

    def add_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of photos")
        if folder:
            self.import_files([folder])

    def import_files(self, files):
        if not self.project:
            self.warn("No project open", "Create or open a project first, then add photos.")
            return
        if self._importing:
            self.warn("Still importing", "Wait for the current import to finish.")
            return
        self._importing = True
        project = self.project

        def work():
            try:
                report = project.import_paths(files, self.bridge.import_progress.emit)
            except Exception as exc:
                log.exception("Import failed")
                report = ImportReport(rejected=[("Import", str(exc))])
            self.bridge.import_done.emit(project, report)

        self.pool.start(_Task(work))

    def _import_done(self, project, report):
        self._importing = False
        for image_id in report.added:
            self.gallery.add_image(project.image(image_id), project.thumbnail_path(image_id), checked=True)
        if report.added and not self.gallery.current_id():
            self.gallery.select(report.added[0])
        self._update_counts()
        text = f"Added {len(report.added)} photo{'' if len(report.added) == 1 else 's'}."
        if report.ignored:
            text += f" Ignored {report.ignored} other files."
        self.note(text)
        if report.rejected:
            shown = "\n".join(f"• {name}: {reason}" for name, reason in report.rejected[:12])
            more = len(report.rejected) - 12
            self.warn("Some files weren't added", f"{text}\n\nNot added:\n{shown}"
                      + (f"\n…and {more} more" if more > 0 else ""))

    def _update_counts(self):
        total = len(self.project.images) if self.project else 0
        checked = self.gallery.checked_ids()
        if not self.project:
            self.count_label.setText("Create or open a project to begin.")
        elif not total:
            self.count_label.setText("Drop photos here, or use Add Images.")
        else:
            self.count_label.setText(f"{total} of {MAX_IMAGES} photos, {len(checked)} ticked")
        self.controls.process_button.setEnabled(bool(self._ids_to_process()))
        self.controls.variation_button.setEnabled(bool(self._ids_to_process()))
        self.controls.folder_button.setEnabled(bool(self.gallery.current_id()))
        self.controls.process_button.setText(f"Process {len(checked)} Ticked Photo{'' if len(checked) == 1 else 's'}"
                                             if checked else "Process This Photo")
        self._update_saving()

    # ---- how results are saved ------------------------------------------------------

    def save_mode(self) -> str:
        """new, replace or ask. The project's own choice comes before the one for all projects."""
        mode = (self.project and self.project.data.get("save_mode")) or self.settings.save_mode
        return mode if mode in ("new", "replace", "ask") else "new"

    def _saving_edited(self):
        mode = self.controls.save_mode.currentData()
        self._session_saving = ""
        try:
            if self.project and self.controls.save_here.isChecked():
                self.project.data["save_mode"] = mode
                self.project.save()
            else:
                if self.project and self.project.data.pop("save_mode", None):
                    self.project.save()
                self.settings.save_mode = mode
                self.settings.save()
        except OSError as exc:
            self.warn("Can't save", str(exc))
        self._update_saving()

    def _slots(self) -> list[tuple]:
        """One (photo, style, method) for every result that Process would make."""
        return [(image_id, self.controls.current_style(), method)
                for image_id in self._ids_to_process() for method in self.controls.methods()]

    def _slot_name(self, slot: tuple) -> str:
        photo = self.project.image(slot[0])["original_name"]
        return f"{photo}: {'AI' if slot[2] == styles.AI else 'Classical'}"

    def _missing_targets(self, slots: list[tuple]) -> dict[tuple, str]:
        """Why each slot can't replace anything yet. Empty if every target is valid."""
        found = {slot: self.project.replacement_problem(*slot, self._targets.get(slot)) for slot in slots}
        return {slot: problem for slot, problem in found.items() if problem}

    def _update_saving(self):
        """Say in the panel exactly what Process will do to the saved results."""
        c = self.controls
        slots = self._slots() if self.project else []
        mode = self.save_mode()
        if mode == "ask" and self._session_saving:
            mode = self._session_saving
        c.save_target.setVisible(mode == "replace" and bool(slots))
        count = len({slot[0] for slot in slots})
        photos = f"{count} photo{'' if count == 1 else 's'}"
        if not slots:
            text = ""
        elif mode == "new":
            text = f"{photos}: creates new results. All existing results are kept."
        elif mode == "ask":
            text = f"{photos}: you'll be asked whether to create or replace. Nothing is replaced without your choice."
        elif self._three():
            text = "Three strengths make three results, which can't replace one. Turn that off, or create new results."
        else:
            missing = self._missing_targets(slots)
            if missing:
                slot, problem = next(iter(missing.items()))
                text = f"{len(missing)} of {len(slots)} not chosen yet. {self._slot_name(slot)}: {problem}"
            elif len(slots) > 2:
                text = f"{photos}: replaces the {len(slots)} results you chose. The previous versions are kept."
            else:
                runs = [self.project.runs[self._targets[slot]] for slot in slots]
                text = "\n".join(f"Replaces {title(r)} ({'AI' if r.data['method'] == styles.AI else 'Classical'}, {when(r)}) of "
                                 f"{self.project.image(r.data['source_image_id'])['original_name']}." for r in runs)
                text += "\nThe previous version is kept and can be restored."
        c.save_note.setText(text)
        c.save_note.setVisible(bool(text))

    def _three(self) -> bool:
        return styles.AI in self.controls.methods() and self.controls.three.isChecked()

    def choose_targets(self) -> bool:
        slots = self._slots() if self.project else []
        if not slots:
            return False
        rows = [(slot, self._slot_name(slot), self.project.runs_for(*slot, completed_only=True, state=CURRENT)) for slot in slots]
        chosen = self.ask_targets(rows, self._targets)
        if chosen is not None:
            self._targets.update(chosen)
        self._update_saving()
        return chosen is not None

    def _saving_plan(self, slots: list[tuple]) -> dict | None:
        """slot -> the result to replace, an empty dict to create new results, or None to do nothing."""
        mode = self.save_mode()
        if mode == "ask":
            if self._session_saving:
                mode = self._session_saving
            else:
                answer = self.ask_saving(f"{len(slots)} new result{'' if len(slots) == 1 else 's'} will be made. Create new "
                                         "results, or replace ones you choose? Replaced versions are kept and can be restored.")
                if answer is None:
                    return None
                mode = answer[0]
                self._session_saving = mode if answer[1] else ""
        if mode == "new":
            return {}
        if self._three():
            self.warn("Can't replace", "Three strengths make three results, and they can't all replace the same one. Turn off "
                      "'Try three strengths', or choose 'Always create new'.")
            return None
        if self._missing_targets(slots) and not self.choose_targets():
            return None
        missing = self._missing_targets(slots)
        if missing:
            slot, problem = next(iter(missing.items()))
            self.warn("Can't replace", f"{self._slot_name(slot)}: {problem} Nothing was started.")
            return None
        return {slot: self._targets[slot] for slot in slots}

    # ---- processing ----------------------------------------------------------------

    def _ids_to_process(self) -> list[str]:
        """The ticked photos, or the one on screen if none are ticked."""
        current = self.gallery.current_id()
        return self.gallery.checked_ids() or ([current] if current else [])

    def process_selected(self) -> int:
        image_ids = self._ids_to_process()
        if not self.project or not image_ids:
            self.warn("No photos yet", "Add a photo first.")
            return 0
        style, methods = self.controls.current_style(), self.controls.methods()
        batches = []
        for method in methods:
            params = self.controls.parameters(method)
            strengths = self.controls.ai_strengths() if method == styles.AI else (None,)
            if len(strengths) > 1 and params["ai"]["seed"] is None:
                params["ai"]["seed"] = random.randrange(MAX_SEED)  # shared, so only the strength differs
            batches += [(method, params if s is None else {**params, "ai": {**params["ai"], "denoise": s}})
                        for s in strengths]
        return self._start(style, [(method, params, "", {"preset": self.controls.preset_name()}) for method, params in batches],
                           image_ids, lambda: self._saving_plan([(i, style, m) for i in image_ids for m in methods]))

    def make_variations(self) -> int:
        """Many versions of each photo with settings thought up by chance. They are always new results."""
        image_ids = self._ids_to_process()
        if not self.project or not image_ids:
            self.warn("No photos yet", "Add a photo first.")
            return 0
        c = self.controls
        style, methods, count = c.current_style(), c.methods(), c.variation_count.value()
        shares = [count] if len(methods) == 1 else [count - count // 2, count // 2]
        try:
            made = [[(method, v) for v in variations.think_up(style, method, c.parameters(method), share,
                                                              c.variation_reach.currentData(), random.randrange(MAX_SEED))]
                    for method, share in zip(methods, shares, strict=True)]
        except ValueError as exc:
            self.warn("Check the settings", str(exc))
            return 0
        if count * len(image_ids) > 60 and not self.confirm(
                "Many pictures", f"This makes {count * len(image_ids)} pictures: {count} for each of {len(image_ids)} photos. Continue?"):
            return 0
        turns = [each for pair in zip_longest(*made) for each in pair if each]        # classical and AI take turns
        batches = [(method, v.params, v.words, {"variation": {"number": number, "count": count, "label": v.label}})
                   for number, (method, v) in enumerate(turns, 1)]
        return self._start(style, batches, image_ids, dict, in_folder=True)

    def _start(self, style: str, batches: list, image_ids: list[str], saving, in_folder: bool = False) -> int:
        """Queue one run per photo and batch. A batch is (method, parameters, words added to the guidance, extra data).
        `saving` returns what to replace, or None to stop. `in_folder`: the pictures of each photo go into a folder of their own."""
        try:
            for method, params, _words, _extra in batches:
                check_parameters(style, method, params)
        except ValueError as exc:
            self.warn("Check the settings", str(exc))
            return 0
        masked = style == styles.STENCIL or SETTINGS[style](**{k: v for k, v in batches[0][1].items() if k != "ai"}).needs_mask
        if masked and not self._subjects_ready(image_ids, batches[0][1]["subject"]):
            return 0
        references = self._references(image_ids)
        if references is None:
            return 0
        free = health.free_gb(self.project.folder)
        needed = 0.05 * len(image_ids) * len(batches) + 0.5
        if free is not None and free < needed and not self.confirm(
                "Low disk space", f"Only {free} GB is free, and this batch may need about {needed:.1f} GB. Continue?"):
            return 0
        targets = saving()
        if targets is None:
            return 0
        guidance = self.controls.guidance.toPlainText()
        jobs = []
        try:
            folders = {i: pictures.new_batch(self.project, i, style) for i in image_ids} if in_folder else {}
            self._batches.update(folders)
            for method, params, words, more in batches:
                for image_id in image_ids:
                    own, extra = params, {**more, **references[image_id]}
                    if in_folder:
                        extra["variation"] = {**more["variation"], "folder": folders[image_id]}
                    if masked:
                        own = {**params, "subject": self._subject_for(image_id, params["subject"])}
                        mask_id = masks.current_id(self.project, image_id, own["subject"])
                        if mask_id and own["subject"] in (stencil.MANUAL, stencil.PICKED):
                            extra["mask"] = {"mask_id": mask_id}      # a later correction must not change this run
                    run = self.project.create_run(image_id, style, method, own,
                                                  ", ".join(t for t in (guidance.strip(), words) if t) if words else guidance,
                                                  replaces=targets.get((image_id, style, method)), **extra)
                    jobs.append(Job(self.project, run))
            self._remember_controls()
        except (OSError, ProjectError) as exc:
            self.warn("Can't save", f"The batch couldn't be fully prepared: {exc}")
        self._drop_preview(render=True)
        self.scheduler.submit(jobs)
        self.tabs.setCurrentWidget(self.jobs)
        return len(jobs)

    def _subject_for(self, image_id: str, chosen: str) -> str:
        """The photo on screen follows the panel. Other photos keep the choice made for them, such as a corrected mask."""
        if image_id == self.gallery.current_id():
            return chosen
        return self.project.image(image_id).get("subject_mode") or (stencil.AUTO if chosen == stencil.MANUAL and
                                                                    subject.available() else chosen)

    def _subjects_ready(self, image_ids: list[str], chosen: str) -> bool:
        kinds = {i: self._subject_for(i, chosen) for i in image_ids}
        missing = next((k for k in kinds.values() if k in (stencil.AUTO, stencil.PERSON) and not subject.available(k)), None)
        if missing:
            self.warn("Subject finder not installed", f"'{SUBJECTS[missing]}' needs it. {subject.SETUP_HINT} "
                      "Or choose Whole image, or paint a mask with See and Edit Mask.")
            return False
        without = [self.project.image(i)["original_name"] for i, k in kinds.items()
                   if k == stencil.MANUAL and masks.load(self.project, i, masks.current_id(self.project, i, k)) is None]
        if without:
            self.warn("No mask yet", f"These photos have no mask of their own: {', '.join(without[:8])}. Choose See and Edit "
                      "Mask for each, or another subject setting.")
        return not without

    def cancel_jobs(self):
        count = self.scheduler.cancel_all()
        if count:
            self.note("Cancellation requested. Finished results are kept.")

    def _job_changed(self, job: Job):
        data = job.run.data
        if job.project is not self.project:
            return
        row = self._rows.get(data["run_id"])
        if row is None:
            row = self.jobs.rowCount()
            self._rows[data["run_id"]] = row
            self.jobs.insertRow(row)
            name = job.project.image(data["source_image_id"])["original_name"]
            for column, text in enumerate((name, styles.RESULT_LABELS[data["style"], data["method"]], "", "")):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, data["run_id"])
                self.jobs.setItem(row, column, item)
        self.jobs.item(row, 2).setText(data["stage"])
        message = data["error"] or ""
        warnings = data["warnings"]
        if data["status"] == COMPLETED and "enclosed_islands_found" in warnings:
            message = (f"Loose pieces: {warnings['enclosed_islands_found']} found, "
                       f"{warnings['island_bridges_added']} bridged, {warnings['enclosed_islands_removed']} filled. "
                       + warnings.get("empty", warnings.get("mostly_black", "")))
        self.jobs.item(row, 3).setText(message)
        self.jobs.item(row, 3).setToolTip(message)

        active = self.scheduler.active()
        done = sum(1 for run_id in self._rows if run_id not in self.project.runs or self.project.runs[run_id].status in FINISHED)
        self.status_jobs.setText(f"Jobs: {done}/{len(self._rows)}")
        self.controls.set_busy(bool(active))
        self._update_image_status(data["source_image_id"])
        if data["status"] in FINISHED:
            slot = job.run.kind
            if data["status"] == COMPLETED and data.get("replaces") and self._targets.get(slot) == data["replaces"]:
                self._targets[slot] = job.run.id      # the version the user chose now lives on in this one
            self._show_history()
            self._update_saving()
            if data["status"] == FAILED:
                self.log_view.appendPlainText(f"{self.jobs.item(row, 0).text()}: {data['error']}")
            if data["source_image_id"] == self.gallery.current_id() and data["style"] == self.controls.current_style():
                self.refresh_view()

    def _update_image_status(self, image_id: str):
        runs = self.project.runs_for(image_id)
        busy = next((r for r in runs if r.status in ("queued", "running")), None)
        done = sum(r.status == COMPLETED and r.state == CURRENT for r in runs)
        if busy:
            text = busy.data["stage"]
        elif runs and runs[0].status != COMPLETED:
            text = f"{runs[0].data['stage']}" + (f", {done} earlier" if done else "")
        else:
            text = f"{done} result{'' if done == 1 else 's'}" if done else ""
        self.gallery.set_status(image_id, self.project.image(image_id)["original_name"], text)

    def _job_row_selected(self):
        items = self.jobs.selectedItems()
        if not items:
            return
        run = self.project.runs.get(items[0].data(Qt.ItemDataRole.UserRole))
        if run is None:
            self.details.setPlainText("This result was deleted.")
            return
        self.show_run(run)
        if run.status != COMPLETED:
            self.details.setPlainText(describe_run(run))

    # ---- the list of saved results ---------------------------------------------------

    def _show_history(self):
        image_id = self.gallery.current_id()
        self.results.show_runs(self.project.runs_for(image_id, completed_only=True) if self.project and image_id else [])

    def show_run(self, run):
        """Show one saved result, whatever its style, age or status."""
        if run.id not in self.project.runs:
            return
        self.gallery.select(run.data["source_image_id"])
        self.controls.style_buttons.button(self.controls.style_buttons.keys.index(run.data["style"])).setChecked(True)
        self._drop_preview()
        self._comparing = []
        combo = self.history[run.data["method"]]
        if run.status == COMPLETED and combo.findData(run.id) < 0:     # archived ones aren't listed there otherwise
            combo.addItem(self._history_text(run), run.id)
            combo.setEnabled(True)
        if combo.findData(run.id) >= 0:
            combo.setCurrentIndex(combo.findData(run.id))
            self._focus = run.data["method"]
        self._runs_picked()

    def _result_action(self, name: str, runs: list):
        if not self.project or not runs:
            return
        run = runs[0]
        try:
            if name == "compare":
                self._drop_preview()
                self._comparing = runs[:3]
                self._render()
            elif name == "reuse":
                self.reuse_settings(run)
            elif name == "target":
                self._target_from_list(run)
            elif name == "cut_safe":
                self.make_cut_safe(run)
            elif name == "rename":
                text = self.ask_text("Name", "A name for this result. Leave it empty to remove the name.", run.data.get("name", ""))
                if text is not None:
                    self.project.annotate(run, name=text)
            elif name == "notes":
                text = self.ask_text("Notes", "Notes about this result:", run.data.get("notes", ""), long=True)
                if text is not None:
                    self.project.annotate(run, notes=text)
            elif name in ("archive", "restore"):
                for each in runs:
                    self.project.set_state(each, ARCHIVED if name == "archive" else CURRENT)
                self.note("Archived. Tick 'Show archived and superseded' to see it again." if name == "archive"
                          else "Restored. It is a current result again.")
            elif name == "delete":
                self._delete(runs)
            elif name == "details":
                self.view_run_log(run)
            elif name == "folder":
                show_in_file_manager(run.primary_output() or run.folder)
        except (OSError, ProjectError) as exc:
            self.warn("That didn't work", str(exc))
        if name in ("rename", "notes", "archive", "restore", "delete"):
            self._update_image_status(self.gallery.current_id())
            self.refresh_view()
            self._update_saving()

    def _delete(self, runs: list):
        names = "\n".join(f"• {title(r)}, {when(r)}" for r in runs[:10])
        if self.confirm("Delete for good?", f"{names}\n\nThe pictures, settings and notes of {'this result' if len(runs) == 1 else 'these results'} "
                        "will be removed from the project. This can't be undone. Exported files and all other results stay."):
            for run in runs:
                self.project.delete_run(run)
            self.note(f"Deleted {len(runs)} result{'' if len(runs) == 1 else 's'}.")

    def _target_from_list(self, run):
        """Choose a result in the list as the one to replace, and make the panel match it."""
        self._targets[run.kind] = run.id
        self.gallery.check_all(False)
        self.show_run(run)
        method = self.controls.method_buttons.button(self.controls.method_buttons.keys.index(run.data["method"]))
        if method.isEnabled():
            method.setChecked(True)
        self.controls.save_mode.setCurrentIndex(self.controls.save_mode.findData("replace"))
        self._saving_edited()

    def make_cut_safe(self, run):
        """A new cut-safe stencil from finished line art, using the cutting settings in the panel."""
        now = self.controls.parameters(styles.CLASSICAL) if self.controls.current_style() == styles.STENCIL else {}
        params = {k: v for k, v in stencil.upgrade(run.data["parameters"]).items()}
        if now.get("cut_safety", "off") == "off":
            now = {"cut_safety": "moderate", **stencil.CUT_LEVELS["moderate"]}
        params.update({k: now[k] for k in ("cut_safety", "bridge_mm", "min_line_mm", "min_gap_mm", "min_island_mm", "cut_priority",
                                           "bridge_strategy", "islands") if k in now})
        made = self.project.create_run(run.data["source_image_id"], styles.STENCIL, styles.CLASSICAL, params,
                                       run.data["user_guidance"], made_from=run.id)
        self.scheduler.submit([Job(self.project, made)])
        self.note("Making a cut-safe copy. The line art stays as it is.")

    # ---- viewing results -----------------------------------------------------------

    def refresh_view(self):
        """Refill the history lists for the current photo and style, showing the newest results."""
        self._drop_preview()
        self._comparing, self._focus = [], ""
        self._show_history()
        image_id = self.gallery.current_id()
        style = self.controls.current_style()
        if self.project and image_id:
            subject = self.project.image(image_id).get("description", "")
            if self.controls.subject.text() != subject:
                self.controls.subject.setText(subject)
        for method, combo in self.history.items():
            combo.clear()
            runs = self.project.runs_for(image_id, style, method, completed_only=True, state=CURRENT) \
                if self.project and image_id else []
            for number, run in enumerate(runs):
                combo.addItem(f"{self._history_text(run)}{' (latest)' if number == 0 else ''}", run.id)
            if not runs:
                combo.addItem("None yet", None)
            combo.setEnabled(bool(runs))
        self._runs_picked()

    @staticmethod
    def _history_text(run) -> str:
        return f"{run.version}  {run.data.get('name') or summary(run)}, {when(run)}"

    def _view_chosen(self, runs: bool = False):
        """A view button or a history list was used."""
        self._comparing, self._focus = [], ""
        self._runs_picked() if runs else self._render()

    def _photo_selected(self):
        """Each photo keeps its own choice of subject, so a corrected mask stays in use."""
        image_id = self.gallery.current_id()
        if self.project and image_id:
            wanted = self.project.image(image_id).get("subject_mode")
            if not wanted and self.controls.subject_mode.currentData() == stencil.MANUAL:
                wanted = stencil.AUTO if subject.available() else stencil.WHOLE
            if wanted:
                self.live.blockSignals(True)
                self.controls.choose_subject(wanted)
                self.live.blockSignals(False)
        self._show_identity()
        self.refresh_view()

    def _subject_mode_chosen(self):
        if self.project and self.gallery.current_id():
            self.project.image(self.gallery.current_id())["subject_mode"] = self.controls.subject_mode.currentData()

    # ---- faces ---------------------------------------------------------------------------

    def _show_identity(self):
        image_id = self.gallery.current_id()
        if not self.project or not image_id:
            self.controls.show_identity(faces.PRESERVE, [], None)
            return
        mode = faces.mode(self.project, image_id)
        versions = [(r.name, r.id) for r in faces.references(self.project, image_id) if r.mode == mode]
        self.controls.show_identity(mode, versions, self.project.image(image_id).get("reference_id"))

    def _identity_chosen(self, mode: str):
        image_id = self.gallery.current_id()
        if self.project and image_id:
            faces.set_mode(self.project, image_id, mode)
            if mode != faces.PRESERVE and not self.project.image(image_id).get("reference_id"):
                self.change_face()
        self._identity_changed()

    def _version_chosen(self, reference_id):
        try:
            faces.choose(self.project, self.gallery.current_id(), reference_id)
        except ValueError as exc:
            self.warn("Can't use this version", str(exc))
        self._identity_changed()

    def _identity_changed(self):
        self._show_identity()
        self._drop_preview(render=True)
        self._render()
        self._settings_edited()

    def change_face(self):
        """Reshape a face, or replace it with a made-up one, and choose what artwork is made from."""
        image_id = self.gallery.current_id()
        if not self.project or not image_id:
            self.warn("No photo yet", "Add a photo first.")
            return
        mode = faces.mode(self.project, image_id)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dialog = FaceDialog(self, self.project, image_id, self.runtime, faces.MORPH if mode == faces.PRESERVE else mode)
        except (imaging.ImageError, OSError, cv2.error) as exc:
            self.warn("Can't look at the faces of this photo", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.run_dialog(dialog)
        self._identity_changed()

    def _references(self, image_ids: list[str]) -> dict | None:
        """The changed photo each photo's artwork is made from. None, with a message, if one still has to be chosen."""
        found, missing = {}, []
        for image_id in image_ids:
            try:
                ref = faces.chosen(self.project, image_id)
                found[image_id] = {"reference": ref.record()} if ref else {}
            except faces.FaceError as exc:
                missing.append(f"{self.project.image(image_id)['original_name']}: {exc}")
        if missing:
            self.warn("No changed face yet", "\n".join(missing[:8]))
            return None
        return found

    # ---- the subject mask ------------------------------------------------------------

    def edit_mask(self):
        image_id = self.gallery.current_id()
        if not self.project or not image_id:
            self.warn("No photo yet", "Add a photo first.")
            return
        project, info = self.project, self.project.image(image_id)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rgb = imaging.load_rgb(project.source_path(image_id), masks.SIDE)
            mask, kind, note = self._mask_to_edit(image_id, rgb)
        except (imaging.ImageError, OSError) as exc:
            self.warn("Can't open this photo", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()

        def automatic(wanted):
            if wanted == "empty":
                return np.zeros(rgb.shape[:2], np.uint8)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                return self._fit_mask(masks.get(project, image_id, wanted, rgb)[0], rgb)
            finally:
                QApplication.restoreOverrideCursor()

        kinds = {k: SUBJECTS[k].split(",")[0] for k in (stencil.PICKED, stencil.AUTO, stencil.PERSON)
                 if (subject.available(k) if k != stencil.PICKED else masks.current_id(project, image_id, k))} | {"empty": "Empty"}
        dialog = MaskEditor(self, info["original_name"], rgb, mask, automatic, kinds, kind, note)
        if self.run_dialog(dialog):
            try:
                masks.save(project, image_id, dialog.canvas.mask, stencil.MANUAL, based_on=kind)
            except OSError as exc:
                self.warn("Can't save the mask", str(exc))
                return
            self.controls.choose_subject(stencil.MANUAL)
            self._subject_mode_chosen()
            self.note("Mask saved. This photo uses it until you choose another subject setting.")
            self._settings_edited()

    def pick_what_matters(self):
        """Let the AI list what is in the photo, and keep what the user ticks."""
        image_id = self.gallery.current_id()
        if not self.project or not image_id:
            self.warn("No photo yet", "Add a photo first.")
            return
        project, info = self.project, self.project.image(image_id)
        try:
            rgb = things.photo(project, image_id)
        except (imaging.ImageError, OSError) as exc:
            self.warn("Can't open this photo", str(exc))
            return
        dialog = PickDialog(self, info["original_name"], rgb, things.Things(project, image_id), self.runtime)
        if not self.run_dialog(dialog):
            return
        try:
            dialog.things.use()
        except (OSError, ValueError) as exc:
            self.warn("Can't save what you picked", str(exc))
            return
        if not info.get("description") and dialog.things.description:      # helps the AI keep what is there
            info["description"] = dialog.things.description
            self.controls.subject.setText(info["description"])
        self.controls.choose_subject(stencil.PICKED)
        self._subject_mode_chosen()
        self.note(f"This photo keeps: {', '.join(dialog.things.picked_names())}.")
        self._settings_edited()

    def run_dialog(self, dialog) -> bool:
        return bool(dialog.exec())

    @staticmethod
    def _fit_mask(mask, rgb):
        height, width = rgb.shape[:2]
        return mask if mask.shape == (height, width) else np.asarray(Image.fromarray(mask).resize((width, height)))

    def _mask_to_edit(self, image_id: str, rgb):
        """(mask, automatic kind it can be reset to, note) to begin with."""
        chosen = self.controls.subject_mode.currentData()
        kind = chosen if chosen in (stencil.AUTO, stencil.PERSON) else stencil.AUTO
        if masks.current_id(self.project, image_id, stencil.PICKED) and chosen not in (stencil.AUTO, stencil.PERSON):
            kind = stencil.PICKED
        saved = masks.load(self.project, image_id, masks.current_id(self.project, image_id, stencil.MANUAL))
        if saved and chosen in (stencil.MANUAL, stencil.WHOLE):
            return self._fit_mask(saved[0], rgb), kind, ""
        try:
            return self._fit_mask(masks.get(self.project, image_id, kind, rgb)[0], rgb), kind, ""
        except ValueError as exc:
            return np.zeros(rgb.shape[:2], np.uint8), "empty", str(exc)

    # ---- live preview --------------------------------------------------------------

    def _subject_edited(self, text: str):
        if self.project and self.gallery.current_id():
            self.project.image(self.gallery.current_id())["description"] = text.strip()

    def _settings_edited(self):
        if self.live.isChecked() and self.project and self.gallery.current_id():
            self._preview_number += 1     # tells a preview that is still painting to stop
            self._preview_timer.start()

    def _drop_preview(self, render: bool = False):
        self._preview_number += 1
        self._preview_timer.stop()
        had, self._preview, self._preview_problem = self._preview or self._preview_problem, None, ""
        if render and had:
            self._render()

    def _start_preview(self):
        if not self.project or not self.gallery.current_id():
            return
        number = self._preview_number
        project, image_id = self.project, self.gallery.current_id()
        style = self.controls.current_style()
        params = self.controls.parameters(styles.CLASSICAL)
        side = SOURCE_SIDE if style == styles.STENCIL else stencil.WORKING_SIDE

        def checkpoint():
            if number != self._preview_number:
                raise JobCanceled

        def show_drawing(rgb):
            settings = stencil.StencilParams.from_saved(params)
            mask = None
            if settings.subject != stencil.WHOLE:
                mask = masks.get(project, image_id, settings.subject, rgb)[0]
            for quick in (True, False):
                result = stencil.process(rgb, settings, checkpoint=checkpoint, mask=mask, vector=not quick,
                                         side=QUICK_SIDE if quick else stencil.WORKING_SIDE)
                drawn = result.line_art if result.cut_safe is None else result.cut_safe
                checkpoint()
                self.bridge.preview_ready.emit(number, imaging.gray_to_rgb(drawn), "", self._preview_label(result, quick))

        def work():
            try:
                checkpoint()
                changed = faces.chosen(project, image_id)
                path = changed.file if changed else project.source_path(image_id)
                if self._preview_source is None or self._preview_source[0] != (path, side):
                    self._preview_source = ((path, side), imaging.load_rgb(path, side))
                rgb = self._preview_source[1]
                if style == styles.STENCIL:
                    show_drawing(rgb)
                else:
                    settings = SETTINGS[style](**params)
                    mask = masks.get(project, image_id, settings.subject, rgb)[0] if settings.needs_mask else None
                    rgb, mask = scene.prepare(rgb, mask, settings.background_treatment, settings.softness)
                    alone = mask if settings.background_treatment == scene.REMOVE else None
                    if style == styles.CHARCOAL:
                        picture = charcoal.process(rgb, settings, checkpoint, side=1100, mask=alone).rgb
                    else:
                        picture, _ = oil.process(rgb, settings, checkpoint, side=900)
                        if alone is not None:
                            picture = scene.cut(picture, alone)[0]
                    self.bridge.preview_ready.emit(number, picture, "", "Live preview (not saved)")
            except JobCanceled:
                pass
            except (ValueError, RuntimeError, OSError, imaging.ImageError) as exc:
                self.bridge.preview_ready.emit(number, None, str(exc), "")

        self.statusBar().showMessage("Updating the preview…")
        self.preview_pool.start(_Task(work))

    @staticmethod
    def _preview_label(result, quick: bool) -> str:
        if quick:
            return "Quick preview (not saved, approximate)"
        if result.cut_safe is None:
            return "Live preview (not saved, not cut-safe)"
        return f"Live preview (not saved). Cut check passed, {result.warnings['island_bridges_added']} bridges"

    def _preview_ready(self, number: int, picture, error: str, label: str):
        if number != self._preview_number:
            return
        if picture is None:
            self.statusBar().showMessage(f"No preview: {error}", 8000)
            self._preview, self._preview_problem = None, error
            self._render()
            return
        self.statusBar().showMessage("Preview only. Press Process to keep it.", 8000)
        self._preview = self.compare.set_preview(picture)
        self._preview_title, self._preview_problem = label, ""
        self._comparing = []
        if self.view_buttons["original"].isChecked() or self.view_buttons["ai"].isChecked():
            self.view_buttons["latest"].setChecked(True)
        self._render()

    def _picked(self, method: str):
        run_id = self.history[method].currentData()
        return self.project.runs.get(run_id) if self.project and run_id else None

    def _latest(self):
        if self._focus and (focused := self._picked(self._focus)):
            return focused
        runs = [r for r in map(self._picked, self.history) if r]
        return max(runs, key=lambda r: r.data["completed_at"] or "", default=None)

    def _runs_picked(self):
        previous = self.artifact.currentData()
        self.artifact.clear()
        self.artifact.addItem("Final result", "")
        names = []
        for run in filter(None, map(self._picked, self.history)):
            for path in run.files():
                if path.suffix.lower() in (".png", ".jpg") and path != run.primary_output():
                    name = path.relative_to(run.folder).as_posix()
                    label = path.stem.removeprefix("ai_").replace("_", " ")
                    if label not in names:
                        names.append(label)
                        self.artifact.addItem(label.capitalize() if label != "raw" else "AI picture before clean-up", name)
        index = self.artifact.findData(previous)
        self.artifact.setCurrentIndex(max(index, 0))
        self._render()

    def _artifact_path(self, run) -> str | None:
        if run is None:
            return None
        wanted = self.artifact.currentData()
        if wanted:
            folder, name = wanted.split("/", 1)
            for candidate in (name, f"ai_{name}", name.removeprefix("ai_")):
                path = run.path(f"{folder}/{candidate}")
                if path.is_file():
                    return str(path)
        path = run.primary_output()
        return str(path) if path else None

    def _render(self):
        image_id = self.gallery.current_id()
        enabled = self.project is not None
        if not enabled or not image_id:
            self.shown_runs = []
            hint = ("Add photos to begin: drop them on the left, or use Add Images." if enabled
                    else "Welcome! Choose New to start a project, or Open to continue one.")
            self.compare.show_items([("", None, hint)])
            self.details.setPlainText("")
        else:
            style = self.controls.current_style()
            source = self.project.source_path(image_id)
            original = ("Original", str(source), "")
            classical, ai = self._picked(styles.CLASSICAL), self._picked(styles.AI)

            def item(method, run):
                if self._preview and method == styles.CLASSICAL:
                    return self._preview_title, self._preview, ""
                if self._preview_problem and method == styles.CLASSICAL:
                    return "No preview", None, self._preview_problem
                text = ("No result yet. Choose settings on the right, then press Process."
                        if method == styles.CLASSICAL or self.ai.ready else self.ai.message)
                name = f"Saved: {title(run)}" if run else styles.RESULT_LABELS[style, method]
                return name, self._artifact_path(run), text

            view = next(k for k, b in self.view_buttons.items() if b.isChecked())
            latest = self._latest()
            method = latest.data["method"] if latest else self.controls.methods()[0]
            if self._preview or self._preview_problem:
                method = styles.CLASSICAL
            changed = self._changed_photo(image_id, None if self._preview or self._preview_problem else latest)
            layouts = {
                "original": ([original, *changed], []),
                "latest": ([original, *changed, item(method, latest)], [latest]),
                "divider": ([original, item(method, latest)], [latest]),
                "classical": ([item(styles.CLASSICAL, classical)], [classical]),
                "ai": ([item(styles.AI, ai)], [ai]),
                "both": ([original, item(styles.CLASSICAL, classical), item(styles.AI, ai)], [classical, ai]),
            }
            items, runs = layouts[view]
            if self._comparing:
                view = "compare"
                runs = [r for r in self._comparing if r.id in self.project.runs]
                items = [(f"Saved: {title(r)}", str(r.primary_output() or "") or None, "Its picture is missing.") for r in runs]
            # A preview has no saved result behind it, so it can't be exported.
            self.shown_runs = [r for r in runs if r and not (self._preview and (
                r.data["method"] == styles.CLASSICAL or view in ("latest", "divider")))]
            self.compare.show_items(items, divider=view == "divider")
            info = self.project.image(image_id)
            self.details.setPlainText("\n\n".join(describe_run(r) for r in self.shown_runs) or
                                      f"{info['original_name']}: {info['width']} × {info['height']} px")
        for name, button in self.bottom_buttons.items():
            button.setEnabled(enabled and (name in ("artifacts", "project_folder", "load") or
                                           (bool(self.shown_runs) if name in ("reuse", "log")
                                            else any(r.status == COMPLETED for r in self.project.runs.values()))))
        if enabled and self._selected_job():
            self.bottom_buttons["log"].setEnabled(True)

    def _changed_photo(self, image_id: str, run) -> list[tuple]:
        """The version with a changed face that the result was made from, or that the next one will be."""
        if run:
            used = run.data.get("reference")
            if not used:
                return []
            ref = faces.reference(self.project, used["reference_id"])
            return [(f"Changed photo: {used['name']}", str(ref.file) if ref else None, "This version was deleted.")]
        ref = faces.reference(self.project, self.project.image(image_id).get("reference_id"))
        return [(f"Changed photo: {ref.name}", str(ref.file), "")] if ref else []

    def _selected_job(self):
        items = self.jobs.selectedItems()
        return self.project.runs.get(items[0].data(Qt.ItemDataRole.UserRole)) if items else None

    def reuse_settings(self, run=None):
        run = run or (self.shown_runs[-1] if self.shown_runs else None)
        if not run:
            return
        self.gallery.select(run.data["source_image_id"])
        self.controls.restore_run(run.data)
        info, mask = self.project.image(run.data["source_image_id"]), run.data.get("mask") or {}
        if run.data["style"] == styles.STENCIL or mask:
            info["subject_mode"] = self.controls.subject_mode.currentData()
            if mask.get("kind") == stencil.MANUAL:       # the mask it was made with, even if it was corrected since
                info["mask_id"] = mask["mask_id"]
            elif mask.get("kind") == stencil.PICKED:
                info.setdefault("auto_masks", {})[stencil.PICKED] = mask["mask_id"]
        used = run.data.get("reference")
        if used and not faces.reference(self.project, used["reference_id"]):
            faces.set_mode(self.project, run.data["source_image_id"], used["changes"][-1]["mode"])
            info.pop("reference_id", None)
            self.note(f"The settings are back, but the changed photo {used['name']} was deleted. Choose another one.")
        else:
            faces.choose(self.project, run.data["source_image_id"], used and used["reference_id"])
            self.note("The settings of this result are back in the panel.")
        self._show_identity()

    def view_run_log(self, run=None):
        run = run or self._selected_job() or (self.shown_runs[-1] if self.shown_runs else None)
        if run:
            path = run.path("logs/process.log")
            text = path.read_text(encoding="utf-8") if path.is_file() else "No log was written."
            TextDialog(self, "Run log", f"{describe_run(run)}\n\n{text}").exec()

    def open_pictures(self):
        """Open the folder with this photo's finished pictures, at the one on screen."""
        image_id = self.gallery.current_id()
        if not self.project or not image_id:
            self.warn("No photo yet", "Add a photo first.")
            return
        folder, batch = pictures.folder_of(self.project, image_id), self._batches.get(image_id)
        running = any((j.run.data.get("variation") or {}).get("folder") == batch for j in self.scheduler.active()) if batch else False
        try:
            folder.mkdir(parents=True, exist_ok=True)
            pictures.keep_all(self.project, image_id)
        except OSError as exc:
            self.warn("Can't make the pictures folder", str(exc))
            return
        shown = next((self.project.folder / r.data["picture"] for r in reversed(self.shown_runs) if r.data.get("picture")), None)
        if running and (folder / batch).is_dir() and (shown is None or shown.parent.name != batch):
            shown = folder / batch             # a batch is being made, and an older picture is on screen
        show_in_file_manager(shown if shown and shown.exists() else folder)

    def load_settings(self):
        """Put the settings that made a picture back in the panel, for any photo."""
        start = pictures.folder_of(self.project, self.gallery.current_id()) if self.gallery.current_id() else self.project.folder
        file, _ = QFileDialog.getOpenFileName(self, "Load settings from a picture", str(start if start.is_dir() else self.project.folder),
                                              "Pictures and settings (*.png *.json)")
        if file:
            self.load_settings_from(Path(file))

    def load_settings_from(self, file: Path) -> bool:
        try:
            found = pictures.load(file)
        except pictures.RecipeError as exc:
            self.warn("Can't load these settings", str(exc))
            return False
        here = self.controls.subject_mode.currentData()       # what counts in this photo isn't part of a style
        there = found["parameters"].get("subject", stencil.AUTO)
        found["parameters"]["subject"] = here if here != stencil.WHOLE else there if there in (stencil.WHOLE, stencil.PERSON) else stencil.AUTO
        self.controls.restore_run(found)
        self.refresh_view()
        self._settings_edited()
        self.note(f"The settings of {file.name} are in the panel. The photo, its subject mask and its face choice stay as they are.")
        return True

    def artifacts_dialog(self):
        ArtifactsDialog(self, self.project.folder, self.shown_runs[-1].folder if self.shown_runs else None).exec()

    # ---- export --------------------------------------------------------------------

    def export_dialog(self, scope: str):
        dialog = ExportDialog(self, str(self.project.folder / "exports"), scope, bool(self.shown_runs),
                              len(self.gallery.checked_ids()))
        for run in self.shown_runs:
            if run.data["parameters"].get("background") == "white":
                dialog.clear.setChecked(False)
        if dialog.exec():
            self.export(self.runs_in_scope(dialog.scope()), Path(dialog.target.text().strip()), dialog.options())

    def runs_in_scope(self, scope: str) -> list:
        if scope == ExportDialog.SHOWN:
            return list(self.shown_runs)
        if scope == ExportDialog.ALL:
            return [r for r in self.project.runs.values() if r.status == COMPLETED and r.state == CURRENT]
        found = []
        for image_id in self.gallery.checked_ids():
            for style, method in styles.RESULT_LABELS:
                found += self.project.runs_for(image_id, style, method, completed_only=True, state=CURRENT)[:1]
        return found

    def export(self, runs: list, target: Path, options: ExportOptions):
        project = self.project

        def work():
            count, error = 0, ""
            try:
                for run in runs:
                    count += len(export_run(project, run, target, options))
            except (OSError, ValueError) as exc:
                error = str(exc)
            self.bridge.export_done.emit(count, str(target), error)

        self.pool.start(_Task(work))

    def _export_done(self, count: int, target: str, error: str):
        if error:
            self.warn("Export stopped", f"{count} files were exported to {target}, then this went wrong: {error}")
        elif not count:
            self.warn("Nothing exported", "None of these results has a file in the formats you chose.")
        else:
            self.note(f"Exported {count} file{'' if count == 1 else 's'} to {target}")

    # ---- AI backend and settings ---------------------------------------------------

    def _start_ai(self, launch: bool):
        """Check the AI engine off the GUI thread, starting it first if `launch`."""
        if self._checking_ai:
            return
        self._checking_ai = True

        def work():
            try:
                status = self.runtime.start() if launch else self.runtime.status()
            except Exception as exc:
                log.exception("AI check failed")
                status = AIStatus("problem", f"The AI engine couldn't be checked: {exc}")
            self.bridge.ai_status.emit(status)

        if launch and self.runtime.installation():
            self.status_ai.setText("AI: Starting…")
            self.controls.set_ai_status(False, "The local AI engine is starting…")
        self.pool.start(_Task(work))

    def _ai_changed(self, status: AIStatus):
        self._checking_ai = False
        changed = (status.state, status.message) != (self.ai.state, self.ai.message)
        self.ai = status
        short = {"ready": status.message, "not_configured": "Not configured", "stopped": "Stopped",
                 "starting": "Starting…"}.get(status.state, "Problem")
        self.status_ai.setText(f"AI: {short}")
        self.status_ai.setToolTip("\n".join([status.message, *status.notes]))
        if changed:
            self.controls.set_ai_status(status.ready, status.message)
            self.log_view.appendPlainText("\n".join([f"AI: {status.message}", *status.notes]))
            self._render()
        if self._settings_dialog:
            self._settings_dialog.ai_result.setText("\n".join([status.message, *status.notes]))

    def settings_dialog(self, tab: int = 0):
        dialog = SettingsDialog(self, self.settings, self.ai.checkpoints, tab)
        self._settings_dialog = dialog
        dialog.test_requested.connect(self._test_ai)
        dialog.health_requested.connect(self._check_health)
        dialog.ai_result.setText("\n".join([self.ai.message, *self.ai.notes]))
        self._check_health()
        if dialog.exec():
            dialog.apply()
            index = self.controls.units.findData(self.settings.units)
            self.controls.units.setCurrentIndex(index)
            self._start_ai(self.settings.comfy_autostart)
        self._settings_dialog = None

    def _test_ai(self):
        if self._checking_ai:
            QTimer.singleShot(500, self._test_ai)
        else:
            self._start_ai(True)

    def _check_health(self):
        def work():
            report = health.collect(self.settings)
            gpus = [f"{g['name']}, {g['vram_gb']} GB, driver {g['driver']}" for g in report["nvidia_gpus"]]
            libs = ", ".join(f"{k} {v}" for k, v in report["libraries"].items() if k != "oil_painting_available")
            self.bridge.health_ready.emit("\n".join([
                f"Faerie Art Lab {report['app_version']} on {report['os']}, Python {report['python']}",
                f"Memory: {report['ram_gb']} GB   Processor threads: {report['cpu_threads']}",
                f"NVIDIA graphics: {'; '.join(gpus) or 'none detected'}",
                report["gpu_advice"], "",
                f"Libraries: {libs}",
                f"Oil paint filter: {'available' if report['libraries']['oil_painting_available'] else 'MISSING'}",
                f"Projects folder: {report['projects_root']} "
                f"({'writable' if report['projects_root_writable'] else 'NOT WRITABLE'}, "
                f"{report['projects_disk_free_gb']} GB free)", "",
                f"AI engine: {self.ai.message}", f"AI device: {self.ai.device or 'unknown'}",
                f"AI models found: {', '.join(self.ai.checkpoints) or 'none'}",
                f"Model license accepted: {self.settings.model_license_accepted or 'no'}",
                *self.ai.notes, *report["notes"]]))

        self.pool.start(_Task(work))

    def _health_ready(self, text: str):
        if self._settings_dialog:
            self._settings_dialog.health.setPlainText(text)

    # ---- closing -------------------------------------------------------------------

    def closeEvent(self, event):
        if self.scheduler.active() and not self.confirm(
                "Work in progress", "Jobs are still running. Cancel them and close? Finished results are kept."):
            event.ignore()
            return
        self._ai_timer.stop()
        self.setEnabled(False)
        self.statusBar().showMessage("Closing…")
        QApplication.processEvents()
        self._drop_preview()
        self.preview_pool.waitForDone(10000)
        self.scheduler.shutdown()
        self.runtime.stop()
        self.pool.waitForDone(10000)
        self.compare.wait()
        self.results.pool.waitForDone()
        self.settings.window_geometry = self.saveGeometry().toBase64().data().decode()
        self.settings.splitters = {"columns": self.columns.saveState().toBase64().data().decode(),
                                   "rows": self.rows.saveState().toBase64().data().decode()}
        self._close_project()
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("Settings were not saved: %s", exc)
        event.accept()
        self.closed.emit()
