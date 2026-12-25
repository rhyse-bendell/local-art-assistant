"""Transform panel: style, method, guidance and settings."""

import dataclasses

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
                               QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from shared.lora_registry import FAMILY_NAMES, SDXL

from .. import styles
from ..core import variations
from ..core.jobs import FREE, HIGH, MAX_SEED, default_ai
from ..pipelines import charcoal, painter, pencil, scene, stencil_presets, subject
from ..pipelines.oil import OilParams
from ..pipelines.stencil import (AUTO, CUT_LEVELS, DETAILED, LINE_ART, MANUAL, PERSON, PICKED, SILHOUETTE, WHOLE,
                                StencilParams, upgrade)

BOTH = "both"
LOOKS = {"impressionist": "Impressionist", "monet": "Monet-like, light and airy",
         "vangogh": "Van Gogh-like, long and thick", "soft": "Soft, broad brush", "dabs": "Small color dabs",
         "custom": "Custom"}
PALETTE_NAMES = {"natural": "As in the photo", "golden": "Golden evening", "blue_hour": "Blue hour", "muted": "Muted", "vivid": "Vivid",
                 "autumn": "Autumn", "rose": "Rose dusk", "earth": "Earth tones"}
# (setting, label, tooltip). Every brushstroke slider.
STROKE_SLIDERS = (
    ("stroke_size", "Brush size", "Bigger brushes simplify the picture."),
    ("stroke_length", "Stroke length", "From round dabs to long sweeps."),
    ("detail", "Detail", "How much is repainted with small brushes. Raise it for faces."),
    ("looseness", "Looseness", "How far strokes wander from the shapes they follow."),
    ("color_variation", "Color variation", "How much neighbouring strokes differ in color."),
    ("colored_light", "Colored shadows", "Blue and violet shadows, warm light, no pure black."),
    ("brightness", "Brightness", ""),
    ("vibrance", "Color vibrance", ""),
    ("contrast", "Contrast", ""),
    ("paint_thickness", "Paint thickness", "How strongly raised paint catches the light."),
    ("bristles", "Bristle marks", "Lines left inside each stroke by the brush."),
    ("canvas_texture", "Canvas texture", "How much of the weave shows through."),
)
FILTER_SLIDERS = ("brightness", "vibrance", "contrast")   # also used by the two simple filters
MODES = {SILHOUETTE: "Silhouette", DETAILED: "Detailed stencil", LINE_ART: "Line art"}
SUBJECTS = {PICKED: "What matters, picked with AI", AUTO: "Main subject, quick guess", PERSON: "Person, quick guess",
            MANUAL: "My corrected mask", WHOLE: "Whole image"}
CHARCOAL_LOOKS = {"classic": "Classic charcoal", "quick": "Quick sketch, loose lines", "soft": "Soft and smudged",
                  "dramatic": "Dramatic, deep blacks", "detailed": "Detailed study", "line": "Lines only",
                  "chalk": "Charcoal and white chalk on kraft paper", "night": "White chalk on black paper", "custom": "Custom"}
PAPER_NAMES = {"white": "White", "cream": "Cream", "gray": "Gray", "kraft": "Brown kraft", "black": "Black, with white chalk"}
STICK_NAMES = {"black": "Black", "graphite": "Graphite gray", "sepia": "Sepia brown", "sanguine": "Red chalk"}
SKETCH_LINES, SKETCH_STROKES, SKETCH_TONES, SKETCH_PAPER = "Lines", "Shading and strokes", "Light and dark", "Paper and finish"
# (setting, section, label, tooltip, low, high)
CHARCOAL_SLIDERS = (
    ("detail", SKETCH_LINES, "Detail", "How many small shapes and faint lines are drawn. Raise it for faces.", 0, 100),
    ("outline", SKETCH_LINES, "Outlines", "How strongly the edges of shapes are drawn.", 0, 100),
    ("line_width", SKETCH_LINES, "Line width", "From a sharp point to a blunt stick.", 0, 100),
    ("sketchiness", SKETCH_LINES, "Sketchiness", "Repeats the lines with an unsteady hand.", 0, 100),
    ("shading", SKETCH_STROKES, "Shading", "How dark the shadows get. At 0 only lines are left.", 0, 100),
    ("layers", SKETCH_STROKES, "Layers", "Few: open, quick strokes. Many: rich, even tones.", 0, 100),
    ("stroke_size", SKETCH_STROKES, "Stroke width", "Use the point, or the broad side of the stick.", 0, 100),
    ("stroke_length", SKETCH_STROKES, "Stroke length", "From short dabs to long sweeps.", 0, 100),
    ("hatch_angle", SKETCH_STROKES, "Stroke angle", "In degrees. 0 is level, 90 is upright.", 0, 180),
    ("follow_shapes", SKETCH_STROKES, "Follow shapes", "At 0 all strokes keep the angle. Higher, they wrap around shapes.", 0, 100),
    ("smudging", SKETCH_STROKES, "Smudging", "Rubs the shading soft, as with a finger.", 0, 100),
    ("brightness", SKETCH_TONES, "Brightness", "", -100, 100),
    ("contrast", SKETCH_TONES, "Contrast", "", -100, 100),
    ("highlights", SKETCH_TONES, "Bare paper", "How much of the light parts is left without charcoal.", 0, 100),
    ("chalk", SKETCH_TONES, "White chalk", "Adds white chalk to the lightest parts. Shows best on colored paper.", 0, 100),
    ("paper_grain", SKETCH_PAPER, "Paper grain", "How much the rough paper breaks up the charcoal.", 0, 100),
    ("grain_size", SKETCH_PAPER, "Grain size", "From smooth drawing paper to coarse.", 0, 100),
    ("edge_fade", SKETCH_PAPER, "Unfinished edges", "Lets the drawing run out towards the picture's edges.", 0, 100),
    ("dust", SKETCH_PAPER, "Dust and smears", "Leaves traces of charcoal on the paper.", 0, 100),
)
PENCIL_LOOKS = {"clean": "Clean lines", "minimal": "Minimal, only what matters", "fine": "Fine, more detail", "shaded": "Clean lines, light shading",
                "loose": "Loose sketch", "bold": "Bold dark lines", "blue": "Blue pencil on cream paper", "custom": "Custom"}
PENCIL_NAMES = {"graphite": "Graphite gray", "black": "Black", "blue": "Blue", "sepia": "Sepia brown", "red": "Red"}
WHAT, HOW, TONE = "What is drawn", "Lines and pencil", "Shading, optional"
PENCIL_SLIDERS = (
    ("detail", WHAT, "Detail", "How many lines are drawn. The most important ones come first.", 0, 100),
    ("simplify", WHAT, "Simplify", "Ignores fine texture, such as stubble, leaves and knitwear.", 0, 100),
    ("busy_areas", WHAT, "Busy areas", "How close together lines may be, for example in patterned clothes.", 0, 100),
    ("face_detail", WHAT, "Face detail", "Faces are drawn from close up. At 0 they are treated like everything else.", 0, 100),
    ("smoothness", HOW, "Smooth lines", "From lines that follow every bump to long, calm curves.", 0, 100),
    ("line_width", HOW, "Line width", "From a sharp point to a thick, soft lead.", 0, 100),
    ("line_variation", HOW, "Line variation", "Lines swell and taper, as when drawn by hand.", 0, 100),
    ("pressure", HOW, "Pressure", "How dark the lines are.", 0, 100),
    ("looseness", HOW, "Looseness", "Lines wander, run on a little, and are drawn more than once.", 0, 100),
    ("pencil_grain", HOW, "Pencil grain", "How much the paper shows through the pencil.", 0, 100),
    ("shading", TONE, "Shading", "Light pencil tones in the darker shapes. At 0 only lines are drawn.", 0, 100),
    ("shading_softness", TONE, "Softness", "From separate pencil lines to rubbed smooth.", 0, 100),
    ("hatch_angle", TONE, "Stroke angle", "In degrees. 0 is level, 90 is upright.", 0, 180),
)
IDENTITY_MODES = {"preserve": "Preserve Original", "morph": "Creative Morph", "replace": "Synthetic Replacement"}
OIL_BACKGROUNDS = {scene.KEEP: "Keep it", scene.SOFTEN: "Soften it", scene.REMOVE: "Remove it"}
SAVE_MODES = {"new": "Always create new", "replace": "Replace active result", "ask": "Ask every time"}
SUBJECT_PART, STRUCTURE, LINES, CUTTING = "Subject and mask", "Structure and tone", "Lines", "Cutting"
# (setting, section, label, tooltip, kind and range). A slider has (low, high), a size in mm has (low, high, step).
STENCIL_CONTROLS = (
    ("mask_grow_mm", SUBJECT_PART, "Grow or shrink", "Moves the subject's edge outwards or inwards.", (-10, 10, 0.2)),
    ("mask_smooth_mm", SUBJECT_PART, "Smooth edge", "Rounds off small bumps in the subject's edge.", (0, 10, 0.1)),
    ("crop_padding", SUBJECT_PART, "Space around it", "In percent of the subject's size.", (0, 60)),
    ("background_suppression", SUBJECT_PART, "Fade background", "How far a simplified background fades.", (0, 100)),
    ("edge_sensitivity", STRUCTURE, "Edge sensitivity", "Higher finds fainter edges.", (0, 100)),
    ("interior_detail", STRUCTURE, "Inside detail", "How many shapes and lines inside the subject are drawn.", (0, 100)),
    ("outer_mm", STRUCTURE, "Outline", "Thickness of the line around the subject.", (0, 10, 0.1)),
    ("shadows", STRUCTURE, "Shadows", "How much of the dark areas becomes solid black. In line art, only the right half does.", (0, 100)),
    ("balance", STRUCTURE, "Black and white", "Right makes more black, left more white.", (-50, 50)),
    ("local_contrast", STRUCTURE, "Local contrast", "Brings out shapes in areas of similar brightness.", (0, 100)),
    ("noise_reduction", STRUCTURE, "Noise reduction", "Smooths grain and fine texture first.", (0, 100)),
    ("simplification", STRUCTURE, "Simplify shapes", "Merges small shapes into larger, rounder ones.", (0, 100)),
    ("min_detail_mm", STRUCTURE, "Smallest detail", "Smaller marks are left out.", (0.2, 10, 0.1)),
    ("line_density", LINES, "Number of lines", "Few: only the strongest and longest lines.", (0, 100)),
    ("stroke_mm", LINES, "Line thickness", "Of the lines inside the subject.", (0.2, 10, 0.1)),
    ("line_smooth", LINES, "Smooth lines", "Makes lines flow and evens out wobbles.", (0, 100)),
    ("line_simplify", LINES, "Straighten lines", "Turns curves into fewer, straighter pieces.", (0, 100)),
    ("line_character", LINES, "Line style", "", {"brush": "Brush, tapered", "even": "Even pen", "carved": "Carved"}),
    ("bridge_mm", CUTTING, "Bridge thickness", "Strips that hold loose pieces.", (0.2, 10, 0.1)),
    ("bridge_strategy", CUTTING, "Bridge placement", "", {
        "shortest": "Shortest way", "vertical": "Straight up or down", "double": "Two per piece, sturdier"}),
    ("min_island_mm", CUTTING, "Smallest loose piece", "Loose pieces smaller than this are cut away.", (0, 30, 0.5)),
    ("min_line_mm", CUTTING, "Narrowest opening", "Thinner openings are widened to this.", (0.2, 10, 0.1)),
    ("min_gap_mm", CUTTING, "Narrowest gap", "Thinner strips between openings are cut away.", (0.2, 10, 0.1)),
    ("cut_priority", CUTTING, "Detail or safety", "Left keeps fine details, right drops what is hard to cut.", (0, 100)),
)
THREE_STRENGTHS = (0.25, 0.4, 0.55)
FIDELITIES = {HIGH: "High Fidelity", FREE: "Creative Interpretation"}
FREE_CHANGE = 0.55
REACHES = {variations.LITTLE: "a little different", variations.CLEAR: "clearly different", variations.VERY: "very different"}
RISKY_CHANGE = 0.45           # from here on, people often come out wrong
MM_PER_INCH = 25.4


def _combo(options: dict) -> QComboBox:
    box = QComboBox()
    for key, label in options.items():
        box.addItem(label, key)
    return box


def _slider(low: int, high: int, value: int) -> tuple[QWidget, QSlider]:
    row, slider, label = QWidget(), QSlider(Qt.Orientation.Horizontal), QLabel(str(value))
    slider.setRange(low, high)
    slider.setValue(value)
    slider.valueChanged.connect(lambda v: label.setText(str(v)))
    label.setMinimumWidth(30)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(slider)
    layout.addWidget(label)
    return row, slider


def _spin(low: float, high: float, step: float, value: float, decimals: int = 2, suffix: str = ""):
    spin = QDoubleSpinBox()
    spin.setDecimals(decimals)
    spin.setRange(low, high)
    spin.setSingleStep(step)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


def applicable(now: dict, drawn: bool = True) -> set[str]:
    """The settings that change the result, given the others. `drawn`: our own drawing is used, not only the AI's."""
    mode, masked = now["mode"], now["subject"] != WHOLE
    outlined = masked and now["background_treatment"] != "keep"
    inside = bool(now["interior_detail"]) if mode != LINE_ART else bool(now["line_density"])
    names = {"min_detail_mm"}
    if masked:
        names |= {"mask_grow_mm", "mask_smooth_mm"} | ({"crop_padding"} if now["crop"] else set())
        names |= {"background_suppression"} if now["background_treatment"] == "simplify" else set()
    if drawn:
        solid = now["shadows"] > (50 if mode == LINE_ART and now["look"] != "woodcut" else 0)
        toned = mode != SILHOUETTE and solid or mode == SILHOUETTE and (now["interior_detail"] or not outlined)
        names |= {"simplification"}
        names |= {"line_density"} if mode == LINE_ART else {"interior_detail"}
        names |= {"shadows"} if mode != SILHOUETTE else set()
        names |= {"balance", "local_contrast"} if toned else set()
        names |= {"noise_reduction"} if toned or inside else set()
        if inside:
            names |= {"edge_sensitivity", "stroke_mm", "line_smooth", "line_simplify"}
            names |= {"line_character"} if mode != SILHOUETTE else set()
        if outlined and mode != SILHOUETTE or mode == SILHOUETTE and inside:
            names |= {"outer_mm"}
        if outlined and mode == LINE_ART:
            names |= {"line_smooth", "line_simplify"}
    else:
        names |= {"balance"} | ({"outer_mm"} if outlined else set())
    if now["cut_safety"] != "off":
        names |= {"min_line_mm", "min_gap_mm", "cut_priority"}
        if now["islands"] == "bridge":
            names |= {"bridge_mm", "bridge_strategy", "min_island_mm"}
    return names


def charcoal_applies(now: dict) -> set[str]:
    """The charcoal sliders that change the drawing, given the others."""
    names = {name for name, *_ in CHARCOAL_SLIDERS}
    if not now["outline"]:
        names -= {"line_width", "sketchiness"}
    if not now["shading"]:
        names -= {"layers", "stroke_size", "stroke_length", "hatch_angle", "follow_shapes", "smudging", "highlights"}
    if now["paper"] == "black":
        names -= {"chalk"}
    if not now["paper_grain"] and not (now["chalk"] and now["paper"] != "black"):
        names -= {"grain_size"}
    return names


def pencil_applies(now: dict) -> set[str]:
    """The pencil sliders that change the drawing, given the others."""
    names = {name for name, *_ in PENCIL_SLIDERS}
    if not now["shading"]:
        names -= {"shading_softness", "hatch_angle"}
    elif now["shading_softness"] == 100:
        names -= {"hatch_angle"}
    return names


class Section(QWidget):
    """A heading that folds its settings away."""

    def __init__(self, title: str):
        super().__init__()
        self.toggle = QToolButton(text=title, checkable=True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.toggle.toggled.connect(self._fold)
        self.body = QWidget(visible=False)
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(9, 0, 0, 6)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)

    def _fold(self, on: bool):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.body.setVisible(on)


def default_stencil() -> dict:
    """New projects look for the subject, if the models for it are installed."""
    return dataclasses.asdict(StencilParams(subject=AUTO if subject.available() else WHOLE))


class ControlsPanel(QWidget):
    process_requested = Signal()
    variations_requested = Signal()
    folder_requested = Signal()
    cancel_requested = Signal()
    configure_ai = Signal()
    style_changed = Signal(str)
    look_changed = Signal()            # a setting that alters the classical picture
    subject_edited = Signal(str)
    edit_mask = Signal()
    pick = Signal()                    # what matters in the photo
    saving_changed = Signal()          # save mode, or whether it is only for this project
    choose_target = Signal()
    identity_chosen = Signal(str)      # preserve, morph or replace
    version_chosen = Signal(object)    # the changed photo to make artwork from
    change_face = Signal()

    def __init__(self, units: str = "in"):
        super().__init__()
        self._ai_by_style = {s: default_ai(s) for s in styles.AI_PRESETS}
        self._restoring = True
        self._style = styles.STENCIL
        self._ai_ready = False
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        self._body, self._scroll = body, scroll

        self.style_buttons = self._radio_group(layout, "Style", styles.STYLE_LABELS)
        self.method_buttons = self._radio_group(
            layout, "Method", {styles.CLASSICAL: "Classical (no AI)", styles.AI: "AI (local)", BOTH: "Both, to compare"})
        self.ai_note = QLabel(wordWrap=True)
        self.ai_button = QPushButton("Set up AI…")
        self.ai_button.clicked.connect(self.configure_ai)
        self.method_box.layout().addWidget(self.ai_note)
        self.method_box.layout().addWidget(self.ai_button)

        self.subject_label = QLabel("What's in this photo? (helps the AI keep it)", wordWrap=True)
        self.subject = QLineEdit()
        self.subject.setPlaceholderText("a woman with long red hair, seen from behind")
        self.subject.setToolTip("Saved with each photo. Name the subject and setting in a few words.")
        self.subject.textEdited.connect(self.subject_edited)
        layout.addWidget(self.subject_label)
        layout.addWidget(self.subject)
        self.guidance_label = QLabel("Guidance for the AI", wordWrap=True)
        self.guidance = QPlainTextEdit()
        self.guidance.setPlaceholderText("Optional, for example: bold black silhouettes; keep the dog's markings")
        self.guidance.setMaximumHeight(80)
        self.guidance.setTabChangesFocus(True)
        self.guidance.setAccessibleName("Guidance for AI")
        layout.addWidget(self.guidance_label)
        layout.addWidget(self.guidance)

        self._build_identity(layout)
        self._build_basic(layout, units)
        self.advanced_toggle = QToolButton(text="Advanced", checkable=True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_toggle.toggled.connect(lambda _on: self._refresh())
        layout.addWidget(self.advanced_toggle)
        self._build_advanced(layout)

        self.process_button = QPushButton("Process This Photo")
        self.process_button.setMinimumHeight(38)
        self.process_button.setDefault(True)
        self.process_button.clicked.connect(self.process_requested)
        self.cancel_button = QPushButton("Cancel", enabled=False)
        self.cancel_button.clicked.connect(self.cancel_requested)
        layout.addStretch(1)
        self.save_mode = _combo(SAVE_MODES)
        self.save_mode.setAccessibleName("Save new results")
        self.save_mode.setToolTip("Always create new: every result is kept.\n"
                                  "Replace active result: the new one takes over; the previous version is kept.\n"
                                  "Ask every time: choose when you press Process.")
        self.save_here = QCheckBox("This project only")
        self.save_target = QPushButton("Choose What to Replace…")
        self.save_note = QLabel(wordWrap=True)
        self.save_mode.activated.connect(lambda _i: self.saving_changed.emit())
        self.save_here.clicked.connect(lambda _on: self.saving_changed.emit())
        self.save_target.clicked.connect(self.choose_target)
        row = QHBoxLayout()
        row.addWidget(QLabel("Saving"))
        row.addWidget(self.save_mode, 1)
        row.addWidget(self.save_here)
        outer = QVBoxLayout(self)   # saving and the action buttons stay visible below the scrolling settings
        outer.addWidget(scroll, 1)
        outer.addLayout(row)
        outer.addWidget(self.save_target)
        outer.addWidget(self.save_note)
        outer.addWidget(self.process_button)
        outer.addWidget(self._variations_box())
        outer.addWidget(self.cancel_button)

        for combo in (self.detail, self.islands, self.technique, self.brush, self.mode, self.subject_mode,
                      self.background_treatment, self.stencil_look, self.oil_background, self.paper, self.stick,
                      self.palette, self.pencil_paper, self.pencil_color):
            combo.currentIndexChanged.connect(lambda _i: self._look_edited())
        self.cut_safety.currentIndexChanged.connect(lambda _i: self._cut_level_chosen())
        for slider in (self.softness, *self.strokes.values(), *self.sketch.values(), *self.pencil.values()):
            slider.valueChanged.connect(lambda _v: self._look_edited())
        for widget in self.stencil_controls.values():
            signal = widget.currentIndexChanged if isinstance(widget, QComboBox) else widget.valueChanged
            signal.connect(lambda _v: self._look_edited())
        self.width.valueChanged.connect(lambda _v: self._look_edited())
        self.crop.toggled.connect(lambda _on: self._look_edited())
        self.style_buttons.idToggled.connect(self._style_toggled)
        self.method_buttons.idToggled.connect(lambda _id, on: on and self._refresh())
        self.set_ai_status(False, "Checking the AI engine…")
        self.restore({})

    # ---- construction --------------------------------------------------------------

    def _variations_box(self) -> QWidget:
        box = QWidget()
        self.variation_count = QSpinBox(minimum=2, maximum=variations.MOST, value=10)
        self.variation_count.setAccessibleName("Number of variations")
        self.variation_count.setToolTip("With 'Both', half are classical and half are AI.")
        self.variation_reach = _combo(REACHES)
        self.variation_reach.setAccessibleName("How different")
        self.variation_reach.setToolTip("A little: close to the settings above.\nClearly: other looks, papers and strokes.\n"
                                        "Very: as far apart as usable pictures allow. Stencils then mix silhouettes, detailed stencils and line art.")
        self.variation_reach.setCurrentIndex(self.variation_reach.findData(variations.CLEAR))
        self.variation_button = QPushButton("Make Variations")
        self.variation_button.setToolTip("Makes this many versions with different settings, all in one folder.\n"
                                         "The subject, background, size, LoRA and face choices above stay the same.")
        self.variation_button.clicked.connect(self.variations_requested)
        self.folder_button = QPushButton("Open Folder")
        self.folder_button.setToolTip("Opens the folder with the finished pictures of this photo, to click through them.")
        self.folder_button.clicked.connect(self.folder_requested)
        rows = QVBoxLayout(box)
        rows.setContentsMargins(0, 0, 0, 0)
        for left, right in ((self.variation_count, self.variation_reach), (self.variation_button, self.folder_button)):
            row = QHBoxLayout()
            row.addWidget(left, 0 if left is self.variation_count else 1)
            row.addWidget(right, 1 if left is self.variation_count else 0)
            rows.addLayout(row)
        return box

    def _radio_group(self, layout, title, options) -> QButtonGroup:
        box = QGroupBox(title)
        inner = QVBoxLayout(box)
        group = QButtonGroup(self)
        group.keys = list(options)
        for index, label in enumerate(options.values()):
            button = QRadioButton(label)
            group.addButton(button, index)
            inner.addWidget(button)
        group.button(0).setChecked(True)
        layout.addWidget(box)
        if title == "Method":
            self.method_box = box
        return group

    def _build_identity(self, layout):
        self.identity_section = Section("Face && Identity")
        form = self.identity_section.form
        self.identity = _combo(IDENTITY_MODES)
        self.identity.setAccessibleName("Identity mode")
        self.identity.setToolTip("Preserve Original: artwork is made from your photo.\nCreative Morph: from a version with a reshaped face."
                                 "\nSynthetic Replacement: from a version with a made-up person's face.\nEach photo keeps its own choice.")
        self.identity.activated.connect(lambda _i: self.identity_chosen.emit(self.identity.currentData()))
        self.version = QComboBox()
        self.version.setAccessibleName("Changed photo to make artwork from")
        self.version.activated.connect(lambda _i: self.version_chosen.emit(self.version.currentData()))
        self.face_button = QPushButton("Make or Choose a Face…")
        self.face_button.clicked.connect(self.change_face)
        self.face_note = QLabel(wordWrap=True)
        self.face_strength_row, self.face_strength = _slider(0, 100, 70)
        self.face_strength.setAccessibleName("Keep faces true")
        self.face_strength.setToolTip("How closely the AI must follow each face. Every face is drawn again, larger, from the photo.\n"
                                      "0 turns this off. Each face makes the picture take longer.")
        form.addRow("Identity", self.identity)
        form.addRow("Version", self.version)
        form.addRow(self.face_button)
        form.addRow("Keep faces true", self.face_strength_row)
        form.addRow(self.face_note)
        layout.addWidget(self.identity_section)

    def show_identity(self, mode: str, versions: list[tuple[str, str]], chosen: str | None):
        """`versions`: (name, ID) of this photo's changed versions of that kind."""
        self.identity.setCurrentIndex(self.identity.findData(mode))
        self.version.clear()
        for name, key in versions:
            self.version.addItem(name, key)
        self.version.setCurrentIndex(self.version.findData(chosen))
        if mode != "preserve":
            self.identity_section.toggle.setChecked(True)
        self._refresh()

    def _refresh_identity(self, ai: bool):
        form, changed = self.identity_section.form, self.identity.currentData() != "preserve"
        form.setRowVisible(self.version, changed and self.version.count() > 0)
        form.setRowVisible(self.face_button, changed)
        faces = ai and self.current_style() != styles.STENCIL
        form.setRowVisible(self.face_strength_row, faces)
        if changed and not self.version.currentData():
            text = "No changed face is chosen for this photo yet, so nothing can be made from it."
        elif changed:
            text = "Artwork is made from the version above. Your original photo stays as it is."
        elif not faces:
            text = "Without AI, drawings and paintings follow the faces in the photo, so there is nothing to set."
        else:
            text = ""
        self.face_note.setText(text)
        form.setRowVisible(self.face_note, bool(text))

    def _build_basic(self, layout, units):
        self.stencil_box = QGroupBox("Drawing")
        form = self.stencil_form = QFormLayout(self.stencil_box)
        self.preset = _combo({**{k: v[0] for k, v in stencil_presets.PRESETS.items()}, "custom": "Custom"})
        self.preset.setToolTip("Sets the controls below. You can change any of them afterwards.")
        self.preset.activated.connect(lambda _i: self.apply_preset(self.preset.currentData()))
        self.mode = _combo(MODES)
        self.mode.setToolTip("Silhouette: the shape, with little inside.\nDetailed stencil: black and white areas to cut.\n"
                             "Line art: a drawing made of lines. Not cut-safe unless you turn that on.")
        self.subject_box = QGroupBox("What matters in the photo")
        self.subject_form = QFormLayout(self.subject_box)
        self.pick_button = QPushButton("Pick What Matters…")
        self.pick_button.setToolTip("The AI looks at the photo and lists what is in it. Tick what you want to keep.")
        self.pick_button.clicked.connect(self.pick)
        self.oil_background = _combo(OIL_BACKGROUNDS)
        self.oil_background.setAccessibleName("Background of the painting")
        self.softness_row, self.softness = _slider(0, 100, OilParams().softness)
        self.softness.setAccessibleName("Background softness")
        self.subject_mode = _combo(SUBJECTS)
        self.subject_mode.setToolTip("What matters: you or the AI pick the things to keep.\nQuick guess: a small model decides, "
                                     "without the graphics card.\nIn a batch, the AI picks for photos you haven't looked at yet.")
        self.edit_mask_button = QPushButton("See and Edit Mask…")
        self.edit_mask_button.clicked.connect(self.edit_mask)
        self.subject_note = QLabel(wordWrap=True)
        self.background_treatment = _combo({"remove": "Remove", "simplify": "Simplify", "keep": "Keep"})
        self.detail = _combo({"very_simple": "Very simple", "simplified": "Simplified", "balanced": "Balanced",
                              "detailed": "Detailed", "very_detailed": "Very detailed"})
        self.stencil_look = _combo({"clean": "Clean", "woodcut": "Woodcut", "storybook": "Storybook",
                                    "bold": "Bold graphic"})
        self.cut_safety = _combo({"off": "Off", "moderate": "Moderate", "strong": "Strong"})
        self.cut_safety.setToolTip("Joins loose pieces and widens parts too thin to cut. Strong uses thicker bridges and "
                                   "drops more fine detail.")
        self.width_mm = StencilParams().width_mm
        self.width = _spin(0.4, 39.3, 0.25, 3.0)
        self.units = _combo({"in": "inches", "mm": "mm"})
        self.width.valueChanged.connect(self._width_edited)
        self.units.currentIndexChanged.connect(self._units_changed)
        row = QHBoxLayout()
        row.addWidget(self.width, 1)
        row.addWidget(self.units)
        for label, field in (("Preset", self.preset), ("Output", self.mode)):
            form.addRow(label, field)
        self.subject_form.addRow("Background", self.oil_background)
        self.subject_form.addRow("How soft", self.softness_row)
        self.subject_form.addRow(self.pick_button)
        self.subject_form.addRow("Subject", self.subject_mode)
        self.subject_form.addRow(self.edit_mask_button)
        self.subject_form.addRow(self.subject_note)
        self.subject_form.addRow("Background", self.background_treatment)
        layout.addWidget(self.subject_box)
        for label, field in (("Detail", self.detail),
                             ("Style", self.stencil_look), ("Cut safety", self.cut_safety), ("Finished width", row)):
            form.addRow(label, field)
        layout.addWidget(self.stencil_box)
        self.units.setCurrentIndex(self.units.findData(units))

        self.sections = {name: Section(name) for name in (SUBJECT_PART, STRUCTURE, LINES, CUTTING)}
        self.stencil_controls, self._stencil_rows = {}, {}
        self.crop = QCheckBox("Crop to the subject")
        self.sections[SUBJECT_PART].form.addRow(self.crop)
        self.islands = _combo({"bridge": "Join with bridges", "fill": "Cut them away"})
        self.islands.setToolTip("Loose pieces are white areas completely surrounded by cut-out black.")
        self.sections[CUTTING].form.addRow("Loose pieces", self.islands)
        for name, section, label, tip, how in STENCIL_CONTROLS:
            if isinstance(how, dict):
                row = control = _combo(how)
            elif len(how) == 2:
                row, control = _slider(*how, 0)
            else:
                row = control = _spin(how[0], how[1], how[2], how[0], 1, " mm")
            row.setToolTip(tip)
            control.setAccessibleName(label)
            self.sections[section].form.addRow(label, row)
            self.stencil_controls[name], self._stencil_rows[name] = control, (self.sections[section].form, row)
        self.background = _combo({"transparent": "Transparent", "white": "White"})
        self.sections[CUTTING].form.addRow("PNG background", self.background)
        for section in self.sections.values():
            layout.addWidget(section)

        self.oil_box = QGroupBox("Brushwork")
        self.oil_form = QFormLayout(self.oil_box)
        self.look = _combo(LOOKS)
        self.look.activated.connect(lambda _i: self._apply_look(self.look.currentData()))
        self.oil_form.addRow("Look", self.look)
        self.palette = _combo(PALETTE_NAMES)
        self.palette.setAccessibleName("Colors")
        self.palette.setToolTip("The mood of the colors, applied to the photo before it is painted.")
        self.oil_form.addRow("Colors", self.palette)
        self.strokes, self._stroke_rows = {}, {}
        for name, label, tip in STROKE_SLIDERS:
            row, slider = _slider(-100 if name in FILTER_SLIDERS else 0, 100, 0)
            row.setToolTip(tip)
            slider.setAccessibleName(label)
            self.oil_form.addRow(label, row)
            self.strokes[name], self._stroke_rows[name] = slider, row
        layout.addWidget(self.oil_box)
        self._build_charcoal(layout)
        self._build_pencil(layout)

        self.ai_box = QGroupBox("AI")
        self.ai_form = form = QFormLayout(self.ai_box)
        self.fidelity = _combo(FIDELITIES)
        self.fidelity.setAccessibleName("Fidelity")
        self.fidelity.setToolTip("High Fidelity: keeps the photo's light and shapes, and draws each face again at full size.\n"
                                 "Creative Interpretation: the AI gets more freedom. Mouths, hands, bodies and clothes may come out wrong.\n"
                                 "This sets Change amount and Keep faces true. You can change both afterwards.")
        self.fidelity.activated.connect(lambda _i: self._apply_fidelity(self.fidelity.currentData()))
        self.fidelity_note = QLabel(wordWrap=True)
        self.denoise = _spin(0.05, 1.0, 0.05, 0.4)
        self.denoise.valueChanged.connect(lambda _v: self._refresh())
        self.denoise.setToolTip("How far the AI may move away from your photo. Below 0.3 changes little; "
                                "above 0.5 it may replace the subject.")
        self.cfg = _spin(1.0, 20.0, 0.5, 6.0, 1)
        self.cfg.setToolTip("How strictly the AI follows the words. Very high values look harsh.")
        self.from_strokes = QCheckBox("Start from the brushwork above")
        self.from_strokes.toggled.connect(lambda _on: self._refresh())
        self.from_strokes.setToolTip("The AI repaints your brushwork settings' result instead of the bare photo.\n"
                                     "This keeps the subject and gives it real strokes to work with.")
        self.three = QCheckBox("Try three strengths (0.25, 0.4, 0.55)")
        self.three.setToolTip("Makes three AI versions to compare. Pick one under 'AI:' below the picture.")
        self.three.toggled.connect(lambda on: (self.denoise.setEnabled(not on), self._refresh()))
        self.lora = QComboBox()
        self.lora.setToolTip("A small add-on that teaches the AI a subject or style of yours. "
                             "Train or add them in Training Studio.")
        self.lora.setAccessibleName("LoRA")
        self.lora.currentIndexChanged.connect(lambda _i: self.lora_strength.setEnabled(bool(self.lora.currentData())))
        self.lora_strength = _spin(0.0, 2.0, 0.05, 0.8)
        self.lora_strength.setToolTip("How strongly the LoRA shows. Around 0.6 to 1.0 usually works best.")
        self.set_loras([])
        form.addRow("LoRA", self.lora)
        form.addRow("LoRA strength", self.lora_strength)
        form.addRow("Fidelity", self.fidelity)
        form.addRow("Change amount", self.denoise)
        form.addRow(self.fidelity_note)
        form.addRow("Prompt strength", self.cfg)
        form.addRow(self.from_strokes)
        form.addRow(self.three)
        layout.addWidget(self.ai_box)

    def _build_charcoal(self, layout):
        self.charcoal_box = QGroupBox("Charcoal")
        self.charcoal_form = form = QFormLayout(self.charcoal_box)
        self.sketch_look = _combo(CHARCOAL_LOOKS)
        self.sketch_look.setToolTip("Sets the controls below. You can change any of them afterwards.")
        self.sketch_look.activated.connect(lambda _i: self._apply_sketch_look(self.sketch_look.currentData()))
        self.paper, self.stick = _combo(PAPER_NAMES), _combo(STICK_NAMES)
        for label, field in (("Look", self.sketch_look), ("Paper", self.paper), ("Charcoal", self.stick)):
            field.setAccessibleName(label)
            form.addRow(label, field)
        layout.addWidget(self.charcoal_box)
        names = dict.fromkeys(section for _, section, *_ in CHARCOAL_SLIDERS)
        self.sketch_sections = {name: Section(name) for name in names}
        self.sketch, self._sketch_rows = {}, {}
        for name, section, label, tip, low, high in CHARCOAL_SLIDERS:
            row, slider = _slider(low, high, 0)
            row.setToolTip(tip)
            slider.setAccessibleName(label)
            self.sketch_sections[section].form.addRow(label, row)
            self.sketch[name], self._sketch_rows[name] = slider, (self.sketch_sections[section].form, row)
        for name, section in self.sketch_sections.items():
            section.toggle.setChecked(name in (SKETCH_LINES, SKETCH_STROKES))
            layout.addWidget(section)

    def _build_pencil(self, layout):
        self.pencil_box = QGroupBox("Pencil")
        self.pencil_form = form = QFormLayout(self.pencil_box)
        self.pencil_look = _combo(PENCIL_LOOKS)
        self.pencil_look.setToolTip("Sets the controls below. You can change any of them afterwards.")
        self.pencil_look.activated.connect(lambda _i: self._apply_pencil_look(self.pencil_look.currentData()))
        self.pencil_paper = _combo({k: PAPER_NAMES[k] for k in pencil.PAPERS})
        self.pencil_color = _combo(PENCIL_NAMES)
        for label, field in (("Look", self.pencil_look), ("Paper", self.pencil_paper), ("Pencil", self.pencil_color)):
            field.setAccessibleName(label)
            form.addRow(label, field)
        layout.addWidget(self.pencil_box)
        self.pencil_sections = {name: Section(name) for name in dict.fromkeys(section for _, section, *_ in PENCIL_SLIDERS)}
        self.pencil, self._pencil_rows = {}, {}
        for name, section, label, tip, low, high in PENCIL_SLIDERS:
            row, slider = _slider(low, high, 0)
            row.setToolTip(tip)
            slider.setAccessibleName(label)
            self.pencil_sections[section].form.addRow(label, row)
            self.pencil[name], self._pencil_rows[name] = slider, (self.pencil_sections[section].form, row)
        for section in self.pencil_sections.values():
            section.toggle.setChecked(True)
            layout.addWidget(section)

    def _build_advanced(self, layout):
        self.oil_adv = QGroupBox("Oil paint effect, advanced")
        form = QFormLayout(self.oil_adv)
        self.technique = _combo({"strokes": "Brushstrokes", "oil": "Simple daubs", "soft": "Smooth stylization"})
        self.technique.currentIndexChanged.connect(lambda _i: self._refresh())
        self.brush = _combo({"small": "Small", "medium": "Medium", "large": "Large"})
        form.addRow("Technique", self.technique)
        form.addRow("Daub size", self.brush)
        layout.addWidget(self.oil_adv)

        self.ai_adv = QGroupBox("AI, advanced")
        form = QFormLayout(self.ai_adv)
        self.steps = QSpinBox(minimum=1, maximum=100, value=24)
        self.max_side = _combo({768: "768 px (less memory)", 1024: "1024 px"})
        self.random_seed = QCheckBox("Random seed", checked=True)
        self.seed = QDoubleSpinBox(decimals=0, maximum=MAX_SEED - 1, enabled=False)
        self.random_seed.toggled.connect(lambda on: self.seed.setEnabled(not on))
        self.negative = QPlainTextEdit(maximumHeight=70)
        self.negative.setTabChangesFocus(True)
        form.addRow("Steps", self.steps)
        form.addRow("Size, longest side", self.max_side)
        form.addRow(self.random_seed)
        form.addRow("Seed", self.seed)
        form.addRow("Avoid", self.negative)
        layout.addWidget(self.ai_adv)

    # ---- behaviour -----------------------------------------------------------------

    def current_style(self) -> str:
        return self.style_buttons.keys[self.style_buttons.checkedId()]

    def current_method(self) -> str:
        return self.method_buttons.keys[self.method_buttons.checkedId()]

    def methods(self) -> list[str]:
        method = self.current_method()
        return [styles.CLASSICAL, styles.AI] if method == BOTH else [method]

    def _style_toggled(self, _index, on):
        if on:
            self._ai_by_style[self._style] = self._read_ai()
            self._style = self.current_style()
            self._write_ai(self._ai_by_style[self._style])
            self._refresh()
            self.style_changed.emit(self._style)

    def _width_edited(self, value):
        self.width_mm = value * (MM_PER_INCH if self.units.currentData() == "in" else 1)

    def _units_changed(self):
        inches = self.units.currentData() == "in"
        mm = self.width_mm
        self.width.blockSignals(True)
        self.width.setRange(0.4, 39.3) if inches else self.width.setRange(10, 1000)
        self.width.setSingleStep(0.25 if inches else 5)
        self.width.setValue(mm / MM_PER_INCH if inches else mm)
        self.width.blockSignals(False)

    def set_ai_status(self, ready: bool, message: str) -> None:
        self._ai_ready = ready
        for index in (1, 2):
            self.method_buttons.button(index).setEnabled(ready)
        if not ready and self.current_method() != styles.CLASSICAL:
            self.method_buttons.button(0).setChecked(True)
        self.ai_note.setText("" if ready else message)
        self.ai_note.setVisible(not ready)
        self.ai_button.setVisible(not ready)
        self._refresh()

    def _refresh(self):
        stencil = self.current_style() == styles.STENCIL
        method = self.current_method()
        classical, ai = method != styles.AI, method != styles.CLASSICAL
        advanced = self.advanced_toggle.isChecked()
        self.advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if advanced else Qt.ArrowType.RightArrow)
        self.stencil_box.setVisible(stencil)
        sketching = self.current_style() == styles.CHARCOAL
        by_hand = classical or self.from_strokes.isChecked()        # our own picture is used, not only the AI's
        penciling = self.current_style() == styles.PENCIL
        painting = self.current_style() == styles.OIL and by_hand
        self.pencil_box.setVisible(penciling)        # as with charcoal, the paper and pencil color an AI drawing too
        self.pencil_form.setRowVisible(self.pencil_look, by_hand)
        applies = pencil_applies(self._read_pencil())
        for name, (form, row) in self._pencil_rows.items():
            form.setRowVisible(row, name in applies)
        for section in self.pencil_sections.values():
            section.setVisible(penciling and by_hand)
        self.charcoal_box.setVisible(sketching)      # paper and charcoal also color an AI drawing
        self.charcoal_form.setRowVisible(self.sketch_look, by_hand)
        self.charcoal_form.setRowVisible(self.stick, self.paper.currentData() != "black")
        applies = charcoal_applies(self._read_charcoal())
        for name, (form, row) in self._sketch_rows.items():
            form.setRowVisible(row, name in applies)
        for section in self.sketch_sections.values():
            section.setVisible(sketching and by_hand)
        self.oil_box.setVisible(painting)
        self.ai_box.setVisible(ai)
        self.ai_form.setRowVisible(self.fidelity, not stencil)
        change = max(self.ai_strengths())
        self.fidelity_note.setText(f"A change of {change:.2f} often gives people wrong mouths, hands or clothes." if change >= RISKY_CHANGE else "")
        self.ai_form.setRowVisible(self.fidelity_note, not stencil and change >= RISKY_CHANGE)
        self.from_strokes.setText("Start from the drawing above" if self.current_style() != styles.OIL else "Start from the brushwork above")
        self.subject.setVisible(ai)
        self.subject_label.setVisible(ai)
        brushwork = self.technique.currentData() == "strokes"
        self.brush.setEnabled(not brushwork)
        self.oil_form.setRowVisible(self.look, brushwork)
        for name, row in self._stroke_rows.items():
            self.oil_form.setRowVisible(row, brushwork or name in FILTER_SLIDERS)
        self._refresh_stencil(stencil, by_hand, not stencil)
        self._refresh_identity(ai)
        self.advanced_toggle.setVisible(ai or painting)
        self.oil_adv.setVisible(painting and advanced)
        self.ai_adv.setVisible(ai and advanced)
        self.negative.setPlaceholderText(styles.ai_words(self.current_style(), self.mode.currentData() if stencil else "")[1])
        self.guidance_label.setVisible(ai)
        self.guidance.setVisible(ai)
        # Wide enough that the scroll bar never covers the controls.
        self._scroll.setMinimumWidth(self._body.minimumSizeHint().width()
                                     + self._scroll.verticalScrollBar().sizeHint().width())

    def _refresh_stencil(self, shown: bool, drawn: bool, painting: bool):
        """Show only the settings that change the result with the current choices."""
        now = self._read_stencil()
        applies = applicable(now, drawn)
        for name, (form, row) in self._stencil_rows.items():
            form.setRowVisible(row, name in applies)
        whole = now["subject"] == WHOLE
        cutting = now["cut_safety"] != "off"
        self.crop.setVisible(not whole)
        treated = self.oil_background.currentData()
        self.subject_box.setVisible(shown or painting)
        for row in (self.oil_background, self.softness_row, self.background_treatment):
            self.subject_form.setRowVisible(row, False)
        self.subject_form.setRowVisible(self.background_treatment, shown and not whole)
        self.subject_form.setRowVisible(self.oil_background, not shown)
        self.subject_form.setRowVisible(self.softness_row, not shown and treated == scene.SOFTEN and not whole)
        for row in (self.pick_button, self.subject_mode, self.edit_mask_button):
            self.subject_form.setRowVisible(row, shown or treated != scene.KEEP)
        self.sections[CUTTING].form.setRowVisible(self.islands, cutting)
        self.sections[SUBJECT_PART].setVisible(shown and not whole)
        self.sections[STRUCTURE].setVisible(shown)
        self.sections[LINES].setVisible(shown and "stroke_mm" in applies)
        self.sections[CUTTING].setVisible(shown)
        ready = subject.available()
        for kind in (AUTO, PERSON):
            item = self.subject_mode.model().item(self.subject_mode.findData(kind))
            item.setEnabled(subject.available(kind))
        note = "" if ready else f"The quick guess isn't installed yet. {subject.SETUP_HINT}"
        if not shown:
            note = ("" if treated == scene.KEEP else note if not whole else
                    "With Whole image there is no background to change. Pick what matters first.")
        self.subject_form.setRowVisible(self.subject_note, bool(note))
        self.subject_note.setText(note)
        self.preset.setCurrentIndex(self.preset.findData(stencil_presets.matching(now, default_stencil())))

    def _cut_level_chosen(self):
        if self._restoring:
            return
        self._restoring = True
        for name, value in CUT_LEVELS.get(self.cut_safety.currentData(), {}).items():
            self.stencil_controls[name].setValue(value)
        self._restoring = False
        self._look_edited()

    def apply_preset(self, name: str):
        if name == "custom":
            return
        self._restoring = True
        self._write_stencil(stencil_presets.settings(name, self._read_stencil(), default_stencil()))
        self._restoring = False
        self._refresh()
        self.look_changed.emit()

    def choose_subject(self, kind: str):
        self.subject_mode.setCurrentIndex(self.subject_mode.findData(kind))

    def preset_name(self) -> str:
        return {styles.STENCIL: self.preset, styles.OIL: self.look, styles.CHARCOAL: self.sketch_look,
                styles.PENCIL: self.pencil_look}[self.current_style()].currentData()

    def _look_edited(self):
        if self._restoring:
            return
        self._name_look()
        self._refresh()
        self.look_changed.emit()

    def _name_look(self):
        """Show which preset the sliders match, or Custom."""
        now = {name: slider.value() for name, slider in self.strokes.items()}
        name = next((k for k, v in painter.PRESETS.items()
                     if dataclasses.asdict(painter.PainterParams(**v)) == now), "custom")
        self.look.setCurrentIndex(self.look.findData(name))
        now = {k: v for k, v in self._read_charcoal().items() if k in self.sketch or k in ("paper", "stick")}
        name = next((k for k in charcoal.PRESETS if self._sketch_look(k) == now), "custom")
        self.sketch_look.setCurrentIndex(self.sketch_look.findData(name))

        now = {k: v for k, v in self._read_pencil().items() if k in self.pencil or k in ("paper", "pencil")}
        name = next((k for k in pencil.PRESETS if self._pencil_settings(k) == now), "custom")
        self.pencil_look.setCurrentIndex(self.pencil_look.findData(name))

    def _pencil_settings(self, name: str) -> dict:
        """All the settings of a look. The paper and the pencil stay as they are, unless the look is about them."""
        kept = {"paper": self.pencil_paper.currentData(), "pencil": self.pencil_color.currentData()}
        full = dataclasses.asdict(pencil.PencilParams(**pencil.PRESETS[name]))
        return {k: full[k] for k in self.pencil} | kept | {k: v for k, v in pencil.PRESETS[name].items() if k in kept}

    def _apply_pencil_look(self, name: str):
        if name == "custom":
            return
        self._restoring = True
        self._write_pencil(self._pencil_settings(name))
        self._restoring = False
        self._refresh()
        self.look_changed.emit()

    def _sketch_look(self, name: str) -> dict:
        """All the settings of a look. The paper and the charcoal stay as they are, unless the look is about them."""
        full = dataclasses.asdict(charcoal.CharcoalParams(**charcoal.PRESETS[name]))
        kept = {"paper": self.paper.currentData(), "stick": self.stick.currentData()}
        return {k: full[k] for k in self.sketch} | kept | {k: v for k, v in charcoal.PRESETS[name].items() if k in kept}

    def _apply_sketch_look(self, name: str):
        if name == "custom":
            return
        self._restoring = True
        look = self._sketch_look(name)
        for key, slider in self.sketch.items():
            slider.setValue(look[key])
        self.paper.setCurrentIndex(self.paper.findData(look["paper"]))
        self._restoring = False
        self._name_look()
        self._refresh()
        self.look_changed.emit()

    def _apply_look(self, name: str):
        if name == "custom":
            return
        self._restoring = True
        for key, value in dataclasses.asdict(painter.PainterParams(**painter.PRESETS[name])).items():
            self.strokes[key].setValue(value)
        self._restoring = False
        self.look_changed.emit()

    def set_busy(self, busy: bool):
        self.cancel_button.setEnabled(busy)

    # ---- settings in and out -------------------------------------------------------

    def set_loras(self, loras: list) -> None:
        """What the Model Library has now. The current choice stays, even if its LoRA is gone."""
        chosen, strength = self.lora.currentData(), self.lora_strength.value()
        self.lora.clear()
        self.lora.addItem("None", None)
        for lora in loras:
            fits = lora.family == SDXL
            self.lora.addItem(lora.label if fits else f"{lora.label}: for {FAMILY_NAMES[lora.family]}",
                              {"model_id": lora.model_id, "name": lora.name})
            self.lora.model().item(self.lora.count() - 1).setEnabled(fits)
        self._choose_lora({**chosen, "strength": strength} if chosen else None)

    def _choose_lora(self, wanted: dict | None) -> None:
        index = 0
        if wanted:
            self.lora_strength.setValue(wanted["strength"])
            index = next((i for i in range(1, self.lora.count())
                          if self.lora.itemData(i)["model_id"] == wanted["model_id"]), 0)
            if not index:       # say so here, and again if it's used, instead of quietly leaving it out
                self.lora.addItem(f"{wanted['name']} (not found)", {k: wanted[k] for k in ("model_id", "name")})
                index = self.lora.count() - 1
        self.lora.setCurrentIndex(index)
        self.lora_strength.setEnabled(bool(index))

    def _read_ai(self) -> dict:
        return {"denoise": round(self.denoise.value(), 2), "steps": self.steps.value(),
                "seed": None if self.random_seed.isChecked() else int(self.seed.value()),
                "max_side": self.max_side.currentData(), "negative": self.negative.toPlainText().strip(),
                "cfg": round(self.cfg.value(), 1), "from_strokes": self.from_strokes.isChecked(),
                "lora": {**self.lora.currentData(), "strength": round(self.lora_strength.value(), 2)}
                if self.lora.currentData() else None,
                "fidelity": FREE if self._style == styles.STENCIL else self.fidelity.currentData(),
                "faces": 0 if self._style == styles.STENCIL else self.face_strength.value()}

    def _apply_fidelity(self, choice: str):
        self.denoise.setValue(FREE_CHANGE if choice == FREE else default_ai(self.current_style())["denoise"])
        self.face_strength.setValue(0 if choice == FREE else default_ai(self.current_style())["faces"])

    def _write_ai(self, data: dict) -> None:
        self.denoise.setValue(data["denoise"])
        self.steps.setValue(data["steps"])
        self.random_seed.setChecked(data["seed"] is None)
        self.seed.setValue(data["seed"] or 0)
        self.max_side.setCurrentIndex(self.max_side.findData(data["max_side"]))
        self.negative.setPlainText(data["negative"])
        self.cfg.setValue(data["cfg"])
        self.from_strokes.setChecked(data["from_strokes"])
        self._choose_lora(data["lora"])
        self.fidelity.setCurrentIndex(self.fidelity.findData(data["fidelity"]))
        self.face_strength.setValue(data["faces"])

    def _read_stencil(self) -> dict:
        values = {name: w.currentData() if isinstance(w, QComboBox) else
                  round(w.value(), 2) if isinstance(w, QDoubleSpinBox) else w.value()
                  for name, w in self.stencil_controls.items()}
        values |= {"mode": self.mode.currentData(), "subject": self.subject_mode.currentData(),
                   "detail": self.detail.currentData(), "background_treatment": self.background_treatment.currentData(),
                   "look": self.stencil_look.currentData(), "cut_safety": self.cut_safety.currentData(),
                   "width_mm": round(self.width_mm, 3), "crop": self.crop.isChecked(),
                   "islands": self.islands.currentData(), "background": self.background.currentData()}
        return {f.name: values[f.name] for f in dataclasses.fields(StencilParams)}

    def _write_stencil(self, data: dict) -> None:
        for combo, name in ((self.mode, "mode"), (self.subject_mode, "subject"), (self.detail, "detail"),
                            (self.background_treatment, "background_treatment"), (self.stencil_look, "look"),
                            (self.cut_safety, "cut_safety"), (self.islands, "islands"), (self.background, "background")):
            combo.setCurrentIndex(combo.findData(data[name]))
        self.crop.setChecked(data["crop"])
        for name, widget in self.stencil_controls.items():
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(widget.findData(data[name]))
            else:
                widget.setValue(data[name])
        self.width_mm = data["width_mm"]
        self._units_changed()

    def _read_oil(self) -> dict:
        return {**{name: slider.value() for name, slider in self.strokes.items()},
                "technique": self.technique.currentData(), "brush": self.brush.currentData(), "palette": self.palette.currentData(),
                "background_treatment": self.oil_background.currentData(), "softness": self.softness.value(),
                "subject": self.subject_mode.currentData()}

    def _read_charcoal(self) -> dict:
        return {**{name: slider.value() for name, slider in self.sketch.items()},
                "paper": self.paper.currentData(), "stick": self.stick.currentData(),
                "background_treatment": self.oil_background.currentData(), "softness": self.softness.value(),
                "subject": self.subject_mode.currentData()}

    def _write_charcoal(self, data: dict) -> None:
        for name, slider in self.sketch.items():
            slider.setValue(data[name])
        self.paper.setCurrentIndex(self.paper.findData(data["paper"]))
        self.stick.setCurrentIndex(self.stick.findData(data["stick"]))
        self._name_look()

    def _read_pencil(self) -> dict:
        return {**{name: slider.value() for name, slider in self.pencil.items()},
                "paper": self.pencil_paper.currentData(), "pencil": self.pencil_color.currentData(),
                "background_treatment": self.oil_background.currentData(), "softness": self.softness.value(),
                "subject": self.subject_mode.currentData()}

    def _write_pencil(self, data: dict) -> None:
        for name, slider in self.pencil.items():
            slider.setValue(data[name])
        self.pencil_paper.setCurrentIndex(self.pencil_paper.findData(data["paper"]))
        self.pencil_color.setCurrentIndex(self.pencil_color.findData(data["pencil"]))
        self._name_look()

    def _write_background(self, data: dict) -> None:
        """Paintings and sketches share this choice. The subject is shared with stencils too, and set there."""
        self.oil_background.setCurrentIndex(self.oil_background.findData(data["background_treatment"]))
        self.softness.setValue(data["softness"])

    def _write_oil(self, data: dict) -> None:
        self.brush.setCurrentIndex(self.brush.findData(data["brush"]))
        self.palette.setCurrentIndex(self.palette.findData(data["palette"]))
        for name, slider in self.strokes.items():
            slider.setValue(data[name])
        self._name_look()
        self.technique.setCurrentIndex(self.technique.findData(data["technique"]))

    def parameters(self, method: str) -> dict:
        """The parameters to record for one run of the current style."""
        params = {styles.STENCIL: self._read_stencil, styles.OIL: self._read_oil, styles.CHARCOAL: self._read_charcoal,
                  styles.PENCIL: self._read_pencil}[self.current_style()]()
        if method == styles.AI:
            params["ai"] = self._read_ai()
        return params

    def ai_strengths(self) -> tuple[float, ...]:
        """The change amounts to run: one, or three to compare."""
        return THREE_STRENGTHS if self.three.isChecked() else (round(self.denoise.value(), 2),)

    def state(self) -> dict:
        self._ai_by_style[self._style] = self._read_ai()
        return {"style": self.current_style(), "method": self.current_method(),
                "variations": [self.variation_count.value(), self.variation_reach.currentData()],
                "guidance": self.guidance.toPlainText(), "stencil": self._read_stencil(),
                "oil": self._read_oil(), "charcoal": self._read_charcoal(), "pencil": self._read_pencil(),
                "ai": {k: dict(v) for k, v in self._ai_by_style.items()}}

    def restore(self, state: dict) -> None:
        """Apply saved settings; anything missing or unknown falls back to the defaults."""
        self._restoring = True
        ai = state.get("ai", {})
        self._ai_by_style = {s: {**default_ai(s), **ai.get(s, {})} for s in styles.AI_PRESETS}
        self._write_stencil({**default_stencil(), **upgrade(state.get("stencil", {}))})
        painting = {**dataclasses.asdict(OilParams()), **state.get("oil", {})}
        sketch = {**dataclasses.asdict(charcoal.CharcoalParams()), **state.get("charcoal", {})}
        self._write_oil(painting)
        self._write_charcoal(sketch)
        lines = {**dataclasses.asdict(pencil.PencilParams()), **state.get("pencil", {})}
        self._write_pencil(lines)
        self._write_background({styles.CHARCOAL: sketch, styles.PENCIL: lines}.get(state.get("style"), painting))
        self.guidance.setPlainText(state.get("guidance", ""))
        count, reach = state.get("variations", (10, variations.CLEAR))
        self.variation_count.setValue(count)
        self.variation_reach.setCurrentIndex(self.variation_reach.findData(reach))
        style, method = state.get("style", styles.STENCIL), state.get("method", styles.CLASSICAL)
        self._write_ai(self._ai_by_style[self._style])
        self.style_buttons.button(self.style_buttons.keys.index(style)).setChecked(True)
        if method == styles.CLASSICAL or self._ai_ready:
            self.method_buttons.button(self.method_buttons.keys.index(method)).setChecked(True)
        self._restoring = False
        self._refresh()

    def restore_run(self, data: dict) -> None:
        """Reuse the settings of an earlier run."""
        state = self.state()
        params = dict(data["parameters"])
        style = data["style"]
        ai = params.pop("ai", None)
        if ai:
            self.three.setChecked(False)
            state["ai"][style] = {"cfg": data.get("cfg") or default_ai(style)["cfg"], "from_strokes": False, "fidelity": FREE, "faces": 0,
                                  **ai, "seed": data.get("seed", ai["seed"])}
        if params:
            state[style] = params          # each style's settings are kept under its own name
            if style != styles.STENCIL and params.get("background_treatment", scene.KEEP) != scene.KEEP:
                state["stencil"]["subject"] = params["subject"]
        state.update(style=style, method=data["method"], guidance=data["user_guidance"])
        self.restore(state)
