"""Oil Paint Effect without AI: brushstrokes (painter.py), or two simpler OpenCV filters. Repeatable, CPU only."""

from collections.abc import Callable
from dataclasses import dataclass, fields

import cv2
import numpy as np

from . import painter, scene
from .stencil import AUTO, SUBJECTS, WHOLE

WORKING_SIDE = 1600
BRUSH = {"small": 4, "medium": 7, "large": 11}  # neighbourhood radius at the working size


TECHNIQUES = ("strokes", "oil", "soft")
# Mood of the colors: (saturation, light added, tint of the shadows, tint of the lights). Tints are green-red and blue-yellow.
PALETTES = {
    "natural": None,
    "golden": (1.10, 1, (10, 12), (7, 30)),
    "blue_hour": (0.72, -9, (3, -32), (0, -9)),
    "muted": (0.42, 2, (1, 4), (1, 8)),
    "vivid": (1.55, 2, (3, -10), (0, 6)),
    "autumn": (1.05, 0, (6, 8), (4, 14)),           # greens also turn orange and red
    "rose": (0.75, 5, (14, -16), (13, 3)),
    "earth": (0.12, 0, (7, 13), (4, 20)),
}


@dataclass
class OilParams(painter.PainterParams):
    technique: str = "strokes"  # "strokes", "oil" (cv2.xphoto.oilPainting) or "soft" (cv2.stylization)
    brush: str = "medium"       # brush size of the two filters
    palette: str = "natural"
    background_treatment: str = scene.KEEP
    subject: str = AUTO         # only used when the background is softened or removed
    softness: int = 60          # of a softened background

    def __post_init__(self):
        if self.brush not in BRUSH:
            raise ValueError(f"Unknown brush scale: {self.brush}")
        if self.technique not in TECHNIQUES:
            raise ValueError(f"Unknown technique: {self.technique}")
        if self.palette not in PALETTES:
            raise ValueError(f"Unknown colors: {self.palette}")
        if self.background_treatment not in (scene.KEEP, scene.SOFTEN, scene.REMOVE) or self.subject not in SUBJECTS:
            raise ValueError("Unknown choice for the background or the subject.")
        if not 0 <= self.softness <= 100:
            raise ValueError("Background softness must be between 0 and 100.")
        self.strokes()  # checks the ranges

    @property
    def needs_mask(self) -> bool:
        return self.background_treatment != scene.KEEP and self.subject != WHOLE

    def strokes(self) -> painter.PainterParams:
        return painter.PainterParams(**{f.name: getattr(self, f.name) for f in fields(painter.PainterParams)})


def toned(rgb: np.ndarray, palette: str) -> np.ndarray:
    """The photo in the colors to paint with."""
    if PALETTES[palette] is None:
        return rgb
    saturation, lift, shadows, lights = PALETTES[palette]
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    light, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    if palette == "autumn":
        green = np.clip(-a / 12, 0, 1)
        a += green * (np.abs(a) * 1.7 + 6)
    # Black and white stay almost neutral, so the picture keeps its depth.
    bright = light / 100
    much = np.clip(np.minimum(bright, 1 - bright) * 5, 0.15, 1)
    a[:] = a * saturation + (shadows[0] * (1 - bright) + lights[0] * bright) * much
    b[:] = b * saturation + (shadows[1] * (1 - bright) + lights[1] * bright) * much
    light += lift * much
    return np.round(np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), 0, 1) * 255).astype(np.uint8)


def process(rgb: np.ndarray, params: OilParams, checkpoint: Callable[[], None] = lambda: None,
            side: int = painter.WORKING_SIDE):
    """Return (painted RGB, intermediates). `side` is the long side of a brushstroke painting."""
    rgb = toned(rgb, params.palette)
    if params.technique == "strokes":
        return painter.process(rgb, params.strokes(), checkpoint, side)
    if not hasattr(cv2, "xphoto"):
        raise RuntimeError("cv2.xphoto is missing: remove other OpenCV packages and reinstall "
                           "opencv-contrib-python (run Setup_Art_Lab.bat again).")
    scale = max(rgb.shape[:2]) / WORKING_SIDE
    radius = max(2, round(BRUSH[params.brush] * scale))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    base = cv2.bilateralFilter(bgr, 9, 40, 7)
    checkpoint()
    if params.technique == "oil":
        painted = cv2.xphoto.oilPainting(base, radius, 1)
        checkpoint()
        # Join the filter's speckle into strokes, then light them like raised paint.
        painted = cv2.medianBlur(painted, max(3, radius | 1) if radius < 128 else 127)
        painted = _relief(painted, scale)
    else:
        painted = cv2.stylization(base, sigma_s=12 * radius, sigma_r=0.45)
    checkpoint()
    out = _grade(painted, params)
    return cv2.cvtColor(out, cv2.COLOR_BGR2RGB), {"smoothed": cv2.cvtColor(base, cv2.COLOR_BGR2RGB)}


def _relief(bgr: np.ndarray, scale: float) -> np.ndarray:
    height = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    height = cv2.GaussianBlur(height, (0, 0), max(0.6, scale))
    light = cv2.Sobel(height, cv2.CV_32F, 1, 0, scale=0.125) + cv2.Sobel(height, cv2.CV_32F, 0, 1, scale=0.125)
    return np.clip(bgr + np.clip(light * 1.2, -18, 18)[..., None], 0, 255).astype(np.uint8)


def _grade(bgr: np.ndarray, params: OilParams) -> np.ndarray:
    lab = cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    lab[..., 0] = np.clip(50 + (lab[..., 0] - 50) * (1 + params.contrast / 100), 0, 100)
    lab[..., 0] = 100 * (lab[..., 0] / 100) ** (2.0 ** (-params.brightness / 100))
    lab[..., 1:] *= 1 + params.vibrance / 100
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return np.round(np.clip(out, 0, 1) * 255).astype(np.uint8)
