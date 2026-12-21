import re

import numpy as np
import pytest
from conftest import CAT
from PySide6.QtCore import QByteArray, QRectF
from PySide6.QtGui import QImage, QPainter

from app.core.imaging import load_rgb
from app.pipelines import stencil, svg
from app.pipelines.stencil import StencilParams
from app.pipelines.stencil_validation import agreement, island_count


def qt_render(text, shape):
    """Render with Qt's SVG engine, which shares no code with ours."""
    from PySide6.QtSvg import QSvgRenderer
    renderer = QSvgRenderer(QByteArray(text.encode()))
    assert renderer.isValid()
    image = QImage(shape[1], shape[0], QImage.Format.Format_Grayscale8)
    image.fill(255)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, shape[1], shape[0]))
    painter.end()
    data = np.frombuffer(image.constBits(), np.uint8).reshape(shape[0], image.bytesPerLine())[:, :shape[1]]
    return np.where(data < 128, 0, 255).astype(np.uint8)


@pytest.fixture(scope="module")
def result():
    return stencil.process(load_rgb(CAT), StencilParams())


def test_a06_svg_is_real_vector_art_matching_the_png(result, qapp):
    assert "<image" not in result.svg and "base64" not in result.svg
    assert result.svg.count("<path") > 5
    rendered = qt_render(result.svg, result.cut_safe.shape)
    assert agreement(result.cut_safe, rendered) > 0.97
    assert island_count(rendered) == 0


@pytest.mark.parametrize("width", [76.2, 150.0, 300.0])
def test_a07_physical_size(width):
    result = stencil.process(load_rgb(CAT), StencilParams(width_mm=width))
    w = float(re.search(r'width="([\d.]+)mm"', result.svg).group(1))
    h = float(re.search(r'height="([\d.]+)mm"', result.svg).group(1))
    box = [float(v) for v in re.search(r'viewBox="([^"]+)"', result.svg).group(1).split()]
    assert w == pytest.approx(width) and box == pytest.approx([0, 0, w, h])
    assert w / h == pytest.approx(result.cut_safe.shape[1] / result.cut_safe.shape[0], rel=1e-3)
    assert result.size["dpi"] == pytest.approx(result.cut_safe.shape[1] / (width / 25.4), abs=0.01)


def test_holes_survive_when_present():
    mask = np.full((100, 100), 255, np.uint8)
    mask[20:80, 20:80] = 0
    mask[40:60, 40:60] = 255
    shapes = svg.trace(mask, 0.5)
    assert len(shapes) == 1 and len(shapes[0]) == 2
    rendered = svg.rasterize(svg.build(shapes, mask.shape, 50, "t"), mask.shape)
    assert rendered[50, 50] == 255 and agreement(mask, rendered) > 0.95  # drawing includes edge pixels


def test_embedded_raster_is_rejected():
    fake = f'<svg xmlns="{svg.SVG_NS}" width="1mm" height="1mm"><image href="data:x"/></svg>'
    with pytest.raises(ValueError):
        svg.parse(fake)
