"""Hub settings, help and the project manager."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout)

from app import paths
from app.core.settings import Settings
from app.widgets.dialogs import _buttons, _folder_row, show_in_file_manager

GUIDE = paths.REPO_ROOT / "docs" / "HUB_USER_GUIDE.md"


class HubSettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Hub settings")
        self.setMinimumWidth(560)
        self.settings = Settings.load()  # read now, because Art Studio also changes this file
        form = QFormLayout(self)
        self.root = QLineEdit(self.settings.projects_root)
        form.addRow("New projects go in", _folder_row(self.root, self, "Choose the projects folder"))
        self.warning = QLabel(wordWrap=True)
        form.addRow(self.warning)
        form.addRow(QLabel("Stencil units and the AI engine are set inside Art Studio, under Settings.", wordWrap=True))
        form.addRow(_buttons(self, "Save"))
        self.root.textChanged.connect(self._check)
        self._check()

    def _check(self):
        sync = paths.cloud_sync_name(Path(self.root.text()))
        self.warning.setText(f"This folder is inside {sync}, which uploads its files to the internet. "
                             "Choose another folder to keep your photos only on this computer." if sync else "")

    def accept(self):
        self.settings.projects_root = self.root.text().strip() or str(paths.default_projects_root())
        self.settings.save()
        super().accept()


class HelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Hub help")
        self.resize(720, 620)
        layout = QVBoxLayout(self)
        text = QTextBrowser()
        text.setOpenLinks(False)  # nothing here opens a web browser
        try:
            text.setMarkdown(GUIDE.read_text(encoding="utf-8"))
        except OSError:
            text.setPlainText(f"The guide is missing: {GUIDE}")
        layout.addWidget(text)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        layout.addWidget(box)


class ManageDialog(QDialog):
    """Rename, locate or remove projects. The Hub window does the work, so errors look the same everywhere."""

    def __init__(self, hub):
        super().__init__(hub)
        self.hub = hub
        self.setWindowTitle("Manage projects")
        self.resize(820, 420)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Project", "State", "Folder"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(1, 130)
        self.table.itemSelectionChanged.connect(self._enable)
        layout.addWidget(self.table, 1)
        layout.addWidget(QLabel("Removing a project from the list never deletes its folder, photos or results.",
                                wordWrap=True))
        row = QHBoxLayout()
        self.buttons = {}
        for name, text, handler in (("rename", "Rename…", self._rename), ("locate", "Locate…", self._locate),
                                    ("show", "Show Folder", self._show),
                                    ("forget", "Remove from List", self._forget)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, h=handler: h())
            row.addWidget(button)
            self.buttons[name] = button
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        hub.updated.connect(self._fill)
        self._fill()

    def _fill(self):
        chosen = self.selected()
        entries = self.hub.registry.by_recent_use()
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            missing = entry.hub_project_id in self.hub.missing
            for column, text in enumerate((entry.name, "Folder missing" if missing else "Available", entry.folder)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setData(Qt.ItemDataRole.UserRole, entry.hub_project_id)
                self.table.setItem(row, column, item)
            if entry.hub_project_id == chosen:
                self.table.selectRow(row)
        self._enable()

    def selected(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].data(Qt.ItemDataRole.UserRole) if rows else None

    def _enable(self):
        chosen = self.selected()
        missing = chosen in self.hub.missing
        self.buttons["forget"].setEnabled(chosen is not None)
        self.buttons["locate"].setEnabled(chosen is not None and missing)
        for name in ("rename", "show"):
            self.buttons[name].setEnabled(chosen is not None and not missing)

    def _rename(self):
        entry = self.hub.registry.get(self.selected())
        name, ok = QInputDialog.getText(self, "Rename project", "New name (the folder keeps its name):",
                                        text=entry.name)
        if ok:
            self.hub.rename_project(entry.hub_project_id, name)

    def _locate(self):
        self.hub.locate_project(self.selected())

    def _show(self):
        show_in_file_manager(Path(self.hub.registry.get(self.selected()).folder))

    def _forget(self):
        self.hub.forget_project(self.selected())
