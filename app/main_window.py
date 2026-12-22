"""The main window: ties the project, the job queues and the widgets together."""

import logging
import random
from pathlib import Path

from PySide6.QtCore import QByteArray, QLockFile, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout,
                               QWidget)

from shared import lora_registry

from . import APP_NAME, styles
from .backends.comfy_runtime import AIStatus, ComfyRuntime
from .core import health
from .core.export import ExportOptions, export_run
from .core import imaging
from .core.jobs import MAX_SEED, Job, JobCanceled, check_parameters
from .core.projects import COMPLETED, FAILED, MAX_IMAGES, ImportReport, Project, ProjectError
from .core.scheduler import FINISHED, RunScheduler
from .core.settings import Settings
from .pipelines import oil, stencil
from .widgets.controls import ControlsPanel
from .widgets.dialogs import (ArtifactsDialog, ExportDialog, NewProjectDialog, OpenProjectDialog, SettingsDialog,
                              TextDialog, describe_run, show_in_file_manager)
from .widgets.gallery import Gallery
from .widgets.viewer import CompareView

log = logging.getLogger(__name__)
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
    preview_ready = Signal(int, object, str)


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
        self.tabs.addTab(self.jobs, "Jobs")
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
                ("export_all", "Export All Completed…", lambda: self.export_dialog(ExportDialog.ALL)),
                ("artifacts", "Open Artifacts", self.artifacts_dialog),
                ("project_folder", "Open Project Folder", lambda: show_in_file_manager(self.project.folder)),
                ("output_folder", "Open Selected Output Folder", self.open_output_folder),
                ("reuse", "Reuse These Settings", self.reuse_settings),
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
        self.rows.setSizes([660, 200])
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
        self.gallery.image_selected.connect(lambda _id: self.refresh_view())
        self.gallery.image_selected.connect(lambda _id: self._update_counts())
        self.gallery.checks_changed.connect(self._update_counts)
        self.check_all.clicked.connect(lambda: self.gallery.check_all(True))
        self.check_none.clicked.connect(lambda: self.gallery.check_all(False))
        self.view_group.buttonClicked.connect(lambda _b: self._render())
        self.fit_button.clicked.connect(self.compare.fit)
        self.actual_button.clicked.connect(self.compare.actual_pixels)
        for combo in self.history.values():
            combo.activated.connect(lambda _i: self._runs_picked())
        self.artifact.activated.connect(lambda _i: self._render())
        self.controls.process_requested.connect(self.process_selected)
        self.controls.cancel_requested.connect(self.cancel_jobs)
        self.controls.configure_ai.connect(lambda: self.settings_dialog(1))
        self.controls.style_changed.connect(lambda _s: self.refresh_view())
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
        self.controls.process_button.setText(f"Process {len(checked)} Ticked Photo{'' if len(checked) == 1 else 's'}"
                                             if checked else "Process This Photo")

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
        try:
            for method, params in batches:
                check_parameters(style, method, params)
        except ValueError as exc:
            self.warn("Check the settings", str(exc))
            return 0
        free = health.free_gb(self.project.folder)
        needed = 0.05 * len(image_ids) * len(batches) + 0.5
        if free is not None and free < needed and not self.confirm(
                "Low disk space", f"Only {free} GB is free, and this batch may need about {needed:.1f} GB. Continue?"):
            return 0
        guidance = self.controls.guidance.toPlainText()
        jobs = []
        try:
            for method, params in batches:
                for image_id in image_ids:
                    run = self.project.create_run(image_id, style, method, params, guidance)
                    jobs.append(Job(self.project, run))
            self._remember_controls()
        except OSError as exc:
            self.warn("Can't save", f"The batch couldn't be fully prepared: {exc}")
        self._drop_preview(render=True)
        self.scheduler.submit(jobs)
        self.tabs.setCurrentWidget(self.jobs)
        return len(jobs)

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
        done = sum(1 for run_id in self._rows if self.project.runs[run_id].status in FINISHED)
        self.status_jobs.setText(f"Jobs: {done}/{len(self._rows)}")
        self.controls.set_busy(bool(active))
        self._update_image_status(data["source_image_id"])
        if data["status"] in FINISHED:
            if data["status"] == FAILED:
                self.log_view.appendPlainText(f"{self.jobs.item(row, 0).text()}: {data['error']}")
            if data["source_image_id"] == self.gallery.current_id() and data["style"] == self.controls.current_style():
                self.refresh_view()

    def _update_image_status(self, image_id: str):
        runs = self.project.runs_for(image_id)
        busy = next((r for r in runs if r.status in ("queued", "running")), None)
        done = sum(r.status == COMPLETED for r in runs)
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
        run = self.project.runs[items[0].data(Qt.ItemDataRole.UserRole)]
        self.gallery.select(run.data["source_image_id"])
        self.controls.style_buttons.button(
            self.controls.style_buttons.keys.index(run.data["style"])).setChecked(True)
        combo = self.history[run.data["method"]]
        index = combo.findData(run.id)
        if index >= 0:
            combo.setCurrentIndex(index)
        self._runs_picked()
        if run.status != COMPLETED:
            self.details.setPlainText(describe_run(run))

    # ---- viewing results -----------------------------------------------------------

    def refresh_view(self):
        """Refill the history lists for the current photo and style, showing the newest results."""
        self._drop_preview()
        image_id = self.gallery.current_id()
        style = self.controls.current_style()
        if self.project and image_id:
            subject = self.project.image(image_id).get("description", "")
            if self.controls.subject.text() != subject:
                self.controls.subject.setText(subject)
        for method, combo in self.history.items():
            combo.clear()
            runs = self.project.runs_for(image_id, style, method, completed_only=True) if self.project and image_id else []
            for number, run in enumerate(runs):
                when = run.data["created_at"][:19].replace("T", " ")
                kind = self._short_name(run)
                combo.addItem(f"{when}  {kind}{' (latest)' if number == 0 else ''}", run.id)
            if not runs:
                combo.addItem("None yet", None)
            combo.setEnabled(bool(runs))
        self._runs_picked()

    @staticmethod
    def _short_name(run) -> str:
        """A few words that tell similar results apart in the history lists."""
        params = run.data["parameters"]
        if "ai" in params:
            lora = params["ai"].get("lora")
            return f"change {params['ai']['denoise']:.2f}" + (f", {lora['name']} {lora['strength']:.2f}" if lora else "")
        if run.data["style"] == styles.STENCIL:
            return params["detail"]
        if params.get("technique") == "strokes":
            return f"brush {params['stroke_size']}, detail {params['detail']}"
        return params.get("brush", "")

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
        had, self._preview = self._preview, None
        if render and had:
            self._render()

    def _start_preview(self):
        if not self.project or not self.gallery.current_id():
            return
        number = self._preview_number
        path = self.project.source_path(self.gallery.current_id())
        style = self.controls.current_style()
        params = self.controls.parameters(styles.CLASSICAL)

        def checkpoint():
            if number != self._preview_number:
                raise JobCanceled

        def work():
            try:
                checkpoint()
                if self._preview_source is None or self._preview_source[0] != path:
                    self._preview_source = (path, imaging.load_rgb(path, stencil.WORKING_SIDE))
                rgb = self._preview_source[1]
                if style == styles.STENCIL:
                    result = stencil.process(rgb, stencil.StencilParams(**params), checkpoint=checkpoint)
                    mask = result.line_art if result.cut_safe is None else result.cut_safe
                    picture = mask[..., None].repeat(3, axis=2)
                else:
                    picture, _ = oil.process(rgb, oil.OilParams(**params), checkpoint, side=900)
                self.bridge.preview_ready.emit(number, picture, "")
            except JobCanceled:
                pass
            except (ValueError, RuntimeError, OSError, imaging.ImageError) as exc:
                self.bridge.preview_ready.emit(number, None, str(exc))

        self.statusBar().showMessage("Updating the preview…")
        self.preview_pool.start(_Task(work))

    def _preview_ready(self, number: int, picture, error: str):
        if number != self._preview_number:
            return
        if picture is None:
            self.statusBar().showMessage(f"No preview: {error}", 8000)
            return
        self.statusBar().showMessage("Preview only. Press Process to keep it.", 8000)
        self._preview = self.compare.set_preview(picture)
        if self.view_buttons["original"].isChecked() or self.view_buttons["ai"].isChecked():
            self.view_buttons["latest"].setChecked(True)
        self._render()

    def _picked(self, method: str):
        run_id = self.history[method].currentData()
        return self.project.runs.get(run_id) if self.project and run_id else None

    def _latest(self):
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
                    return "Live preview (not saved)", self._preview, ""
                text = ("No result yet. Choose settings on the right, then press Process."
                        if method == styles.CLASSICAL or self.ai.ready else self.ai.message)
                return styles.RESULT_LABELS[style, method], self._artifact_path(run), text

            view = next(k for k, b in self.view_buttons.items() if b.isChecked())
            latest = self._latest()
            method = latest.data["method"] if latest else self.controls.methods()[0]
            if self._preview:
                method = styles.CLASSICAL
            layouts = {
                "original": ([original], []),
                "latest": ([original, item(method, latest)], [latest]),
                "divider": ([original, item(method, latest)], [latest]),
                "classical": ([item(styles.CLASSICAL, classical)], [classical]),
                "ai": ([item(styles.AI, ai)], [ai]),
                "both": ([original, item(styles.CLASSICAL, classical), item(styles.AI, ai)], [classical, ai]),
            }
            items, runs = layouts[view]
            # A preview has no saved result behind it, so it can't be exported.
            self.shown_runs = [r for r in runs if r and not (self._preview and (
                r.data["method"] == styles.CLASSICAL or view in ("latest", "divider")))]
            self.compare.show_items(items, divider=view == "divider")
            info = self.project.image(image_id)
            self.details.setPlainText("\n\n".join(describe_run(r) for r in self.shown_runs) or
                                      f"{info['original_name']}: {info['width']} × {info['height']} px")
        for name, button in self.bottom_buttons.items():
            button.setEnabled(enabled and (name in ("artifacts", "project_folder") or
                                           (bool(self.shown_runs) if name in ("output_folder", "reuse", "log")
                                            else any(r.status == COMPLETED for r in self.project.runs.values()))))
        if enabled and self._selected_job():
            self.bottom_buttons["log"].setEnabled(True)

    def _selected_job(self):
        items = self.jobs.selectedItems()
        return self.project.runs.get(items[0].data(Qt.ItemDataRole.UserRole)) if items else None

    def reuse_settings(self):
        if self.shown_runs:
            self.controls.restore_run(self.shown_runs[-1].data)
            self.note("The settings of this result are back in the panel.")

    def view_run_log(self):
        run = self._selected_job() or (self.shown_runs[-1] if self.shown_runs else None)
        if run:
            path = run.path("logs/process.log")
            text = path.read_text(encoding="utf-8") if path.is_file() else "No log was written."
            TextDialog(self, "Run log", f"{describe_run(run)}\n\n{text}").exec()

    def open_output_folder(self):
        if self.shown_runs:
            show_in_file_manager(self.shown_runs[-1].primary_output() or self.shown_runs[-1].folder)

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
            return [r for r in self.project.runs.values() if r.status == COMPLETED]
        found = []
        for image_id in self.gallery.checked_ids():
            for style, method in styles.RESULT_LABELS:
                found += self.project.runs_for(image_id, style, method, completed_only=True)[:1]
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
