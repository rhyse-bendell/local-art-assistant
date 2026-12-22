"""The Evaluate and Model Library steps."""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QVBoxLayout,
                               QWidget)

from shared import lora_registry as registry
from shared.catalog import CatalogError
from shared.workspace import when

from . import runs
from .curate import button, hint

PICTURE = 230


class Picture(QLabel):
    """Click to see it at full size in Windows' own viewer."""

    def __init__(self, file: Path | None, missing: str):
        super().__init__(missing, alignment=Qt.AlignmentFlag.AlignCenter)
        self.file = file
        self.setFixedSize(PICTURE, PICTURE)
        picture = QPixmap(str(file)) if file else QPixmap()
        if not picture.isNull():
            self.setPixmap(picture.scaled(PICTURE, PICTURE, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Click to open it at full size")

    def mouseReleaseEvent(self, _event):
        if self.file:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.file)))


class EvaluatePage(QWidget):
    def __init__(self, window, adapter):
        super().__init__()
        self.window_, self.adapter = window, adapter
        self.run_box = QComboBox(minimumWidth=320)
        self.run_box.activated.connect(lambda _i: self._show())
        self.about = QLabel(wordWrap=True)
        self.scroll = QScrollArea(widgetResizable=True)
        self.add_buttons = {}
        layout = QVBoxLayout(self)
        line = QHBoxLayout()
        line.addWidget(QLabel("Training run"))
        line.addWidget(self.run_box)
        line.addStretch(1)
        layout.addLayout(line)
        layout.addWidget(self.about)
        layout.addWidget(self.scroll, 1)

    def reload(self, chosen: str = ""):
        chosen = chosen or (self.run_box.currentData() or {}).get("training_run_id")
        self.run_box.clear()
        for run in runs.all_runs(self.window_.folder):
            if self.adapter.list_checkpoints(run["folder"]):
                self.run_box.addItem(f"{run['name']}, {when(run['created_at'])}", run)
                if run["training_run_id"] == chosen:
                    self.run_box.setCurrentIndex(self.run_box.count() - 1)
        self._show()

    def _show(self):
        run = self.run_box.currentData()
        table = QWidget()
        grid = QGridLayout(table)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.add_buttons = {}
        if not run:
            self.about.setText("Nothing to compare yet. Results appear here once a training run has saved a version.")
            self.scroll.setWidget(table)
            return
        self.about.setText("Each column is the LoRA at a later point of training, drawn with the same words and seed. Look "
                           "for the earliest one that shows the subject well: later ones can copy the photos too closely, "
                           "so they get worse at anything new. Choose the one you like best.")
        checkpoints = [c for c in self.adapter.list_checkpoints(run["folder"])]
        first = self.adapter.first_samples(run["folder"])
        prompts = run["settings"]["prompts"]
        real = [runs.holdout_picture(self.window_.folder, run, p) for p in prompts]
        offset = 1 + any(real)
        grid.addWidget(QLabel("<b>Without the LoRA</b>"), 0, offset)
        if any(real):
            grid.addWidget(QLabel("<b>Holdout photo</b>"), 0, 1)
        for row, prompt in enumerate(prompts, 1):
            words = QLabel(prompt, wordWrap=True)
            words.setFixedWidth(150)
            grid.addWidget(words, row, 0)
            if real[row - 1]:
                grid.addWidget(Picture(real[row - 1], ""), row, 1)
            grid.addWidget(Picture(first[row - 1] if row <= len(first) else None, "Not drawn"), row, offset)
        for column, checkpoint in enumerate(checkpoints, offset + 1):
            grid.addWidget(QLabel(f"<b>Step {checkpoint.step}</b>" + (" (last)" if checkpoint.final else "")), 0, column)
            for row in range(1, len(prompts) + 1):
                file = checkpoint.samples[row - 1] if row <= len(checkpoint.samples) else None
                grid.addWidget(Picture(file, "Not drawn"), row, column)
            add = button("Use This One", lambda c=checkpoint: self.choose(c), "Add it to the Model Library")
            self.add_buttons[checkpoint.step] = add
            grid.addWidget(add, len(prompts) + 1, column)
        self.scroll.setWidget(table)

    def choose(self, checkpoint):
        run = self.run_box.currentData()
        name, ok = QInputDialog.getText(self, "Add to the Model Library", "Name for this LoRA:",
                                        text=f"{run['name']}, step {checkpoint.step}")
        if ok and name.strip():
            self.add(checkpoint, name)

    def add(self, checkpoint, name: str):
        run = self.run_box.currentData()
        about = {"step": checkpoint.step, "base_model": run["base_model"], "dataset": run["dataset"],
                 "settings": {k: v for k, v in run["settings"].items() if k != "prompts"}, "trainer": run["trainer"]}

        def done(model_id):
            if model_id:
                self.window_.note(f"“{name}” is in the Model Library. Choose it under AI in Art Studio.")
            self.window_.reload()

        self.window_.run_task("Adding the LoRA", lambda task: registry.register(
            task.catalog, checkpoint.file, name, run["trigger_word"], run["training_run_id"], about), done)


class ModelsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.catalog = window, window.catalog
        layout = QVBoxLayout(self)
        layout.addWidget(hint("These LoRAs can be chosen in Art Studio, under AI. Each file is kept inside this project."))
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self._show())
        layout.addWidget(self.list, 1)
        box = QGroupBox("Selected LoRA")
        form = QFormLayout(box)
        self.about = QLabel(wordWrap=True, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        self.trigger = QLineEdit(placeholderText="None")
        self.trigger.setToolTip("Art Studio adds this word to the description when the LoRA is used.")
        self.trigger.editingFinished.connect(self.save_trigger)
        form.addRow(self.about)
        form.addRow("Trigger word", self.trigger)
        layout.addWidget(box)
        line = QHBoxLayout()
        self.share_button = button("Share With My Other Projects", self.toggle_share,
                                   "Other projects on this PC can then choose it. Nothing is sent anywhere.")
        self.remove_button = button("Remove From Library…", self.remove_dialog)
        line.addWidget(button("Add a LoRA File…", self.add_dialog, "Copy a .safetensors LoRA you already have into this project"))
        line.addStretch(1)
        line.addWidget(self.share_button)
        line.addWidget(self.remove_button)
        layout.addLayout(line)

    def reload(self):
        chosen = (self.chosen() or {}).get("model_id")
        self.list.blockSignals(True)
        self.list.clear()
        for model in registry.models(self.catalog):
            shared = ", shared with other projects" if model["visibility"] == "shared" else ""
            item = QListWidgetItem(f"{model['name']}  ({registry.FAMILY_NAMES[model['family']]}{shared})")
            item.setData(Qt.ItemDataRole.UserRole, model)
            self.list.addItem(item)
            if model["model_id"] == chosen:
                self.list.setCurrentItem(item)
        if self.list.count() and not self.list.currentItem():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show()

    def chosen(self) -> dict | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show(self):
        model = self.chosen()
        for widget in (self.share_button, self.remove_button, self.trigger):
            widget.setEnabled(model is not None)
        self.trigger.setText(model["trigger_word"] if model else "")
        if not model:
            self.about.setText("No LoRAs yet. Train one, or add a file.")
            return
        file = self.catalog.folder / model["path"]
        lines = [f"Added {when(model['created_at'])}, {model['bytes'] / 1e6:.0f} MB",
                 str(file) if file.is_file() else f"The file is missing: {file}"]
        if model["family"] != registry.SDXL:
            lines.append("Art Studio's AI uses SDXL, so this one can't be used there.")
        self.about.setText("\n".join(lines))
        self.share_button.setText("Stop Sharing" if model["visibility"] == "shared" else "Share With My Other Projects")

    def save_trigger(self):
        model, text = self.chosen(), self.trigger.text().strip()
        if model and text != model["trigger_word"]:
            self.catalog.db.execute("UPDATE models SET trigger_word = ? WHERE model_id = ?", (text, model["model_id"]))
            self.reload()

    def toggle_share(self):
        model = self.chosen()
        registry.share(self.catalog, model["model_id"], model["visibility"] != "shared")
        self.reload()

    def add_dialog(self):
        file, _ = QFileDialog.getOpenFileName(self, "Add a LoRA", "", "LoRA files (*.safetensors)")
        if file:
            self.add_file(Path(file))

    def add_file(self, file: Path, trigger: str = ""):
        try:
            family = registry.inspect_lora(file).family
        except (CatalogError, OSError) as exc:
            self.window_.warn("Add a LoRA", str(exc))
            return
        if family != registry.SDXL and not self.window_.confirm(
                "Add a LoRA", f"This LoRA is for {registry.FAMILY_NAMES[family]}. Art Studio's AI uses SDXL, so it "
                              "couldn't be used there. Add it anyway?"):
            return
        self.window_.run_task("Adding the LoRA", lambda task: registry.register(task.catalog, file, file.stem, trigger),
                              lambda _id: self.reload())

    def remove_dialog(self):
        model = self.chosen()
        box = QMessageBox(QMessageBox.Icon.Question, "Remove a LoRA", f"Take “{model['name']}” out of the Model Library?",
                          parent=self.window_)
        box.setInformativeText("Pictures made with it stay. Its training run stays too, so you can add it again from there.")
        keep = box.addButton("Remove, Keep the File", QMessageBox.ButtonRole.AcceptRole)
        delete = box.addButton("Remove and Delete the File", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() in (keep, delete):
            self.remove(box.clickedButton() is delete)

    def remove(self, delete_file: bool):
        file = registry.remove(self.catalog, self.chosen()["model_id"], delete_file)
        self.window_.note("Removed, and the file was deleted." if delete_file else f"Removed. The file is still at {file}")
        self.reload()
