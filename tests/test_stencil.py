import cv2
import numpy as np
import pytest
from conftest import CAT, COFFEE

from app.core.imaging import load_rgb
from app.pipelines import stencil
from app.pipelines.stencil import StencilParams
from app.pipelines.stencil_validation import island_count, small_features


def rings():
    """Line art with three enclosed white islands: large, medium and nested."""
    art = np.full((900, 1600), 255, np.uint8)
    cv2.circle(art, (400, 450), 300, 0, 60)
    cv2.circle(art, (400, 450), 120, 0, 50)
    cv2.rectangle(art, (1000, 200), (1400, 700), 0, 70)
    assert island_count(art) == 3
    return art


@pytest.mark.parametrize("photo", [CAT, COFFEE])
@pytest.mark.parametrize("detail", ["simplified", "balanced", "detailed"])
def test_a04_photo_gives_pure_black_and_white(photo, detail):
    result = stencil.process(load_rgb(photo), StencilParams(detail=detail))
    assert set(np.unique(result.line_art)) == {0, 255}
    assert set(np.unique(result.cut_safe)) == {0, 255}
    assert island_count(result.cut_safe) == 0
    assert result.svg and result.warnings["small_features"] == 0


@pytest.mark.parametrize("mode", ["fill", "bridge"])
def test_a05_known_islands_are_removed_and_counted(mode):
    art = rings()
    mask, _, warnings = stencil.make_cut_safe(art, StencilParams(islands=mode))
    assert island_count(mask) == 0
    assert warnings["enclosed_islands_found"] == 3
    if mode == "fill":
        assert warnings["enclosed_islands_removed"] == 3 and warnings["island_bridges_added"] == 0
        assert mask[450, 400] == 0 and mask[450, 1200] == 0
    else:
        assert warnings["island_bridges_added"] == 3 and warnings["enclosed_islands_removed"] == 0
        assert mask[450, 400] == 255 and mask[450, 1200] == 255


def test_bridges_are_as_wide_as_the_smallest_detail():
    params = StencilParams(islands="bridge", min_detail_mm=2.0)
    mask, _, _ = stencil.make_cut_safe(rings(), params)
    pixels = int(2.0 * 1600 / 76.2)
    # Eroding the material by just under half the bridge width must not break it apart.
    size = int(pixels * 0.8) | 1
    padded = np.pad(mask, size, constant_values=255)
    slim = cv2.erode(padded, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    assert island_count(slim) == 0


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("mode", ["fill", "bridge"])
def test_random_blobs_never_leave_islands(seed, mode):
    noise = np.random.default_rng(seed).normal(size=(500, 700)).astype(np.float32)
    art = np.where(cv2.GaussianBlur(noise, (0, 0), 9) > 0, 255, 0).astype(np.uint8)
    params = StencilParams(islands=mode, min_detail_mm=1.5)
    mask, _, _ = stencil.make_cut_safe(art, params)
    assert island_count(mask) == 0
    stencil.vectorize(mask, params, "t")  # raises if the outline adds an island or drifts


def test_corner_contact_counts_as_an_island():
    mask = np.zeros((10, 10), np.uint8)
    mask[0:3, 0:3] = 255     # touches the border
    mask[3:6, 3:6] = 255     # touches the first square only at a corner
    assert island_count(mask) == 1


def test_small_features_are_counted_by_width():
    mask = np.full((200, 200), 255, np.uint8)
    mask[20:22, 10:190] = 0      # long but only 2 px thick
    mask[100:160, 100:160] = 0
    assert small_features(mask, 10) == 1


def test_thin_lines_are_widened_not_lost():
    art = np.full((1000, 1600), 255, np.uint8)
    cv2.line(art, (200, 500), (1400, 500), 0, 5)
    mask, _, _ = stencil.make_cut_safe(art, StencilParams())
    column = mask[:, 800]
    assert 18 <= np.count_nonzero(column == 0) <= 26   # 1 mm is 21 px here


def test_blank_and_black_photos_dont_crash():
    for value in (0, 255):
        result = stencil.process(np.full((50, 80, 3), value, np.uint8), StencilParams())
        assert island_count(result.cut_safe) == 0


def test_same_input_same_output():
    photo = load_rgb(CAT)
    first, second = (stencil.process(photo, StencilParams()) for _ in range(2))
    assert np.array_equal(first.cut_safe, second.cut_safe) and first.svg == second.svg


@pytest.mark.parametrize("bad", [{"detail": "x"}, {"width_mm": 0}, {"min_detail_mm": 50}, {"islands": "x"}])
def test_impossible_settings_are_refused(bad):
    with pytest.raises(ValueError):
        StencilParams(**bad)
