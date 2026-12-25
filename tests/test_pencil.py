"""Simple pencil sketches. The AI tests use a stand-in for ComfyUI: they check this app's steps, not how an AI drawing looks."""

import dataclasses

import cv2
import numpy as np
import pytest
from conftest import COFFEE, FIXTURES
from PIL import Image
from scenes import fairy
from test_gui import idle, make_window, start
from test_things import paint

from app import styles
from app.core import variations
from app.core.imaging import load_rgb
from app.core.jobs import default_ai, default_parameters
from app.core.projects import COMPLETED
from app.faces import find, keep
from app.pipelines import pencil
from app.pipelines.pencil import PRESETS, PencilParams, Stroke, _flowing, _joined, process, recolored
from app.pipelines.stencil import AUTO
from app.widgets.controls import PENCIL_LOOKS, PENCIL_SLIDERS, pencil_applies
from app.widgets.history import summary

SIDE = 500


@pytest.fixture(scope="module")
def people():
    return load_rgb(FIXTURES / "made_up_people.jpg", 900)


def draw(photo, **params):
    return process(photo, PencilParams(**params), side=SIDE).rgb


def lines(photo, **params) -> float:
    """The part of the paper that is covered by lines."""
    return float((draw(photo, **{"line_width": 35, "pressure": 100, "pencil_grain": 0, **params}).mean(axis=2) < 180).mean())


def test_the_same_settings_give_the_same_drawing(people):
    assert np.array_equal(draw(people), draw(people))


@pytest.mark.parametrize("name", PRESETS)
def test_every_look_is_mostly_paper_with_clear_lines(people, name):
    drawn = draw(people, **PRESETS[name]).astype(int).mean(axis=2)
    paper = np.percentile(drawn, 95)
    assert (drawn < paper - 60).mean() > 0.008, "there are clear lines"
    assert (drawn < paper - 90).mean() < 0.25, "and a lot of paper"


@pytest.mark.parametrize("name, low, high", [(n, lo, hi) for n, _, _, _, lo, hi in PENCIL_SLIDERS])
def test_every_slider_changes_the_drawing(people, name, low, high):
    start = {"shading": 60} if name in ("shading_softness", "hatch_angle") else {}
    one, other = (draw(people, **{**start, name: v}) for v in (low, 90 if name == "hatch_angle" else high))
    assert np.abs(one.astype(int) - other).mean() > 0.15


@pytest.mark.parametrize("off", [{}, {"shading": 50, "shading_softness": 100}])
def test_hidden_sliders_have_no_effect(people, off):
    now = {**dataclasses.asdict(PencilParams()), **off}
    hidden = {name for name, *_ in PENCIL_SLIDERS} - pencil_applies(now)
    assert hidden
    before = draw(people, **now)
    for name in hidden:
        assert np.array_equal(draw(people, **{**now, name: 10}), before), name


def test_fewer_lines_when_asked_for(people):
    assert lines(people, detail=10) < 0.75 * lines(people, detail=95)
    assert lines(people, busy_areas=0) < lines(people, busy_areas=100)
    assert draw(people, shading=80).mean() < draw(people).mean() - 3


def test_lines_follow_the_edges_of_a_shape():
    photo = np.full((400, 400, 3), 235, np.uint8)
    cv2.circle(photo, (200, 200), 110, (60, 90, 150), -1, cv2.LINE_AA)
    drawn = process(photo, PencilParams(looseness=0), side=400).rgb.mean(axis=2)
    ys, xs = np.nonzero(drawn < 170)
    away = np.abs(np.hypot(xs - 200, ys - 200) - 110)
    assert len(xs) > 300 and np.percentile(away, 95) < 6
    around = np.unique(np.round(np.degrees(np.arctan2(ys - 200, xs - 200)) / 10))
    assert len(around) > 30, "nearly the whole circle is drawn"


def test_texture_is_left_out():
    rng = np.random.default_rng(3)
    noise = cv2.GaussianBlur(rng.integers(0, 255, (500, 500, 3), np.uint8), (0, 0), 1.2)
    photo = cv2.addWeighted(np.full_like(noise, 150), 0.6, noise, 0.4, 0)
    photo[150:350, 150:350] = photo[150:350, 150:350] // 3
    drawn = process(photo, PencilParams(simplify=70), side=500).rgb.mean(axis=2) < 170
    edge = np.zeros_like(drawn)
    edge[135:365, 135:365] = True
    edge[165:335, 165:335] = False
    assert drawn[edge].sum() > 3 * drawn[~edge].sum(), "the square is drawn, the noise mostly isn't"


def test_paths_that_go_on_in_the_same_direction_become_one_stroke():
    across = lambda a, b, y=50.0: Stroke(np.column_stack([np.arange(a, b, 1.0), np.full(b - a, y)]).astype(np.float32), 0.8)  # noqa: E731
    down = Stroke(np.column_stack([np.full(40, 52.0), np.arange(54, 94, 1.0)]).astype(np.float32), 0.8)
    joined = _joined([across(10, 50), across(54, 100), down])
    assert sorted(len(s.points) for s in joined) == [40, 86]


def test_scribbles_count_less_than_curves():
    t = np.linspace(0, 1, 200)
    arc = np.column_stack([100 * np.cos(3 * t), 100 * np.sin(3 * t)])
    scribble = np.column_stack([100 * t, 12 * np.sin(60 * t)])
    assert _flowing(arc, 24) > 0.9 > 0.6 > _flowing(scribble, 24)


def test_faces_get_eyes_and_a_mouth(people):
    drawn = process(people, PencilParams(pencil_grain=0), side=1400).rgb.mean(axis=2)
    scale = 1400 / max(people.shape[:2])
    for face in find.find(people):
        for spot in ((159, 145), (386, 374), (13, 14)):              # between the lids, and between the lips
            x, y = face.points[list(spot), :2].mean(0) * scale
            reach = int(face.size * scale * 0.09)
            around = drawn[int(y) - reach:int(y) + reach, int(x) - reach:int(x) + reach]
            assert (around < 190).mean() > 0.02


def test_colors_come_from_the_paper_and_the_pencil(people):
    drawn = draw(people, paper="cream", pencil="blue", pressure=100, line_width=80).reshape(-1, 3).astype(int)
    darkest = drawn[drawn.sum(1) < np.percentile(drawn.sum(1), 1)].mean(0)
    assert darkest[2] > darkest[0] + 40
    assert np.abs(np.median(drawn, axis=0) - pencil.PAPERS["cream"]).max() < 6


def test_only_the_subject_is_drawn():
    photo, parts = fairy()
    drawn = process(photo, PencilParams(pencil_grain=0), side=800, mask=parts["person"])
    mask = cv2.resize(parts["person"], drawn.rgb.shape[1::-1]) > 127
    away = cv2.dilate(mask.astype(np.uint8), np.ones((25, 25))) == 0
    paper = np.array(pencil.PAPERS["white"])
    assert np.abs(drawn.rgb[away].astype(int) - paper).max() < 3 and (drawn.clear[away][:, 3] == 0).all()
    rim = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3))) > 0
    near = cv2.dilate((drawn.rgb.mean(axis=2) < 200).astype(np.uint8), np.ones((9, 9))) > 0
    assert near[rim].mean() > 0.85, "the outline is closed"


@pytest.mark.parametrize("shape", [(60, 400), (400, 60), (40, 40)])
@pytest.mark.parametrize("fill", ["plain", "noise"])
def test_odd_pictures_work(shape, fill):
    photo = np.full((*shape, 3), 128, np.uint8) if fill == "plain" else np.random.default_rng(1).integers(0, 255, (*shape, 3), np.uint8)
    drawn = process(photo, PencilParams(shading=50, looseness=60), side=300, mask=np.full(shape, 255, np.uint8))
    assert max(drawn.rgb.shape) == 300 and drawn.clear.shape[2] == 4


def test_wrong_settings_are_refused():
    for wrong in ({"paper": "black"}, {"pencil": "green"}, {"shading": 101}, {"hatch_angle": 181}, {"subject": "nobody"}):
        with pytest.raises(ValueError):
            PencilParams(**wrong)


@pytest.mark.parametrize("stretch", [True, False])
def test_an_ai_drawing_gets_the_chosen_colors(stretch):
    ramp = np.repeat(np.linspace(0, 255, 256).astype(np.uint8)[None, :, None], 3, 2)
    out = recolored(ramp, PencilParams(pencil="sepia", paper="cream"), stretch)[0].astype(int)
    assert np.abs(out[0] - pencil.PENCILS["sepia"]).max() <= 1 and np.abs(out[-1] - pencil.PAPERS["cream"]).max() <= 1
    assert (np.diff(out.sum(1)) >= 0).all(), "brighter stays brighter"


def test_a_face_drawn_by_the_ai_is_set_in_as_lines(people):
    params = PencilParams()
    drawing = process(people, params, side=1024).rgb
    spot = keep.spots(people, drawing.shape[:2])[0]
    start = keep.close_up(spot, params)
    assert start.shape == (keep.SIDE, keep.SIDE, 3) and (start.mean(axis=2) > 235).mean() > 0.6
    out = keep.set_in(drawing, start, spot, 100, params)
    changed = np.abs(out.astype(int) - drawing).max(axis=2) > 12
    x, y, w, h = (v * drawing.shape[1 - n % 2] for n, v in enumerate(spot.square))
    ys, xs = np.nonzero(changed)
    assert len(xs) and xs.min() >= x - 1 and xs.max() <= x + w + 1 and ys.min() >= y - 1 and ys.max() <= y + h + 1


# ---- as a job -----------------------------------------------------------------------------


@pytest.fixture
def photo(project, scene_file):
    return project.import_paths([scene_file]).added[0]


@pytest.mark.parametrize("method", [styles.CLASSICAL, styles.AI])
def test_a_sketch_of_only_the_subject(settings, project, photo, known_subject, fake_comfy, method):
    run = paint(settings, project, photo, method, style=styles.PENCIL, subject=AUTO, background_treatment="remove", paper="cream")
    assert run.status == COMPLETED, run.data["error"]
    assert "pencil_sketch" in run.primary_output().name
    corner = load_rgb(run.primary_output())[:4, :4].astype(int)
    assert np.abs(corner - pencil.PAPERS["cream"]).max() < 6, "the background is bare paper"
    clear = np.asarray(Image.open(next(run.path("outputs").glob("*_transparent.png"))))
    assert clear[0, 0, 3] == 0 and 0.15 < (clear[..., 3] > 127).mean() < 0.8
    assert "background removed" in summary(run) and "graphite pencil" in summary(run)


def test_the_ai_starts_from_the_lines_or_the_photo(settings, project, photo, fake_comfy):
    for from_strokes in (True, False):
        run = paint(settings, project, photo, styles.AI, style=styles.PENCIL, ai={**default_ai(styles.PENCIL), "from_strokes": from_strokes})
        assert run.status == COMPLETED, run.data["error"]
        staged = load_rgb(run.path("inputs/staged.png")).astype(int)
        assert (np.median(staged) > 240) == from_strokes
        assert "pencil line drawing" in str(next(iter(reversed(fake_comfy.prompts.values()))))


def test_variations_differ_and_can_all_be_made(people):
    made = variations.think_up(styles.PENCIL, styles.CLASSICAL, default_parameters(styles.PENCIL, styles.CLASSICAL), 5, variations.CLEAR, 4)
    pictures = [draw(people, **v.params).astype(int) for v in made]
    assert len({v.label for v in made}) == 5
    assert min(np.abs(a - b).mean() for n, a in enumerate(pictures) for b in pictures[:n]) > 1


# ---- in the window ------------------------------------------------------------------------


@pytest.fixture
def window(qtbot, settings, tmp_path, known_subject, scene_file):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [scene_file, COFFEE])
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    w.controls.style_buttons.button(w.controls.style_buttons.keys.index(styles.PENCIL)).setChecked(True)
    yield w
    w.close()


def test_the_panel_shows_what_has_an_effect_and_remembers_it(window):
    c = window.controls
    shown = lambda name: c._pencil_rows[name][0].isRowVisible(c._pencil_rows[name][1])  # noqa: E731
    assert not c.pencil_box.isHidden() and c.oil_box.isHidden() and c.charcoal_box.isHidden() and c.stencil_box.isHidden()
    assert all(s.isHidden() for s in c.sketch_sections.values())
    assert c.pencil_look.currentData() == "clean" and not shown("hatch_angle")
    c.pencil["shading"].setValue(40)
    assert shown("hatch_angle") and c.pencil_look.currentData() == "custom"
    state = c.state()
    c.restore({})
    assert c.pencil["shading"].value() == 0
    c.restore(state)
    assert c.pencil["shading"].value() == 40 and c.current_style() == styles.PENCIL
    c.style_buttons.button(c.style_buttons.keys.index(styles.CHARCOAL)).setChecked(True)
    assert c.pencil_box.isHidden() and all(s.isHidden() for s in c.pencil_sections.values()) and not c.charcoal_box.isHidden()


def test_looks_set_the_sliders(window):
    c = window.controls
    assert set(PENCIL_LOOKS) == {*PRESETS, "custom"} and set(pencil.PENCILS) == {c.pencil_color.itemData(i) for i in range(c.pencil_color.count())}
    for name, look in PRESETS.items():
        c.pencil_paper.setCurrentIndex(c.pencil_paper.findData("white"))
        c.pencil_color.setCurrentIndex(c.pencil_color.findData("graphite"))
        c._apply_pencil_look(name)
        wanted = {**dataclasses.asdict(PencilParams(**look))}
        assert c.parameters(styles.CLASSICAL) | {"subject": wanted["subject"]} == wanted
        assert c.pencil_look.currentData() == name


def test_preview_process_and_reuse(qtbot, window):
    w, c = window, window.controls
    c.pencil_color.setCurrentIndex(c.pencil_color.findData("sepia"))
    c.pencil["looseness"].setValue(64)
    qtbot.waitUntil(lambda: w._preview is not None, timeout=60000)
    assert not w.project.runs, "a preview saves nothing"
    w.process_selected()
    idle(qtbot, w)
    run = next(iter(w.project.runs.values()))
    assert run.status == COMPLETED and run.primary_output().name == "pencil_sketch.png", run.data["error"]
    c.pencil["looseness"].setValue(1)
    c.style_buttons.button(c.style_buttons.keys.index(styles.STENCIL)).setChecked(True)
    w.reuse_settings(run)
    assert c.current_style() == styles.PENCIL and c.parameters(styles.CLASSICAL) == run.data["parameters"]
