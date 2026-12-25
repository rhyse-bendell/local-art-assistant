"""Photo -> charcoal drawing without AI. Repeatable, CPU only.

How dark each spot should be is worked out first. Then charcoal is laid on in strokes, broad to fine, wherever the drawing is
still too light. Contours follow, some is smudged, and the paper's grain decides where the charcoal catches.

Sizes are relative to the picture, so a small preview looks like the full drawing.
"""

from collections.abc import Callable
from dataclasses import dataclass, fields

import cv2
import numpy as np

from . import scene
from .painter import ANGLES, SEED, VARIANTS, _stamps
from .stencil import AUTO, SUBJECTS, WHOLE

WORKING_SIDE = 2000
PAPERS = {"white": (252, 251, 248), "cream": (243, 233, 212), "gray": (176, 174, 170), "kraft": (194, 160, 118),
          "black": (30, 30, 32)}
STICKS = {"black": (26, 25, 26), "graphite": (74, 76, 82), "sepia": (72, 44, 28), "sanguine": (146, 58, 34)}
CHALK = (250, 248, 242)

PRESETS = {
    "classic": {},
    "quick": {"outline": 85, "line_width": 40, "sketchiness": 80, "shading": 35, "stroke_size": 60, "stroke_length": 80,
              "layers": 25, "follow_shapes": 10, "smudging": 5, "detail": 35, "highlights": 60, "edge_fade": 55},
    "soft": {"outline": 25, "line_width": 30, "sketchiness": 15, "shading": 60, "stroke_size": 55, "layers": 70, "smudging": 75,
             "paper_grain": 35, "detail": 65, "contrast": 0, "dust": 25},
    "dramatic": {"outline": 50, "detail": 70, "shading": 88, "stroke_size": 55, "layers": 85, "smudging": 45, "contrast": 45, "highlights": 45,
                 "brightness": -20, "dust": 25},
    "detailed": {"outline": 60, "line_width": 15, "sketchiness": 10, "shading": 60, "stroke_size": 15, "stroke_length": 45,
                 "layers": 90, "follow_shapes": 85, "smudging": 35, "paper_grain": 40, "detail": 95},
    "line": {"outline": 95, "line_width": 35, "sketchiness": 45, "shading": 0, "smudging": 0, "detail": 60, "dust": 0},
    "chalk": {"paper": "kraft", "chalk": 75, "shading": 60, "highlights": 35, "smudging": 30},
    "night": {"paper": "black", "shading": 65, "outline": 60, "smudging": 35, "highlights": 30},
}


@dataclass
class CharcoalParams:
    paper: str = "white"
    stick: str = "black"           # color of the charcoal; on black paper, white chalk is used
    outline: int = 55
    line_width: int = 30
    sketchiness: int = 35
    detail: int = 60
    shading: int = 60
    layers: int = 60               # how patiently the tones are built up
    stroke_size: int = 35
    stroke_length: int = 60
    hatch_angle: int = 45          # degrees
    follow_shapes: int = 45        # 0: all strokes at the angle above; 100: along the shapes
    smudging: int = 30
    paper_grain: int = 45
    grain_size: int = 35
    contrast: int = 15             # -100..100
    brightness: int = 0            # -100..100
    highlights: int = 40           # how much bare paper is left
    chalk: int = 0                 # white chalk on the lightest parts
    edge_fade: int = 0
    dust: int = 15
    background_treatment: str = scene.KEEP
    subject: str = AUTO            # only used when the background is softened or removed
    softness: int = 60

    def __post_init__(self):
        if self.paper not in PAPERS or self.stick not in STICKS:
            raise ValueError("Unknown paper or charcoal.")
        if self.background_treatment not in (scene.KEEP, scene.SOFTEN, scene.REMOVE) or self.subject not in SUBJECTS:
            raise ValueError("Unknown choice for the background or the subject.")
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, str):
                continue
            low, high = {"contrast": (-100, 100), "brightness": (-100, 100), "hatch_angle": (0, 180)}.get(f.name, (0, 100))
            if not low <= value <= high:
                raise ValueError(f"{f.name.replace('_', ' ').capitalize()} must be between {low} and {high}.")

    @property
    def needs_mask(self) -> bool:
        return self.background_treatment != scene.KEEP and self.subject != WHOLE


@dataclass
class Drawing:
    rgb: np.ndarray
    clear: np.ndarray | None        # RGBA with a transparent background, if only the subject was drawn
    steps: dict[str, np.ndarray]


def process(rgb: np.ndarray, params: CharcoalParams, checkpoint: Callable[[], None] = lambda: None, side: int = WORKING_SIDE,
            mask: np.ndarray | None = None) -> Drawing:
    """`mask` limits the drawing to the subject. Leave it out to draw the whole picture."""
    scale = side / max(rgb.shape[:2])
    size = (max(16, round(rgb.shape[1] * scale)), max(16, round(rgb.shape[0] * scale)))
    photo = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    unit = side / 1000
    rng = np.random.default_rng(SEED)
    light = cv2.cvtColor(photo, cv2.COLOR_RGB2LAB)[..., 0].astype(np.float32) / 255
    inside = None if mask is None else scene.edge(cv2.resize(mask, size, interpolation=cv2.INTER_LINEAR))

    light = _exposed(light, params, inside, unit)
    on_black = params.paper == "black"
    wanted = _tones(light if on_black else 1 - light, params)
    fade = _fade(size, params, unit, rng)
    if inside is not None:
        wanted = wanted * inside
    wanted = (wanted * fade).astype(np.float32)
    checkpoint()

    angle, clear = _directions(light, 7 * unit)
    laid = np.zeros_like(wanted)
    if params.shading:
        laid = _shade(wanted, angle, clear, params, unit, rng, checkpoint)
        # Small shapes such as eyes are worked over with the tip of the stick, which strokes this size can't show.
        laid += (np.clip(wanted, 0, 1) - laid) * 0.6 * params.detail / 100
    lines = _contours(1 - light if on_black else light, inside, angle, clear, params, unit, rng) * fade
    checkpoint()

    grain = grain_of(size, params.grain_size, unit, rng)
    strength = params.paper_grain / 100
    smudge = params.smudging / 100 if params.shading else 0
    soft = _along(cv2.GaussianBlur(laid, (0, 0), max(0.6, 3 * unit * smudge)), angle, 11 * unit * smudge)
    # Smudged charcoal is rubbed into the paper, so its grain hardly shows. A fresh stroke only touches the raised parts.
    rubbed = _catch(soft * (0.25 + 0.65 * smudge) * min(1.0, smudge * 3), grain, strength * 0.35)
    fresh = _catch(laid * (1 - 0.7 * smudge), grain, strength)
    drawn = _catch(lines * (1 - 0.25 * smudge), grain, strength * 0.7)
    dark = 1 - (1 - rubbed) * (1 - fresh) * (1 - drawn)
    dark = np.maximum(dark, _dust(size, params, unit, rng) * (1 - 0.6 * dark))

    paper = np.array(PAPERS[params.paper], np.float32) + (grain[..., None] - 0.5) * 7 * strength
    color = np.array(CHALK if on_black else STICKS[params.stick], np.float32)
    out = paper + (color - paper) * (dark * 0.97)[..., None]
    white = np.zeros_like(dark)
    if params.chalk and not on_black:
        white = _chalk(light, inside, angle, grain, params, unit) * fade * (1 - np.clip(dark * 1.6, 0, 1))
        out += (np.array(CHALK, np.float32) - out) * white[..., None]
    out = np.round(np.clip(out, 0, 255)).astype(np.uint8)

    clear_copy = None
    if inside is not None:
        alpha = np.maximum(inside, np.clip(np.maximum(lines, laid) * 1.5, 0, 1) * np.maximum(dark, white))
        clear_copy = np.dstack([out, np.round(alpha * 255).astype(np.uint8)])
    return Drawing(out, clear_copy, {"tones": _picture(wanted), "strokes": _picture(laid), "contours": _picture(lines)})


def recolored(rgb: np.ndarray, params: CharcoalParams, stretch: bool) -> np.ndarray:
    """An AI picture in only the colors of the chosen paper and charcoal. `stretch`: it wasn't started from our drawing, so
    its black and white still have to become the charcoal's and the paper's."""
    light = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    paper = np.array(PAPERS[params.paper], np.float32)
    ink = np.array(CHALK if params.paper == "black" else STICKS[params.stick], np.float32)
    dark, bright = sorted((ink, paper), key=np.sum)
    low, high = (0.0, 1.0) if stretch else (dark.mean() / 255, bright.mean() / 255)
    share = (light - low) / (high - low)
    out = dark + (bright - dark) * np.clip(share, 0, 1)[..., None]
    above = np.clip((light - high) / max(1 - high, 0.02), 0, 1) if high < 0.9 else np.zeros_like(light)
    out += (np.array(CHALK, np.float32) - out) * above[..., None]
    return np.round(np.clip(out, 0, 255)).astype(np.uint8)


def _picture(dark: np.ndarray) -> np.ndarray:
    return np.repeat(np.round(255 * (1 - np.clip(dark, 0, 1))).astype(np.uint8)[..., None], 3, axis=2)


# ---- tones ---------------------------------------------------------------------------


def _exposed(light: np.ndarray, params: CharcoalParams, inside: np.ndarray | None, unit: float) -> np.ndarray:
    """The photo's brightness, using the whole range, with a little more local contrast."""
    seen = light if inside is None or not (inside > 0.5).any() else light[inside > 0.5]
    low, high = np.percentile(seen, (1, 99))
    light = np.clip((light - low) / max(high - low, 0.15), 0, 1)
    local = cv2.createCLAHE(2.0, (6, 6)).apply(np.round(light * 255).astype(np.uint8)).astype(np.float32) / 255
    light = light * 0.65 + local * 0.35
    # An artist lifts small shapes such as eyes out of a shadow. Without this they drown in it.
    small = light - cv2.GaussianBlur(light, (0, 0), 14 * unit)
    light = np.clip(light + small * 1.1 * params.detail / 100, 0, 1)
    light = np.clip(0.5 + (light - 0.5) * (1 + params.contrast / 80 if params.contrast > 0 else 1 + params.contrast / 130), 0, 1)
    return (light ** (2.0 ** (-params.brightness / 70))).astype(np.float32)


def _tones(dark: np.ndarray, params: CharcoalParams) -> np.ndarray:
    """How much charcoal each spot should get, 0 to 1. The lightest parts stay bare paper."""
    bare = 0.02 + 0.45 * params.highlights / 100
    dark = np.clip((dark - bare) / (1 - bare), 0, 1)
    return (dark ** 0.85 * min(1.0, 0.25 + 1.15 * params.shading / 100)).astype(np.float32)


def _fade(size, params, unit, rng) -> np.ndarray | float:
    """1 in the middle, falling to 0 towards the picture's edges, unevenly, like a drawing that was left unfinished."""
    if not params.edge_fade:
        return 1.0
    width, height = size
    x = np.minimum(np.arange(width), np.arange(width)[::-1])[None, :]
    y = np.minimum(np.arange(height), np.arange(height)[::-1])[:, None]
    wide = min(size) * (0.06 + 0.36 * params.edge_fade / 100)
    away = (1 - np.clip(1 - x / wide, 0, 1) ** 2) * (1 - np.clip(1 - y / wide, 0, 1) ** 2)
    ragged = smooth_noise(size, 45 * unit, rng) * 0.22
    return np.clip((away + ragged - 0.3) / 0.45, 0, 1).astype(np.float32)


# ---- strokes and lines -----------------------------------------------------------------


def _directions(light: np.ndarray, radius: float) -> tuple[np.ndarray, np.ndarray]:
    """Direction along the shapes, and how clear it is, 0 to 1."""
    soft = cv2.GaussianBlur(light, (0, 0), max(1.0, radius * 0.35)) * 100
    gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1)
    xx, yy, xy = (cv2.GaussianBlur(v, (0, 0), max(1.5, radius)) for v in (gx * gx, gy * gy, gx * gy))
    angle = 0.5 * np.arctan2(2 * xy, xx - yy) + np.pi / 2
    return angle, np.sqrt((xx - yy) ** 2 + 4 * xy**2) / (xx + yy + 4.0)


def _along(image: np.ndarray, angle: np.ndarray, reach: float, steps: int = 5) -> np.ndarray:
    """Averaged along the direction at each spot."""
    if reach < 0.7:
        return image
    height, width = image.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    dx, dy = np.cos(angle).astype(np.float32), np.sin(angle).astype(np.float32)
    total = image.copy()
    for n in range(1, steps + 1):
        for sign in (-1, 1):
            far = sign * reach * n / steps
            total += cv2.remap(image, x + dx * far, y + dy * far, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return total / (2 * steps + 1)


def _shade(wanted, angle, clear, params: CharcoalParams, unit, rng, checkpoint) -> np.ndarray:
    """Lay strokes until the tones are right: first the broad side of the stick, then ever finer."""
    height, width = wanted.shape
    laid = np.zeros_like(wanted)
    broad = (2.6 + 0.17 * params.stroke_size) * unit
    passes = [(broad, 0.0), (broad * 0.62, 0.35), (broad * 0.4, -0.3)]
    passes = [p for p in passes if p[0] >= 0.8 * unit] or passes[:1]
    if params.detail > 40:
        passes.append((max(0.75 * unit, broad * 0.24), 0.15))
    follow = params.follow_shapes / 100
    base = -np.deg2rad(params.hatch_angle)
    ratio = 1.6 + params.stroke_length / 100 * 8
    patience = 0.16 - 0.12 * params.layers / 100
    for level, (radius, turned) in enumerate(passes):
        for again in range(1 + (params.layers > 45)):
            step = radius * 1.25
            ys, xs = np.mgrid[0:int(np.ceil(height / step)) + 1, 0:int(np.ceil(width / step)) + 1]
            count = ys.size
            x = np.clip((xs.ravel() + rng.uniform(-0.5, 0.5, count)) * step, 0, width - 1)
            y = np.clip((ys.ravel() + rng.uniform(-0.5, 0.5, count)) * step, 0, height - 1)
            turn, press, pick = rng.normal(size=count), rng.normal(size=count), rng.integers(0, VARIANTS, count)
            order = rng.permutation(count)
            missing = cv2.GaussianBlur(wanted - laid, (0, 0), max(0.6, radius * (0.8 if level < 2 else 0.5)))
            ix, iy = x.astype(int), y.astype(int)
            lack = missing[iy, ix]
            hatch = base + (turned if again == 0 else -turned)
            weight = follow * np.clip(clear[iy, ix] * 2, 0, 1)
            along = angle[iy, ix]
            direction = 0.5 * np.arctan2(weight * np.sin(2 * along) + (1 - weight) * np.sin(2 * hatch),
                                         weight * np.cos(2 * along) + (1 - weight) * np.cos(2 * hatch)) + turn * 0.09
            # A stroke that would run out of its shadow into the light is made shorter.
            reach, short = radius * ratio, np.zeros(count, int)
            here = wanted[iy, ix]
            for sign in (-1, 1):
                ex = np.clip(x + sign * np.cos(direction) * reach * 0.85, 0, width - 1).astype(int)
                ey = np.clip(y + sign * np.sin(direction) * reach * 0.85, 0, height - 1).astype(int)
                drop = here - wanted[ey, ex]
                short = np.maximum(short, (drop > 0.14).astype(int) + (drop > 0.3).astype(int))
            brushes = [[_stamps(radius, max(1.2, ratio * f), rng) for _ in range(VARIANTS)] for f in (1.0, 0.55, 0.28)]
            turns = np.round(direction / np.pi * ANGLES).astype(int) % ANGLES
            # Several strokes cross every spot, so each one lays only its share. Too many of them would blur into a flat tone.
            crossing = 2.56 * np.choose(short, [max(1.2, ratio * f) for f in (1.0, 0.55, 0.28)])
            share = np.minimum(1, 2.4 / crossing)
            pressure = 1 - (1 - np.clip(lack, 0, 0.93)) ** (1 / np.maximum(1, crossing * share))
            pressure = np.clip(pressure * (1 + 0.3 * press), 0, 0.9)
            used = (lack > patience * (1 if level else 0.6)) & (rng.random(count) < share)
            for n, i in enumerate(order[used[order]]):
                if n % 1000 == 0:
                    checkpoint()
                alpha, marks = brushes[short[i]][pick[i]][turns[i]]
                h, w = marks.shape
                top, left = iy[i] - h // 2, ix[i] - w // 2
                y0, x0, y1, x1 = max(top, 0), max(left, 0), min(top + h, height), min(left + w, width)
                part = (slice(y0 - top, y1 - top), slice(x0 - left, x1 - left))
                mark = alpha[part][..., 0] * (0.8 + 0.45 * marks[part]) * pressure[i]
                spot = laid[y0:y1, x0:x1]
                spot += (1 - spot) * np.clip(mark, 0, 1)
    return np.clip(laid, 0, 1)


def _contours(light, inside, angle, clear, params: CharcoalParams, unit, rng) -> np.ndarray:
    """Lines along the edges of shapes, drawn once or several times by an unsteady hand."""
    if not params.outline:
        return np.zeros_like(light)
    fine = (3.4 - 2.6 * params.detail / 100) * unit
    calm = cv2.bilateralFilter(light, 0, 0.12, max(1.5, 3.0 * unit))
    # The dark side of each edge, or with chalk on black paper the light side. Faint edges only count if a lot of detail is wanted.
    edges = cv2.GaussianBlur(calm, (0, 0), fine * 1.7) - cv2.GaussianBlur(calm, (0, 0), max(0.5, fine))
    edges = _along(edges.astype(np.float32), angle, 6 * unit)
    least = 0.030 - 0.022 * params.detail / 100
    lines = np.clip((edges - least) / 0.035, 0, 1)
    lines *= np.clip(0.25 + clear * 1.4, 0, 1)                    # texture without a direction gives weaker lines
    if inside is not None:
        rim = cv2.morphologyEx(inside, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        lines = np.maximum(lines * inside, np.clip(cv2.GaussianBlur(rim, (0, 0), 0.8 * unit) * 1.6, 0, 1))
    wide = 3.6 * unit * params.line_width / 100
    if wide > 0.3:
        lines = np.clip(cv2.GaussianBlur(lines, (0, 0), wide) * (1.35 + 0.45 * wide), 0, 1)
    height, width = lines.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    loose = params.sketchiness / 100
    total = np.zeros_like(lines)
    for n in range(1 + round(loose * 3)):
        sway = (0.8 + 9 * loose) * unit * (0.25 if n == 0 else 1)
        dx, dy = (smooth_noise((width, height), 38 * unit, rng) * sway for _ in range(2))
        one = cv2.remap(lines, x + dx, y + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        press = 0.85 + 0.32 * smooth_noise((width, height), 30 * unit, rng)       # the hand leans in and lifts off
        one *= np.clip(press if n == 0 else press - 0.25, 0, 1.1)
        total = 1 - (1 - total) * (1 - np.clip(one, 0, 1))
    return (total * min(1.0, 1.25 * params.outline / 100)).astype(np.float32)


# ---- paper ---------------------------------------------------------------------------


def smooth_noise(size, spread: float, rng) -> np.ndarray:
    """Noise that varies over about `spread` pixels, mostly between -2 and 2."""
    width, height = size
    small = (max(4, int(width / spread) + 3), max(4, int(height / spread) + 3))
    return cv2.resize(rng.normal(size=small[::-1]).astype(np.float32), size, interpolation=cv2.INTER_CUBIC)


def grain_of(size, grain_size: int, unit, rng) -> np.ndarray:
    """How high the paper is at each spot, spread evenly over 0 to 1."""
    fine = (0.2 + 1.1 * grain_size / 100) * unit
    noise = rng.normal(size=(size[1], size[0])).astype(np.float32)
    rough = sum(share * _unit(cv2.GaussianBlur(noise, (0, 0), max(0.45, fine * f))) for share, f in ((1.0, 1), (0.6, 2.3)))
    laid = _unit(cv2.GaussianBlur(noise, (0, 0), sigmaX=max(0.5, fine * 3), sigmaY=max(0.4, fine * 0.7)))     # fibers
    tooth = _unit(cv2.GaussianBlur(rng.normal(size=noise.shape).astype(np.float32), (0, 0), max(0.4, 0.3 * unit)))
    rough = _unit(rough + 0.45 * laid + 0.9 * tooth)            # the tooth breaks up what would look like blots
    return (1 / (1 + np.exp(-1.7 * rough))).astype(np.float32)       # close to the normal distribution's own curve


def _unit(values: np.ndarray) -> np.ndarray:
    return (values - values.mean()) / max(float(values.std()), 1e-6)


def _catch(laid: np.ndarray, grain: np.ndarray, strength: float) -> np.ndarray:
    """Charcoal on rough paper: the lighter the touch, the fewer of the raised spots it reaches. The average stays."""
    laid = np.clip(laid, 0, 1)
    if not strength:
        return laid
    touched = np.clip((laid * 1.8 - 0.4 - grain) / 0.8 + 0.5, 0, 1) * np.clip(laid * 12, 0, 1)
    return laid + (touched - laid) * min(1.0, strength * 0.95)


def grainy(laid: np.ndarray, params: CharcoalParams, unit: float) -> np.ndarray:
    """An amount of charcoal, 0 to 1 at each spot, as it catches on the paper."""
    return _catch(laid, grain_of(laid.shape[1::-1], params.grain_size, unit, np.random.default_rng(SEED)), 1.0)


def _dust(size, params: CharcoalParams, unit, rng) -> np.ndarray | float:
    """The gray veil and small smears that charcoal leaves on the paper."""
    if not params.dust:
        return 0.0
    cloud = np.clip(smooth_noise(size, 120 * unit, rng) * 0.6 + smooth_noise(size, 28 * unit, rng) * 0.3, 0, 2)
    noise = cv2.GaussianBlur(rng.normal(size=(size[1], size[0])).astype(np.float32), (0, 0), max(0.5, 0.6 * unit))
    specks = np.clip(_unit(noise) - 3.3, 0, 1) * 0.7
    return np.clip(cloud * 0.16 + specks, 0, 1) * params.dust / 100


def _chalk(light, inside, angle, grain, params: CharcoalParams, unit) -> np.ndarray:
    """White chalk on the lightest parts, in short strokes along the shapes."""
    from_ = 0.93 - 0.35 * params.chalk / 100
    bright = np.clip((cv2.GaussianBlur(light, (0, 0), 1.5 * unit) - from_) / 0.18, 0, 1)
    if inside is not None:
        bright = bright * inside
    return _catch(_along(bright, angle, 9 * unit) * 0.95, 1 - grain, 0.75)
