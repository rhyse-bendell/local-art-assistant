"""A grid of pictures that stays quick with thousands of them. Thumbnails load in the background as they come into view."""

from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView

from app.core import imaging

from .analysis import inspect, thumbnail_file
from .catalog import MANAGED, MISSING, OK, SVG, UNREADABLE

CELL = 132
MAX_LOADED = 3000


class _Signals(QObject):
    loaded = Signal(str, QImage)


class _Load(QRunnable):
    def __init__(self, signals, asset_id: str, thumbnail: Path, source: Path):
        super().__init__()
        self.signals, self.asset_id, self.thumbnail, self.source = signals, asset_id, thumbnail, source

    def run(self):
        image = QImage(str(self.thumbnail))
        if image.isNull():
            try:
                inspect(self.source, self.thumbnail)
                image = QImage(str(self.thumbnail))
            except (imaging.ImageError, OSError):
                pass
        if not image.isNull():
            image = image.scaled(CELL, CELL, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        try:
            self.signals.loaded.emit(self.asset_id, image)
        except RuntimeError:
            pass  # the window closed


class AssetModel(QAbstractListModel):
    def __init__(self, folder: Path, badge=lambda asset: ""):
        super().__init__()
        self.folder, self.badge = Path(folder), badge
        self.assets: list[dict] = []
        self.position: dict[str, int] = {}
        self._pictures: dict[str, QPixmap | None] = {}
        self._signals = _Signals()
        self._signals.loaded.connect(self._loaded)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)

    def show(self, assets: list[dict]):
        self.beginResetModel()
        self.assets = assets
        self.position = {a["asset_id"]: i for i, a in enumerate(assets)}
        self.pool.clear()
        self._pictures = {k: v for k, v in self._pictures.items() if v is not None and k in self.position}
        self.endResetModel()

    def refresh_badges(self):
        if self.assets:
            self.dataChanged.emit(self.index(0), self.index(len(self.assets) - 1))

    def rowCount(self, parent=QModelIndex()):  # noqa: B008
        return 0 if parent.isValid() else len(self.assets)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.assets):
            return None
        asset = self.assets[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            badge = {MISSING: "File missing", UNREADABLE: "Can't be read"}.get(asset["availability"]) or self.badge(asset)
            return asset["name"] + (f"\n{badge}" if badge else "")
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{asset['name']}\n{asset['path']}"
        if role == Qt.ItemDataRole.DecorationRole:
            return self._picture(asset)
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(CELL + 14, CELL + 42)      # room for two lines, also while the first cell has only one
        if role == Qt.ItemDataRole.UserRole:
            return asset["asset_id"]
        return None

    def _picture(self, asset) -> QPixmap:
        asset_id = asset["asset_id"]
        if asset_id not in self._pictures:
            if len(self._pictures) > MAX_LOADED:
                self._pictures.clear()
            self._pictures[asset_id] = None
            source = self.folder / asset["path"] if asset["storage_mode"] == MANAGED else Path(asset["path"])
            if asset["kind"] == SVG:
                source = source.with_suffix(".png")
            if asset["availability"] == OK or thumbnail_file(self.folder, asset_id).is_file():
                self.pool.start(_Load(self._signals, asset_id, thumbnail_file(self.folder, asset_id), source))
        return self._pictures[asset_id] or self._blank()

    def _blank(self):
        if not hasattr(self, "_empty"):
            self._empty = QPixmap(CELL, CELL)
            self._empty.fill(QColor(0, 0, 0, 18))
        return self._empty

    def _loaded(self, asset_id, image):
        if asset_id not in self._pictures:
            return
        if not image.isNull():
            canvas = QPixmap(CELL, CELL)
            canvas.fill(Qt.GlobalColor.transparent)
            painter = QPainter(canvas)
            painter.drawImage((CELL - image.width()) // 2, (CELL - image.height()) // 2, image)
            painter.end()
            self._pictures[asset_id] = canvas
        row = self.position.get(asset_id)
        if row is not None:
            self.dataChanged.emit(self.index(row), self.index(row), [Qt.ItemDataRole.DecorationRole])


class AssetGrid(QListView):
    selection_changed = Signal()

    def __init__(self, folder: Path, badge=lambda asset: ""):
        super().__init__()
        self.assets = AssetModel(folder, badge)
        self.setModel(self.assets)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(200)
        self.setIconSize(QSize(CELL, CELL))
        self.setGridSize(QSize(CELL + 20, CELL + 46))
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAccessibleName("Pictures")
        self.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed.emit())

    def show_assets(self, assets: list[dict]):
        """Keeps the selection where the same pictures are still listed."""
        chosen = set(self.selected_ids())
        self.assets.show(assets)
        self.select([i for i in self.assets.position if i in chosen])
        self.selection_changed.emit()

    def select(self, asset_ids):
        from PySide6.QtCore import QItemSelection, QItemSelectionModel

        selection = QItemSelection()
        for asset_id in asset_ids:
            index = self.assets.index(self.assets.position[asset_id])
            selection.select(index, index)
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def selected(self) -> list[dict]:
        return [self.assets.assets[i.row()] for i in sorted(self.selectedIndexes(), key=lambda i: i.row())]

    def selected_ids(self) -> list[str]:
        return [a["asset_id"] for a in self.selected()]

    def finish(self):
        self.assets.pool.clear()
        self.assets.pool.waitForDone(5000)
