"""Settings, cut safety and vector output for silhouettes, stencils and line art. Deterministic, CPU only.

drawing.py draws. This module makes the drawing safe to cut and turns it into an SVG. AI pictures use the same path.
"""

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import drawing, svg
from .drawing import DETAIL, WORKING_SIDE, disc, drop_specks, padded
from .stencil_validation import agreement, enclosed_islands, island_count, small_features

SILHOUETTE, DETAILED, LINE_ART = "silhouette", "detailed", "line_art"
WHOLE, AUTO, PERSON, MANUAL, PICKED = "whole", "auto", "person", "manual", "picked"
SUBJECTS = (WHOLE, PICKED, AUTO, PERSON, MANUAL)
CHOICES = {
    "mode": (SILHOUETTE, DETAILED, LINE_ART), "subject": SUBJECTS, "detail": tuple(DETAIL),
    "background_treatment": ("keep", "simplify", "remove"), "look": ("clean", "woodcut", "storybook", "bold"),
    "cut_safety": ("off", "moderate", "strong"), "line_character": ("brush", "even", "carved"),
    "bridge_strategy": ("shortest", "vertical", "double"), "islands": ("bridge", "fill"),
    "background": ("transparent", "white"),
}
# What each cut-safety level sets. The numbers can be changed afterwards.
CUT_LEVELS = {
    "moderate": {"bridge_mm": 1.0, "min_line_mm": 1.0, "min_gap_mm": 1.0, "min_island_mm": 2.0, "cut_priority": 50},
    "strong": {"bridge_mm": 1.6, "min_line_mm": 1.2, "min_gap_mm": 1.2, "min_island_mm": 4.0, "cut_priority": 85},
}


@dataclass
class StencilParams:
    mode: str = DETAILED
    subject: str = WHOLE
    detail: str = "balanced"
    background_treatment: str = "remove"   # only used when there is a subject
    look: str = "clean"
    cut_safety: str = "moderate"
    width_mm: float = 76.2
    # Subject and mask
    mask_grow_mm: float = 0.0
    mask_smooth_mm: float = 0.3
    crop: bool = True
    crop_padding: int = 5                  # percent of the subject's longer side
    background_suppression: int = 80
    # Structure and tone
    edge_sensitivity: int = 50
    interior_detail: int = 55
    outer_mm: float = 1.0                  # the outline around the subject
    balance: int = 0                       # above 0: more black
    shadows: int = 50
    local_contrast: int = 25
    noise_reduction: int = 30
    simplification: int = 30
    min_detail_mm: float = 0.8             # smallest mark that is kept
    # Lines
    stroke_mm: float = 0.8
    line_density: int = 60
    line_smooth: int = 30
    line_simplify: int = 10
    line_character: str = "brush"
    # Cutting
    bridge_mm: float = 1.0
    min_line_mm: float = 1.0               # narrowest opening
    min_gap_mm: float = 1.0                # narrowest strip of material between openings
    min_island_mm: float = 2.0             # loose pieces smaller than this are cut away
    bridge_strategy: str = "shortest"
    islands: str = "bridge"                # "bridge": keep loose pieces, joined by strips; "fill": cut them away
    cut_priority: int = 50                 # 0: keep fine details; 100: most reliable to cut
    background: str = "transparent"        # of the exported PNG

    def __post_init__(self):
        for name, allowed in CHOICES.items():
            if getattr(self, name) not in allowed:
                raise ValueError(f"Unknown value for {name.replace('_', ' ')}: {getattr(self, name)}")
        if not 10 <= self.width_mm <= 1000:
            raise ValueError("The finished width must be between 10 and 1000 mm.")
        for name, label in (("min_detail_mm", "smallest detail"), ("stroke_mm", "line thickness"),
                            ("bridge_mm", "bridge thickness"), ("min_line_mm", "narrowest opening"),
                            ("min_gap_mm", "narrowest gap")):
            if not 0 < getattr(self, name) <= self.width_mm / 4:
                raise ValueError(f"The {label} must be above 0 and at most a quarter of the width.")
        if not 0 <= self.outer_mm <= self.width_mm / 4 or not 0 <= self.min_island_mm <= self.width_mm / 2:
            raise ValueError("The outline or the smallest loose piece is too large for this width.")
        if abs(self.mask_grow_mm) > self.width_mm / 4 or not 0 <= self.mask_smooth_mm <= self.width_mm / 4:
            raise ValueError("The mask can grow, shrink or be smoothed by at most a quarter of the width.")

    @property
    def cut_safe(self) -> bool:
        return self.cut_safety != "off"

    @classmethod
    def from_saved(cls, saved: dict) -> "StencilParams":
        """Read settings from a result or project of any version."""
        return cls(**upgrade(saved))


def upgrade(saved: dict) -> dict:
    """Settings from before version 0.4 have no output mode and worked on the whole photo."""
    known = {f.name for f in dataclasses.fields(StencilParams)}
    new = {k: v for k, v in saved.items() if k in known}
    if saved and "mode" not in saved:
        small = saved.get("min_detail_mm", 1.0)
        new |= {"mode": DETAILED, "subject": WHOLE, "cut_safety": "moderate" if saved.get("cut_safe", True) else "off",
                "bridge_mm": small, "min_line_mm": small, "min_gap_mm": small}
    return new


@dataclass
class StencilResult:
    line_art: np.ndarray
    cut_safe: np.ndarray | None = None
    svg: str | None = None
    intermediates: dict[str, np.ndarray] = field(default_factory=dict)
    warnings: dict = field(default_factory=dict)
    size: dict = field(default_factory=dict)


# ---- cut safety --------------------------------------------------------------------


def _widen_thin_openings(ink: np.ndarray, min_px: float, shortest: float) -> np.ndarray:
    """Widen openings too narrow to cut; drop fragments shorter than `shortest` times the minimum width."""
    # A tenth thinner than asked is let through, so that a line drawn at the limit isn't widened here and there.
    solid = padded(cv2.MORPH_OPEN, ink, disc(min_px * 0.9), 0)
    thin = cv2.subtract(ink, cv2.dilate(solid, disc(3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    extent = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = extent >= shortest * min_px
    keep[0] = False
    core = np.where(keep[labels], 255, 0).astype(np.uint8)
    # Work from the centre of each line so all of them end up about equally wide.
    depth = cv2.distanceTransform(core, cv2.DIST_L2, 3)
    ridge = np.where((depth > 0) & (depth >= cv2.dilate(depth, disc(3)) - 0.5), 255, 0).astype(np.uint8)
    wide = cv2.dilate(ridge, disc(min_px))
    joined = cv2.bitwise_or(solid, cv2.morphologyEx(wide, cv2.MORPH_OPEN, disc(min_px)))
    # A line about as thin as allowed is widened in some places only. Rounding evens that out; straight lines keep their width.
    even = drawing.rounded(joined, min_px * 0.45)
    return cv2.bitwise_or(even, padded(cv2.MORPH_OPEN, joined, disc(min_px * 2.5), 0))


def _nearest(island: np.ndarray, attached: np.ndarray):
    """The shortest way from an island to the attached material: ((x, y) start, (x, y) end)."""
    distance, nearest = cv2.distanceTransformWithLabels(
        (~attached).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    distance[~island] = np.inf
    start = np.unravel_index(int(np.argmin(distance)), distance.shape)
    if not np.isfinite(distance[start]):
        return None
    end = np.argwhere(attached & (nearest == nearest[start]))[0]
    return (int(start[1]), int(start[0])), (int(end[1]), int(end[0]))


def _straight_up_or_down(island: np.ndarray, attached: np.ndarray):
    """The shortest vertical way out of an island, or None if there is none."""
    rows = np.arange(island.shape[0])[:, None]
    columns = np.flatnonzero(island.any(0))
    here, there = island[:, columns], attached[:, columns]
    best = None
    for sign in (1, -1):
        edge = np.where(here, rows * sign, -10**6).max(0)              # the island's last row in this direction
        beyond = there & (rows * sign > edge)
        reach = np.where(beyond, rows * sign, 10**6).min(0)
        gap = reach - edge
        at = int(np.argmin(gap))
        if reach[at] < 10**6 and (best is None or gap[at] < best[0]):
            best = (gap[at], (int(columns[at]), int(edge[at] * sign)), (int(columns[at]), int(reach[at] * sign)))
    return best and best[1:]


def _bridge(mask: np.ndarray, width_px: float, strategy: str) -> tuple[np.ndarray, int]:
    """Join each loose white piece to the attached material with white strips."""
    mask = mask.copy()
    bridges = 0
    thickness = max(2, int(np.ceil(width_px)))
    for _ in range(len(enclosed_islands(mask)[2])):
        labels, _, islands = enclosed_islands(mask)
        if not islands:
            break
        loose = np.isin(labels, islands)
        attached = (mask == 255) & ~loose
        if not attached.any():
            break
        way = _nearest(loose, attached)
        island = labels == labels[way[0][1], way[0][0]]
        if strategy == "vertical":
            way = _straight_up_or_down(island, attached) or way
        ways = [way]
        if strategy == "double":        # a second strip on the far side, so the piece can't swing
            ys, xs = np.nonzero(island)
            middle = np.array([xs.mean(), ys.mean()])
            toward = np.array(way[1]) - middle
            far = island.copy()
            far[ys, xs] = ((np.column_stack([xs, ys]) - middle) @ toward) < 0
            second = _nearest(far, attached) if far.any() else None
            ways += [second] if second else []
        for start, end in ways:
            cv2.line(mask, start, end, 255, thickness)
            bridges += 1
    return mask, bridges


def make_cut_safe(line_art: np.ndarray, params: StencilParams):
    """Return (mask, islands overlay RGB, warnings) with no loose white pieces left."""
    px_per_mm = line_art.shape[1] / params.width_mm
    line_px, gap_px = max(2.0, params.min_line_mm * px_per_mm), max(1.0, params.min_gap_mm * px_per_mm)
    care = params.cut_priority / 100
    min_area = np.pi / 4 * line_px**2 * (0.6 + 1.6 * care)
    before = small_features(line_art, line_px)
    ink = _widen_thin_openings(255 - line_art, line_px, 1.5 + 2.5 * care)
    webs = padded(cv2.MORPH_CLOSE, ink, disc(gap_px), 0)    # strips of material too thin to survive
    thin_web_pixels = int(np.count_nonzero(webs != ink))
    mask = 255 - drop_specks(webs, min_area)

    labels, stats, islands = enclosed_islands(mask)
    overlay = cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB)
    overlay[np.isin(labels, islands)] = (230, 40, 90)
    island_area = int(sum(stats[i, cv2.CC_STAT_AREA] for i in islands))

    bridges, filled = 0, len(islands)
    if params.islands == "bridge" and islands:
        smallest = np.pi / 4 * max(params.min_island_mm * px_per_mm, params.bridge_mm * px_per_mm) ** 2
        tiny = [i for i in islands if stats[i, cv2.CC_STAT_AREA] < smallest]
        mask[np.isin(labels, tiny)] = 0
        mask, bridges = _bridge(mask, params.bridge_mm * px_per_mm, params.bridge_strategy)
        # Bridges may slice off slivers of opening; drop those (this only joins material).
        mask = 255 - drop_specks(255 - mask, min_area)
        filled = len(tiny)
    labels, _, remaining = enclosed_islands(mask)
    mask[np.isin(labels, remaining)] = 0
    if params.islands == "bridge":
        filled += len(remaining)

    px_area = 1 / px_per_mm**2
    warnings = {
        "enclosed_islands_found": len(islands),
        "enclosed_islands_removed": filled,
        "island_bridges_added": bridges,
        "island_area_mm2": round(island_area * px_area, 2),
        "loose_pieces_left": island_count(mask),
        "small_features_before_cleanup": before,
        "small_features": small_features(mask, line_px * 0.9),
        "thin_material_filled_mm2": round(thin_web_pixels * px_area, 2),
    }
    return mask, overlay, warnings


def vectorize(mask: np.ndarray, params: StencilParams, title: str, for_cutting: bool = True):
    """Return (svg text, agreement with the mask, artwork size in mm).

    For cutting, an SVG with a loose piece is never returned.
    """
    px_per_mm = mask.shape[1] / params.width_mm
    tolerance = float(np.clip(0.05 * px_per_mm, 0.35, 1.5))
    for attempt in (tolerance, tolerance / 2, 0.0):
        shapes = svg.trace(mask, attempt)
        text = svg.build(shapes, mask.shape, params.width_mm, title)
        rendered = svg.rasterize(text, mask.shape)
        match = agreement(mask, rendered)
        if match >= (0.98 if for_cutting else 0.95) and not (for_cutting and island_count(rendered)):
            return text, match, svg.bounds_mm(shapes, mask.shape, params.width_mm)
    raise RuntimeError("The vector outline didn't match the drawing closely enough, so no SVG was written.")


# ---- the whole way -----------------------------------------------------------------


def clean_drawing(rgb: np.ndarray, mask: np.ndarray | None, params: StencilParams, side: int):
    """Turn a picture that is already drawn (by the AI) into pure black and white. Returns (ink, steps)."""
    whole = dataclasses.replace(params, crop=False, mask_grow_mm=0.0, mask_smooth_mm=0.0, noise_reduction=0,
                                background_treatment="keep")
    c = drawing.compose(rgb, mask, whole, side)
    sigma = DETAIL[params.detail][0]
    gray = cv2.cvtColor(c.rgb, cv2.COLOR_RGB2GRAY)
    soft = cv2.GaussianBlur(gray, (0, 0), max(0.6, sigma * c.scale * (0.3 if params.mode == LINE_ART else 0.5)))
    level, _ = cv2.threshold(soft, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    ink = np.where(soft <= level + params.balance, 255, 0).astype(np.uint8)
    steps = {"grayscale": gray}
    if c.mask is not None:
        steps["subject_mask"] = c.mask
        if params.background_treatment == "remove":
            ink = cv2.bitwise_and(ink, c.mask)
        if params.background_treatment != "keep":
            ink = cv2.bitwise_or(ink, c.mask if params.mode == SILHOUETTE and not params.interior_detail
                                 else drawing.contour_band(c.mask, params.outer_mm * c.px_per_mm))
    return drop_specks(ink, drawing.smallest(c, params)), steps


def process(rgb: np.ndarray, params: StencilParams, title: str = "Stencil", already_drawn: bool = False,
            checkpoint: Callable[[], None] = lambda: None, mask: np.ndarray | None = None,
            side: int = WORKING_SIDE, vector: bool = True) -> StencilResult:
    """`mask` marks the subject. `checkpoint` is called between stages and may raise to cancel.

    A smaller `side` with vector=False gives a quick, approximate preview.
    """
    if params.subject != WHOLE and mask is None:
        raise ValueError("This photo has no subject mask yet.")
    if params.subject == WHOLE:
        mask = None
    if already_drawn:
        ink, steps = clean_drawing(rgb, mask, params, side)
    else:
        composition = drawing.compose(rgb, mask, params, side)
        checkpoint()
        ink, steps = drawing.draw(composition, params)
    checkpoint()
    return finish(255 - ink, params, title, steps, checkpoint, vector)


def finish(line_art: np.ndarray, params: StencilParams, title: str = "Stencil", steps: dict | None = None,
           checkpoint: Callable[[], None] = lambda: None, vector: bool = True) -> StencilResult:
    """Cut safety, vectors and measurements for a finished black-and-white drawing."""
    result = StencilResult(line_art=line_art, intermediates=steps if steps is not None else {})
    height, width = line_art.shape
    result.size = {"width_mm": round(params.width_mm, 3), "height_mm": round(params.width_mm * height / width, 3),
                   "pixels": [width, height], "dpi": round(width / (params.width_mm / 25.4), 2)}
    final = line_art
    if params.cut_safe:
        final, overlay, result.warnings = make_cut_safe(line_art, params)
        result.intermediates["islands_overlay"] = overlay
        result.cut_safe = final
        checkpoint()
        if (final == 0).mean() > 0.6:
            result.warnings["mostly_black"] = (
                "Over 60% of the sheet would be cut away. Try fewer shadows, or a lower black and white balance.")
    if not (final == 0).any():
        result.warnings["empty"] = "Nothing is left to draw. Try more detail, a larger width or another subject."
    if vector:
        result.svg, match, art = vectorize(final, params, title, for_cutting=params.cut_safe)
        result.warnings["svg_match"] = round(float(match), 4)
        result.size["artwork_mm"] = art
    return result


def transparent(mask: np.ndarray) -> np.ndarray:
    """Black ink on a fully transparent background."""
    out = np.zeros((*mask.shape, 4), np.uint8)
    out[..., 3] = 255 - mask
    return out
