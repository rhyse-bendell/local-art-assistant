"""Every saved result of one photo, with names, notes, and what can be done with them."""

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView,
                               QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import styles
from ..core import imaging
from ..core.projects import ARCHIVED, CURRENT, SUPERSEDED
from ..pipelines import stencil_presets
from .controls import CHARCOAL_LOOKS, LOOKS, MODES, PENCIL_LOOKS, SUBJECTS

STATES = {CURRENT: "Current", ARCHIVED: "Archived", SUPERSEDED: "Superseded"}
COLUMNS = ("Result", "Version", "Made", "Method", "Settings", "Status", "Notes")
THUMB = 56


def kind_name(run) -> str:
    """What the result is, such as 'Detailed stencil' or 'Oil Paint Effect'."""
    data = run.data
    if data["style"] == styles.STENCIL:
        return MODES[data["parameters"].get("mode", "detailed")]
    return styles.RESULT_LABELS[data["style"], data["method"]]


def when(run) -> str:
    return run.data["created_at"][:16].replace("T", " ")


def title(run) -> str:
    """One line that names a result without doubt."""
    name = f" “{run.data['name']}”" if run.data.get("name") else ""
    return f"{kind_name(run)}, version {run.version}{name}"


def _subject(data: dict, params: dict) -> str:
    """What a result shows: the names of the things picked for it, or the kind of mask."""
    names = (data.get("mask") or {}).get("things") or []
    if names:
        return " + ".join(names[:3]) + (f" + {len(names) - 3} more" if len(names) > 3 else "")
    return SUBJECTS[params["subject"]].split(",")[0].lower()


def summary(run) -> str:
    """The preset and the settings that matter most."""
    data, p = run.data, run.data["parameters"]
    parts = []
    if data.get("made_from"):
        parts.append("made from line art")
    if data.get("variation"):
        parts.append(f"variation {data['variation']['number']}: {data['variation']['label']}")
    preset = data.get("preset")
    if preset and preset != "custom":
        looks = {styles.CHARCOAL: CHARCOAL_LOOKS, styles.PENCIL: PENCIL_LOOKS}.get(data["style"], LOOKS)
        parts.append(stencil_presets.PRESETS[preset][0] if preset in stencil_presets.PRESETS else looks.get(preset, preset))
    if data["style"] == styles.STENCIL:
        parts.append(p["detail"].replace("_", " "))
        if p.get("subject", "whole") != "whole":
            parts.append(_subject(data, p))
        if p.get("look", "clean") != "clean":
            parts.append(p["look"])
        parts.append(f"{p['width_mm'] / 25.4:.2g} in")
        if p.get("cut_safety", "moderate" if p.get("cut_safe", True) else "off") != "off":
            parts.append("cut-safe")
    elif data["style"] == styles.CHARCOAL:
        parts.append(f"{p['paper']} paper" + ("" if p["paper"] == "black" else f", {p['stick']} charcoal"))
    elif data["style"] == styles.PENCIL:
        parts.append(f"{p['pencil']} pencil, detail {p['detail']}")
    elif p.get("technique") == "strokes":
        parts.append(f"brush {p['stroke_size']}, detail {p['detail']}")
    else:
        parts.append(p.get("brush", ""))
    if data["style"] != styles.STENCIL and p.get("background_treatment", "keep") != "keep" and p["subject"] != "whole":
        parts.append(f"{_subject(data, p)}, background {'softened' if p['background_treatment'] == 'soften' else 'removed'}")
    if data.get("reference"):
        parts.append(data["reference"]["name"].lower())
    if "ai" in p:
        parts.append(f"change {p['ai']['denoise']:.2f}")
        if lora := p["ai"].get("lora"):
            parts.append(f"{lora['name']} {lora['strength']:.2f}")
        if data.get("seed") is not None:
            parts.append(f"seed {data['seed']}")
    return ", ".join(filter(None, parts))


class _Signals(QObject):
    done = Signal(str, object)


class _Thumbnail(QRunnable):
    def __init__(self, path: str, signals: _Signals):
        super().__init__()
        self.path, self.signals = path, signals

    def run(self):
        try:
            picture = imaging.fit(imaging.flatten(imaging.open_upright(self.path)[0]), THUMB * 2)
            image = QImage(picture.tobytes(), picture.width, picture.height, picture.width * 3,
                           QImage.Format.Format_RGB888).copy()
            self.signals.done.emit(self.path, image)
        except (imaging.ImageError, OSError, RuntimeError):
            pass                       # no picture is shown; the rest of the row still helps


class HistoryPanel(QWidget):
    picked = Signal(object)                 # run: show it
    action = Signal(str, list)              # name, runs

    ACTIONS = (("compare", "Compare"), ("reuse", "Reuse Settings"), ("target", "Replace This Next"), ("cut_safe", "Make Cut-Safe"),
               ("rename", "Name…"), ("notes", "Notes…"), ("archive", "Archive"), ("restore", "Restore"), ("delete", "Delete…"),
               ("details", "Details…"), ("folder", "Open Folder"))

    def __init__(self):
        super().__init__()
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(THUMB + 6)
        self.table.setIconSize(QSize(THUMB, THUMB))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setWordWrap(True)
        self.table.setAccessibleName("Saved results of this photo")
        for column, width in enumerate((250, 60, 120, 80, 330, 95)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.itemDoubleClicked.connect(lambda _item: self.action.emit("details", self.selected()))
        self.show_old = QCheckBox("Show archived and superseded")
        self.show_old.toggled.connect(lambda _on: self._fill())
        self.buttons = {}
        row = QHBoxLayout()
        row.addWidget(self.show_old)
        for name, text in self.ACTIONS:
            button = QPushButton(text)
            button.clicked.connect(lambda _on=False, n=name: self.action.emit(n, self.selected()))
            self.buttons[name] = button
            row.addWidget(button)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        self._runs: list = []
        self._shown: list = []
        self._pictures: dict[str, QPixmap] = {}
        self._signals = _Signals()
        self._signals.done.connect(self._picture_ready)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._update_buttons()

    def show_runs(self, runs: list) -> None:
        self._runs = runs
        self._fill()

    def _fill(self):
        chosen = {r.id for r in self.selected()}
        self._shown = [r for r in self._runs if r.state == CURRENT or self.show_old.isChecked()]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._shown))
        for index, run in enumerate(self._shown):
            name = run.data.get("name")
            texts = (f"{name}\n{kind_name(run)}" if name else kind_name(run), str(run.version), when(run),
                     "AI" if run.data["method"] == styles.AI else "Classical", summary(run), STATES[run.state],
                     run.data.get("notes", ""))
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(index, column, item)
            self._set_picture(index, run)
        self.table.clearSelection()
        for index, run in enumerate(self._shown):
            if run.id in chosen:
                for column in range(len(COLUMNS)):
                    self.table.item(index, column).setSelected(True)
        self.table.blockSignals(False)
        self._update_buttons()

    def _set_picture(self, row: int, run) -> None:
        path = str(run.primary_output() or "")
        if path in self._pictures:
            self.table.item(row, 0).setIcon(QIcon(self._pictures[path]))
        elif path:
            self.pool.start(_Thumbnail(path, self._signals))

    def _picture_ready(self, path: str, image: QImage):
        self._pictures[path] = QPixmap.fromImage(image)
        for row, run in enumerate(self._shown):
            if str(run.primary_output() or "") == path:
                self.table.item(row, 0).setIcon(QIcon(self._pictures[path]))

    def selected(self) -> list:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._shown[r] for r in rows if r < len(self._shown)]

    def select(self, run_id: str) -> None:
        for row, run in enumerate(self._shown):
            if run.id == run_id:
                self.table.selectRow(row)

    def _selected(self):
        self._update_buttons()
        runs = self.selected()
        if len(runs) == 1:
            self.picked.emit(runs[0])

    def _update_buttons(self):
        runs = self.selected()
        one = len(runs) == 1
        enabled = {
            "compare": 2 <= len(runs) <= 3, "reuse": one, "rename": one, "notes": one, "details": one, "folder": one,
            "target": one and runs[0].state == CURRENT,
            "cut_safe": one and runs[0].data["style"] == styles.STENCIL
            and any(f.name in ("line_art.png", "ai_line_art.png") for f in runs[0].files()),
            "archive": bool(runs) and all(r.state != ARCHIVED for r in runs),
            "restore": bool(runs) and all(r.state != CURRENT for r in runs), "delete": bool(runs),
        }
        for name, button in self.buttons.items():
            button.setEnabled(enabled[name])


class TargetDialog(QDialog):
    """Choose, for each photo, exactly which result the new one replaces. Nothing is chosen in advance."""

    def __init__(self, parent, slots: list[tuple[tuple, str, list]], chosen: dict):
        """slots: (key, photo and type, results that can be replaced) for each new result."""
        super().__init__(parent)
        self.setWindowTitle("Choose what to replace")
        self.setMinimumWidth(720)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The chosen result is marked as superseded once its replacement is finished. Its files and "
                                "settings stay in the project, and you can restore it at any time.", wordWrap=True))
        self.table = QTableWidget(len(slots), 2)
        self.table.setHorizontalHeaderLabels(["New result", "Replaces"])
        self.table.verticalHeader().hide()
        self.table.setColumnWidth(0, 270)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.combos = {}
        for row, (key, text, runs) in enumerate(slots):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 0, item)
            combo = QComboBox()
            combo.setAccessibleName(f"What {text} replaces")
            combo.addItem("Choose…" if runs else "Nothing to replace yet", None)
            for run in runs:
                combo.addItem(f"{title(run)}, {when(run)}", run.id)
            combo.setCurrentIndex(max(0, combo.findData(chosen.get(key))))
            combo.setEnabled(bool(runs))
            combo.currentIndexChanged.connect(lambda _i: self._update())
            self.table.setCellWidget(row, 1, combo)
            self.combos[key] = combo
        layout.addWidget(self.table, 1)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.accept_button = self.box.addButton("Use These", QDialogButtonBox.ButtonRole.AcceptRole)
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        layout.addWidget(self.box)
        self._update()

    def targets(self) -> dict:
        return {key: combo.currentData() for key, combo in self.combos.items() if combo.currentData()}

    def _update(self):
        self.accept_button.setEnabled(len(self.targets()) == len(self.combos))


class SaveChoiceDialog(QDialog):
    """Ask every time: a new result, or replace one."""

    def __init__(self, parent, text: str):
        super().__init__(parent)
        self.setWindowTitle("How should the new results be saved?")
        self.choice = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(text, wordWrap=True))
        self.remember = QCheckBox("Do this until I close Art Studio")
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        for name, label in (("new", "Create New"), ("replace", "Replace a Result…")):
            button = box.addButton(label, QDialogButtonBox.ButtonRole.AcceptRole)
            button.clicked.connect(lambda _on=False, n=name: setattr(self, "choice", n))
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(self.remember)
        layout.addWidget(box)
