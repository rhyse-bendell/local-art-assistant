"""The Training Studio window: six steps from photos to a finished LoRA."""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel, QPushButton, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

from shared import analysis
from shared.catalog import CatalogError
from shared.photos import PhotoAdder
from shared.workspace import WorkspaceWindow

from . import datasets
from .curate import CuratePage
from .results import EvaluatePage, ModelsPage
from .train_page import TrainPage

PHOTOS, TAGS, DATASET, TRAIN, EVALUATE, MODELS = range(6)
STEPS = ("Photo Library", "Tag & Caption", "Dataset", "Train", "Evaluate", "Model Library")
LAST_DATASET = "training_last_dataset"


class TrainingWindow(PhotoAdder, WorkspaceWindow):
    title = "Training Studio"

    def __init__(self, folder, from_hub=False):
        super().__init__(folder, from_hub)
        datasets.add_starter_tags(self.catalog)
        self._undo: list[tuple[str, object]] = []
        self.add_photo_actions()
        self.add_action("Check for Changes", self.refresh, "Look again at the project's photos and folders")
        self.undo_action = self.add_action("Undo", self.undo)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.finish_toolbar()

        self.steps = QTabBar(expanding=False, drawBase=False)
        for step in STEPS:
            self.steps.addTab(step.replace("&", "&&"))
        self.dataset_box = QComboBox(minimumWidth=200)
        self.dataset_box.setAccessibleName("Dataset")
        self.new_button = QPushButton("New Dataset")
        self.new_button.clicked.connect(lambda _c=False: self.new_dataset_dialog())

        self.curate = CuratePage(self)
        self.train = TrainPage(self)
        self.evaluate = EvaluatePage(self, self.train.adapter)
        self.models = ModelsPage(self)
        self.close_after_training = False
        self.pages = QStackedWidget()
        for page in (self.curate, self.train, self.evaluate, self.models):
            self.pages.addWidget(page)

        middle = QWidget()
        layout = QVBoxLayout(middle)
        line = QHBoxLayout()
        line.addWidget(self.steps)
        line.addStretch(1)
        line.addWidget(QLabel("Dataset"))
        line.addWidget(self.dataset_box)
        line.addWidget(self.new_button)
        layout.addLayout(line)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(middle)

        self._list_datasets(self.catalog.get_meta(LAST_DATASET))
        self.dataset_box.currentIndexChanged.connect(lambda _i: self._dataset_changed())
        self.steps.currentChanged.connect(self._show_step)
        self._show_undo()
        self._show_step(PHOTOS)
        if self.catalog.problem:
            QTimer.singleShot(0, lambda: self.warn("Library rebuilt", self.catalog.problem))
        self.reload()
        self.refresh()
        self.train.check_environment()

    # ---- datasets ------------------------------------------------------------------

    @property
    def dataset_id(self) -> str:
        return self.dataset_box.currentData() or ""

    def _list_datasets(self, chosen=None):
        self.dataset_box.blockSignals(True)
        self.dataset_box.clear()
        for dataset in datasets.all_datasets(self.catalog):
            self.dataset_box.addItem(dataset["name"], dataset["dataset_id"])
        if not self.dataset_box.count():
            self.dataset_box.addItem("None yet", "")
        self.dataset_box.setCurrentIndex(max(0, self.dataset_box.findData(chosen)))
        self.dataset_box.blockSignals(False)

    def _dataset_changed(self):
        self.catalog.set_meta(LAST_DATASET, self.dataset_id)
        self.reload()

    def new_dataset_dialog(self):
        name, ok = QInputDialog.getText(self, "New dataset", "Name (one subject or style per dataset works best):")
        if ok and name.strip():
            self.new_dataset(name)

    def new_dataset(self, name: str, trigger: str = ""):
        try:
            dataset_id = datasets.create(self.catalog, name, trigger)
        except CatalogError as exc:
            self.warn("New dataset", str(exc))
            return
        self._list_datasets(dataset_id)
        self._dataset_changed()

    # ---- steps ---------------------------------------------------------------------

    def _show_step(self, step: int):
        self.curate.leave_editor()
        self.pages.setCurrentIndex(max(0, step - DATASET))
        if step <= DATASET:
            self.curate.show_step(step)
        else:
            self.pages.currentWidget().reload()

    def show_results(self, run: dict):
        self.steps.setCurrentIndex(EVALUATE)
        self.evaluate.reload(run["training_run_id"])

    def training_ended(self, run: dict):
        if self.close_after_training:
            self.close()
        else:
            self.note(f"{run['name']}: {run['status']}.")

    def refresh(self):
        self.run_task("Updating the photo list", lambda task: analysis.refresh(task.catalog, task.progress, task.check),
                      lambda _r: self.reload())
        QTimer.singleShot(400, self.reload)

    def reload(self):
        if not self.is_closed:
            self.curate.reload()
            if self.pages.currentWidget() is not self.curate:
                self.pages.currentWidget().reload()

    # ---- undo ----------------------------------------------------------------------

    def can_undo(self, text: str, function):
        """Remember how to take back the change just made."""
        self._undo = [*self._undo[-99:], (text, function)]
        self._show_undo()

    def undo(self):
        self.curate.leave_editor()
        if self._undo:
            text, function = self._undo.pop()
            function()
            self.note(f"Undone: {text}.")
            self._show_undo()
            self.reload()

    def _show_undo(self):
        self.undo_action.setEnabled(bool(self._undo))
        self.undo_action.setToolTip(f"Undo: {self._undo[-1][0]}" if self._undo else "Nothing to undo")

    # ---- closing -------------------------------------------------------------------

    def may_close(self) -> bool:
        return self.train.may_close()

    def closeEvent(self, event):
        if not self.is_closed:
            self.curate.leave_editor()
        super().closeEvent(event)
        if event.isAccepted():
            self.curate.grid.finish()
