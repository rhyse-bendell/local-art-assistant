"""Photo list with checkboxes. Accepts dropped files and folders."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

ID_ROLE = Qt.ItemDataRole.UserRole


class Gallery(QListWidget):
    files_dropped = Signal(list)
    image_selected = Signal(str)
    checks_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setIconSize(QSize(72, 72))
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setUniformItemSizes(True)
        self.setAccessibleName("Photos in this project")
        self.currentItemChanged.connect(
            lambda item, _old: self.image_selected.emit(item.data(ID_ROLE) if item else ""))
        self.itemChanged.connect(lambda _item: self.checks_changed.emit())

    def add_image(self, image: dict, thumbnail, checked: bool) -> None:
        item = QListWidgetItem(QIcon(str(thumbnail)), image["original_name"])
        item.setData(ID_ROLE, image["image_id"])
        item.setToolTip(f"{image['original_name']}\n{image['width']} × {image['height']} pixels")
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.addItem(item)

    def _items(self):
        return [self.item(i) for i in range(self.count())]

    def set_status(self, image_id: str, name: str, status: str) -> None:
        for item in self._items():
            if item.data(ID_ROLE) == image_id:
                text = f"{name}\n{status}" if status else name
                if item.text() != text:
                    self.blockSignals(True)
                    item.setText(text)
                    self.blockSignals(False)
                    self.viewport().update()

    def checked_ids(self) -> list[str]:
        return [i.data(ID_ROLE) for i in self._items() if i.checkState() == Qt.CheckState.Checked]

    def check_all(self, checked: bool) -> None:
        self.blockSignals(True)
        for item in self._items():
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.blockSignals(False)
        self.viewport().update()
        self.checks_changed.emit()

    def current_id(self) -> str:
        item = self.currentItem()
        return item.data(ID_ROLE) if item else ""

    def select(self, image_id: str) -> None:
        for item in self._items():
            if item.data(ID_ROLE) == image_id:
                self.setCurrentItem(item)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if files:
            event.acceptProposedAction()
            self.files_dropped.emit(files)
