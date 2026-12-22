"""The first three steps share one photo grid, so a selection carries over from step to step."""

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSplitter,
                               QStackedWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from shared import analysis
from shared.catalog import EXCLUDE, HOLDOUT, OK, PHOTO, TRAIN, CatalogError
from shared.grid import AssetGrid
from shared.workspace import when

from . import datasets

ALL, NO_TAGS, TO_APPROVE, APPROVED, NOT_IN = "all", "no_tags", "to_approve", "approved", "not_in"
SHOW = (("All photos", ALL), ("Without tags", NO_TAGS), ("Caption not approved", TO_APPROVE),
        ("Caption approved", APPROVED), ("In Train", TRAIN), ("In Holdout", HOLDOUT), ("Excluded", EXCLUDE),
        ("Not in this dataset", NOT_IN))
STATE_NAMES = {TRAIN: "Train", HOLDOUT: "Holdout", EXCLUDE: "Excluded"}


def button(text, handler, tip="") -> QPushButton:
    made = QPushButton(text, toolTip=tip)
    made.clicked.connect(lambda _c=False: handler())
    return made


def hint(text) -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setEnabled(False)
    return label


class CuratePage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.catalog = window, window.catalog
        self._states: dict[str, str] = {}
        self._tag_counts: dict[str, int] = {}
        self._groups: dict[str, str] = {}      # photo -> why it's shown, while reviewing look-alikes and blur
        self._editing: str | None = None       # the photo whose text is in the editor
        self._filling = False
        self._timer = QTimer(self, interval=250, singleShot=True)
        self._timer.timeout.connect(self.reload)

        self.search = QLineEdit(placeholderText="Name, tag, caption or note", clearButtonEnabled=True)
        self.search.textChanged.connect(lambda _t: self._timer.start())
        self.show_box = QComboBox()
        for text, value in SHOW:
            self.show_box.addItem(text, value)
        self.show_box.activated.connect(lambda _i: self.reload())
        self.count = QLabel()
        self.back = button("Show All Again", self.end_review)
        self.grid = AssetGrid(window.folder, self._badge)
        self.grid.selection_changed.connect(self._selected)

        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        line.addWidget(self.search, 1)
        line.addWidget(self.show_box)
        line.addWidget(button("Select All", self.grid.selectAll))
        line.addWidget(self.back)
        line.addWidget(self.count)
        layout.addLayout(line)
        layout.addWidget(self.grid, 1)

        self.panels = QStackedWidget()
        for panel in (self._photo_panel(), self._tag_panel(), self._dataset_panel()):
            self.panels.addWidget(panel)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.panels)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 420])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(split)

    # ---- panels --------------------------------------------------------------------

    def _photo_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, minimumHeight=260)
        self.about = QTextBrowser()
        layout.addWidget(self.preview)
        layout.addWidget(self.about, 1)
        layout.addWidget(hint("Photos stay where they are on this PC. Nothing is copied until you make a dataset "
                              "version, and nothing is ever uploaded."))
        return panel

    def _tag_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.chosen = QLabel(wordWrap=True)
        layout.addWidget(self.chosen)
        box = QGroupBox("Tags for the selected photos")
        inside = QVBoxLayout(box)
        self.tree = QTreeWidget(headerHidden=True)
        self.tree.setAccessibleName("Tags")
        self.tree.itemChanged.connect(self._tag_clicked)
        inside.addWidget(self.tree)
        inside.addWidget(button("Add My Own Tag", self.new_tag_dialog))
        layout.addWidget(box, 1)

        box = QGroupBox("Training caption")
        inside = QVBoxLayout(box)
        self.caption = QPlainTextEdit(maximumHeight=90, placeholderText="What's in the picture, separated by commas")
        self.caption.setTabChangesFocus(True)
        inside.addWidget(self.caption)
        self.caption_state = QLabel(wordWrap=True)
        inside.addWidget(self.caption_state)
        self.written = QLabel(wordWrap=True, enabled=False)
        inside.addWidget(self.written)
        line = QHBoxLayout()
        self.draft_button = button("Draft From Tags", self.draft, "Write draft captions from the tags. "
                                   "Captions you already approved are left alone.")
        self.approve_button = button("Approve", self.approve, "Only approved captions are used for training")
        line.addWidget(self.draft_button)
        line.addWidget(self.approve_button)
        inside.addLayout(line)
        layout.addWidget(box)

        box = QGroupBox("Private note (never used for training)")
        inside = QVBoxLayout(box)
        self.note = QPlainTextEdit(maximumHeight=70)
        self.note.setTabChangesFocus(True)
        inside.addWidget(self.note)
        layout.addWidget(box)
        return panel

    def _dataset_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        box = QGroupBox("Use the selected photos for")
        grid = QGridLayout(box)
        self.state_buttons = {}
        for index, (state, text, tip) in enumerate((
                (TRAIN, "Train", "Learn from these"),
                (HOLDOUT, "Holdout", "Keep aside, to check results against photos it never saw"),
                (EXCLUDE, "Exclude", "Decided against, and remembered"),
                ("", "Take Out", "Not in this dataset"))):
            self.state_buttons[state] = made = button(text, lambda s=state: self.set_state(s), tip)
            grid.addWidget(made, index // 2, index % 2)
        layout.addWidget(box)

        box = QGroupBox("Dataset settings")
        form = QFormLayout(box)
        self.trigger = QLineEdit(placeholderText="Such as faer1_subject")
        self.template = QLineEdit(placeholderText=datasets.TEMPLATE)
        self.trigger.editingFinished.connect(self.save_settings)
        self.template.editingFinished.connect(self.save_settings)
        form.addRow("Trigger word", self.trigger)
        form.addRow("Caption pattern", self.template)
        form.addRow(hint("The trigger word is a made-up word that calls up the subject later. "
                         "It's better not to use a real name."))
        layout.addWidget(box)

        box = QGroupBox("Check and save")
        inside = QVBoxLayout(box)
        self.review_button = button("Show Similar and Blurry Photos", self.review)
        inside.addWidget(self.review_button)
        self.findings = QTextBrowser()
        inside.addWidget(self.findings, 1)
        self.make_button = button("Make Dataset Version", self.make_version,
                                  "Copy the pictures and captions into a new numbered folder")
        inside.addWidget(self.make_button)
        layout.addWidget(box, 2)

        box = QGroupBox("Versions")
        inside = QVBoxLayout(box)
        self.version_list = QListWidget()
        self.version_list.itemDoubleClicked.connect(lambda _i: self.show_version_folder())
        inside.addWidget(self.version_list)
        self.folder_button = button("Show in Folder", self.show_version_folder)
        inside.addWidget(self.folder_button)
        layout.addWidget(box, 1)
        return panel

    # ---- what's on screen ----------------------------------------------------------

    def show_step(self, step: int):
        self.panels.setCurrentIndex(step)
        self._selected()
        if step == 2:
            self._show_check()

    def _badge(self, asset) -> str:
        asset_id = asset["asset_id"]
        if asset_id in self._groups:
            return self._groups[asset_id] + (f", {STATE_NAMES[self._states[asset_id]]}" if asset_id in self._states else "")
        parts = [STATE_NAMES[self._states[asset_id]]] if asset_id in self._states else []
        if self._tag_counts.get(asset_id):
            parts.append(f"{self._tag_counts[asset_id]} tags")
        if asset["caption_reviewed"]:
            parts.append("approved")
        return ", ".join(parts)

    def reload(self):
        self.leave_editor()
        dataset = self.window_.dataset_id
        self._states = datasets.states(self.catalog, dataset)
        self._tag_counts = dict(self.catalog.db.execute(
            "SELECT asset_id, COUNT(*) FROM asset_tags GROUP BY asset_id").fetchall())
        photos = self.catalog.assets(kinds=(PHOTO,), text=self.search.text())
        total, show = len(photos), self.show_box.currentData()
        keep = {ALL: lambda p: True, NO_TAGS: lambda p: not self._tag_counts.get(p["asset_id"]),
                TO_APPROVE: lambda p: not p["caption_reviewed"], APPROVED: lambda p: p["caption_reviewed"],
                NOT_IN: lambda p: p["asset_id"] not in self._states,
                }.get(show, lambda p: self._states.get(p["asset_id"]) == show)
        photos = [p for p in photos if keep(p)]
        if self._groups:
            order = {asset_id: i for i, asset_id in enumerate(self._groups)}
            photos = sorted((p for p in self.catalog.assets(kinds=(PHOTO,)) if p["asset_id"] in order),
                            key=lambda p: order[p["asset_id"]])
        self.back.setVisible(bool(self._groups))
        self.search.setEnabled(not self._groups)
        self.show_box.setEnabled(not self._groups)
        self.count.setText(f"{len(photos)} of {total}")
        self.grid.show_assets(photos)
        self._fill_settings()
        if self.panels.currentIndex() == 2:
            self._show_check()

    def _selected(self):
        self.leave_editor()
        chosen = self.grid.selected()
        step = self.panels.currentIndex()
        if step == 0:
            self._show_about(chosen)
        elif step == 1:
            self._show_tags([a["asset_id"] for a in chosen])
            self._show_text(chosen)
        for state in self.state_buttons.values():
            state.setEnabled(bool(chosen) and bool(self.window_.dataset_id))

    def _show_about(self, chosen):
        self.preview.clear()
        if len(chosen) != 1:
            self.about.setPlainText(f"{len(chosen)} selected." if chosen else
                                    "Add photos or a folder, then choose the ones worth training on.")
            return
        one = chosen[0]
        self.preview.setPixmap(QPixmap(str(analysis.thumbnail_file(self.window_.folder, one["asset_id"]))))
        lines = [one["name"], f"{one['width'] or '?'} × {one['height'] or '?'} pixels", str(self.catalog.full_path(one))]
        if one["sharpness"] is not None and one["sharpness"] < datasets.BLURRY:
            lines.append("This photo may be blurry.")
        if one["width"] and one["width"] * one["height"] < datasets.SMALL:
            lines.append("This photo is small for SDXL.")
        if one["availability"] != OK:
            lines.append("The file can't be found or read.")
        self.about.setPlainText("\n\n".join(lines))

    # ---- tags ----------------------------------------------------------------------

    def _show_tags(self, asset_ids):
        self._filling = True
        have = self.catalog.tags_of(asset_ids)
        closed = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())
                  if not self.tree.topLevelItem(i).isExpanded()}
        place = self.tree.verticalScrollBar().value()
        self.tree.clear()
        groups = {}
        for tag in self.catalog.tags():
            if tag["category"] not in groups:
                groups[tag["category"]] = group = QTreeWidgetItem(self.tree, [tag["category"]])
                group.setFlags(Qt.ItemFlag.ItemIsEnabled)
                group.setExpanded(tag["category"] not in closed)
            item = QTreeWidgetItem(groups[tag["category"]], [tag["label"]])
            item.setData(0, Qt.ItemDataRole.UserRole, tag["tag_id"])
            count = sum(tag["tag_id"] in tags for tags in have.values())
            item.setCheckState(0, Qt.CheckState.Unchecked if not count else
                               Qt.CheckState.Checked if count == len(asset_ids) else Qt.CheckState.PartiallyChecked)
            if 0 < count < len(asset_ids):
                item.setText(0, f"{tag['label']} ({count} of {len(asset_ids)})")
        self.tree.setEnabled(bool(asset_ids))
        self.tree.verticalScrollBar().setValue(place)
        self._filling = False

    def _tag_clicked(self, item, _column):
        if not self._filling:
            tag_id, on = item.data(0, Qt.ItemDataRole.UserRole), item.checkState(0) == Qt.CheckState.Checked
            QTimer.singleShot(0, lambda: self.set_tag(tag_id, on))   # the list is rebuilt, so not while it's in use

    def set_tag(self, tag_id: int, on: bool):
        chosen = self.grid.selected_ids()
        changed = self.catalog.set_tag(tag_id, chosen, on)
        if changed:
            label = next(t["label"] for t in self.catalog.tags() if t["tag_id"] == tag_id)
            self.window_.can_undo(f"{'add' if on else 'remove'} “{label}” on {len(changed)} photos",
                                  lambda: self.catalog.set_tag(tag_id, changed, not on))
        self.reload()

    def new_tag_dialog(self):
        groups = list(dict.fromkeys([t["category"] for t in self.catalog.tags()] + ["My tags"]))
        group, ok = QInputDialog.getItem(self, "Add a tag", "Group (choose one, or type a new one):", groups,
                                         len(groups) - 1, True)
        if ok and group.strip():
            label, ok = QInputDialog.getText(self, "Add a tag", f"New tag in {group}:")
            if ok and label.strip():
                self.new_tag(group, label)

    def new_tag(self, group: str, label: str):
        """Adds it, and puts it on the selected photos."""
        try:
            tag_id = self.catalog.tag_id(group, label)
        except CatalogError as exc:
            self.window_.warn("Add a tag", str(exc))
            return
        self.set_tag(tag_id, True)

    # ---- captions and notes --------------------------------------------------------

    def _show_text(self, chosen):
        one = chosen[0] if len(chosen) == 1 else None
        self.caption.setPlainText(one["caption"] if one else "")
        self.note.setPlainText(one["note"] if one else "")
        self._editing = one["asset_id"] if one else None
        self.caption.setEnabled(one is not None)
        self.note.setEnabled(one is not None)
        self.draft_button.setEnabled(bool(chosen))
        self.approve_button.setEnabled(bool(chosen))
        self.approve_button.setText("Approve" if len(chosen) < 2 else f"Approve {len(chosen)} Captions")
        self.chosen.setText(one["name"] if one else f"{len(chosen)} photos selected" if chosen else
                            "Select one or more photos. Ctrl+A selects them all.")
        waiting = sum(not a["caption_reviewed"] for a in chosen)
        dataset = self._dataset()
        self.written.setText("Written as: " + datasets.final_caption(
            one["caption"], dataset["trigger_word"], dataset["caption_template"]) if one and one["caption"] else "")
        self.caption_state.setText("" if not chosen else "Approved for training." if not waiting else
                                   "This is a draft until you approve it." if one else
                                   f"{waiting} of these captions aren't approved.")

    def leave_editor(self):
        """Keep what was typed. A changed caption is a draft again until it's approved."""
        if self._editing is None:
            return
        asset_id, self._editing = self._editing, None
        before = self.catalog.asset(asset_id)
        if before is None:
            return
        caption, note = datasets.tidy(self.caption.toPlainText()), self.note.toPlainText().strip()
        if caption != datasets.tidy(before["caption"]):
            self._write({asset_id: (caption, 0)}, "caption change")
        if note != before["note"]:
            self.catalog.set_text(asset_id, note=note)
            self.window_.can_undo("note change", lambda: self.catalog.set_text(asset_id, note=before["note"]))
            self._refresh_rows([asset_id])

    def _write(self, captions: dict, what: str):
        before = {}
        with self.catalog.change():
            for asset_id, (text, reviewed) in captions.items():
                old = self.catalog.asset(asset_id)
                before[asset_id] = (old["caption"], old["caption_reviewed"])
                self.catalog.set_text(asset_id, caption=text, caption_reviewed=reviewed)

        def back():
            with self.catalog.change():
                for asset_id, (text, reviewed) in before.items():
                    self.catalog.set_text(asset_id, caption=text, caption_reviewed=reviewed)

        self.window_.can_undo(what, back)
        self._refresh_rows(captions)

    def _refresh_rows(self, asset_ids):
        """The grid holds copies of the rows."""
        model = self.grid.assets
        for asset_id in asset_ids:
            if asset_id in model.position:
                model.assets[model.position[asset_id]].update(self.catalog.asset(asset_id))
        model.refresh_badges()

    def draft(self):
        self.leave_editor()
        ids = [a["asset_id"] for a in self.grid.selected() if not a["caption_reviewed"]]
        if not ids:
            self.window_.note("These captions are approved already, so they were left alone. Edit one to change it.")
        elif (kept := sum(bool(self.catalog.asset(i)["caption"]) for i in ids)) and not self.window_.confirm(
                "Draft from tags", f"{kept} of these photos already have a draft caption. Replace it?"):
            pass
        else:
            drafts = datasets.caption_from_tags(self.catalog, ids)
            self._write({i: (text, 0) for i, text in drafts.items()}, f"draft {len(ids)} captions")
        self._selected()

    def approve(self):
        self.leave_editor()
        captions = {i: self.catalog.asset(i) for i in self.grid.selected_ids()}
        empty = [a["name"] for a in captions.values() if not a["caption"].strip()]
        ready = {i: (a["caption"], 1) for i, a in captions.items() if a["caption"].strip() and not a["caption_reviewed"]}
        if ready:
            self._write(ready, f"approve {len(ready)} captions")
        if empty:
            self.window_.note(f"{len(empty)} photos have no caption yet. Tag them and choose Draft From Tags, or type one.")
        self._selected()

    # ---- the dataset ---------------------------------------------------------------

    def _dataset(self) -> dict:
        if self.window_.dataset_id:
            return datasets.get(self.catalog, self.window_.dataset_id)
        return {"trigger_word": "", "caption_template": datasets.TEMPLATE}

    def _fill_settings(self):
        dataset, exists = self._dataset(), bool(self.window_.dataset_id)
        for box, value in ((self.trigger, dataset["trigger_word"]), (self.template, dataset["caption_template"])):
            if not box.hasFocus():
                box.setText(value)
            box.setEnabled(exists)
        self.review_button.setEnabled(exists)

    def save_settings(self):
        dataset = self._dataset()
        if not self.window_.dataset_id or (self.trigger.text(), self.template.text()) == (
                dataset["trigger_word"], dataset["caption_template"]):
            return
        try:
            datasets.update(self.catalog, self.window_.dataset_id, self.trigger.text(), self.template.text())
        except CatalogError as exc:
            self.trigger.setText(dataset["trigger_word"])
            self.window_.warn("Trigger word", str(exc))
        self._show_check()

    def set_state(self, state: str):
        dataset, chosen = self.window_.dataset_id, self.grid.selected_ids()
        before = datasets.set_state(self.catalog, dataset, chosen, state)

        def back():
            for old in set(before.values()):
                datasets.set_state(self.catalog, dataset, [i for i, s in before.items() if s == old], old)

        self.window_.can_undo(f"{STATE_NAMES.get(state, 'take out')} for {len(chosen)} photos", back)
        self.reload()

    def review(self):
        photos = [p for p in datasets.members(self.catalog, self.window_.dataset_id) if p["state"] != EXCLUDE]
        self._groups = {}
        for number, group in enumerate(analysis.similar_groups(photos), 1):
            self._groups |= dict.fromkeys(group, f"Similar {number}")
        for photo in photos:
            if photo["sharpness"] is not None and photo["sharpness"] < datasets.BLURRY:
                self._groups.setdefault(photo["asset_id"], "May be blurry")
        if not self._groups:
            self.window_.note("No similar or blurry photos were found in this dataset.")
        self.reload()

    def end_review(self):
        self._groups = {}
        self.reload()

    def _show_check(self):
        self.version_list.clear()
        self.make_button.setEnabled(False)
        self.folder_button.setEnabled(False)
        if not self.window_.dataset_id:
            self.findings.setPlainText("Choose New Dataset at the top to start one.")
            return
        found = datasets.check(self.catalog, self.window_.dataset_id)
        states = list(datasets.states(self.catalog, self.window_.dataset_id).values())
        lines = [f"Train: {states.count(TRAIN)}   Holdout: {states.count(HOLDOUT)}   Excluded: {states.count(EXCLUDE)}"]
        lines += [f"To fix first: {p}" for p in found.problems] + [f"Worth a look: {w}" for w in found.warnings]
        if not found.problems:
            lines.append("Ready to make a version.")
        self.findings.setPlainText("\n\n".join(lines))
        self.make_button.setEnabled(not found.problems)
        for version in datasets.versions(self.catalog, self.window_.dataset_id):
            item = QListWidgetItem(f"Version {version['version']}: {version['train']} train, {version['holdout']} "
                                   f"holdout, {when(version['created_at'])}")
            item.setData(Qt.ItemDataRole.UserRole, version["manifest_path"])
            self.version_list.addItem(item)
        if self.version_list.count():
            self.version_list.setCurrentRow(0)
            self.folder_button.setEnabled(True)

    def make_version(self):
        self.leave_editor()
        dataset = self.window_.dataset_id

        def done(manifest):
            if manifest:
                self.window_.note(f"Version {manifest['version']} is ready with {len(manifest['photos'])} pictures.")
            self.window_.reload()

        self.make_button.setEnabled(False)
        self.window_.run_task("Making a dataset version",
                              lambda task: datasets.make_version(task.catalog, dataset, task.progress), done)

    def show_version_folder(self):
        item = self.version_list.currentItem()
        if item:
            folder = (self.window_.folder / item.data(Qt.ItemDataRole.UserRole)).parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
