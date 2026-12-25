"""Change the faces of one photo: reshape one, or replace it with a made-up one, compare the versions, and choose which one
artwork is made from. The original photo is never changed."""

import random
import threading
from dataclasses import asdict

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from ..backends.comfy_client import ComfyCanceled, ComfyError
from ..core import imaging
from ..faces import morph, store, synth
from .controls import Section, _combo, _slider
from .mask_editor import MaskEditor
from .picker import _Runner
from .viewer import ImagePane, ViewState

SHOWN_SIDE = 1600
MOST_AT_ONCE = 4
LOOK_NAMES = {"softer": "Softer", "sharper": "Sharper", "rounder": "Rounder", "longer": "Longer", "custom": "My own mix"}
PARTS = (("face_width", "Face width"), ("jaw", "Jaw"), ("chin", "Chin length"), ("cheeks", "Cheeks"), ("nose_width", "Nose width"),
         ("nose_length", "Nose length"), ("eye_size", "Eye size"), ("eye_distance", "Eye distance"), ("brows", "Eyebrow height"),
         ("mouth_width", "Mouth width"), ("lips", "Lip fullness"))


def pixmap(rgb: np.ndarray) -> QPixmap:
    height, width = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888))


class FacePane(ImagePane):
    """A picture with the outlines of its faces. A click chooses one."""

    clicked = Signal(str)

    def __init__(self, view: ViewState):
        super().__init__(view)
        self.outlines: dict[str, np.ndarray] = {}       # face ID -> points as parts of the picture's width and height
        self.names: dict[str, str] = {}
        self.current = ""
        self._pressed = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.pixmap:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        target = self._target()
        for face_id, outline in self.outlines.items():
            shape = QPolygonF([QPointF(target.x() + x * target.width(), target.y() + y * target.height()) for x, y in outline])
            chosen = face_id == self.current
            for color, wide in ((QColor(0, 0, 0, 160), 4 if chosen else 3), (QColor(255, 200, 60) if chosen else QColor("white"), 2 if chosen else 1)):
                painter.setPen(QPen(color, wide))
                painter.drawPolygon(shape)
            painter.drawText(shape.boundingRect().topLeft() + QPointF(0, -5), self.names[face_id])

    def mousePressEvent(self, event):
        self._pressed = event.position()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.pixmap and self._pressed is not None and (event.position() - self._pressed).manhattanLength() < 6:
            target = self._target()
            spot = ((event.position().x() - target.x()) / target.width(), (event.position().y() - target.y()) / target.height())
            for face_id, outline in self.outlines.items():
                if cv2.pointPolygonTest(outline.astype(np.float32).reshape(-1, 1, 2), spot, False) >= 0:
                    self.clicked.emit(face_id)
                    break
        self._pressed = None


class _Signals(QObject):
    told = Signal(str)
    made = Signal(str)              # the ID of a new version
    done = Signal(str)              # an error, or ""
    previewed = Signal(int, object)


class FaceDialog(QDialog):
    """`mode` is what to begin with: store.MORPH or store.REPLACE."""

    def __init__(self, parent, project, image_id: str, runtime, mode: str = store.MORPH):
        super().__init__(parent)
        self.project, self.image_id, self.runtime = project, image_id, runtime
        self.setWindowTitle(f"Face & Identity: {project.image(image_id)['original_name']}")
        self.resize(1240, 800)
        self.faces = store.Faces(project, image_id)
        self.photo = imaging.load_rgb(project.source_path(image_id), store.SIDE)
        self.small = self._shrunk(self.photo)
        self._cancel = threading.Event()
        self._busy = False
        self._number = 0
        self._signals = _Signals(self)
        self._signals.told.connect(self._say)
        self._signals.made.connect(self._made)
        self._signals.done.connect(self._finished)
        self._signals.previewed.connect(self._previewed)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._timer = QTimer(self, interval=120, singleShot=True)
        self._timer.timeout.connect(self._preview)

        self.view = ViewState()
        self.before, self.after = FacePane(self.view), FacePane(self.view)
        self.before.clicked.connect(self.choose_face)
        self.before_title = QLabel("Original photo. Click a face to work on it.", alignment=Qt.AlignmentFlag.AlignCenter)
        self.after_title = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        pictures = QHBoxLayout()
        for title, pane in ((self.before_title, self.before), (self.after_title, self.after)):
            column = QVBoxLayout()
            column.addWidget(title)
            column.addWidget(pane, 1)
            pictures.addLayout(column, 1)
        self.versions = QListWidget()
        self.versions.setAccessibleName("Versions of this photo")
        self.versions.setMaximumHeight(110)
        self.versions.currentItemChanged.connect(lambda *_: self._version_chosen())
        self.keep_person = QPushButton("Keep This Person…", autoDefault=False)
        self.keep_person.setToolTip("Gives the made-up person a name, so other photos can show the same face.")
        self.keep_person.clicked.connect(self.save_person)
        self.delete_button = QPushButton("Delete Version…", autoDefault=False)
        self.delete_button.clicked.connect(self.delete_version)
        self.delete_all_button = QPushButton("Delete All Face Data…", autoDefault=False)
        self.delete_all_button.setToolTip("Removes this photo's face outlines, face masks and changed versions.")
        self.delete_all_button.clicked.connect(self.delete_everything)
        row = QHBoxLayout()
        row.addWidget(QLabel("Versions"), 1)
        for button in (self.keep_person, self.delete_button, self.delete_all_button):
            row.addWidget(button)
        left = QVBoxLayout()
        left.addLayout(pictures, 1)
        left.addLayout(row)
        left.addWidget(self.versions)

        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 9, 0)
        self._build_faces(column)
        self.mode = _combo({store.MORPH: "Creative Morph: reshape the face", store.REPLACE: "Synthetic Replacement: a made-up face"})
        self.mode.setAccessibleName("What to do with the face")
        self.mode.setCurrentIndex(self.mode.findData(mode))
        self.mode.currentIndexChanged.connect(lambda _i: self._refresh())
        column.addWidget(self.mode)
        self.on_top = _combo({})
        self.on_top.setToolTip("Begin with a version to change another face in the same photo as well.")
        form = QFormLayout()
        form.addRow("Begin with", self.on_top)
        self.on_top.currentIndexChanged.connect(lambda _i: self._edited())
        column.addLayout(form)
        self._build_morph(column)
        self._build_replace(column)
        self.bar = QProgressBar(minimum=0, maximum=0, textVisible=False, visible=False)
        self.bar.setMaximumHeight(8)
        self.stop = QPushButton("Stop", autoDefault=False, visible=False)
        self.stop.clicked.connect(self._cancel.set)
        self.note = QLabel(wordWrap=True)
        for widget in (self.bar, self.stop, self.note):
            column.addWidget(widget)
        column.addStretch(1)
        scroll = QScrollArea(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(side)
        scroll.setFixedWidth(370)
        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addWidget(scroll)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.use_button = box.addButton("Use for Artwork", QDialogButtonBox.ButtonRole.AcceptRole)
        box.accepted.connect(self.use)
        box.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(QLabel("A different-looking face doesn't make a person anonymous: hair, body, clothes and place can still give "
                             "them away.", wordWrap=True), 1)
        row.addWidget(box)
        layout.addLayout(row)

        self.face_id = ""
        if not self.faces.looked:
            self._look()
        chosen = project.image(image_id).get("reference_id")
        self._fill_versions(chosen)
        self._fill_people()
        self._show_faces()
        self._refresh()

    # ---- construction ------------------------------------------------------------------

    def _build_faces(self, column):
        box = QGroupBox("Face")
        inner = QVBoxLayout(box)
        self.face = QComboBox()
        self.face.setAccessibleName("Face to work on")
        self.face.activated.connect(lambda _i: self.choose_face(self.face.currentData()))
        self.face_note = QLabel(wordWrap=True)
        inner.addWidget(self.face)
        inner.addWidget(self.face_note)
        self.look_button = QPushButton("Look Again", autoDefault=False)
        self.look_button.clicked.connect(self.look_again)
        self.mark_button = QPushButton("Mark by Hand…", autoDefault=False)
        self.mark_button.setToolTip("For a face that wasn't found: paint over it.")
        self.mark_button.clicked.connect(self.mark)
        self.mask_button = QPushButton("See and Edit Its Mask…", autoDefault=False)
        self.mask_button.clicked.connect(self.edit_mask)
        row = QHBoxLayout()
        row.addWidget(self.look_button)
        row.addWidget(self.mark_button)
        inner.addLayout(row)
        inner.addWidget(self.mask_button)
        column.addWidget(box)

    def _build_morph(self, column):
        self.morph_box = QWidget()
        inner = QVBoxLayout(self.morph_box)
        inner.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.look = _combo(LOOK_NAMES)
        self.look.activated.connect(lambda _i: self._look_chosen())
        self.chance = QPushButton("Surprise Me", autoDefault=False)
        self.chance.setToolTip("A new mix of small changes each time.")
        self.chance.clicked.connect(self._chance)
        strength_row, self.strength = _slider(0, 100, 60)
        self.strength.setAccessibleName("Morph strength")
        form.addRow("Look", self.look)
        form.addRow("Strength", strength_row)
        inner.addLayout(form)
        inner.addWidget(self.chance)
        fine = Section("Fine-tune")
        self.parts = {}
        for name, label in PARTS:
            row, slider = _slider(-100, 100, 0)
            slider.setAccessibleName(label)
            slider.valueChanged.connect(lambda _v: self._edited(custom=True))
            fine.form.addRow(label, row)
            self.parts[name] = slider
        inner.addWidget(fine)
        self.keep_button = QPushButton("Keep This Version", autoDefault=False)
        self.keep_button.clicked.connect(self.keep_morph)
        inner.addWidget(self.keep_button)
        inner.addWidget(QLabel("This changes the shape of the face. The person may still be recognizable.", wordWrap=True))
        self.strength.valueChanged.connect(lambda _v: self._edited())
        column.addWidget(self.morph_box)

    def _build_replace(self, column):
        self.replace_box = QWidget()
        inner = QVBoxLayout(self.replace_box)
        inner.setContentsMargins(0, 0, 0, 0)
        form = self.replace_form = QFormLayout()
        self.person = _combo({"": "Somebody new"})
        self.person.setToolTip("Somebody new each time, or a made-up person you kept earlier.")
        self.person.currentIndexChanged.connect(lambda _i: self._refresh())
        self.who = QLineEdit(maxLength=300)
        self.who.setPlaceholderText("a woman of about fifty with freckles")
        self.who.setToolTip("Optional. Without it, a person of about the same age is made up.\nThe more you ask for that differs, such as age or nose, the less the new face resembles the old one.")
        self.count = QSpinBox(minimum=1, maximum=MOST_AT_ONCE, value=2)
        self.side = _combo({1024: "1024 px, finest", 768: "768 px, faster"})
        form.addRow("Person", self.person)
        form.addRow("Who", self.who)
        form.addRow("How many tries", self.count)
        form.addRow("Drawn at", self.side)
        inner.addLayout(form)
        self.make_button = QPushButton("Make New Faces", autoDefault=False)
        self.make_button.clicked.connect(self.make)
        inner.addWidget(self.make_button)
        inner.addWidget(QLabel("The pose, expression, hair and light are kept as well as possible. Everything outside the face stays "
                               "exactly the same.", wordWrap=True))
        column.addWidget(self.replace_box)

    # ---- faces -------------------------------------------------------------------------

    @staticmethod
    def _shrunk(rgb: np.ndarray) -> np.ndarray:
        scale = SHOWN_SIDE / max(rgb.shape[:2])
        return rgb if scale >= 1 else cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    def _look(self):
        self.faces.look(self.photo)

    def look_again(self):
        self._look()
        self.face_id = ""
        self._show_faces()

    def _show_faces(self):
        height, width = self.small.shape[:2]
        self.face.clear()
        outlines, names = {}, {}
        for number, face in enumerate(self.faces.known, 1):
            mask = self.faces.mask(face, (height, width))
            parts, _ = cv2.findContours((mask > 127).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not parts:
                continue
            outlines[face.id] = max(parts, key=cv2.contourArea).reshape(-1, 2) / [width, height]
            names[face.id] = f"Face {number}"
            self.face.addItem(names[face.id], face.id)
        self.before.outlines, self.before.names = outlines, names
        self.before.show_image(pixmap(self.small))
        ids = list(outlines)
        self.choose_face(self.face_id if self.face_id in ids else ids[0] if ids else "")

    def choose_face(self, face_id: str):
        self.face_id = self.before.current = face_id
        self.face.setCurrentIndex(self.face.findData(face_id))
        self.before.update()
        if face_id:
            outline = self.before.outlines[face_id]
            size = float(np.ptp(outline, axis=0).max())
            self.view.set(1.0 if size > 0.1 else min(6.0, 0.25 / size), QPointF(*outline.mean(0)))   # tiny faces are zoomed in on
        self._refresh()
        self._edited()

    def _known(self) -> store.Known | None:
        return self.faces.get(self.face_id) if self.face_id else None

    def _edit(self, mask: np.ndarray):
        editor = MaskEditor(self, "face", self.small, mask, lambda _kind: np.zeros(self.small.shape[:2], np.uint8), {"empty": "Empty"}, "empty",
                            "Paint over the face, from the hairline to the chin.")
        return editor.canvas.mask if self.run_dialog(editor) else None

    def run_dialog(self, dialog) -> bool:
        return bool(dialog.exec())

    def edit_mask(self):
        face = self._known()
        mask = face and self._edit(self.faces.mask(face, self.small.shape[:2]))
        if mask is not None and face:
            self._try(lambda: self.faces.correct(face, mask))
            self._show_faces()

    def mark(self):
        mask = self._edit(np.zeros(self.small.shape[:2], np.uint8))
        if mask is not None:
            face = self._try(lambda: self.faces.mark(self.small, mask))
            if face:
                self.face_id = face.id
                self._show_faces()

    def _try(self, action):
        try:
            return action()
        except (ValueError, OSError, RuntimeError) as exc:       # ProjectError and ComfyError are shown the same way
            self._say(str(exc))
        except (store.ProjectError, ComfyError) as exc:
            self._say(str(exc))

    # ---- what is shown and possible -------------------------------------------------------

    def _refresh(self):
        face = self._known()
        morphing = self.mode.currentData() == store.MORPH
        self.morph_box.setVisible(morphing)
        self.replace_box.setVisible(not morphing)
        new = not self.person.currentData()
        self.replace_form.setRowVisible(self.who, new)
        if face is None:
            text = "No face was found. Look again, or mark one by hand."
        else:
            text = " ".join(face.problems)
            if morphing and face.points is None:
                text = "No points were found on this face, so it can't be reshaped. A made-up face is possible."
        self.face_note.setText(text)
        self.face_note.setVisible(bool(text))
        self.face.setVisible(self.face.count() > 1)
        self.mask_button.setEnabled(face is not None and not self._busy)
        for widget in (self.look_button, self.mark_button, self.mode, self.on_top, self.versions, self.face, self.before):
            widget.setEnabled(not self._busy)
        ready = face is not None and not self._busy
        self.keep_button.setEnabled(ready and face.points is not None)
        self.make_button.setEnabled(ready)
        self.make_button.setText("Make New Faces" if self.count.value() > 1 else "Make a New Face")
        self.bar.setVisible(self._busy)
        self.stop.setVisible(self._busy)
        ref = self._version()
        self.delete_button.setEnabled(ref is not None and not self._busy)
        self.delete_all_button.setEnabled(not self._busy)
        self.keep_person.setEnabled(ref is not None and not self._busy and ref.data["changes"][-1]["mode"] == store.REPLACE)
        self.use_button.setEnabled(not self._busy)
        self.use_button.setText(f"Use {ref.name} for Artwork" if ref else "Use the Original for Artwork")

    def _say(self, text: str):
        self.note.setText(text)

    def _version(self) -> store.Reference | None:
        item = self.versions.currentItem()
        return store.reference(self.project, item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _fill_versions(self, wanted: str | None):
        refs = store.references(self.project, self.image_id)
        base = self.on_top.currentData()
        for widget in (self.versions, self.on_top):
            widget.blockSignals(True)
            widget.clear()
        for name, ref_id in [("Original photo", None)] + [(r.name, r.id) for r in refs]:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, ref_id)
            self.versions.addItem(item)
            self.on_top.addItem(name, ref_id)
        ids = [None] + [r.id for r in refs]
        self.versions.setCurrentRow(ids.index(wanted) if wanted in ids else 0)
        self.on_top.setCurrentIndex(ids.index(base) if base in ids else 0)
        for widget in (self.versions, self.on_top):
            widget.blockSignals(False)
        self._version_chosen()

    def _version_chosen(self):
        self._number += 1           # a preview on its way is no longer wanted
        ref = self._version()
        rgb = imaging.load_rgb(ref.file, SHOWN_SIDE) if ref else self.small
        self.after.show_image(pixmap(rgb))
        self.after_title.setText(f"{ref.name} (kept)" if ref else "Original photo, nothing changed yet")
        self._refresh()

    # ---- reshaping ---------------------------------------------------------------------

    def shape(self) -> morph.Shape:
        return morph.Shape(**{name: slider.value() for name, slider in self.parts.items()})

    def _set_shape(self, shape: morph.Shape):
        for name, value in asdict(shape).items():
            self.parts[name].blockSignals(True)
            self.parts[name].setValue(value)
            self.parts[name].blockSignals(False)
        self._edited()

    def _look_chosen(self):
        look = self.look.currentData()
        if look in morph.LOOKS:
            self._set_shape(morph.LOOKS[look])

    def _chance(self):
        self.look.setCurrentIndex(self.look.findData("custom"))
        self._set_shape(morph.varied(random.randrange(morph.RANDOM_SEEDS)))

    def _edited(self, custom: bool = False):
        if custom:
            now = self.shape()
            self.look.setCurrentIndex(self.look.findData(next((k for k, v in morph.LOOKS.items() if v == now), "custom")))
        face = self._known()
        if self.mode.currentData() == store.MORPH and not self._busy and face and face.points is not None \
                and any(asdict(self.shape()).values()):
            self._timer.start()

    def _preview(self):
        self._number += 1
        number, shape, strength = self._number, self.shape(), self.strength.value() / 100
        face, base = self._known().at(self.small.shape), self.on_top.currentData()

        def work():
            if number != self._number:
                return
            ref = store.reference(self.project, base)
            rgb = imaging.load_rgb(ref.file, SHOWN_SIDE) if ref else self.small
            self._signals.previewed.emit(number, morph.reshape(rgb, face, shape, strength))

        self.pool.start(_Runner(work))

    def _previewed(self, number: int, rgb):
        if number == self._number:
            self.after.show_image(pixmap(rgb))
            self.after_title.setText("Preview, not kept yet")

    def keep_morph(self):
        face, shape = self._known(), self.shape()
        if not any(asdict(shape).values()) or not self.strength.value():
            self._say("Nothing is changed yet. Choose a look, or press Surprise Me.")
            return

        def action():
            on = store.reference(self.project, self.on_top.currentData())
            rgb = store.base(self.project, self.image_id, on)
            new = morph.reshape(rgb, face.at(rgb.shape), shape, self.strength.value() / 100)
            change = {"mode": store.MORPH, "face_id": face.id, "mask_id": face.mask_id,
                      "parameters": {**asdict(shape), "strength": self.strength.value(), "look": self.look.currentData()}}
            return store.keep(self.project, self.image_id, new, change, on, {"name": "opencv", "version": cv2.__version__})

        if ref := self._try(action):
            self._say(f"Kept as {ref.name}.")
            self._fill_versions(ref.id)

    # ---- made-up faces -----------------------------------------------------------------

    def _fill_people(self, wanted: str = ""):
        self.person.blockSignals(True)
        self.person.clear()
        for name, key in [("Somebody new", "")] + [(i.name, i.id) for i in store.identities(self.project)]:
            self.person.addItem(name, key)
        self.person.setCurrentIndex(max(0, self.person.findData(wanted)))
        self.person.blockSignals(False)

    def make(self):
        face, person, base = self._known(), self.person.currentData(), self.on_top.currentData()
        count, who, side = self.count.value(), "" if person else self.who.text(), self.side.currentData()
        self._cancel.clear()
        self._busy = True
        self._say("Starting…")
        self._refresh()

        def work():
            error = ""
            try:
                on = store.reference(self.project, base)
                rgb = store.base(self.project, self.image_id, on)
                mask = self.faces.mask(face, rgb.shape[:2])
                identity = store.identity(self.project, person) if person else None
                portrait = imaging.load_rgb(identity.portrait) if identity else None
                with synth.Maker(self.runtime, self._cancel.is_set) as maker:
                    for number in range(1, count + 1):
                        self._signals.told.emit(f"Making face {number} of {count}…")
                        params = synth.SynthParams(random.randrange(synth.MAX_SEED), who, side)
                        made = maker.replace(rgb, mask, face.at(rgb.shape), params, portrait)
                        change = {"mode": store.REPLACE, "face_id": face.id, "mask_id": face.mask_id, "seed": params.seed,
                                  "parameters": asdict(params), "prompt": made.prompt, "problems": made.problems,
                                  "identity": identity.record() if identity else None}
                        ref = store.keep(self.project, self.image_id, made.photo, change, on, maker.backend())
                        imaging.save(ref.folder / "portrait.png", made.portrait)
                        self._signals.made.emit(ref.id)
                        if made.problems:
                            error = made.problems[0]
            except ComfyCanceled:
                error = "Stopped. Faces that were finished are kept."
            except (ComfyError, store.ProjectError, ValueError, OSError) as exc:
                error = str(exc)
            self._signals.done.emit(error)

        self.pool.start(_Runner(work))

    def _made(self, reference_id: str):
        self._fill_versions(reference_id)

    def _finished(self, error: str):
        self._busy = False
        self._say(error or "Done. Choose the version you like best.")
        self._refresh()

    def save_person(self):
        ref = self._version()
        name, ok = self.ask_name()
        if not ok or not ref:
            return

        def action():
            change = ref.data["changes"][-1]
            return store.keep_identity(self.project, name, imaging.load_rgb(ref.folder / "portrait.png"), made_in=ref.id,
                                       backend=ref.data["backend"], seed=change["seed"], who=change["parameters"]["who"],
                                       prompt=change["prompt"])

        if person := self._try(action):
            self._fill_people(person.id)
            self._refresh()
            self._say(f"{person.name} is kept. Choose this person for other photos under Person.")

    def ask_name(self) -> tuple[str, bool]:
        return QInputDialog.getText(self, "Keep this person", "Name of the made-up person:")

    # ---- finishing ---------------------------------------------------------------------

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def delete_version(self):
        ref = self._version()
        used = len(store.used_by(self.project, ref.id))
        text = f"{ref.name} will be deleted for good."
        if used:
            text += (f"\n\n{used} result{'s were' if used > 1 else ' was'} made from it. The artwork stays, but it can't be made "
                     "again with the same face.")
        if self.confirm("Delete this version?", text):
            self._try(lambda: store.delete(self.project, ref))
            self._fill_versions(None)

    def delete_everything(self):
        if self.confirm("Delete all face data?", "The face outlines, face masks and all changed versions of this photo will be deleted "
                        "for good. The original photo, finished artwork and made-up people you kept stay."):
            self._try(lambda: store.delete_all(self.project, self.image_id))
            self.faces = store.Faces(self.project, self.image_id)
            self.face_id = ""
            self._fill_versions(None)
            self._show_faces()

    def use(self):
        ref = self._version()
        self._try(lambda: store.choose(self.project, self.image_id, ref.id if ref else None))
        self.accept()

    def done(self, code: int):
        self._cancel.set()
        self._number += 1
        self.pool.waitForDone(5000)
        super().done(code)

