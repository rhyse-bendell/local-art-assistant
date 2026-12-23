"""Pick what matters in a photo: the AI lists and cuts out what it sees, the user ticks, clicks or types."""

import threading

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..backends.comfy_client import ComfyCanceled, ComfyError
from ..backends.vision import Vision
from ..core.things import Things
from ..pipelines.drawing import disc
from .mask_editor import MaskCanvas

PART = Qt.ItemDataRole.UserRole


class PickCanvas(MaskCanvas):
    """The photo with everything that isn't picked tinted. Reports clicks instead of painting."""

    clicked = Signal(int, int)
    hovered = Signal(int, int)

    def __init__(self, rgb: np.ndarray):
        super().__init__(rgb, np.zeros(rgb.shape[:2], np.uint8))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("The photo. Everything tinted is left out. Click a thing to pick it or leave it out.")
        self._marked, self._outline = None, None

    def set_mask(self, mask: np.ndarray | None):
        self.mask = np.zeros_like(self.mask) if mask is None else np.where(mask > 127, 255, 0).astype(np.uint8)
        self._draw_overlay()

    def mark(self, part_id: str | None, shape: np.ndarray | None = None):
        """Outline the part under the mouse, or the one chosen in the list."""
        if part_id == self._marked:
            return
        self._marked, self._outline = part_id, None
        if shape is not None:
            height, width = shape.shape
            line = np.zeros((height, width, 4), np.uint8)
            line[shape > 127] = (90, 200, 255, 60)
            line[cv2.morphologyEx(shape, cv2.MORPH_GRADIENT, disc(max(5, width / 220))) > 127] = (90, 200, 255, 255)
            self._outline = QPixmap.fromImage(QImage(line.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888))
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._outline is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(self._target(), self._outline, QRectF(self._outline.rect()))

    def _pixel(self, at: QPointF) -> tuple[int, int] | None:
        spot = self.to_photo(at)
        x, y = int(spot.x()), int(spot.y())
        height, width = self.mask.shape
        return (x, y) if spot.x() >= 0 and spot.y() >= 0 and x < width and y < height else None

    def set_brush(self, _diameter: float):
        pass

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if spot := self._pixel(event.position()):
                self.clicked.emit(*spot)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            super().mouseMoveEvent(event)
            self._cursor = None
        elif spot := self._pixel(event.position()):
            self.hovered.emit(*spot)
        else:
            self.mark(None)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.mark(None)


class _Work(QObject):
    told = Signal(str)
    done = Signal(object, str)      # what the work returned, and an error or ""


class _Runner(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work

    def run(self):
        self.work()


class PickDialog(QDialog):
    """`start` looks at the photo at once if nobody has yet."""

    def __init__(self, parent, name: str, rgb: np.ndarray, things: Things, runtime, start: bool = True):
        super().__init__(parent)
        self.setWindowTitle(f"Pick what matters: {name}")
        self.resize(1180, 760)
        self.rgb, self.things, self.runtime = rgb, things, runtime
        self._cancel = threading.Event()
        self._busy = False
        self._then = None
        self._work = _Work(self)
        self._work.told.connect(self._say)
        self._work.done.connect(self._finished)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)

        self.canvas = PickCanvas(rgb)
        self.canvas.clicked.connect(self._clicked)
        self.canvas.hovered.connect(self._hovered)
        self.description = QLabel(wordWrap=True)
        self.tree = QTreeWidget(headerHidden=True)
        self.tree.setAccessibleName("Things found in the photo. Ticked things are kept.")
        self.tree.setMouseTracking(True)
        self.tree.itemChanged.connect(self._ticked)
        self.tree.itemEntered.connect(lambda item, _c: self._mark_item(item))
        self.tree.currentItemChanged.connect(lambda item, _old: self._mark_item(item))
        self.words = QLineEdit()
        self.words.setPlaceholderText("Something else, such as: dog, red umbrella")
        self.words.setAccessibleName("Find something else")
        self.find = QPushButton("Find", autoDefault=False)
        self.find.clicked.connect(self.ask)
        self.words.returnPressed.connect(self.ask)
        self.again = QPushButton("Look Again", autoDefault=False)
        self.again.setToolTip("The AI looks at the photo afresh. What is listed now goes away.")
        self.again.clicked.connect(self.look)
        self.stop = QPushButton("Stop", autoDefault=False, visible=False)
        self.stop.clicked.connect(self._cancel.set)
        self.bar = QProgressBar(minimum=0, maximum=0, textVisible=False, visible=False)
        self.bar.setMaximumHeight(8)
        self.note = QLabel(wordWrap=True)

        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(9, 0, 0, 0)
        column.addWidget(self.description)
        column.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addWidget(self.words, 1)
        row.addWidget(self.find)
        column.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self.again)
        row.addWidget(self.stop)
        row.addStretch(1)
        column.addLayout(row)
        column.addWidget(self.bar)
        column.addWidget(self.note)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.canvas)
        split.addWidget(side)
        split.setStretchFactor(0, 1)
        split.setSizes([800, 360])
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Ticked things are kept, everything tinted is left out. Click a thing in the photo to pick it or "
                                "leave it out. Clicking something that isn't in the list cuts it out too.", wordWrap=True))
        layout.addWidget(split, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Wheel: zoom.  Right button: move."), 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.use_button = box.addButton("Use These", QDialogButtonBox.ButtonRole.AcceptRole)
        self.use_button.setDefault(True)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        layout.addLayout(row)
        self._show()
        if start and not things.looked:
            self.look()

    # ---- the list --------------------------------------------------------------------

    def _show(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for thing in self.things.found:
            parts = thing["parts"]
            row = QTreeWidgetItem([thing["name"][:1].upper() + thing["name"][1:]])
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            self.tree.addTopLevelItem(row)
            if len(parts) == 1:
                row.setData(0, PART, parts[0]["id"])
                row.setCheckState(0, _state(parts[0]))
                continue
            row.setText(0, f"{row.text(0)} ({len(parts)})")
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsAutoTristate)
            for number, part in enumerate(parts, 1):
                child = QTreeWidgetItem([f"{thing['name']} {number}"])
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setData(0, PART, part["id"])
                child.setCheckState(0, _state(part))
                row.addChild(child)
        self.tree.blockSignals(False)
        text = self.things.description
        self.description.setText(text)
        self.description.setVisible(bool(text))
        self._picked()

    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            yield from ([top] if not top.childCount() else map(top.child, range(top.childCount())))

    def _ticked(self, _item, _column=0):
        parts = {p["id"]: p for p in self.things.parts()}
        for item in self._items():
            parts[item.data(0, PART)]["picked"] = item.checkState(0) == Qt.CheckState.Checked
        self._picked()

    def _picked(self):
        self.canvas.set_mask(self.things.mask())
        self.use_button.setEnabled(not self._busy and any(p["picked"] for p in self.things.parts()))

    def _mark_item(self, item):
        part_id = item.data(0, PART) if item is not None else None
        self.canvas.mark(part_id, self.things.shape(part_id) if part_id else None)

    def _hovered(self, x: int, y: int):
        part = None if self._busy else self.things.at(x, y)
        self.canvas.mark(part and part["id"], self.things.shape(part["id"]) if part else None)

    def _clicked(self, x: int, y: int):
        if self._busy:
            return
        part = self.things.at(x, y)
        if part:
            part["picked"] = not part["picked"]
            self._show()
            return
        self._start("Cutting out what you clicked…", lambda vision: self.things.point(vision, self.rgb, x, y),
                    lambda found: "" if found else "Nothing clear was found there. Click nearer its middle, or type its name.")

    # ---- work for the AI ---------------------------------------------------------------

    def look(self):
        self._start("Starting…", lambda vision: self.things.look(vision, self.rgb, self._work.told.emit),
                    lambda _none: "" if self.things.found else "Nothing could be cut out. Type what you want, or click it.")

    def ask(self):
        words = self.words.text().strip()
        if not words or self._busy:
            return

        def then(missing):
            if missing:
                return f"Not found: {', '.join(missing)}. Try other words, or click it in the photo."
            self.words.clear()
            return ""

        self._start("Looking for it…", lambda vision: self.things.ask(vision, self.rgb, words), then)

    def _start(self, text: str, action, then):
        if self._busy:
            return
        self._cancel.clear()
        self._then = then
        self._set_busy(True)
        self._say(text)

        def work():
            try:
                with Vision(self.runtime, self._cancel.is_set) as vision:
                    result = action(vision)
                self._work.done.emit(result, "")
            except ComfyCanceled:
                self._work.done.emit(None, "Stopped.")
            except (ComfyError, ValueError, OSError) as exc:
                self._work.done.emit(None, str(exc))

        self.pool.start(_Runner(work))

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.bar.setVisible(busy)
        self.stop.setVisible(busy)
        for widget in (self.find, self.again, self.tree):
            widget.setEnabled(not busy)
        self.again.setText("Look Again" if self.things.looked else "Look at the Photo")

    def _say(self, text: str):
        self.note.setText(text)

    def _finished(self, result, error: str):
        self._set_busy(False)
        if not error:
            try:
                self.things.save()          # so the AI needn't look again next time
            except OSError as exc:
                error = str(exc)
        self._say(error or self._then(result))
        self._show()

    def done(self, code: int):
        self._cancel.set()
        self.pool.waitForDone(5000)
        super().done(code)


def _state(part: dict):
    return Qt.CheckState.Checked if part["picked"] else Qt.CheckState.Unchecked
