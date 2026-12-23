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


@dataclass
class OilParams(painter.PainterParams):
    technique: str = "strokes"  # "strokes", "oil" (cv2.xphoto.oilPainting) or "soft" (cv2.stylization)
    brush: str = "medium"       # brush size of the two filters
    background_treatment: str = scene.KEEP
    subject: str = AUTO         # only used when the background is softened or removed
    softness: int = 60          # of a softened background

    def __post_init__(self):
        if self.brush not in BRUSH:
            raise ValueError(f"Unknown brush scale: {self.brush}")
        if self.technique not in TECHNIQUES:
            raise ValueError(f"Unknown technique: {self.technique}")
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


def process(rgb: np.ndarray, params: OilParams, checkpoint: Callable[[], None] = lambda: None,
            side: int = painter.WORKING_SIDE):
    """Return (painted RGB, intermediates). `side` is the long side of a brushstroke painting."""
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
