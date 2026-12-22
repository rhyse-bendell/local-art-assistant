import numpy as np
import pytest
from conftest import CAT, COFFEE

from app.core.imaging import load_rgb
from app.pipelines import oil, painter


@pytest.mark.parametrize("photo", [CAT, COFFEE])
@pytest.mark.parametrize("technique", ["strokes", "oil", "soft"])
def test_a08_visible_repeatable_colour_change(photo, technique):
    rgb = load_rgb(photo)
    params = oil.OilParams(technique=technique)
    first, _ = oil.process(rgb, params, side=max(rgb.shape))
    second, _ = oil.process(rgb, params, side=max(rgb.shape))
    assert np.array_equal(first, second)
    assert first.shape == rgb.shape
    assert np.abs(first.astype(int) - rgb.astype(int)).mean() > 2
    assert first.std(axis=2).mean() > 5  # still in colour


def test_settings_matter():
    rgb = load_rgb(CAT)
    base = oil.process(rgb, oil.OilParams(technique="oil"))[0].astype(int)
    for other in ({"brush": "large"}, {"vibrance": 80}, {"contrast": -40}, {"brightness": 60}):
        assert np.abs(oil.process(rgb, oil.OilParams(technique="oil", **other))[0].astype(int) - base).mean() > 1


@pytest.mark.parametrize("name", list(vars(painter.PainterParams())))
def test_every_brushwork_slider_changes_the_painting(name):
    rgb = load_rgb(CAT)
    low, high = (painter.process(rgb, painter.PainterParams(**{name: v}), side=400)[0].astype(int) for v in (0, 100))
    assert np.abs(low - high).mean() > 1


@pytest.mark.parametrize("look", list(painter.PRESETS))
def test_looks_keep_the_picture_recognisable(look):
    import cv2
    rgb = load_rgb(COFFEE)
    painted, _ = painter.process(rgb, painter.PainterParams(**painter.PRESETS[look]), side=600)
    small = [cv2.cvtColor(cv2.resize(p, (48, 32), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).ravel()
             for p in (rgb, painted)]
    assert np.corrcoef(*small)[0, 1] > 0.95


def test_flat_tiny_and_narrow_pictures():
    for shape in ((1, 1, 3), (3, 400, 3), (300, 200, 3)):
        painted, _ = painter.process(np.full(shape, 200, np.uint8), painter.PainterParams(), side=300)
        assert painted.dtype == np.uint8


def test_slider_ranges_are_enforced():
    with pytest.raises(ValueError, match="Stroke size"):
        oil.OilParams(stroke_size=101)


def test_checkpoint_can_stop_the_work():
    def stop():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        oil.process(load_rgb(CAT), oil.OilParams(), stop)
