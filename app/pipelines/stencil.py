"""Photo -> line art -> cut-safe stencil. Deterministic, CPU only.

The same mask clean-up, island handling and vector export is used for AI stencils.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import svg
from .stencil_validation import agreement, enclosed_islands, island_count, small_features

WORKING_SIDE = 1600  # long side of the working image; kernel sizes below assume it

# smoothing strength, line scale (sigma), dark-area level, smallest line-art fleck (share of picture)
DETAIL = {
    "simplified": (3, 5.0, 0.62, 6e-4),
    "balanced": (2, 3.2, 0.68, 2.5e-4),
    "detailed": (1, 2.0, 0.74, 8e-5),
}


@dataclass
class StencilParams:
    detail: str = "balanced"
    edge_sensitivity: int = 50      # 0..100
    stroke_mm: float = 1.0          # thickness of drawn lines at final size
    width_mm: float = 76.2
    min_detail_mm: float = 1.0
    islands: str = "bridge"         # "bridge": keep them, joined by strips; "fill": solid black
    background: str = "transparent"
    cut_safe: bool = True

    def __post_init__(self):
        if self.detail not in DETAIL:
            raise ValueError(f"Unknown detail level: {self.detail}")
        if self.islands not in ("fill", "bridge"):
            raise ValueError(f"Unknown island handling: {self.islands}")
        if not 10 <= self.width_mm <= 1000:
            raise ValueError("The stencil width must be between 10 and 1000 mm.")
        if not 0 < self.min_detail_mm <= self.width_mm / 4:
            raise ValueError("The minimum detail must be above 0 and at most a quarter of the width.")
        if not 0 < self.stroke_mm <= self.width_mm / 4:
            raise ValueError("The line thickness must be above 0 and at most a quarter of the width.")


@dataclass
class StencilResult:
    line_art: np.ndarray
    cut_safe: np.ndarray | None = None
    svg: str | None = None
    intermediates: dict[str, np.ndarray] = field(default_factory=dict)
    warnings: dict = field(default_factory=dict)
    size: dict = field(default_factory=dict)


def _odd(value: float) -> int:
    return max(1, int(round(value))) | 1


def _disc(diameter: float) -> np.ndarray:
    size = _odd(diameter)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _padded(operation, image: np.ndarray, kernel: np.ndarray, fill: int) -> np.ndarray:
    pad = kernel.shape[0]
    big = cv2.copyMakeBorder(image, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=fill)
    return cv2.morphologyEx(big, operation, kernel)[pad:-pad, pad:-pad]


def _drop_specks(ink: np.ndarray, min_area: float) -> np.ndarray:
    """Remove ink blobs smaller than `min_area` pixels (ink = 255)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= min_area
    keep[0] = False
    return np.where(keep[labels], 255, 0).astype(np.uint8)


def draw_line_art(rgb: np.ndarray, params: StencilParams, already_drawn: bool = False):
    """Return (ink mask with ink=255, intermediates). `already_drawn` art is only thresholded."""
    passes, sigma, dark_level, fleck = DETAIL[params.detail]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    steps = {"grayscale": gray}
    if already_drawn:
        smooth = cv2.GaussianBlur(gray, (0, 0), sigma / 2)
        level, _ = cv2.threshold(smooth, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        ink = np.where(smooth <= level, 255, 0).astype(np.uint8)
        return _drop_specks(ink, fleck * ink.size), steps

    even = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(gray)
    smooth = even
    for _ in range(passes):
        smooth = cv2.bilateralFilter(smooth, 15, 45, 12)

    # Lines: where the image is darker than its neighbourhood (extended difference of Gaussians).
    sensitivity = params.edge_sensitivity / 100
    base = smooth.astype(np.float32)
    near = cv2.GaussianBlur(base, (0, 0), sigma)
    wide = cv2.GaussianBlur(base, (0, 0), sigma * 2.5)
    lines = np.where(near - wide < -(14 - 11 * sensitivity), 255, 0).astype(np.uint8)
    # Strong outlines, for boundaries between two mid tones.
    high = 260 - 170 * sensitivity
    canny = cv2.Canny(cv2.GaussianBlur(smooth, (0, 0), sigma), high * 0.4, high, L2gradient=True)
    canny = _drop_specks(canny, 60 * sigma / 2)  # short, broken edge fragments
    edges = cv2.bitwise_or(lines, canny)
    steps["edges"] = edges

    # Shadows: solid dark masses, relative to this photo's own mid tone.
    tone = cv2.GaussianBlur(gray, (0, 0), sigma * 2)
    level, _ = cv2.threshold(tone, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    shadows = np.where(tone <= level * dark_level, 255, 0).astype(np.uint8)
    steps["shadows"] = shadows

    px_per_mm = rgb.shape[1] / params.width_mm
    stroke = cv2.dilate(canny, _disc(params.stroke_mm * px_per_mm))
    ink = cv2.bitwise_or(cv2.bitwise_or(lines, shadows), stroke)
    ink = _padded(cv2.MORPH_CLOSE, ink, _disc(sigma * 2), 0)
    # Blur-and-threshold rounds off jagged outlines.
    ink = np.where(cv2.GaussianBlur(ink, (0, 0), sigma) > 127, 255, 0).astype(np.uint8)
    return _drop_specks(ink, fleck * ink.size), steps


def _thicken_thin_lines(ink: np.ndarray, min_px: float) -> np.ndarray:
    """Widen lines too narrow to cut to the minimum width; drop fragments too short to matter."""
    solid = _padded(cv2.MORPH_OPEN, ink, _disc(min_px), 0)
    thin = cv2.subtract(ink, cv2.dilate(solid, _disc(3)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    extent = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = extent >= 2.5 * min_px
    keep[0] = False
    core = np.where(keep[labels], 255, 0).astype(np.uint8)
    # Work from the centre of each line so all of them end up about equally wide.
    depth = cv2.distanceTransform(core, cv2.DIST_L2, 3)
    ridge = np.where((depth > 0) & (depth >= cv2.dilate(depth, _disc(3)) - 0.5), 255, 0).astype(np.uint8)
    wide = cv2.dilate(ridge, _disc(min_px))
    return cv2.bitwise_or(solid, cv2.morphologyEx(wide, cv2.MORPH_OPEN, _disc(min_px)))


def _bridge(mask: np.ndarray, width_px: float) -> tuple[np.ndarray, int]:
    """Join each enclosed white island to the attached material with the shortest white strip."""
    mask = mask.copy()
    bridges = 0
    thickness = max(2, int(np.ceil(width_px)))
    limit = len(enclosed_islands(mask)[2])
    for _ in range(limit):
        labels, _, islands = enclosed_islands(mask)
        if not islands:
            break
        island_px = np.isin(labels, islands)
        attached = (mask == 255) & ~island_px
        if not attached.any():
            break
        distance, nearest = cv2.distanceTransformWithLabels(
            (~attached).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        distance[~island_px] = np.inf
        start = np.unravel_index(int(np.argmin(distance)), distance.shape)
        ends = np.argwhere(attached & (nearest == nearest[start]))
        end = ends[0]
        cv2.line(mask, (int(start[1]), int(start[0])), (int(end[1]), int(end[0])), 255, thickness)
        bridges += 1
    return mask, bridges


def make_cut_safe(line_art: np.ndarray, params: StencilParams):
    """Return (mask, islands overlay RGB, warnings) with no enclosed white islands left."""
    min_px = max(2.0, params.min_detail_mm * line_art.shape[1] / params.width_mm)
    min_area = np.pi / 4 * min_px**2
    before = small_features(line_art, min_px)
    ink = 255 - line_art
    ink = _thicken_thin_lines(ink, min_px)
    webs = _padded(cv2.MORPH_CLOSE, ink, _disc(min_px), 0)    # material too thin to survive
    thin_web_pixels = int(np.count_nonzero(webs != ink))
    mask = 255 - _drop_specks(webs, min_area)

    labels, stats, islands = enclosed_islands(mask)
    overlay = cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)
    overlay[np.isin(labels, islands)] = (230, 40, 90)
    island_area = int(sum(stats[i, cv2.CC_STAT_AREA] for i in islands))

    bridges = 0
    filled = len(islands)
    if params.islands == "bridge" and islands:
        # Islands too small to hold a bridge are still filled.
        tiny = [i for i in islands if stats[i, cv2.CC_STAT_AREA] < 4 * min_area]
        mask[np.isin(labels, tiny)] = 0
        mask, bridges = _bridge(mask, min_px)
        # Bridges may slice off slivers of opening; drop those (this only joins material).
        mask = 255 - _drop_specks(255 - mask, min_area)
        filled = len(tiny)
    labels, _, remaining = enclosed_islands(mask)
    mask[np.isin(labels, remaining)] = 0
    if params.islands == "bridge":
        filled += len(remaining)

    px_area = (params.width_mm / line_art.shape[1]) ** 2
    warnings = {
        "enclosed_islands_found": len(islands),
        "enclosed_islands_removed": filled,
        "island_bridges_added": bridges,
        "island_area_mm2": round(island_area * px_area, 2),
        "small_features_before_cleanup": before,
        "small_features": small_features(mask, min_px * 0.9),
        "thin_material_filled_mm2": round(thin_web_pixels * px_area, 2),
    }
    return mask, overlay, warnings


def vectorize(mask: np.ndarray, params: StencilParams, title: str):
    """Return (svg text, agreement with the mask, artwork size in mm). Never yields a trapped island."""
    px_per_mm = mask.shape[1] / params.width_mm
    tolerance = float(np.clip(0.05 * px_per_mm, 0.35, 1.5))
    for attempt in (tolerance, tolerance / 2, 0.0):
        shapes = svg.trace(mask, attempt)
        text = svg.build(shapes, mask.shape, params.width_mm, title)
        rendered = svg.rasterize(text, mask.shape)
        match = agreement(mask, rendered)
        if match >= 0.98 and island_count(rendered) == 0:
            return text, match, svg.bounds_mm(shapes, mask.shape, params.width_mm)
    raise RuntimeError("The vector outline didn't match the stencil closely enough, so no SVG was written.")


def prepare(rgb: np.ndarray) -> np.ndarray:
    """Bring any photo to the working size, so settings mean the same for every photo."""
    scale = WORKING_SIDE / max(rgb.shape[:2])
    size = (max(1, round(rgb.shape[1] * scale)), max(1, round(rgb.shape[0] * scale)))
    return cv2.resize(rgb, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)


def process(rgb: np.ndarray, params: StencilParams, title: str = "Stencil", already_drawn: bool = False,
            checkpoint: Callable[[], None] = lambda: None) -> StencilResult:
    """`checkpoint` is called between stages and may raise to cancel."""
    work = prepare(rgb)
    checkpoint()
    ink, steps = draw_line_art(work, params, already_drawn)
    result = StencilResult(line_art=255 - ink, intermediates=steps)
    height_mm = params.width_mm * work.shape[0] / work.shape[1]
    result.size = {"width_mm": round(params.width_mm, 3), "height_mm": round(height_mm, 3),
                   "pixels": [work.shape[1], work.shape[0]],
                   "dpi": round(work.shape[1] / (params.width_mm / 25.4), 2)}
    checkpoint()
    if params.cut_safe:
        mask, overlay, result.warnings = make_cut_safe(result.line_art, params)
        steps["islands_overlay"] = overlay
        checkpoint()
        result.svg, match, art = vectorize(mask, params, title)
        result.cut_safe = mask
        result.warnings["svg_match"] = round(float(match), 4)
        result.size["artwork_mm"] = art
        if not (mask == 0).any():
            result.warnings["empty"] = "Nothing is left to cut. Try more detail or a larger width."
        elif (mask == 0).mean() > 0.6:
            result.warnings["mostly_black"] = (
                "Over 60% of the sheet would be cut away. "
                + ("Try 'Join with bridges' for islands, or less detail." if params.islands == "fill"
                   else "A photo with a lighter background may work better."))
    return result


def transparent(mask: np.ndarray) -> np.ndarray:
    """Black ink on a fully transparent background."""
    out = np.zeros((*mask.shape, 4), np.uint8)
    out[..., 3] = 255 - mask
    return out
