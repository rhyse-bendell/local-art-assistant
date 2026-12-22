"""Transform panel: style, method, guidance and settings."""

import dataclasses

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
                               QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from .. import styles
from ..core.jobs import MAX_SEED, AIParams
from ..pipelines.oil import OilParams
from ..pipelines.stencil import StencilParams

BOTH = "both"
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


class ControlsPanel(QWidget):
    process_requested = Signal()
    cancel_requested = Signal()
    configure_ai = Signal()
    style_changed = Signal(str)

    def __init__(self, units: str = "in"):
        super().__init__()
        self._ai_by_style = {s: dataclasses.asdict(AIParams(denoise=p["denoise"]))
                             for s, p in styles.AI_PRESETS.items()}
        self._style = styles.STENCIL
        self._ai_ready = False
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)

        self.style_buttons = self._radio_group(layout, "Style", styles.STYLE_LABELS)
        self.method_buttons = self._radio_group(
            layout, "Method", {styles.CLASSICAL: "Classical (no AI)", styles.AI: "AI (local)", BOTH: "Both, to compare"})
        self.ai_note = QLabel(wordWrap=True)
        self.ai_button = QPushButton("Set up AI…")
        self.ai_button.clicked.connect(self.configure_ai)
        self.method_box.layout().addWidget(self.ai_note)
        self.method_box.layout().addWidget(self.ai_button)

        self.guidance_label = QLabel(wordWrap=True)
        self.guidance = QPlainTextEdit()
        self.guidance.setPlaceholderText("Optional, for example: bold black silhouettes; keep the dog's markings")
        self.guidance.setMaximumHeight(80)
        self.guidance.setTabChangesFocus(True)
        self.guidance.setAccessibleName("Guidance for AI")
        layout.addWidget(self.guidance_label)
        layout.addWidget(self.guidance)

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
        outer = QVBoxLayout(self)   # the action buttons stay visible below the scrolling settings
        outer.addWidget(scroll, 1)
        outer.addWidget(self.process_button)
        outer.addWidget(self.cancel_button)

        self.style_buttons.idToggled.connect(self._style_toggled)
        self.method_buttons.idToggled.connect(lambda _id, on: on and self._refresh())
        self.set_ai_status(False, "Checking the AI engine…")
        self.restore({})

    # ---- construction --------------------------------------------------------------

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

    def _build_basic(self, layout, units):
        self.stencil_box = QGroupBox("Stencil settings")
        form = QFormLayout(self.stencil_box)
        d = StencilParams()
        self.detail = _combo({"simplified": "Simplified", "balanced": "Balanced", "detailed": "Detailed"})
        self.width_mm = d.width_mm
        self.width = _spin(0.4, 39.3, 0.25, 3.0)
        self.units = _combo({"in": "inches", "mm": "mm"})
        self.width.valueChanged.connect(self._width_edited)
        self.units.currentIndexChanged.connect(self._units_changed)
        row = QHBoxLayout()
        row.addWidget(self.width, 1)
        row.addWidget(self.units)
        self.cut_safe = QCheckBox("Cut-safe stencil and SVG")
        self.cut_safe.setToolTip("Also makes a version with no loose pieces, ready to cut.")
        self.cut_safe.toggled.connect(lambda _on: self._refresh())
        self.islands = _combo({"bridge": "Join with bridges", "fill": "Fill in solid"})
        self.islands.setToolTip("Loose pieces are white areas completely surrounded by cut-out black.\n"
                                "Bridges keep them, held by thin strips. Fill cuts them away.")
        form.addRow("Detail", self.detail)
        form.addRow("Finished width", row)
        form.addRow(self.cut_safe)
        form.addRow("Loose pieces", self.islands)
        layout.addWidget(self.stencil_box)
        self.units.setCurrentIndex(self.units.findData(units))

        self.oil_box = QGroupBox("Oil paint effect settings")
        form = QFormLayout(self.oil_box)
        self.brush = _combo({"small": "Small", "medium": "Medium", "large": "Large"})
        vib_row, self.vibrance = _slider(-100, 100, 25)
        con_row, self.contrast = _slider(-100, 100, 10)
        form.addRow("Brush size", self.brush)
        form.addRow("Color vibrance", vib_row)
        form.addRow("Contrast", con_row)
        layout.addWidget(self.oil_box)

    def _build_advanced(self, layout):
        self.stencil_adv = QGroupBox("Stencil, advanced")
        form = QFormLayout(self.stencil_adv)
        edge_row, self.edge = _slider(0, 100, 50)
        self.stroke = _spin(0.2, 20, 0.1, 1.0, 1, " mm")
        self.min_detail = _spin(0.2, 20, 0.1, 1.0, 1, " mm")
        self.background = _combo({"transparent": "Transparent", "white": "White"})
        form.addRow("Edge sensitivity", edge_row)
        form.addRow("Line thickness", self.stroke)
        form.addRow("Smallest detail", self.min_detail)
        form.addRow("PNG background", self.background)
        layout.addWidget(self.stencil_adv)

        self.oil_adv = QGroupBox("Oil paint effect, advanced")
        form = QFormLayout(self.oil_adv)
        self.technique = _combo({"oil": "Oil paint", "soft": "Soft stylization"})
        form.addRow("Technique", self.technique)
        layout.addWidget(self.oil_adv)

        self.ai_adv = QGroupBox("AI, advanced")
        form = QFormLayout(self.ai_adv)
        self.denoise = _spin(0.05, 1.0, 0.05, 0.45)
        self.denoise.setToolTip("How far the AI may move away from your photo. Lower stays closer.")
        self.steps = QSpinBox(minimum=1, maximum=100, value=24)
        self.max_side = _combo({768: "768 px (less memory)", 1024: "1024 px"})
        self.random_seed = QCheckBox("Random seed", checked=True)
        self.seed = QDoubleSpinBox(decimals=0, maximum=MAX_SEED - 1, enabled=False)
        self.random_seed.toggled.connect(lambda on: self.seed.setEnabled(not on))
        self.negative = QPlainTextEdit(maximumHeight=70)
        self.negative.setTabChangesFocus(True)
        form.addRow("Change amount (denoise)", self.denoise)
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
        self.oil_box.setVisible(not stencil and classical)
        self.stencil_adv.setVisible(stencil and advanced)
        self.oil_adv.setVisible(not stencil and classical and advanced)
        self.ai_adv.setVisible(ai and advanced)
        self.islands.setEnabled(self.cut_safe.isChecked())
        self.negative.setPlaceholderText(styles.AI_PRESETS[self.current_style()]["negative"])
        self.guidance_label.setText(
            "Guidance for the AI" if ai else
            "Guidance (saved as a note; Classical doesn't use it)")

    def set_busy(self, busy: bool):
        self.cancel_button.setEnabled(busy)

    # ---- settings in and out -------------------------------------------------------

    def _read_ai(self) -> dict:
        return {"denoise": round(self.denoise.value(), 2), "steps": self.steps.value(),
                "seed": None if self.random_seed.isChecked() else int(self.seed.value()),
                "max_side": self.max_side.currentData(), "negative": self.negative.toPlainText().strip()}

    def _write_ai(self, data: dict) -> None:
        self.denoise.setValue(data["denoise"])
        self.steps.setValue(data["steps"])
        self.random_seed.setChecked(data["seed"] is None)
        self.seed.setValue(data["seed"] or 0)
        self.max_side.setCurrentIndex(self.max_side.findData(data["max_side"]))
        self.negative.setPlainText(data["negative"])

    def _read_stencil(self) -> dict:
        return {"detail": self.detail.currentData(), "edge_sensitivity": self.edge.value(),
                "stroke_mm": round(self.stroke.value(), 2), "width_mm": round(self.width_mm, 3),
                "min_detail_mm": round(self.min_detail.value(), 2), "islands": self.islands.currentData(),
                "background": self.background.currentData(), "cut_safe": self.cut_safe.isChecked()}

    def _write_stencil(self, data: dict) -> None:
        self.detail.setCurrentIndex(self.detail.findData(data["detail"]))
        self.edge.setValue(data["edge_sensitivity"])
        self.stroke.setValue(data["stroke_mm"])
        self.width_mm = data["width_mm"]
        self._units_changed()
        self.min_detail.setValue(data["min_detail_mm"])
        self.islands.setCurrentIndex(self.islands.findData(data["islands"]))
        self.background.setCurrentIndex(self.background.findData(data["background"]))
        self.cut_safe.setChecked(data["cut_safe"])

    def _read_oil(self) -> dict:
        return {"brush": self.brush.currentData(), "vibrance": self.vibrance.value(),
                "contrast": self.contrast.value(), "technique": self.technique.currentData()}

    def _write_oil(self, data: dict) -> None:
        self.brush.setCurrentIndex(self.brush.findData(data["brush"]))
        self.vibrance.setValue(data["vibrance"])
        self.contrast.setValue(data["contrast"])
        self.technique.setCurrentIndex(self.technique.findData(data["technique"]))

    def parameters(self, method: str) -> dict:
        """The parameters to record for one run of the current style."""
        stencil = self.current_style() == styles.STENCIL
        params = self._read_stencil() if stencil else ({} if method == styles.AI else self._read_oil())
        if method == styles.AI:
            params["ai"] = self._read_ai()
        return params

    def state(self) -> dict:
        self._ai_by_style[self._style] = self._read_ai()
        return {"style": self.current_style(), "method": self.current_method(),
                "guidance": self.guidance.toPlainText(), "stencil": self._read_stencil(),
                "oil": self._read_oil(), "ai": {k: dict(v) for k, v in self._ai_by_style.items()}}

    def restore(self, state: dict) -> None:
        """Apply saved settings; anything missing or unknown falls back to the defaults."""
        ai = state.get("ai", {})
        self._ai_by_style = {s: {**dataclasses.asdict(AIParams(denoise=p["denoise"])), **ai.get(s, {})}
                             for s, p in styles.AI_PRESETS.items()}
        self._write_stencil({**dataclasses.asdict(StencilParams()), **state.get("stencil", {})})
        self._write_oil({**dataclasses.asdict(OilParams()), **state.get("oil", {})})
        self.guidance.setPlainText(state.get("guidance", ""))
        style, method = state.get("style", styles.STENCIL), state.get("method", styles.CLASSICAL)
        self._write_ai(self._ai_by_style[self._style])
        self.style_buttons.button(self.style_buttons.keys.index(style)).setChecked(True)
        if method == styles.CLASSICAL or self._ai_ready:
            self.method_buttons.button(self.method_buttons.keys.index(method)).setChecked(True)
        self._refresh()

    def restore_run(self, data: dict) -> None:
        """Reuse the settings of an earlier run."""
        state = self.state()
        params = dict(data["parameters"])
        style = data["style"]
        ai = params.pop("ai", None)
        if ai:
            state["ai"][style] = {**ai, "seed": data.get("seed", ai["seed"])}
        if params:
            state["stencil" if style == styles.STENCIL else "oil"] = params
        state.update(style=style, method=data["method"], guidance=data["user_guidance"])
        self.restore(state)
