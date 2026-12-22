"""See and correct the subject mask of one photo: paint parts in or out, grow, shrink and smooth."""

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from ..pipelines.drawing import disc

ADD, REMOVE = "add", "remove"
UNDO_STEPS = 30


class MaskCanvas(QWidget):
    """The photo with everything outside the subject tinted. The mask has the photo's pixel size."""

    changed = Signal()

    def __init__(self, rgb: np.ndarray, mask: np.ndarray):
        super().__init__()
        height, width = rgb.shape[:2]
        self.photo = QPixmap.fromImage(QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888))
        self.mask = np.where(mask > 127, 255, 0).astype(np.uint8)
        self.tool, self.brush = ADD, 40              # brush: diameter in photo pixels
        self.zoom, self.center = 1.0, QPointF(0.5, 0.5)
        self.history: list[np.ndarray] = []
        self.future: list[np.ndarray] = []
        self._last = self._pan = self._cursor = None
        self.setMouseTracking(True)
        self.setMinimumSize(420, 360)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Subject mask. The tinted area is background.")
        self._draw_overlay()

    # ---- changes ---------------------------------------------------------------------

    def _draw_overlay(self):
        height, width = self.mask.shape
        tint = np.zeros((height, width, 4), np.uint8)
        out = self.mask == 0
        tint[out] = (110, 20, 90, 170)
        edge = cv2.morphologyEx(self.mask, cv2.MORPH_GRADIENT, disc(max(3, width / 350))) > 0
        tint[edge] = (255, 220, 90, 255)
        self.overlay = QPixmap.fromImage(QImage(tint.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888))
        self.update()

    def remember(self):
        self.history = [*self.history[-UNDO_STEPS + 1:], self.mask.copy()]
        self.future.clear()

    def replace(self, mask: np.ndarray):
        """Set a whole new mask, as one step that can be undone."""
        self.remember()
        self.mask = np.where(mask > 127, 255, 0).astype(np.uint8)
        self._show()

    def _show(self):
        self._draw_overlay()
        self.changed.emit()

    def undo(self):
        if self.history:
            self.future.append(self.mask)
            self.mask = self.history.pop()
            self._show()

    def redo(self):
        if self.future:
            self.history.append(self.mask)
            self.mask = self.future.pop()
            self._show()

    def grow(self, pixels: int):
        self.replace(cv2.morphologyEx(self.mask, cv2.MORPH_DILATE if pixels > 0 else cv2.MORPH_ERODE,
                                      disc(2 * abs(pixels) + 1), borderType=cv2.BORDER_REPLICATE))

    def smooth(self):
        self.replace(cv2.GaussianBlur(self.mask, (0, 0), max(1.5, self.mask.shape[1] / 300)))

    def stroke(self, start: QPointF, end: QPointF):
        """Paint between two points, given in photo pixels."""
        color = 255 if self.tool == ADD else 0
        a, b = ((round(p.x()), round(p.y())) for p in (start, end))
        cv2.line(self.mask, a, b, color, max(1, round(self.brush)), cv2.LINE_8)
        self._draw_overlay()

    # ---- view ------------------------------------------------------------------------

    def _target(self) -> QRectF:
        size = self.photo.size()
        fit = min(self.width() / size.width(), self.height() / size.height()) * self.zoom
        w, h = size.width() * fit, size.height() * fit
        return QRectF(self.width() / 2 - self.center.x() * w, self.height() / 2 - self.center.y() * h, w, h)

    def to_photo(self, at: QPointF) -> QPointF:
        target = self._target()
        return QPointF((at.x() - target.x()) / target.width() * self.photo.width(),
                       (at.y() - target.y()) / target.height() * self.photo.height())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(46, 46, 50))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        target = self._target()
        painter.drawPixmap(target, self.photo, QRectF(self.photo.rect()))
        painter.drawPixmap(target, self.overlay, QRectF(self.overlay.rect()))
        if self._cursor is not None:
            radius = self.brush / 2 * target.width() / self.photo.width()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for color, wide in ((QColor("black"), 3), (QColor("white"), 1)):
                painter.setPen(QPen(color, wide))
                painter.drawEllipse(self._cursor, radius, radius)

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_brush(self.brush * 1.15 ** steps)
            return
        at, before = event.position(), self.to_photo(event.position())
        self.zoom = min(max(self.zoom * 1.2 ** steps, 1.0), 20.0)
        target = self._target()
        self.center = QPointF(before.x() / self.photo.width() - (at.x() - self.width() / 2) / target.width(),
                              before.y() / self.photo.height() - (at.y() - self.height() / 2) / target.height())
        if self.zoom == 1.0:
            self.center = QPointF(0.5, 0.5)
        self.update()

    def set_brush(self, diameter: float):
        self.brush = min(max(diameter, 2), max(self.mask.shape) / 3)
        self.changed.emit()
        self.update()

    def mousePressEvent(self, event):
        if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self._pan = event.position()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.remember()
            self._last = self.to_photo(event.position())
            self.stroke(self._last, self._last)

    def mouseMoveEvent(self, event):
        self._cursor = event.position()
        if self._pan is not None:
            target, moved = self._target(), event.position() - self._pan
            self._pan = event.position()
            self.center -= QPointF(moved.x() / target.width(), moved.y() / target.height())
        elif self._last is not None:
            now = self.to_photo(event.position())
            self.stroke(self._last, now)
            self._last = now
        self.update()

    def mouseReleaseEvent(self, _event):
        if self._last is not None:
            self.changed.emit()
        self._last = self._pan = None

    def leaveEvent(self, _event):
        self._cursor = None
        self.update()


class MaskEditor(QDialog):
    """`automatic(kind)` returns a fresh automatic mask, or raises ValueError with a readable reason."""

    def __init__(self, parent, name: str, rgb: np.ndarray, mask: np.ndarray, automatic, kinds: dict, start: str, note: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Subject mask: {name}")
        self.resize(1000, 760)
        self.automatic = automatic
        self.canvas = MaskCanvas(rgb, mask)
        self._saved = self.canvas.mask.copy()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Everything tinted is left out. Paint missing parts in, such as wings or a staff, and paint out "
                                "what doesn't belong.", wordWrap=True))
        row = QHBoxLayout()
        self.tools = QButtonGroup(self)
        for key, text, shortcut in ((ADD, "Add", "A"), (REMOVE, "Remove", "R")):
            button = QPushButton(f"{text} ({shortcut})", checkable=True, checked=key == ADD)
            button.setShortcut(shortcut)
            button.clicked.connect(lambda _on, k=key: setattr(self.canvas, "tool", k))
            self.tools.addButton(button)
            row.addWidget(button)
        self.size = QSlider(Qt.Orientation.Horizontal, minimum=2, maximum=max(20, max(mask.shape) // 3))
        self.size.setAccessibleName("Brush size")
        self.size.setMaximumWidth(220)
        self.size.valueChanged.connect(self.canvas.set_brush)
        row.addWidget(QLabel("Brush size"))
        row.addWidget(self.size)
        step = max(1, round(max(mask.shape) / 400))
        for text, action in (("Grow", lambda: self.canvas.grow(step)), ("Shrink", lambda: self.canvas.grow(-step)),
                             ("Smooth", self.canvas.smooth)):
            button = QPushButton(text, autoDefault=False)
            button.clicked.connect(lambda _on=False, a=action: a())
            row.addWidget(button)
        self.undo_button, self.redo_button = QPushButton("Undo", autoDefault=False), QPushButton("Redo", autoDefault=False)
        for button, action, key in ((self.undo_button, self.canvas.undo, QKeySequence.StandardKey.Undo),
                                    (self.redo_button, self.canvas.redo, QKeySequence.StandardKey.Redo)):
            button.clicked.connect(lambda _on=False, a=action: a())
            QShortcut(QKeySequence(key), self, action)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        self.kind = QComboBox()
        for key, text in kinds.items():
            self.kind.addItem(text, key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(start)))
        reset = QPushButton("Reset to This", autoDefault=False)
        reset.clicked.connect(self.reset)
        row.addWidget(QLabel("Automatic mask"))
        row.addWidget(self.kind)
        row.addWidget(reset)
        self.note = QLabel(note, wordWrap=True)
        row.addWidget(self.note, 1)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Wheel: zoom.  Right button: move.  Ctrl + wheel: brush size."), 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.save_button = box.addButton("Save and Use This Mask", QDialogButtonBox.ButtonRole.AcceptRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        layout.addLayout(row)
        self.canvas.changed.connect(self._update)
        self.canvas.set_brush(max(mask.shape) / 30)
        self._update()

    def _update(self):
        self.size.blockSignals(True)
        self.size.setValue(round(self.canvas.brush))
        self.size.blockSignals(False)
        self.undo_button.setEnabled(bool(self.canvas.history))
        self.redo_button.setEnabled(bool(self.canvas.future))
        self.save_button.setEnabled(bool(self.canvas.mask.any()))

    def reset(self):
        try:
            self.canvas.replace(self.automatic(self.kind.currentData()))
            self.note.setText("")
        except ValueError as exc:
            self.note.setText(str(exc))

    @property
    def edited(self) -> bool:
        return not np.array_equal(self._saved, self.canvas.mask)
