import numpy as np
import pytest
from conftest import CAT, COFFEE

from app.core.imaging import load_rgb
from app.pipelines import oil


@pytest.mark.parametrize("photo", [CAT, COFFEE])
@pytest.mark.parametrize("technique", ["oil", "soft"])
def test_a08_visible_repeatable_colour_change(photo, technique):
    rgb = load_rgb(photo)
    params = oil.OilParams(technique=technique)
    first, _ = oil.process(rgb, params)
    second, _ = oil.process(rgb, params)
    assert np.array_equal(first, second)
    assert first.shape == rgb.shape
    assert np.abs(first.astype(int) - rgb.astype(int)).mean() > 2
    assert first.std(axis=2).mean() > 5  # still in colour


def test_settings_matter():
    rgb = load_rgb(CAT)
    base = oil.process(rgb, oil.OilParams())[0].astype(int)
    for other in ({"brush": "large"}, {"vibrance": 80}, {"contrast": -40}):
        assert np.abs(oil.process(rgb, oil.OilParams(**other))[0].astype(int) - base).mean() > 1


def test_checkpoint_can_stop_the_work():
    def stop():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        oil.process(load_rgb(CAT), oil.OilParams(), stop)
