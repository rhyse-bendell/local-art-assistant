"""The Library window."""

import os
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from app.widgets.dialogs import show_in_file_manager
from shared import analysis
from shared.catalog import ARTWORK, MANAGED, MISSING, OK, PHOTO, REFERENCE, STENCIL, SVG
from shared.grid import AssetGrid
from shared.photos import PhotoAdder
from shared.workspace import WorkspaceWindow

from .details import describe
from .send import free_slots, send_to_art_studio

SHOW = {"Everything": {}, "All photos": {"kinds": (PHOTO,)},
        "Photos in Art Studio": {"kinds": (PHOTO,), "storage": MANAGED},
        "Photos left in their folders": {"kinds": (PHOTO,), "storage": REFERENCE},
        "All results": {"kinds": (ARTWORK, STENCIL, SVG)}, "Paintings": {"kinds": (ARTWORK,)},
        "Stencils": {"kinds": (STENCIL,)}, "Stencil SVG files": {"kinds": (SVG,)}}


class LibraryWindow(PhotoAdder, WorkspaceWindow):
    title = "Project Library"

    def __init__(self, folder, from_hub=False):
        super().__init__(folder, from_hub)
        self.add_photo_actions()
        self.add_action("Check for Changes", self.refresh, "Look again at the project's photos, results and folders")
        self.finish_toolbar()
        self._timer = QTimer(self, interval=250, singleShot=True)
        self._timer.timeout.connect(self.reload)
        self._only: list[str] = []
        self._build()
        if self.catalog.problem:
            QTimer.singleShot(0, lambda: self.warn("Library rebuilt", self.catalog.problem))
        self.reload()
        self.refresh()

    def _build(self):
        left = QWidget()
        layout = QVBoxLayout(left)
        box = QGroupBox("Find")
        form = QFormLayout(box)
        self.search = QLineEdit(placeholderText="Name, tag, caption or prompt", clearButtonEnabled=True)
        self.search.textChanged.connect(lambda _t: self._timer.start())
        self.show_box, self.method, self.state, self.tag = QComboBox(), QComboBox(), QComboBox(), QComboBox()
        for text, value in SHOW.items():
            self.show_box.addItem(text, value)
        for text, value in (("Any", ""), ("Classical", "classical"), ("AI", "ai")):
            self.method.addItem(text, value)
        for text, value in (("Any", ""), ("Available", OK), ("File missing", MISSING), ("Can't be read", "unreadable")):
            self.state.addItem(text, value)
        for label, widget in (("Search", self.search), ("Show", self.show_box), ("Made with", self.method),
                              ("File", self.state), ("Tag", self.tag)):
            form.addRow(label, widget)
        for combo in (self.show_box, self.method, self.state, self.tag):
            combo.activated.connect(lambda _i: self.reload())
        layout.addWidget(box)
        self.count = QLabel(wordWrap=True)
        layout.addWidget(self.count)
        self.back = QPushButton("Show All Again", visible=False)
        self.back.clicked.connect(lambda _c=False: self.show_only([]))
        layout.addWidget(self.back)
        layout.addStretch(1)

        self.grid = AssetGrid(self.folder)
        self.grid.selection_changed.connect(self._show_details)

        right = QWidget()
        layout = QVBoxLayout(right)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, minimumHeight=220)
        layout.addWidget(self.preview)
        self.details = QTextBrowser(openLinks=False)
        layout.addWidget(self.details, 1)
        self.buttons = {}
        for row in ((("related", "Show Related", self.show_related), ("folder", "Show in Folder", self.show_folder)),
                    (("send", "Send to Art Studio", self.send), ("locate", "Locate…", self.locate)),
                    (("forget", "Remove from Library", self.forget),)):
            line = QHBoxLayout()
            for name, text, handler in row:
                button = QPushButton(text)
                button.clicked.connect(lambda _c=False, h=handler: h())
                line.addWidget(button)
                self.buttons[name] = button
            layout.addLayout(line)

        split = QSplitter()
        for widget in (left, self.grid, right):
            split.addWidget(widget)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 780, 340])
        self.setCentralWidget(split)

    # ---- what's on screen ----------------------------------------------------------

    def refresh(self):
        self.run_task("Updating the library", lambda task: analysis.refresh(task.catalog, task.progress, task.check),
                      lambda _r: self.reload())
        QTimer.singleShot(400, self.reload)     # the list is ready long before the thumbnails are

    def reload(self):
        if self.is_closed:
            return
        chosen = self.tag.currentData()
        self.tag.clear()
        self.tag.addItem("Any", None)
        for tag in self.catalog.tags():
            if tag["uses"]:
                self.tag.addItem(f"{tag['label']} ({tag['uses']})", tag["tag_id"])
        self.tag.setCurrentIndex(max(0, self.tag.findData(chosen)))
        tag = self.tag.currentData()
        found = self.catalog.assets(text=self.search.text(), method=self.method.currentData(),
                                    availability=self.state.currentData(), tags=[tag] if tag else [],
                                    **self.show_box.currentData())
        if self._only:
            found = [a for a in self.catalog.assets() if a["asset_id"] in self._only]
        self.back.setVisible(bool(self._only))
        counts = self.catalog.counts()
        results = sum(counts.get(k, 0) for k in (ARTWORK, STENCIL, SVG))
        self.count.setText(f"Showing {len(found)}.\nIn this project: {counts.get(PHOTO, 0)} photos and "
                           f"{results} result files.")
        self.grid.show_assets(found)

    def show_only(self, asset_ids: list[str]):
        self._only = asset_ids
        self.reload()

    def _show_details(self):
        chosen = self.grid.selected()
        one = chosen[0] if len(chosen) == 1 else None
        photos = [a for a in chosen if a["kind"] == PHOTO]
        references = [a for a in chosen if a["storage_mode"] == REFERENCE]
        self.buttons["related"].setEnabled(one is not None)
        self.buttons["folder"].setEnabled(one is not None and one["availability"] != MISSING)
        self.buttons["send"].setEnabled(any(a["availability"] == OK for a in references))
        self.buttons["locate"].setEnabled(one is not None and one in references and one["availability"] == MISSING)
        self.buttons["forget"].setEnabled(bool(references) and len(references) == len(chosen))
        self.preview.clear()
        if one is None:
            self.details.setPlainText(f"{len(chosen)} selected, {len(photos)} of them photos." if chosen
                                      else "Choose a picture to see where it came from.")
            return
        picture = QPixmap(str(analysis.thumbnail_file(self.folder, one["asset_id"])))
        if not picture.isNull():
            self.preview.setPixmap(picture)
        self.details.setHtml("".join(f"<p><b>{escape(k)}</b><br>{escape(v)}</p>" for k, v in describe(self.catalog, one)))

    # ---- actions -------------------------------------------------------------------

    def show_related(self):
        one = self.grid.selected()[0]
        before, after = self.catalog.related(one["asset_id"])
        related = [a["asset_id"] for a in before + after]
        if not related:
            self.note("Nothing else in this project is linked to it.")
            return
        self.show_only([one["asset_id"], *related])

    def show_folder(self):
        show_in_file_manager(self.catalog.full_path(self.grid.selected()[0]))

    def send(self):
        files = [self.catalog.full_path(a) for a in self.grid.selected()
                 if a["storage_mode"] == REFERENCE and a["availability"] == OK]
        room = free_slots(self.folder)
        if len(files) > room:
            self.warn("Too many photos", f"Art Studio holds up to 100 photos per project. There's room for {room} more, "
                      f"and you chose {len(files)}.")
            return
        if not self.confirm("Send to Art Studio", f"Copy {len(files)} photo{'s' if len(files) > 1 else ''} into this "
                            f"project for Art Studio? The originals stay as they are. Art Studio has room for {room} more."):
            return

        def done(sent):
            if sent:
                text = f"Copied {sent.added} into Art Studio."
                if sent.already:
                    text += f" {sent.already} already there."
                self.note(text)
                if sent.problems:
                    self.warn("Some photos weren't copied", "\n".join(sent.problems[:15]))
            self.refresh()

        self.run_task("Copying to Art Studio", lambda task: send_to_art_studio(self.folder, files, task.progress), done)

    def locate(self):
        asset = self.grid.selected()[0]
        file, _ = QFileDialog.getOpenFileName(self, f"Where is {asset['name']} now?", "", "Photos (*.jpg *.jpeg *.png *.webp)")
        if file:
            self.relocate(asset, file)

    def relocate(self, asset: dict, file: str):
        def work(task):
            task.catalog.relocate(asset["asset_id"], file)
            old, new = os.path.dirname(asset["path"]), os.path.dirname(os.path.abspath(file))
            return 1 + task.catalog.relocate_folder(old, new)

        self.run_task("Locating photos", work, lambda n: (self.note(f"Found {n} photo(s) there.") if n else None,
                                                          self.reload()))

    def forget(self):
        ids = self.grid.selected_ids()
        if self.confirm("Remove from library", f"Remove {len(ids)} photo(s) from this library? Their tags, captions and "
                        "dataset choices in this project go too. The photo files themselves aren't touched."):
            self.catalog.forget(ids)
            self.reload()

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            self.grid.finish()
