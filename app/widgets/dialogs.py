"""New project, export, artifacts, run details and settings dialogs."""

import json
import subprocess
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QDir, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFileSystemModel, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QRadioButton,
                               QSpinBox, QTabWidget, QTreeView, QVBoxLayout, QWidget)

from .. import paths, styles
from ..core.export import ExportOptions
from ..core.metadata import now_iso, read_json
from ..core.projects import list_projects
from ..core.settings import Settings


def show_in_file_manager(path: Path) -> None:
    """Open a folder, or open a file's folder with the file highlighted."""
    path = Path(path)
    if sys.platform == "win32" and path.is_file():
        # explorer needs this exact quoting; it doesn't accept a normal argument list here.
        subprocess.Popen(f'explorer /select,"{path}"')
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))


def _folder_row(edit: QLineEdit, parent: QWidget, title: str) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    button = QPushButton("Browse…")

    def browse():
        chosen = QFileDialog.getExistingDirectory(parent, title, edit.text())
        if chosen:
            edit.setText(str(Path(chosen)))

    button.clicked.connect(browse)
    layout.addWidget(edit, 1)
    layout.addWidget(button)
    return row


def _buttons(dialog: QDialog, accept: str) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    box.addButton(accept, QDialogButtonBox.ButtonRole.AcceptRole)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class NewProjectDialog(QDialog):
    def __init__(self, parent, root: str):
        super().__init__(parent)
        self.setWindowTitle("New project")
        self.setMinimumWidth(520)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Cricut Test: Winter Napkin")
        self.root = QLineEdit(root)
        self.warning = QLabel(wordWrap=True)
        self.root.textChanged.connect(self._check)
        form = QFormLayout(self)
        form.addRow("Name", self.name)
        form.addRow("Save in", _folder_row(self.root, self, "Choose where to save the project"))
        form.addRow(self.warning)
        self.box = _buttons(self, "Create")
        form.addRow(self.box)
        self.name.textChanged.connect(self._check)
        self._check()

    def _check(self):
        sync = paths.cloud_sync_name(Path(self.root.text()))
        self.warning.setText(f"This folder is inside {sync}, which uploads its files to the internet. "
                             "Choose another folder to keep your photos only on this computer." if sync else "")
        create = [b for b in self.box.buttons() if self.box.buttonRole(b) == QDialogButtonBox.ButtonRole.AcceptRole]
        create[0].setEnabled(bool(self.name.text().strip() and self.root.text().strip()))


class OpenProjectDialog(QDialog):
    def __init__(self, parent, settings: Settings):
        super().__init__(parent)
        self.setWindowTitle("Open project")
        self.resize(620, 420)
        self.chosen = ""
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        seen = set()
        projects = list_projects(Path(settings.projects_root))
        for recent in settings.recent_projects:
            projects += [p for p in list_projects(Path(recent).parent) if str(p[0]) == recent]
        for folder, name, updated in projects:
            if str(folder) in seen:
                continue
            seen.add(str(folder))
            item = QListWidgetItem(f"{name}\nLast changed {updated[:16].replace('T', ' ')}")
            item.setData(Qt.ItemDataRole.UserRole, str(folder))
            item.setToolTip(str(folder))
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        if self.list.count():
            self.list.setCurrentRow(0)
        layout.addWidget(QLabel("Your projects" if seen else "No projects found in your projects folder yet."))
        layout.addWidget(self.list, 1)
        box = _buttons(self, "Open")
        other = box.addButton("Choose another folder…", QDialogButtonBox.ButtonRole.ActionRole)
        other.clicked.connect(self._browse)
        layout.addWidget(box)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a project folder")
        if folder:
            self.chosen = folder
            super().accept()

    def accept(self):
        item = self.list.currentItem()
        if item:
            self.chosen = item.data(Qt.ItemDataRole.UserRole)
            super().accept()


class ExportDialog(QDialog):
    SHOWN, CHECKED, ALL = "shown", "checked", "all"

    def __init__(self, parent, target: str, scope: str, can_show: bool, checked_count: int):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        box = QGroupBox("What to export")
        inner = QVBoxLayout(box)
        self.scopes = QButtonGroup(self)
        self._keys = [self.SHOWN, self.CHECKED, self.ALL]
        labels = ["The results shown now", f"Latest results of the {checked_count} ticked photos",
                  "Every current result in the project (archived ones are left out)"]
        for index, label in enumerate(labels):
            button = QRadioButton(label)
            self.scopes.addButton(button, index)
            inner.addWidget(button)
        self.scopes.button(0).setEnabled(can_show)
        self.scopes.button(1).setEnabled(checked_count > 0)
        want = self._keys.index(scope)
        self.scopes.button(want if self.scopes.button(want).isEnabled() else 2).setChecked(True)
        layout.addWidget(box)

        self.svg = QCheckBox("SVG, for cutting (cut-safe stencils)", checked=True)
        self.clear = QCheckBox("PNG, transparent background (stencils)", checked=True)
        self.png = QCheckBox("PNG (paintings, and stencils on white)", checked=True)
        self.jpg = QCheckBox("JPG (paintings)")
        box = QGroupBox("Formats")
        inner = QVBoxLayout(box)
        for check in (self.svg, self.clear, self.png, self.jpg):
            inner.addWidget(check)
        layout.addWidget(box)
        form = QFormLayout()
        self.target = QLineEdit(target)
        self.suffix = QLineEdit()
        self.suffix.setPlaceholderText("Optional")
        form.addRow("Folder", _folder_row(self.target, self, "Choose the export folder"))
        form.addRow("Add to file names", self.suffix)
        self.photo_name = QCheckBox("Use the photo's name in the file names", checked=True)
        form.addRow(self.photo_name)
        layout.addLayout(form)
        layout.addWidget(QLabel("Exports are copies. Existing files are never replaced.\nThey hold only the artwork: no photo, prompt, "
                                "place, date or face data."))
        layout.addWidget(_buttons(self, "Export"))

    def scope(self) -> str:
        return self._keys[self.scopes.checkedId()]

    def options(self) -> ExportOptions:
        return ExportOptions(svg=self.svg.isChecked(), png_transparent=self.clear.isChecked(),
                             png=self.png.isChecked(), jpg=self.jpg.isChecked(), suffix=self.suffix.text(),
                             photo_name=self.photo_name.isChecked())


class ArtifactsDialog(QDialog):
    """Browse every file of the project."""

    def __init__(self, parent, project_folder: Path, select: Path | None):
        super().__init__(parent)
        self.setWindowTitle("Artifacts")
        self.resize(860, 560)
        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        root = self.model.setRootPath(str(project_folder))
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setRootIndex(root)
        self.tree.setColumnWidth(0, 480)
        self.tree.doubleClicked.connect(self._open)
        if select:
            index = self.model.index(str(select))
            self.tree.setCurrentIndex(index)
            self.tree.expand(index)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Double-click a file to open it in its usual program."))
        layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        show = QPushButton("Show in Explorer")
        show.clicked.connect(lambda: show_in_file_manager(self._current() or project_folder))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(show)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)

    def _current(self) -> Path | None:
        index = self.tree.currentIndex()
        return Path(self.model.filePath(index)) if index.isValid() else None

    def _open(self, index):
        if not self.model.isDir(index):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.model.filePath(index)))


class TextDialog(QDialog):
    def __init__(self, parent, title: str, text: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QPlainTextEdit(text, readOnly=True))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        layout.addWidget(box)


def describe_run(run) -> str:
    """Readable summary of a run, for the details tab."""
    d = run.data
    size = d.get("output_size") or {}
    lines = [f"{styles.RESULT_LABELS[d['style'], d['method']]}: {d['status']}"]
    if run.version:
        named = f", “{d['name']}”" if d.get("name") else ""
        lines.append(f"Saved result, version {run.version}{named} ({run.state})")
    lines.append(f"Made: {d['created_at'][:19].replace('T', ' ')}")
    if d.get("notes"):
        lines.append(f"Notes: {d['notes']}")
    for key, text in (("replaces", "Replaced"), ("superseded_by", "Replaced by"), ("made_from", "Made from the line art of")):
        if d.get(key) and (key != "replaces" or d.get("replacement_done")):
            lines.append(f"{text}: {d[key]}")
    if d.get("mask"):
        lines.append(f"Subject mask: {d['mask'].get('kind') or 'manual'}, {d['mask'].get('mask_id')}")
    if d.get("reference"):
        lines.append(f"Made from the changed photo {d['reference']['name']} ({d['reference']['reference_id']}), not from the original")
    if d.get("error"):
        lines.append(f"Problem: {d['error']}")
    if size.get("width_mm"):
        inch = size["width_mm"] / 25.4
        lines.append(f"Finished size: {size['width_mm']:.1f} × {size['height_mm']:.1f} mm ({inch:.2f} in wide)")
    if size.get("artwork_mm"):
        w, h = size["artwork_mm"]
        lines.append(f"Size of the black artwork alone: {w} × {h} mm ({w / 25.4:.2f} × {h / 25.4:.2f} in). "
                     "Design Space should show about this size after you import the SVG.")
    if size.get("reduced_from_source"):
        lines.append(f"Painted at {size['pixels'][0]} × {size['pixels'][1]} px, reduced from the original photo.")
    warnings = d.get("warnings") or {}
    if "enclosed_islands_found" in warnings:
        lines.append(f"Loose pieces: {warnings['enclosed_islands_found']} found, "
                     f"{warnings['island_bridges_added']} bridges added, "
                     f"{warnings['enclosed_islands_removed']} filled in")
        lines.append(f"Details too small to cut: {warnings['small_features_before_cleanup']} in the line art, "
                     f"{warnings['small_features']} left in the cut-safe version")
        if warnings.get("loose_pieces_left"):
            lines.append(f"PROBLEM: {warnings['loose_pieces_left']} loose pieces are left. Don't cut this one.")
    elif d["style"] == styles.STENCIL and d["status"] == "completed":
        lines.append("Not made for cutting. Choose Make Cut-Safe under Results for a version you can cut.")
    lines += [f"Note: {warnings[k]}" for k in ("empty", "mostly_black", "source_changed") if k in warnings]
    if d["method"] == styles.AI:
        if d["parameters"].get("ai", {}).get("from_strokes"):
            lines.append(f"The AI started from the {'drawing' if d['style'] == styles.STENCIL else 'brushwork'} version "
                         "(inputs/staged.png).")
        lines += ["", f"Prompt: {d.get('effective_prompt')}", f"Avoid: {d.get('negative_prompt')}",
                  f"Seed: {d.get('seed')}   Steps: {d.get('steps')}   Denoise: {d.get('denoise')}   CFG: {d.get('cfg')}",
                  f"Model: {d.get('checkpoint_name')}"]
    elif d["user_guidance"]:
        lines += ["", f"Note saved with this run (not used by Classical): {d['user_guidance']}"]
    lines += ["", "Settings: " + json.dumps(d["parameters"]), f"Folder: {run.folder}"]
    return "\n".join(lines)


class SettingsDialog(QDialog):
    test_requested = Signal()
    health_requested = Signal()

    def __init__(self, parent, settings: Settings, checkpoints: list[str], tab: int = 0):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Settings")
        self.resize(680, 520)
        tabs = QTabWidget()
        tabs.addTab(self._storage_tab(), "Storage")
        tabs.addTab(self._ai_tab(checkpoints), "AI Backend")
        tabs.addTab(self._health_tab(), "Health check")
        tabs.setCurrentIndex(tab)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        layout.addWidget(_buttons(self, "Save"))

    def _storage_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self.root = QLineEdit(self.settings.projects_root)
        form.addRow("Projects folder", _folder_row(self.root, self, "Choose the projects folder"))
        note = QLabel("New projects are saved here as ordinary, unencrypted files. Avoid folders that sync to "
                      "OneDrive, Dropbox or similar if your photos should stay only on this computer.", wordWrap=True)
        form.addRow(note)
        self.units = QComboBox()
        self.units.addItem("Inches", "in")
        self.units.addItem("Millimetres", "mm")
        self.units.setCurrentIndex(self.units.findData(self.settings.units))
        form.addRow("Stencil size units", self.units)
        return page

    def _ai_tab(self, checkpoints):
        page = QWidget()
        form = QFormLayout(page)
        try:
            model = read_json(paths.MODEL_MANIFEST)["checkpoints"][0]
        except (OSError, ValueError, KeyError):
            model = None
        intro = QLabel("The AI styles run in ComfyUI, a separate program on this computer. To install it, close "
                       "this app and double-click scripts\\Setup_Art_Lab.bat, or point to a copy you already have.",
                       wordWrap=True)
        form.addRow(intro)
        self.comfy_dir = QLineEdit(self.settings.comfy_dir)
        form.addRow("ComfyUI folder", _folder_row(self.comfy_dir, self, "Choose the ComfyUI folder"))
        self.comfy_python = QLineEdit(self.settings.comfy_python)
        self.comfy_python.setPlaceholderText("Only for a ComfyUI that isn't the portable version")
        form.addRow("Python program", self.comfy_python)
        self.port = QSpinBox(minimum=1024, maximum=65535, value=self.settings.comfy_port)
        form.addRow("Port on 127.0.0.1", self.port)
        self.checkpoint = QComboBox(editable=True)
        self.checkpoint.addItems(sorted({self.settings.checkpoint, *checkpoints}))
        self.checkpoint.setCurrentText(self.settings.checkpoint)
        form.addRow("AI model file", self.checkpoint)
        self.autostart = QCheckBox("Start the AI engine with the app", checked=self.settings.comfy_autostart)
        self.low_vram = QCheckBox("Low-memory mode", checked=self.settings.comfy_low_vram)
        self.cpu = QCheckBox("Run without a graphics card (extremely slow)", checked=self.settings.comfy_cpu)
        for check in (self.autostart, self.low_vram, self.cpu):
            form.addRow(check)
        self.license = QCheckBox("I have read and accept the model's license",
                                 checked=bool(self.settings.model_license_accepted))
        form.addRow(self.license)
        if model:
            link = QPushButton(f"Read the {model['license']} license (opens your browser)")
            link.clicked.connect(lambda: webbrowser.open(model["license_url"]))
            form.addRow(link)
        test = QPushButton("Save and test connection")
        test.clicked.connect(self._test)
        form.addRow(test)
        self.ai_result = QLabel(wordWrap=True)
        self.ai_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(self.ai_result)
        return page

    def _health_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.health = QPlainTextEdit(readOnly=True)
        button = QPushButton("Check again")
        button.clicked.connect(self.health_requested)
        layout.addWidget(self.health, 1)
        layout.addWidget(button)
        return page

    def _test(self):
        self.apply()
        self.ai_result.setText("Testing… starting the AI engine can take a few minutes the first time.")
        self.test_requested.emit()

    def apply(self) -> None:
        s = self.settings
        s.projects_root = self.root.text().strip() or str(paths.default_projects_root())
        s.units = self.units.currentData()
        s.comfy_dir = self.comfy_dir.text().strip()
        s.comfy_python = self.comfy_python.text().strip()
        s.comfy_port = self.port.value()
        s.checkpoint = self.checkpoint.currentText().strip()
        s.comfy_autostart = self.autostart.isChecked()
        s.comfy_low_vram = self.low_vram.isChecked()
        s.comfy_cpu = self.cpu.isChecked()
        if self.license.isChecked() != bool(s.model_license_accepted):
            s.model_license_accepted = now_iso() if self.license.isChecked() else ""
        s.save()
