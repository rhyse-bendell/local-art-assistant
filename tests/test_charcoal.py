"""Charcoal sketches. The AI tests use a stand-in for ComfyUI: they check this app's steps, not how an AI drawing looks."""

import dataclasses

import numpy as np
import pytest
from conftest import CAT, COFFEE
from PIL import Image
from scenes import fairy
from test_gui import idle, make_window, start
from test_things import paint

from app import styles
from app.core.imaging import load_rgb
from app.core.jobs import default_ai
from app.core.projects import COMPLETED
from app.pipelines import charcoal
from app.pipelines.charcoal import PRESETS, CharcoalParams, process, recolored
from app.pipelines.stencil import AUTO, WHOLE
from app.widgets.controls import CHARCOAL_LOOKS, CHARCOAL_SLIDERS, charcoal_applies
from app.widgets.history import summary

SIDE = 400


@pytest.fixture(scope="module")
def cat():
    return load_rgb(CAT, SIDE)


def draw(photo, **params):
    return process(photo, CharcoalParams(**params), side=SIDE).rgb


def test_the_same_settings_give_the_same_drawing(cat):
    assert np.array_equal(draw(cat), draw(cat))


@pytest.mark.parametrize("name", PRESETS)
def test_every_look_is_a_drawing_with_lights_and_darks(cat, name):
    drawn = draw(cat, **PRESETS[name])
    assert max(drawn.shape) == SIDE and drawn.std() > 20
    light, dark = np.percentile(drawn, (97, 3))
    assert light - dark > 90


@pytest.mark.parametrize("name, low, high", [(n, lo, hi) for n, _, _, _, lo, hi in CHARCOAL_SLIDERS])
def test_every_slider_changes_the_drawing(cat, name, low, high):
    start = PRESETS["chalk"] if name in ("chalk", "grain_size") else {}
    # An angle of 180 is the same as 0, so that one is compared with upright.
    one, other = (draw(cat, **{**start, name: v}) for v in (low, 90 if name == "hatch_angle" else high))
    assert np.abs(one.astype(int) - other).mean() > 0.4


@pytest.mark.parametrize("off", [{"outline": 0}, {"shading": 0}, {"paper": "black"}, {"paper_grain": 0},
                                 {"outline": 0, "shading": 0, "paper_grain": 0, "chalk": 50, "paper": "kraft"}])
def test_hidden_sliders_have_no_effect(cat, off):
    now = {**dataclasses.asdict(CharcoalParams()), **off}
    before = draw(cat, **now)
    shown = charcoal_applies(now)
    for name, _, _, _, low, high in CHARCOAL_SLIDERS:
        if name not in shown:
            for value in (low, high):
                assert np.array_equal(draw(cat, **{**now, name: value}), before), name


def test_shading_and_brightness_go_the_right_way(cat):
    assert draw(cat, shading=90).mean() < draw(cat, shading=20).mean() - 10
    assert draw(cat, brightness=60).mean() > draw(cat, brightness=-60).mean() + 10
    assert draw(cat, highlights=90).mean() > draw(cat, highlights=0).mean() + 5


def test_colors_come_from_the_paper_and_the_charcoal(cat):
    red = draw(cat, stick="sanguine").reshape(-1, 3)
    darkest = red[red.sum(1) < np.percentile(red.sum(1), 5)].mean(0)
    assert darkest[0] > darkest[2] + 60
    assert np.abs(draw(cat, paper="black", shading=0, outline=0, dust=0) - np.array(charcoal.PAPERS["black"])).max() < 6


def test_only_the_subject_is_drawn():
    photo, parts = fairy()
    drawn = process(photo, CharcoalParams(dust=0), side=800, mask=parts["person"])
    away = np.zeros(drawn.clear.shape[:2], bool)
    away[:20, :20] = True
    paper = np.array(charcoal.PAPERS["white"])
    assert np.abs(drawn.rgb[away] - paper).max() < 6 and (drawn.clear[away][:, 3] == 0).all()
    solid = drawn.clear[..., 3] > 127
    assert 0.05 < solid.mean() < 0.8 and drawn.rgb[solid].std() > 20


def test_wrong_settings_are_refused():
    for wrong in ({"paper": "blue"}, {"shading": 101}, {"contrast": -101}, {"subject": "nobody"}):
        with pytest.raises(ValueError):
            CharcoalParams(**wrong)


@pytest.mark.parametrize("stretch", [True, False])
def test_an_ai_drawing_gets_the_chosen_colors(stretch):
    ramp = np.repeat(np.linspace(0, 255, 256).astype(np.uint8)[None, :, None], 3, 2)
    out = recolored(ramp, CharcoalParams(stick="sepia", paper="cream"), stretch)[0].astype(int)
    assert np.abs(out[0] - charcoal.STICKS["sepia"]).max() <= 1
    assert (np.diff(out.sum(1)) >= 0).all(), "brighter stays brighter"
    colored = recolored(np.dstack([ramp[..., 0], ramp[..., 0] * 0, ramp[..., 0]]), CharcoalParams(), stretch)
    assert np.ptp(colored.astype(int), axis=2).max() < 8, "no color is left"


# ---- as a job -----------------------------------------------------------------------------


@pytest.fixture
def photo(project, scene_file):
    return project.import_paths([scene_file]).added[0]


@pytest.mark.parametrize("method", [styles.CLASSICAL, styles.AI])
def test_a_sketch_of_only_the_subject(settings, project, photo, known_subject, fake_comfy, method):
    run = paint(settings, project, photo, method, style=styles.CHARCOAL, subject=AUTO, background_treatment="remove",
                paper="cream", dust=0)
    assert run.status == COMPLETED, run.data["error"]
    assert "charcoal_sketch" in run.primary_output().name
    corner = load_rgb(run.primary_output())[:4, :4].astype(int)
    assert np.abs(corner - charcoal.PAPERS["cream"]).max() < 6, "the background is bare paper"
    clear = np.asarray(Image.open(next(run.path("outputs").glob("*_transparent.png"))))
    assert clear[0, 0, 3] == 0 and 0.15 < (clear[..., 3] > 127).mean() < 0.8
    assert "background removed" in summary(run) and "cream paper" in summary(run)


def test_the_ai_starts_from_the_drawing_or_the_photo(settings, project, photo, fake_comfy):
    for from_strokes in (True, False):
        run = paint(settings, project, photo, styles.AI, style=styles.CHARCOAL,
                    ai={**default_ai(styles.CHARCOAL), "from_strokes": from_strokes})
        assert run.status == COMPLETED, run.data["error"]
        staged = load_rgb(run.path("inputs/staged.png")).astype(int)
        assert (np.ptp(staged, axis=2).max() < 12) == from_strokes
        assert "charcoal" in str(next(iter(reversed(fake_comfy.prompts.values()))))


# ---- in the window ------------------------------------------------------------------------


@pytest.fixture
def window(qtbot, settings, tmp_path, known_subject, scene_file):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [scene_file, COFFEE])
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    w.controls.style_buttons.button(w.controls.style_buttons.keys.index(styles.CHARCOAL)).setChecked(True)
    yield w
    w.close()


def test_only_sliders_with_an_effect_are_shown(window):
    c = window.controls
    shown = lambda name: c._sketch_rows[name][0].isRowVisible(c._sketch_rows[name][1])  # noqa: E731
    assert not c.charcoal_box.isHidden() and c.oil_box.isHidden() and c.stencil_box.isHidden()
    assert all(shown(name) for name in c.sketch)
    c.sketch["shading"].setValue(0)
    assert not shown("smudging") and shown("outline")
    c.paper.setCurrentIndex(c.paper.findData("black"))
    assert not shown("chalk") and not c.charcoal_form.isRowVisible(c.stick)
    c.style_buttons.button(c.style_buttons.keys.index(styles.OIL)).setChecked(True)
    assert c.charcoal_box.isHidden() and all(s.isHidden() for s in c.sketch_sections.values()) and not c.oil_box.isHidden()


def test_looks_set_the_sliders(window):
    c = window.controls
    assert set(CHARCOAL_LOOKS) == {*PRESETS, "custom"}
    for name in PRESETS:
        c.sketch_look.setCurrentIndex(c.sketch_look.findData(name))
        c._apply_sketch_look(name)
        assert c.preset_name() == name
        params = c.parameters(styles.CLASSICAL)
        assert all(params[k] == v for k, v in PRESETS[name].items())
    c.sketch["dust"].setValue(77)
    assert c.preset_name() == "custom"


def test_preview_process_and_reuse(qtbot, window):
    w, c = window, window.controls
    c.stick.setCurrentIndex(c.stick.findData("sepia"))
    c.oil_background.setCurrentIndex(c.oil_background.findData("remove"))
    c.sketch["smudging"].setValue(64)
    qtbot.waitUntil(lambda: w._preview is not None, timeout=30000)
    assert not w.project.runs, "a preview saves nothing"
    w.process_selected()
    idle(qtbot, w)
    run = next(iter(w.project.runs.values()))
    assert run.status == COMPLETED and run.data["mask"]["kind"] == AUTO, run.data["error"]
    c.oil_background.setCurrentIndex(0)
    c.sketch["smudging"].setValue(1)
    c.style_buttons.button(c.style_buttons.keys.index(styles.STENCIL)).setChecked(True)
    w.reuse_settings(run)
    now = c.parameters(styles.CLASSICAL)
    assert c.current_style() == styles.CHARCOAL and now == run.data["parameters"]
    c.choose_subject(WHOLE)
    state = c.state()
    c.restore(state)
    assert c.state() == state
