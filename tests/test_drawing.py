"""Silhouettes, stencils and line art, drawn from a scene whose subject is known exactly."""

import dataclasses
import re

import cv2
import numpy as np
import pytest
from scenes import fairy

from app.pipelines import stencil, stencil_presets
from app.pipelines.stencil import DETAILED, LINE_ART, MANUAL, SILHOUETTE, WHOLE, StencilParams
from app.pipelines.stencil_validation import island_count
from app.widgets.controls import STENCIL_CONTROLS, applicable

SIDE = 700


def draw(mask="all", side=SIDE, vector=False, **settings):
    photo, masks = fairy()
    params = StencilParams(**{"subject": MANUAL if mask else WHOLE, "crop": False, **settings})
    return stencil.process(photo, params, mask=masks[mask] if mask else None, side=side, vector=vector)


def ink(result):
    return (result.line_art if result.cut_safe is None else result.cut_safe) == 0


def at_size(mask, picture):
    return cv2.resize(mask, picture.shape[::-1], interpolation=cv2.INTER_AREA) > 127


@pytest.mark.parametrize("mode", [SILHOUETTE, DETAILED, LINE_ART])
def test_leaves_leave_no_marks_outside_the_mask(mode):
    drawn = ink(draw(mode=mode, cut_safety="off"))
    near = cv2.dilate(at_size(fairy()[1]["all"], drawn).astype(np.uint8), np.ones((17, 17))) > 0   # half an outline
    assert drawn.any() and not (drawn & ~near).any()
    leaves = ink(draw(mask=None, mode=mode, cut_safety="off")) & ~near
    assert leaves.mean() > 0.05, "without a mask, the leaves are drawn too"


def test_silhouette_is_the_outer_shape_only():
    """The outline follows the subject. Eyes, folds and other inner contours are left out."""
    drawn = ink(draw(mode=SILHOUETTE, interior_detail=0, cut_safety="off"))
    truth = at_size(fairy()[1]["all"], drawn)
    assert (drawn & truth).sum() / (drawn | truth).sum() > 0.96
    opened = ink(draw(mode=SILHOUETTE, interior_detail=70, cut_safety="off"))
    inside = cv2.erode(truth.astype(np.uint8), np.ones((15, 15))) > 0
    assert drawn[inside].mean() > 0.99 > opened[inside].mean() + 0.02, "openings are drawn only when asked for"


def test_the_three_modes_are_different_drawings():
    amount = {}
    drawings = {m: ink(draw(mode=m, cut_safety="off")) for m in (SILHOUETTE, DETAILED, LINE_ART)}
    for mode, drawn in drawings.items():
        amount[mode] = drawn.mean()
    assert amount[SILHOUETTE] > amount[DETAILED] > amount[LINE_ART] * 1.3 > 0
    lines = drawings[LINE_ART].astype(np.uint8)
    assert cv2.distanceTransform(lines, cv2.DIST_L2, 3).max() < SIDE / 60, "line art has lines, not filled areas"


def test_wings_and_staff_stay_when_they_are_in_the_mask():
    parts = fairy()[1]["accessories"]
    whole, person = (ink(draw(mask=m, mode=SILHOUETTE, interior_detail=0, cut_safety="off")) for m in ("all", "person"))
    parts = at_size(parts, whole) & ~at_size(fairy()[1]["person"], whole)
    assert whole[parts].mean() > 0.9 and person[parts].mean() < 0.1


@pytest.mark.parametrize("mode", [SILHOUETTE, DETAILED, LINE_ART])
def test_every_control_that_is_offered_changes_the_picture(mode):
    base = {"mode": mode, "crop": True, "cut_safety": "moderate", "shadows": 70, "min_island_mm": 4.0, "line_smooth": 40}
    now = {**dataclasses.asdict(StencilParams(subject=MANUAL)), **base}
    before = ink(draw(**base))
    dead = []
    for name, _part, _label, _tip, options in STENCIL_CONTROLS:
        if name not in applicable(now):
            continue
        tries = list(options) if isinstance(options, dict) else [options[0], options[1]]
        changed = False
        for value in tries:
            try:
                after = ink(draw(**{**base, name: value}))
            except ValueError:             # too large for this width, which the panel says as well
                after = ink(draw(**{**base, name: 3.0}))
            changed |= after.shape != before.shape or (after != before).any()
        if not changed:
            dead.append(name)
    assert not dead, f"these do nothing in {mode}"


def test_other_choices_change_the_picture():
    before = ink(draw(cut_safety="off"))
    for change in ({"detail": "very_simple"}, {"detail": "very_detailed"}, {"look": "woodcut"}, {"look": "storybook"},
                   {"look": "bold"}, {"background_treatment": "keep"}, {"background_treatment": "simplify"}):
        after = ink(draw(cut_safety="off", **change))
        assert (after != before).mean() > 0.004, change


def test_more_detail_means_more_marks():
    def outlines(level):
        drawn = ink(draw(detail=level, cut_safety="off", side=1200)).astype(np.uint8)
        return cv2.morphologyEx(drawn, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).sum()
    assert outlines("very_simple") < outlines("balanced") < outlines("very_detailed")


def test_thickness_is_in_millimeters():
    """The same line is twice as wide in pixels when the finished piece is half as wide."""
    def outline(width_mm):
        drawn = ink(draw(mode=LINE_ART, line_density=0, shadows=0, outer_mm=1.0, width_mm=width_mm, cut_safety="off", line_character="even",
                          side=1600))
        return 2 * np.percentile(cv2.distanceTransform(drawn.astype(np.uint8), cv2.DIST_L2, 5)[drawn], 98)
    big, small = outline(150), outline(75)
    assert 1.6 < small / big < 2.4


@pytest.mark.parametrize("preset", stencil_presets.PRESETS)
def test_presets_make_valid_files(preset):
    defaults = dataclasses.asdict(StencilParams(subject=MANUAL, crop=False))
    settings = stencil_presets.settings(preset, defaults, defaults)
    result = draw(side=1000, vector=True, **settings)
    assert stencil_presets.matching(settings, defaults) == preset
    assert "empty" not in result.warnings and "mostly_black" not in result.warnings
    if settings["cut_safety"] == "off":
        assert result.cut_safe is None
        return
    assert island_count(result.cut_safe) == result.warnings["loose_pieces_left"] == 0
    assert result.warnings["svg_match"] > 0.98
    size = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', result.svg)
    assert float(size[1]) == pytest.approx(settings["width_mm"], abs=0.01)
    height, width = result.cut_safe.shape
    assert float(size[2]) == pytest.approx(settings["width_mm"] * height / width, abs=0.05)
    assert "<image" not in result.svg and "stroke-width" not in result.svg


@pytest.mark.parametrize("strategy", ["shortest", "vertical", "double"])
def test_bridges_hold_every_loose_piece(strategy):
    result = draw(bridge_strategy=strategy, min_island_mm=1.0)
    assert result.warnings["island_bridges_added"] > 0 and island_count(result.cut_safe) == 0


def test_double_uses_more_bridges_than_shortest():
    art = np.full((600, 600), 255, np.uint8)
    cv2.circle(art, (300, 300), 200, 0, 60)
    counts = {s: stencil.finish(art, StencilParams(bridge_strategy=s), vector=False).warnings["island_bridges_added"]
              for s in ("shortest", "double")}
    assert counts == {"shortest": 1, "double": 2}


def test_line_art_can_be_made_cut_safe_afterwards():
    art = draw(mode=LINE_ART, cut_safety="off").line_art
    kept = art.copy()
    made = stencil.finish(art, StencilParams(mode=LINE_ART, cut_safety="strong", **stencil.CUT_LEVELS["strong"]))
    assert (art == kept).all() and island_count(made.cut_safe) == 0 and made.svg


def test_preview_looks_like_the_full_result():
    small, large = ink(draw(side=600, cut_safety="off")), ink(draw(side=1600, cut_safety="off"))
    large = cv2.resize(large.astype(np.uint8) * 255, small.shape[::-1], interpolation=cv2.INTER_AREA) > 127
    assert (small == large).mean() > 0.9


def test_empty_or_missing_masks_are_explained():
    photo, _ = fairy()
    with pytest.raises(ValueError, match="mask is empty"):
        stencil.process(photo, StencilParams(subject=MANUAL), mask=np.zeros(photo.shape[:2], np.uint8))
    with pytest.raises(ValueError, match="no subject mask"):
        stencil.process(photo, StencilParams(subject=MANUAL))


def test_settings_from_before_modes_existed_still_load():
    old = {"detail": "detailed", "width_mm": 100.0, "min_detail_mm": 1.4, "balance": 10, "cut_safe": True, "islands": "fill",
           "background": "white", "something_gone": 3}
    new = StencilParams.from_saved(old)
    assert (new.mode, new.subject, new.cut_safety, new.bridge_mm, new.islands) == (DETAILED, WHOLE, "moderate", 1.4, "fill")
    assert StencilParams.from_saved({**old, "cut_safe": False}).cut_safety == "off"
    assert StencilParams.from_saved(dataclasses.asdict(new)) == new
