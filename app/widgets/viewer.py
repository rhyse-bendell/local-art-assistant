"""Image comparison: panes that zoom and pan together, plus a before/after divider."""

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core import imaging

MAX_PREVIEW_SIDE = 4096


class ViewState(QObject):
    """Zoom and centre shared by all panes, in units that don't depend on pixel size."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.zoom = 1.0                    # 1.0 = fit to the pane
        self.center = QPointF(0.5, 0.5)    # as a fraction of the picture

    def set(self, zoom=None, center=None):
        if zoom is not None:
            self.zoom = min(max(zoom, 1.0), 60.0)
        if center is not None:
            self.center = QPointF(min(max(center.x(), 0.0), 1.0), min(max(center.y(), 0.0), 1.0))
        if self.zoom == 1.0:
            self.center = QPointF(0.5, 0.5)
        self.changed.emit()

    def reset(self):
        self.set(1.0, QPointF(0.5, 0.5))


class ImagePane(QWidget):
    def __init__(self, view: ViewState):
        super().__init__()
        self.view = view
        self.pixmap: QPixmap | None = None
        self.before: QPixmap | None = None   # drawn left of the divider when set
        self.split = 0.5
        self.message = ""
        self._drag = None
        self._moving_split = False
        view.changed.connect(self.update)
        self.setMinimumSize(160, 160)
        self.setMouseTracking(True)

    def show_image(self, pixmap, before=None, message=""):
        self.pixmap, self.before, self.message = pixmap, before, message
        self.update()

    def _target(self) -> QRectF:
        """Where the whole picture lands in widget coordinates."""
        size = self.pixmap.size()
        fit = min(self.width() / size.width(), self.height() / size.height())
        w, h = size.width() * fit * self.view.zoom, size.height() * fit * self.view.zoom
        return QRectF(self.width() / 2 - self.view.center.x() * w,
                      self.height() / 2 - self.view.center.y() * h, w, h)

    def zoom_for_actual_pixels(self) -> float:
        if not self.pixmap:
            return 1.0
        size = self.pixmap.size()
        fit = min(self.width() / size.width(), self.height() / size.height())
        return 1 / (fit * self.devicePixelRatioF())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(46, 46, 50))
        if not self.pixmap:
            painter.setPen(QColor(200, 200, 205))
            painter.drawText(self.rect().adjusted(12, 12, -12, -12),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.view.zoom < 8)
        target = self._target()
        self._tiles(painter, target.intersected(QRectF(self.rect())))
        painter.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
        if self.before:
            x = self.split * self.width()
            painter.save()
            painter.setClipRect(QRectF(0, 0, x, self.height()))
            self._tiles(painter, target.intersected(QRectF(self.rect())))
            painter.drawPixmap(target, self.before, QRectF(self.before.rect()))
            painter.restore()
            painter.fillRect(QRectF(x - 1.5, 0, 3, self.height()), QColor(255, 190, 90))

    @staticmethod
    def _tiles(painter, area):
        painter.fillRect(area, QColor("white"))

    def wheelEvent(self, event):
        if not self.pixmap:
            return
        old = self._target()
        pos = event.position()
        spot = QPointF((pos.x() - old.x()) / old.width(), (pos.y() - old.y()) / old.height())
        zoom = min(max(self.view.zoom * 1.0015 ** event.angleDelta().y(), 1.0), 60.0)
        w, h = old.width() * zoom / self.view.zoom, old.height() * zoom / self.view.zoom
        # Keep the point under the cursor in place.
        self.view.set(zoom, QPointF(spot.x() - (pos.x() - self.width() / 2) / w,
                                    spot.y() - (pos.y() - self.height() / 2) / h))

    def mousePressEvent(self, event):
        x = event.position().x()
        if self.before and abs(x - self.split * self.width()) < 10:
            self._moving_split = True
        else:
            self._drag = event.position()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._moving_split:
            self.split = min(max(pos.x() / max(1, self.width()), 0.0), 1.0)
            self.update()
        elif self._drag is not None and self.pixmap and event.buttons():
            target = self._target()
            delta = pos - self._drag
            self._drag = pos
            self.view.set(center=self.view.center - QPointF(delta.x() / target.width(), delta.y() / target.height()))
        elif self.before:
            near = abs(pos.x() - self.split * self.width()) < 10
            self.setCursor(Qt.CursorShape.SplitHCursor if near else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _event):
        self._drag = None
        self._moving_split = False

    def mouseDoubleClickEvent(self, _event):
        self.view.reset()


class _LoadSignals(QObject):
    done = Signal(str, object, str)   # path, QImage or None, error


class _LoadTask(QRunnable):
    def __init__(self, path: str, signals: _LoadSignals):
        super().__init__()
        self.path, self.signals = path, signals

    def run(self):
        try:
            image, _ = imaging.open_upright(self.path)
            image = imaging.fit(image, MAX_PREVIEW_SIDE).convert("RGBA")
            data = image.tobytes()
            result = QImage(data, image.width, image.height, image.width * 4,
                            QImage.Format.Format_RGBA8888).copy()
            error = ""
        except (imaging.ImageError, OSError) as exc:
            result, error = None, str(exc)
        try:
            self.signals.done.emit(self.path, result, error)
        except RuntimeError:
            pass  # the window closed while this was loading


PREVIEW = "preview:"   # a "path" with this prefix is a picture held only in memory


class CompareView(QWidget):
    """Shows one to three titled images, or two with a divider. Loads off the GUI thread."""

    def __init__(self):
        super().__init__()
        self.view = ViewState()
        self._cache: dict[str, QPixmap] = {}
        self._previews = 0
        self._errors: dict[str, str] = {}
        self._loading: set[str] = set()
        self._signals = _LoadSignals()
        self._signals.done.connect(self._loaded)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._items: list[tuple[str, str | None, str]] = []
        self._divider = False
        self.panes: list[ImagePane] = []
        self.titles: list[QLabel] = []
        self._columns: list[QWidget] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        for _ in range(3):
            column = QWidget()
            layout = QVBoxLayout(column)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(2)
            title = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            pane = ImagePane(self.view)
            layout.addWidget(title)
            layout.addWidget(pane, 1)
            row.addWidget(column, 1)
            self._columns.append(column)
            self.panes.append(pane)
            self.titles.append(title)

    def show_items(self, items: list[tuple[str, str | None, str]], divider: bool = False) -> None:
        """items: (title, image path or None, text to show when there's no image)."""
        self._items, self._divider = items, divider
        wanted = {path for _, path, _ in items if path}
        # Bounded memory: keep what's shown plus a few recent pictures.
        for path in [p for p in self._cache if p not in wanted][:-4]:
            del self._cache[path]
        for path in wanted:
            self._errors.pop(path, None)
            if path not in self._cache and path not in self._loading and not path.startswith(PREVIEW):
                self._loading.add(path)
                self._pool.start(_LoadTask(path, self._signals))
        self._refresh()

    def set_preview(self, rgb) -> str:
        """Hold an RGB array for display and return the name to show it by."""
        height, width = rgb.shape[:2]
        image = QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888)
        for path in [p for p in self._cache if p.startswith(PREVIEW)]:
            del self._cache[path]
        self._previews += 1
        name = f"{PREVIEW}{self._previews}"
        self._cache[name] = QPixmap.fromImage(image)
        return name

    def _loaded(self, path, image, error):
        self._loading.discard(path)
        if image is None:
            self._errors[path] = error
        else:
            self._cache[path] = QPixmap.fromImage(image)
        self._refresh()

    def _refresh(self):
        def lookup(path, text):
            if not path:
                return None, text
            if path in self._cache:
                return self._cache[path], ""
            return None, self._errors.get(path, "Loading…")

        if self._divider and len(self._items) == 2 and self._items[1][1]:
            (left, before, _), (right, after, text) = self._items
            pixmap, message = lookup(after, text)
            self.titles[0].setText(f"◀ {left}   |   {right} ▶")
            self.panes[0].show_image(pixmap, lookup(before, "")[0], message)
            shown = 1
        else:
            for index, (title, path, text) in enumerate(self._items[:3]):
                self.titles[index].setText(title)
                pixmap, message = lookup(path, text)
                self.panes[index].show_image(pixmap, None, message)
            shown = len(self._items[:3])
        for index, column in enumerate(self._columns):
            column.setVisible(index < max(shown, 1))
        if not self._items:
            self.titles[0].setText("")
            self.panes[0].show_image(None, None, "")

    def fit(self):
        self.view.reset()

    def actual_pixels(self):
        self.view.set(max(1.0, self.panes[0].zoom_for_actual_pixels()))

    def wait(self):
        self._pool.waitForDone()
