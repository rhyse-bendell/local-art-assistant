"""Brushstroke painter: builds a picture from thousands of individual strokes. CPU only, repeatable.

Strokes go on in layers, big brushes first. Each one follows the shapes in the photo, takes its
colour from the photo and leaves bristle marks. Smaller brushes only return where the painting
still differs from the photo. All sizes are relative to the picture, so a small preview and the
full result look alike.
"""

from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np

WORKING_SIDE = 2000
ANGLES = 36
VARIANTS = 4
SEED = 1874  # fixed, so the same settings always give the same picture

# Every slider runs 0..100 unless noted.
PRESETS = {
    "impressionist": {},
    "monet": {"stroke_size": 26, "stroke_length": 35, "detail": 58, "looseness": 45, "color_variation": 50,
              "colored_light": 65, "brightness": 35, "vibrance": 30, "contrast": -15, "paint_thickness": 35,
              "bristles": 25},
    "vangogh": {"stroke_size": 34, "stroke_length": 85, "detail": 50, "looseness": 12, "color_variation": 55,
                "colored_light": 35, "brightness": 10, "paint_thickness": 75, "bristles": 60, "vibrance": 45,
                "contrast": 15},
    "soft": {"stroke_size": 45, "stroke_length": 55, "detail": 40, "looseness": 25, "color_variation": 15,
             "colored_light": 30, "brightness": 10, "paint_thickness": 15, "bristles": 15, "vibrance": 5,
             "contrast": -10},
    "dabs": {"stroke_size": 18, "stroke_length": 0, "detail": 45, "looseness": 60, "color_variation": 75,
             "colored_light": 45, "brightness": 20, "paint_thickness": 35, "bristles": 15, "vibrance": 35},
}


@dataclass
class PainterParams:
    stroke_size: int = 32
    stroke_length: int = 50
    detail: int = 54
    looseness: int = 30
    color_variation: int = 35
    colored_light: int = 35
    paint_thickness: int = 45
    bristles: int = 25
    canvas_texture: int = 20
    brightness: int = 10       # -100..100
    vibrance: int = 20         # -100..100
    contrast: int = 0          # -100..100

    def __post_init__(self):
        for name, value in vars(self).items():
            low = -100 if name in ("brightness", "vibrance", "contrast") else 0
            if not low <= value <= 100:
                raise ValueError(f"{name.replace('_', ' ').capitalize()} must be between {low} and 100.")


def process(rgb: np.ndarray, params: PainterParams, checkpoint: Callable[[], None] = lambda: None,
            side: int = WORKING_SIDE):
    """Return (painted RGB, intermediates)."""
    scale = side / max(rgb.shape[:2])
    size = (max(8, round(rgb.shape[1] * scale)), max(8, round(rgb.shape[0] * scale)))
    photo = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    lab = cv2.cvtColor(photo.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    lab = _palette(lab, params)
    rng = np.random.default_rng(SEED)

    unit = side / 1000
    largest = (4 + 0.26 * params.stroke_size) * unit      # half the width of the biggest brush
    canvas = cv2.GaussianBlur(lab, (0, 0), largest * 1.5)
    canvas[..., 0] *= 0.93                                  # a slightly darker ground shows between strokes
    height = np.zeros(lab.shape[:2], np.float32)
    under = None
    for level, radius in enumerate((largest, largest * 0.52, largest * 0.27)):
        if radius < 0.9 * unit:
            break
        _paint_layer(canvas, height, lab, radius, level, params, rng, checkpoint)
        if under is None:
            under = _to_rgb(canvas)
    checkpoint()
    out = _finish(canvas, height, params, unit)
    return out, {"first_layer": under, "color_plan": _to_rgb(lab)}


def _to_rgb(lab: np.ndarray) -> np.ndarray:
    return np.round(np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), 0, 1) * 255).astype(np.uint8)


def _palette(lab: np.ndarray, params: PainterParams) -> np.ndarray:
    """Impressionists painted shadows as blue and violet, and light as warm, rather than black and white."""
    lab = lab.copy()
    light = lab[..., 0]
    light[:] = np.clip(50 + (light - 50) * (1 + params.contrast / 100), 0, 100)
    light[:] = 100 * (light / 100) ** (2.0 ** (-params.brightness / 100))  # lifts mid tones, keeps black and white
    lab[..., 1:] *= 1 + params.vibrance / 100
    amount = params.colored_light / 100
    shadow = np.clip((45 - light) / 45, 0, 1) * amount
    glow = np.clip((light - 60) / 40, 0, 1) * amount
    light += 16 * shadow
    lab[..., 1] += 7 * shadow + 2 * glow
    lab[..., 2] += -17 * shadow + 9 * glow
    return lab


def _flow(light: np.ndarray, radius: float) -> tuple[np.ndarray, np.ndarray]:
    """Direction along the shapes in the picture, and how clear that direction is (0..1)."""
    soft = cv2.GaussianBlur(light, (0, 0), max(1.0, radius * 0.4))
    gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1)
    spread = max(1.5, radius * 1.6)
    xx, yy, xy = (cv2.GaussianBlur(v, (0, 0), spread) for v in (gx * gx, gy * gy, gx * gy))
    angle = 0.5 * np.arctan2(2 * xy, xx - yy) + np.pi / 2
    clear = np.sqrt((xx - yy) ** 2 + 4 * xy**2) / (xx + yy + 4.0)
    return angle, clear


def _paint_layer(canvas, height, lab, radius, level, params, rng, checkpoint):
    h, w = lab.shape[:2]
    target = cv2.GaussianBlur(lab, (0, 0), max(0.6, radius * (0.45 if level == 0 else 0.3)))
    angle, clear = _flow(lab[..., 0], radius)
    loose = params.looseness / 100

    step = radius * (0.95 if level == 0 else 1.05)
    ys, xs = np.mgrid[0:int(np.ceil(h / step)) + 1, 0:int(np.ceil(w / step)) + 1]
    count = ys.size
    x = (xs.ravel() + rng.uniform(-0.5, 0.5, count)) * step
    y = (ys.ravel() + rng.uniform(-0.5, 0.5, count)) * step
    order = rng.permutation(count)
    x, y = np.clip(x[order], 0, w - 1), np.clip(y[order], 0, h - 1)
    turn, tone, hue, sort, pick = (rng.normal(size=count), rng.normal(size=count), rng.normal(size=(count, 2)),
                                   rng.random(count), rng.integers(0, VARIANTS, count))
    ix, iy = x.astype(int), y.astype(int)

    keep = np.ones(count, bool)
    if level:
        # Finer brushes only go where the painting is still wrong.
        error = np.linalg.norm(canvas - target, axis=2)
        error = cv2.GaussianBlur(error, (0, 0), radius)
        limit = (22 - 0.19 * params.detail) * (0.75 if level == 1 else 1.0)
        keep = error[iy, ix] > limit
        if params.detail < 5:
            keep[:] = False

    # Where the picture gives no clear direction, drift with a broad, smooth sweep.
    field = cv2.resize(rng.normal(size=(5, 5)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    follow = np.clip(clear[iy, ix] * 2.2, 0, 1)
    along, sweep = angle[iy, ix], -0.35 + 0.7 * field[iy, ix]
    direction = 0.5 * np.arctan2(follow * np.sin(2 * along) + (1 - follow) * np.sin(2 * sweep),
                                 follow * np.cos(2 * along) + (1 - follow) * np.cos(2 * sweep))
    direction = direction + turn * loose * 0.75

    ratio = (1.1 + params.stroke_length / 100 * 4.2) * (1.0 if level == 0 else 0.85)
    # Shorten strokes that would run across an edge into a different colour.
    colors = target[iy, ix]
    reach = radius * ratio
    shortness = np.zeros(count, int)
    for sign in (-1, 1):
        ex = np.clip(x + sign * np.cos(direction) * reach * 0.8, 0, w - 1).astype(int)
        ey = np.clip(y + sign * np.sin(direction) * reach * 0.8, 0, h - 1).astype(int)
        jump = np.linalg.norm(target[ey, ex] - colors, axis=1)
        shortness = np.maximum(shortness, (jump > 16).astype(int) + (jump > 34).astype(int))
    vary = params.color_variation / 100 * (1.0 if level < 2 else 0.6)
    colors = colors.copy()
    colors[:, 0] += tone * 5.5 * vary
    colors[:, 1:] += hue * 9.5 * vary

    ratios = [max(1.0, ratio * f) for f in (1.0, 0.62, 0.38)]
    brushes = [[_stamps(radius * (0.85 + 0.1 * v), r, rng) for v in range(VARIANTS)] for r in ratios]
    turns = np.round(direction / np.pi * ANGLES).astype(int) % ANGLES
    raised = 0.6 + 0.4 * sort
    grain = 0.12 * params.bristles
    for n, i in enumerate(np.flatnonzero(keep)):
        if n % 500 == 0:
            checkpoint()
        alpha, marks = brushes[shortness[i]][pick[i]][turns[i]]
        sh, sw = alpha.shape[:2]
        top, left = iy[i] - sh // 2, ix[i] - sw // 2
        y0, x0, y1, x1 = max(top, 0), max(left, 0), min(top + sh, h), min(left + sw, w)
        if y1 <= y0 or x1 <= x0:
            continue
        part = (slice(y0 - top, y1 - top), slice(x0 - left, x1 - left))
        a, m = alpha[part], marks[part]
        spot = canvas[y0:y1, x0:x1]
        spot += a * (colors[i] - spot)
        spot[..., 0] += a[..., 0] * m * grain               # bristles leave lighter and darker lines
        bump = height[y0:y1, x0:x1]
        bump += a[..., 0] * (raised[i] + grain * 0.11 * m - bump)


def _stamps(radius: float, ratio: float, rng) -> list[tuple[np.ndarray, np.ndarray]]:
    """One brush mark in every direction: (opacity HxWx1, bristle marks HxW in -1..1)."""
    half_w, half_l = max(1.0, radius), max(1.0, radius * ratio)
    reach = int(np.ceil(np.hypot(half_w, half_l))) + 2
    v, u = np.mgrid[-reach:reach + 1, -reach:reach + 1].astype(np.float32)
    bend = rng.uniform(-0.22, 0.22)
    bristles = max(5, int(half_w * 1.3))
    streak = rng.normal(size=bristles + 4).astype(np.float32)
    starts, ends = rng.uniform(-0.16, 0.10, bristles + 4), rng.uniform(-0.22, 0.10, bristles + 4)
    result = []
    for n in range(ANGLES):
        t = np.pi * n / ANGLES
        along = (u * np.cos(t) + v * np.sin(t)) / half_l
        across = (-u * np.sin(t) + v * np.cos(t)) / half_w - bend * (along**2 - 0.4) * min(ratio, 3)
        row = (across + 1) / 2 * bristles + 1.5
        low = np.clip(np.floor(row).astype(int), 0, bristles + 2)
        mix = np.clip(row - low, 0, 1)
        marks = streak[low] * (1 - mix) + streak[low + 1] * mix
        begin = -1 - (starts[low] * (1 - mix) + starts[low + 1] * mix)
        end = 1 + (ends[low] * (1 - mix) + ends[low + 1] * mix)
        round_off = 0.28 * across**2
        edge = np.minimum((1 - np.abs(across)) * half_w,
                          np.minimum(along - begin - round_off, end - along - round_off) * half_l)
        dry = np.clip(1.08 - 0.22 * np.clip(along, 0, 1) * (marks > 0.6), 0, 1)
        alpha = np.clip(edge + 0.5, 0, 1) * dry * 0.96
        result.append((alpha[..., None].astype(np.float32), np.clip(marks / 2, -1, 1).astype(np.float32)))
    return result


def _finish(canvas, height, params: PainterParams, unit: float) -> np.ndarray:
    """Light the raised paint from the upper left and let the canvas weave show through."""
    h, w = height.shape
    relief = cv2.GaussianBlur(height, (0, 0), 0.7 * unit)
    weave = 0.0
    if params.canvas_texture:
        period = 4.2 * unit
        yy, xx = np.arange(h, dtype=np.float32)[:, None], np.arange(w, dtype=np.float32)[None, :]
        weave = np.sin(2 * np.pi * xx / period) * np.sin(2 * np.pi * yy / period)
        weave = weave * (params.canvas_texture / 100) * np.clip(1.2 - height, 0.25, 1)
    slope = cv2.Sobel(relief, cv2.CV_32F, 1, 0, scale=0.25) + cv2.Sobel(relief, cv2.CV_32F, 0, 1, scale=0.25)
    shine = np.clip(slope * unit * 62 * params.paint_thickness / 100, -16, 16)
    out = canvas.copy()
    out[..., 0] = np.clip(out[..., 0] + shine + 5.0 * weave, 0, 100)
    return _to_rgb(out)
