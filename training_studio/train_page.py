"""The Train step: start a real training run, watch it, stop it and go on with it."""

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QSpinBox,
                               QSplitter, QToolButton, QVBoxLayout, QWidget)

from app.core.gpu_lock import training_lock
from app.core.metadata import now_iso
from shared.workspace import when

from . import datasets, runs
from .curate import button, hint
from .sd_scripts import SdScripts
from .trainer import ENDED, FAILED, FINISHED, RUNNING, STARTING, STOPPED, Environment, TrainerError, TrainingSettings

log = logging.getLogger(__name__)
STATUS = {"ready": "Not started", STARTING: "Getting ready", RUNNING: "Training", FINISHED: "Finished",
          STOPPED: "Stopped", FAILED: "Failed"}
LITTLE_MEMORY = 7.5


def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    return f"about {minutes} min" if minutes < 60 else f"about {minutes // 60} h {minutes % 60} min"


class TrainPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.catalog = window, window.catalog
        self.adapter = SdScripts()
        self.environment = Environment(message="Checking the trainer…")
        self._lock = training_lock()
        self._current: dict | None = None      # the run being watched
        self._busy = False                     # between pressing Start and the trainer starting
        self._suggested: list = []
        self._poll = QTimer(self, interval=1000)
        self._poll.timeout.connect(self._watch)

        form_side = QWidget()
        layout = QVBoxLayout(form_side)
        self.about = QLabel(wordWrap=True, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        self.check_button = button("Check Again", self.check_environment)
        line = QHBoxLayout()
        line.addWidget(self.about, 1)
        line.addWidget(self.check_button)
        layout.addLayout(line)

        box = QGroupBox("New LoRA (SDXL)")
        form = QFormLayout(box)
        self.name = QLineEdit(placeholderText="Such as Faerie portrait")
        self.version = QComboBox()
        self.version.currentIndexChanged.connect(lambda _i: self._suggest())
        self.steps = QSpinBox(minimum=1, maximum=20000, singleStep=100, value=1500)
        self.steps.setToolTip("About 100 for each training photo is a good start. More isn't always better.")
        self.prompts = QPlainTextEdit(maximumHeight=110)
        self.prompts.setTabChangesFocus(True)
        form.addRow("Name", self.name)
        form.addRow("Dataset version", self.version)
        form.addRow("Steps", self.steps)
        form.addRow("Test pictures", self.prompts)
        form.addRow(hint("One description per line. Each is drawn along the way, always the same way, so you can see "
                         "which version of the LoRA is best. Descriptions of Holdout photos can be compared with the "
                         "real photo."))
        layout.addWidget(box)

        self.advanced_toggle = QToolButton(text="Advanced", checkable=True, arrowType=Qt.ArrowType.RightArrow)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.toggled.connect(self._show_advanced)
        layout.addWidget(self.advanced_toggle)
        self.advanced = QGroupBox("Advanced", visible=False)
        form = QFormLayout(self.advanced)
        self.versions = QSpinBox(minimum=1, maximum=20, value=6)
        self.resolution = QComboBox()
        for size in (1024, 768, 512):
            self.resolution.addItem(f"{size} px" + (" (less memory)" if size < 1024 else ""), size)
        self.rank = QComboBox()
        for rank in (8, 16, 32, 64):
            self.rank.addItem(str(rank), rank)
        self.rank.setCurrentIndex(1)
        self.rate = QDoubleSpinBox(decimals=6, minimum=0.000001, maximum=0.01, singleStep=0.00001, value=0.0001)
        self.seed = QSpinBox(minimum=0, maximum=2**31 - 1, value=42)
        for label, widget in (("Versions to compare", self.versions), ("Picture size", self.resolution),
                              ("LoRA size (rank)", self.rank), ("Learning rate", self.rate), ("Seed", self.seed)):
            form.addRow(label, widget)
        layout.addWidget(self.advanced)
        self.start_button = button("Start Training", self.start)
        self.start_button.setMinimumHeight(38)
        layout.addWidget(self.start_button)
        layout.addStretch(1)

        run_side = QWidget()
        layout = QVBoxLayout(run_side)
        self.state = QLabel(wordWrap=True, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.stop_button = button("Stop and Save", self.stop)
        self.kill_button = button("Stop Now Without Saving", lambda: self.stop(True))
        line = QHBoxLayout()
        line.addWidget(self.stop_button)
        line.addWidget(self.kill_button)
        line.addStretch(1)
        layout.addWidget(self.state)
        layout.addWidget(self.bar)
        layout.addLayout(line)
        layout.addWidget(hint("Training runs only while this window is open."))
        box = QGroupBox("Training runs in this project")
        inside = QVBoxLayout(box)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self._show_chosen())
        inside.addWidget(self.list)
        self.chosen = QLabel(wordWrap=True, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        inside.addWidget(self.chosen)
        line = QHBoxLayout()
        self.resume_button = button("Continue This Run", self.resume)
        self.compare_button = button("Compare Results", lambda: window.show_results(self._chosen()))
        line.addWidget(self.resume_button)
        line.addWidget(self.compare_button)
        inside.addLayout(line)
        layout.addWidget(box, 1)

        split = QSplitter()
        split.addWidget(form_side)
        split.addWidget(run_side)
        split.setSizes([560, 740])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(split)
        self._pick_up_left_over_run()
        self._refresh()

    # ---- what's on screen ----------------------------------------------------------

    def _show_advanced(self, on):
        self.advanced.setVisible(on)
        self.advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def check_environment(self, then=None):
        def done(environment):
            if environment:
                self.environment = environment
            self._refresh()
            if then:
                then()

        self.about.setText("Checking the trainer…")
        self.check_button.setEnabled(False)
        self.window_.run_task("Checking the trainer", lambda _task: self.adapter.inspect_environment(), done)

    def reload(self):
        dataset, chosen = self.window_.dataset_id, self.version.currentData()
        self.version.blockSignals(True)
        self.version.clear()
        for row in datasets.versions(self.catalog, dataset) if dataset else ():
            self.version.addItem(f"{self.window_.dataset_box.currentText()}, version {row['version']} "
                                 f"({row['train']} photos)", row["manifest_path"])
        self.version.setCurrentIndex(max(0, self.version.findData(chosen)))
        self.version.blockSignals(False)
        self._suggest()
        self.reload_runs()

    def reload_runs(self):
        chosen = self._chosen()
        self.list.blockSignals(True)
        self.list.clear()
        for run in runs.all_runs(self.window_.folder):
            item = QListWidgetItem(f"{run['name']}: {STATUS.get(run['status'], run['status'])}, {when(run['created_at'])}")
            item.setData(Qt.ItemDataRole.UserRole, run)
            self.list.addItem(item)
            if chosen and run["training_run_id"] == chosen["training_run_id"]:
                self.list.setCurrentItem(item)
        if self.list.count() and not self.list.currentItem():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show_chosen()

    def _suggest(self):
        """Fill in steps and test pictures for this dataset, unless they were changed by hand."""
        path = self.version.currentData()
        now = [self.steps.value(), self.prompts.toPlainText()]
        if path and (not self._suggested or now == self._suggested or not now[1].strip()):
            try:
                manifest = datasets.read_json(self.window_.folder / path)
            except (OSError, ValueError):
                return
            self.steps.setValue(runs.suggested_steps(sum(p["state"] == "train" for p in manifest["photos"])))
            self.prompts.setPlainText("\n".join(runs.suggested_prompts(manifest)))
            self._suggested = [self.steps.value(), self.prompts.toPlainText()]
        self._refresh()

    def _chosen(self) -> dict | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show_chosen(self):
        run = self._chosen()
        lines = []
        if run:
            used = run["settings"]
            lines = [f"{run['dataset']['name']}, version {run['dataset']['version']}: {run['dataset']['photos']} photos, "
                     f"{used['steps']} steps at {used['resolution']} px, trigger word “{run['trigger_word'] or 'none'}”"]
            if run["problem"]:
                lines.append(run["problem"])
        self.chosen.setText("\n".join(lines))
        self._refresh()

    def _refresh(self):
        env, run = self.environment, self._chosen()
        text = env.message
        if env.gpu:
            text += f"\n{env.gpu}: {env.vram_gb} GB, {env.free_vram_gb} GB free."
        self.about.setText(text)
        self.check_button.setEnabled(not self._busy and not self.adapter.active)
        idle = not self._busy and not self.adapter.active and self.usable
        self.start_button.setEnabled(idle and self.version.count() > 0)
        self.start_button.setToolTip("" if self.version.count() else "Make a dataset version first.")
        can_resume = bool(run) and run["status"] in (STOPPED, FAILED) and self.adapter.resume_if_supported(run["folder"])
        self.resume_button.setEnabled(idle and can_resume)
        self.compare_button.setEnabled(bool(run) and bool(self.adapter.list_checkpoints(run["folder"])))
        for widget in (self.bar, self.stop_button, self.kill_button):
            widget.setVisible(self.adapter.active)
        if not self.adapter.active and not self._busy:
            self.state.setText("Nothing is being trained." if not self._current else
                               f"{self._current['name']}: {STATUS[self._current['status']].lower()}."
                               + (f"\n{self._current['problem']}" if self._current["problem"] else ""))

    @property
    def usable(self) -> bool:
        """Training without a graphics card is only for testing, and takes the same switch as the AI pictures do."""
        return self.environment.installed and bool(self.environment.gpu or self.window_.settings.comfy_cpu)

    # ---- starting ------------------------------------------------------------------

    def settings(self) -> TrainingSettings:
        return TrainingSettings(self.steps.value(), min(self.versions.value(), self.steps.value()),
                                self.resolution.currentData(), self.rank.currentData(), self.rate.value(),
                                self.seed.value(),
                                [p.strip() for p in self.prompts.toPlainText().splitlines() if p.strip()])

    def start(self):
        try:
            settings = self.settings()
            checkpoint = runs.base_model(self.window_.settings)
        except (TrainerError, ValueError) as exc:
            self.window_.warn("Start training", str(exc))
            return
        name, dataset = self.name.text(), (self.window_.folder / self.version.currentData()).parent

        def prepared(folder):
            if folder:
                self._launch(folder)
            else:
                self._not_started()

        self._begin(lambda: self.window_.run_task(
            "Preparing the training run",
            lambda task: runs.create(task.catalog, self.adapter, self.environment, name, dataset, checkpoint, settings),
            prepared))

    def resume(self):
        run = self._chosen()

        def ready(ok):
            if ok:
                self._launch(run["folder"])
            else:
                self._not_started()

        def check(_task):
            self.adapter.validate_dataset(self.window_.folder / run["dataset"]["folder"])
            return True

        self._begin(lambda: self.window_.run_task("Checking the dataset", check, ready))

    def _begin(self, then):
        """Look at the graphics card again right before using it."""
        self._busy = True
        self.state.setText("Getting ready…")
        self.check_environment(lambda: then() if self._card_is_free() else self._not_started())
        self._refresh()

    def _not_started(self):
        self._busy = False
        self.reload_runs()

    def _card_is_free(self) -> bool:
        if not self.usable:
            return False
        ask = self.window_.confirm
        comfy, working = runs.comfy_in_the_way(self.window_.settings)
        if comfy:
            doing = " It's making a picture right now, which would be lost." if working else ""
            if comfy.owned:
                if not ask("The graphics card is in use", "Faerie Art Lab's own AI engine is running and holds graphics "
                           f"memory.{doing} Stop it and start training?"):
                    return False
                comfy.stop()
            elif not ask("The graphics card is in use", "A ComfyUI that you started yourself is running and may hold "
                         f"graphics memory. Faerie Art Lab won't close it.{' It is making a picture right now.' if working else ''} "
                         "Start training anyway? It may run out of memory."):
                return False
        env = self.environment
        if env.gpu and env.vram_gb < LITTLE_MEMORY:
            return ask("Little graphics memory", f"This card has {env.vram_gb} GB. SDXL training usually needs 8 GB or "
                       "more, so it will probably stop with an error. Try anyway?")
        if env.gpu and not (comfy and comfy.owned) and env.free_vram_gb < LITTLE_MEMORY:
            return ask("The graphics card is in use", f"Only {env.free_vram_gb} of {env.vram_gb} GB of graphics memory is "
                       "free. Other programs, such as games or browsers, are using the rest. Start training anyway?")
        return True

    def _launch(self, folder):
        self._busy = False
        try:
            if not self._lock.tryLock(500):
                raise TrainerError("Another Faerie Art Lab window is already training on this PC.")
            self.adapter.start(folder)
        except TrainerError as exc:
            self._lock.unlock()
            self.window_.warn("Start training", str(exc))
            self.reload_runs()
            return
        self._current = {**runs.update(folder, status=STARTING, problem="", ended_at=None), "folder": folder}
        self.reload_runs()
        self.list.setCurrentRow(next(i for i in range(self.list.count()) if self.list.item(i).data(
            Qt.ItemDataRole.UserRole)["training_run_id"] == self._current["training_run_id"]))
        self._poll.start()
        self._watch()

    def _pick_up_left_over_run(self):
        """If this window ended unexpectedly, its trainer may still be at work, or have ended since."""
        for run in runs.all_runs(self.window_.folder):
            if run["status"] not in (STARTING, RUNNING):
                continue
            if self.adapter.attach(run["folder"]) and self._lock.tryLock(0):
                self._current = run
                self._poll.start()
            elif not self.adapter.active:
                runs.update(run["folder"], status=FAILED, ended_at=now_iso(),
                            problem="Training was cut off because Training Studio closed unexpectedly. "
                                    "The versions saved before that are safe.")

    # ---- watching ------------------------------------------------------------------

    def _watch(self):
        now = self.adapter.progress()
        if now.state != self._current["status"]:
            changes = {"status": now.state, "problem": now.message if now.state == FAILED else ""}
            if now.state in ENDED:
                changes["ended_at"] = now_iso()
            self._current |= runs.update(self._current["folder"], **changes)
            self.reload_runs()
        if now.state in ENDED:
            self._poll.stop()
            self._lock.unlock()
            self._refresh()
            self.window_.training_ended(self._current)
            return
        text = f"{self._current['name']}: {STATUS[now.state].lower()}"
        if now.state == STARTING:
            text += ". Loading the model, preparing photos and drawing the first test pictures takes a few minutes."
        else:
            text += f", step {now.step} of {now.steps}"
            text += f", {duration(now.seconds_left)} left" if now.seconds_left else ""
            text += f"\nAverage loss {now.loss:.3f}" if now.loss is not None else ""
            text += f", {now.vram_gb:.1f} GB of graphics memory" if now.vram_gb else ""
        self.state.setText(text + (f"\n{now.message}" if now.message else ""))
        self.bar.setRange(0, now.steps)
        self.bar.setValue(now.step)

    def stop(self, now: bool = False):
        self.adapter.cancel(now)
        self._watch()

    def may_close(self) -> bool:
        """Training can't go on without this window, so ask."""
        if not self.adapter.active:
            return not self._busy
        if self._ask_to_stop():
            self.window_.close_after_training = True
            self.stop()
            return not self.adapter.active
        return False

    def _ask_to_stop(self) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, "Training is still going",
                          f"“{self._current['name']}” is still being trained. Training stops when this window closes.",
                          parent=self.window_)
        box.setInformativeText("If you stop, it saves first, which can take a minute. You can continue the run later.")
        stop = box.addButton("Stop Training and Close", QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton("Keep Open", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        return box.clickedButton() is stop
