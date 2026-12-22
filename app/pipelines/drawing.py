"""Photo + subject mask -> black-and-white drawing. Deterministic, CPU only.

compose()    cuts the subject out and quiets the background
structure()  finds outlines that belong to shapes, and ignores texture such as leaves
silhouette(), detailed() and line_art() each draw in their own way

Masks: 255 = subject. Ink: 255 = black. Sizes in pixels assume a working picture of WORKING_SIDE;
smaller previews scale them down, so they look the same.
"""

from dataclasses import dataclass

import cv2
import numpy as np

WORKING_SIDE = 1600

# How coarse to look (sigma in pixels), and how much larger than the smallest detail a mark must be, per detail level.
DETAIL = {
    "very_simple": (6.5, 5.0), "simplified": (4.6, 3.0), "balanced": (3.2, 1.6),
    "detailed": (2.3, 1.0), "very_detailed": (1.6, 0.6),
}


@dataclass
class Composition:
    rgb: np.ndarray                 # cropped, scaled to the working size, background treated
    mask: np.ndarray | None         # the subject at the same size, or None for the whole picture
    scale: float                    # working size relative to WORKING_SIDE
    px_per_mm: float
    box: tuple[int, int, int, int]  # x, y, width and height of the part of the photo that is used

    @property
    def inside(self) -> np.ndarray:
        return np.ones(self.rgb.shape[:2], bool) if self.mask is None else self.mask > 127

    background_removed: bool = False

    @property
    def drawable(self) -> np.ndarray:
        """Where there may be ink."""
        return self.inside if self.background_removed else np.ones(self.rgb.shape[:2], bool)


def disc(diameter: float) -> np.ndarray:
    size = max(1, int(round(diameter))) | 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def padded(operation, image: np.ndarray, kernel: np.ndarray, fill: int) -> np.ndarray:
    pad = kernel.shape[0]
    big = cv2.copyMakeBorder(image, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=fill)
    return cv2.morphologyEx(big, operation, kernel)[pad:-pad, pad:-pad]


def drop_specks(ink: np.ndarray, min_area: float) -> np.ndarray:
    """Remove ink blobs smaller than `min_area` pixels (ink = 255)."""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= min_area
    keep[0] = False
    return np.where(keep[labels], 255, 0).astype(np.uint8)


def _tidy(ink: np.ndarray, min_area: float) -> np.ndarray:
    """Remove specks of black and pinholes of white."""
    return 255 - drop_specks(255 - drop_specks(ink, min_area), min_area)


def rounded(ink: np.ndarray, sigma: float) -> np.ndarray:
    """Blur and threshold: rounds off jagged outlines."""
    return ink if sigma < 0.3 else np.where(cv2.GaussianBlur(ink, (0, 0), sigma) > 127, 255, 0).astype(np.uint8)


# ---- composition -------------------------------------------------------------------


def refine_mask(mask: np.ndarray, grow_px: float, smooth_px: float) -> np.ndarray:
    """A clean black-and-white mask, grown (or shrunk, if negative) and with a smoother edge."""
    mask = np.where(mask > 127, 255, 0).astype(np.uint8)
    if abs(grow_px) >= 0.5:
        mask = padded(cv2.MORPH_DILATE if grow_px > 0 else cv2.MORPH_ERODE, mask, disc(2 * abs(grow_px)), 0)
    return rounded(mask, smooth_px)


def compose(rgb: np.ndarray, mask: np.ndarray | None, p, side: int = WORKING_SIDE) -> Composition:
    height, width = rgb.shape[:2]
    x, y, w, h = 0, 0, width, height
    if mask is not None:
        if mask.shape != (height, width):
            mask = cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)
        found = cv2.boundingRect((mask > 127).astype(np.uint8))
        if not found[2]:
            raise ValueError("The subject mask is empty. Choose Edit Mask and paint the subject, or use Whole image.")
        if p.crop:
            pad = round(max(found[2:]) * p.crop_padding / 100) + 2
            x, y = max(0, found[0] - pad), max(0, found[1] - pad)
            w = min(width, found[0] + found[2] + pad) - x
            h = min(height, found[1] + found[3] + pad) - y
    factor = side / max(w, h)
    size = (max(1, round(w * factor)), max(1, round(h * factor)))
    how = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
    work = cv2.resize(rgb[y:y + h, x:x + w], size, interpolation=how)
    px_per_mm = size[0] / p.width_mm
    if mask is not None:
        mask = cv2.resize(mask[y:y + h, x:x + w], size, interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR)
        mask = refine_mask(mask, p.mask_grow_mm * px_per_mm, p.mask_smooth_mm * px_per_mm)
        if not mask.any():
            raise ValueError("Nothing is left of the subject after shrinking and smoothing its mask.")
        if p.background_treatment == "remove":
            work = _without_background(work, mask, 40 * side / WORKING_SIDE)
        elif p.background_treatment == "simplify" and p.background_suppression:
            calm = cv2.GaussianBlur(work, (0, 0), (2 + p.background_suppression * 0.3) * side / WORKING_SIDE)
            work = np.where(mask[..., None] > 127, work, calm)
    return Composition(work, mask, side / WORKING_SIDE, px_per_mm, (x, y, w, h),
                       mask is not None and p.background_treatment == "remove")


def _without_background(rgb: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    """Continue the subject's own colors outwards, so its edge isn't mistaken for a line inside it."""
    small = 0.25
    inner = cv2.erode(mask, disc(5))
    weight = cv2.resize((inner > 127).astype(np.float32), None, fx=small, fy=small, interpolation=cv2.INTER_AREA)
    color = cv2.resize(rgb, (weight.shape[1], weight.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
    total, amount = np.zeros_like(color), np.zeros_like(weight)
    for spread in (sigma * small / 4, sigma * small, sigma * small * 6):
        total += cv2.GaussianBlur(color * weight[..., None], (0, 0), spread) * (0.02 if spread > sigma else 1)
        amount += cv2.GaussianBlur(weight, (0, 0), spread) * (0.02 if spread > sigma else 1)
    fill = total / np.maximum(amount, 1e-6)[..., None]
    fill = cv2.resize(np.where(amount[..., None] > 1e-5, fill, 255), (rgb.shape[1], rgb.shape[0]))
    return np.where(inner[..., None] > 127, rgb, fill.clip(0, 255).astype(np.uint8))


# ---- tone and structure ------------------------------------------------------------


def _smooth_photo(c: Composition, p) -> np.ndarray:
    """Remove texture but keep the edges of shapes (rolling guidance: small things first, edges stay)."""
    sigma = DETAIL[p.detail][0] * c.scale
    rgb = c.rgb
    if p.noise_reduction:
        rgb = cv2.bilateralFilter(rgb, max(3, round(9 * c.scale)) | 1, 10 + p.noise_reduction * 0.6,
                                  max(1.0, 7 * c.scale))
    grain = sigma * (0.5 + p.simplification / 50)
    small = min(1.0, 2.2 / max(grain, 1e-3))       # large grain sizes don't need every pixel
    work = cv2.resize(rgb, None, fx=small, fy=small, interpolation=cv2.INTER_AREA) if small < 1 else rgb
    work = cv2.ximgproc.rollingGuidanceFilter(work, d=-1, sigmaColor=22, sigmaSpace=max(0.8, grain * small), numOfIter=4)
    return cv2.resize(work, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC) if small < 1 else work


def _lightness(smooth: np.ndarray, c: Composition, p) -> np.ndarray:
    """Lightness from 0 to 255, stretched over the subject's own range, so the background doesn't set the scale."""
    light = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[..., 0]
    if p.local_contrast:
        even = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(4, 4)).apply(light)
        light = cv2.addWeighted(light, 1 - p.local_contrast / 100, even, p.local_contrast / 100, 0)
    low, high = np.percentile(light[c.inside], (2, 98))
    light = (light.astype(np.float32) - low) * (255 / max(high - low, 20))
    if c.mask is not None and p.background_treatment == "simplify":
        light[~c.inside] += p.background_suppression * 2.55       # fades to white
    return light.clip(0, 255)


def structure(smooth: np.ndarray, c: Composition, p) -> tuple[np.ndarray, np.ndarray]:
    """(thin edge lines, their strength 0..1). Long, consistent edges count; busy texture doesn't."""
    sigma = DETAIL[p.detail][0] * c.scale
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[..., 1:] *= 1.3                                   # color borders matter as much as light and dark
    lab = cv2.GaussianBlur(lab, (0, 0), max(0.8, sigma * 0.6))
    dx, dy = cv2.Sobel(lab, cv2.CV_32F, 1, 0, scale=0.25), cv2.Sobel(lab, cv2.CV_32F, 0, 1, scale=0.25)
    xx, yy, xy = (dx * dx).sum(2), (dy * dy).sum(2), (dx * dy).sum(2)
    size = np.sqrt(xx + yy)
    # Direction of each edge, and how much its neighbourhood agrees with it.
    angle = 0.5 * np.arctan2(2 * xy, xx - yy)
    sxx, syy, sxy = (cv2.GaussianBlur(v, (0, 0), sigma * 2.2) for v in (xx, yy, xy))
    coherence = np.sqrt((sxx - syy) ** 2 + 4 * sxy**2) / (sxx + syy + 1e-3)
    # A strong edge in a calm area is an outline. In an area full of edges it is texture.
    busy = cv2.GaussianBlur(size, (0, 0), sigma * 7)
    strength = size * (0.35 + 0.65 * coherence) / (1 + 0.5 * busy / (size + 1e-3))
    if c.mask is not None:
        rim = cv2.erode(c.mask, disc(sigma * 2.5), borderType=cv2.BORDER_CONSTANT, borderValue=255)
        if p.background_treatment == "remove":
            strength[rim < 128] = 0                       # the outline itself comes from the mask
        elif p.background_treatment == "simplify":
            strength[c.mask < 128] *= 1 - p.background_suppression / 100
    scale = max(np.percentile(strength[c.inside], 99), 1.5)
    strength = (strength / scale).clip(0, 1)
    high = 0.62 - 0.55 * p.edge_sensitivity / 100
    gx, gy = (np.round(strength * f(angle) * 8000).astype(np.int16) for f in (np.cos, np.sin))
    lines = cv2.Canny(gx, gy, high * 0.4 * 8000, high * 8000, L2gradient=True)
    return lines, strength


# ---- strokes -----------------------------------------------------------------------


def trace_lines(lines: np.ndarray, min_length: float) -> list[np.ndarray]:
    """Turn thin lines into ordered lists of (x, y) points, split where lines meet."""
    on = np.pad(cv2.ximgproc.thinning(drop_specks(lines, min_length), thinningType=cv2.ximgproc.THINNING_GUOHALL), 1) > 0
    # Going once around a pixel, count how often a line begins: 1 at a loose end, 2 along a line, more where lines meet.
    ring = [np.roll(on, shift, (0, 1)) for shift in ((1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1))]
    arms = sum((~ring[k] & ring[(k + 1) % 8]).astype(np.uint8) for k in range(8))
    meeting = on & (arms > 2)
    row = on.shape[1]
    around = (1, row, -1, -row, row + 1, row - 1, 1 - row, -row - 1)
    left, joints = bytearray((on & ~meeting).tobytes()), meeting.tobytes()
    starts = np.concatenate([np.flatnonzero(on & (arms == 1)), np.flatnonzero(on & (arms != 1) & ~meeting)])
    paths = []

    def walk(at: int) -> list[int]:
        path = [at]
        while True:
            for step in around:
                if left[at + step]:
                    at += step
                    left[at] = 0
                    path.append(at)
                    break
            else:
                return path + [at + step for step in around if joints[at + step]][:1]

    for at in starts:                       # loose ends first, then loops
        at = int(at)
        if left[at]:
            left[at] = 0
            path = walk(at)
            path = walk(at)[:0:-1] + path   # a second walk goes the other way
            if len(path) >= min_length:
                y, x = np.divmod(np.array(path), row)
                paths.append(np.column_stack([x, y]).astype(np.float32) - 1)
    return paths


def _smooth_path(points: np.ndarray, sigma: float, closed: bool = False) -> np.ndarray:
    if sigma < 0.3 or len(points) < 5:
        return points
    reach = min(int(sigma * 3), len(points) - 1)
    ends = (points[-reach:], points[:reach]) if closed else (
        2 * points[0] - points[reach:0:-1], 2 * points[-1] - points[-2:-reach - 2:-1])
    long = np.concatenate([ends[0], points, ends[1]])
    soft = cv2.GaussianBlur(long.reshape(-1, 1, 2), (1, reach * 2 + 1), 0, sigmaY=sigma, borderType=cv2.BORDER_REPLICATE)
    return soft[len(ends[0]):len(ends[0]) + len(points), 0]


def _widths(count: int, base: float, character: str, weight: np.ndarray) -> np.ndarray:
    at = np.linspace(0, 1, count)
    if character == "even":
        return np.full(count, base)
    if character == "brush":       # swells in the middle and tapers to both ends
        return base * (0.35 + 1.0 * np.sin(np.pi * at) ** 0.7) * (0.7 + 0.6 * weight)
    return base * (1.5 - 1.25 * at) * (0.8 + 0.4 * weight)    # carved: starts wide, ends in a point


def draw_strokes(shape, paths, width_px: float, p, unit: float, strength=None, closed: bool = False,
                 character: str | None = None) -> np.ndarray:
    """Draw paths as strokes. Drawn at twice the size and reduced, so the edges come out smooth."""
    canvas = np.zeros((shape[0] * 2, shape[1] * 2), np.uint8)
    character = character or p.line_character
    for path in paths:
        weight = np.ones(len(path)) if strength is None else strength[
            path[:, 1].astype(int).clip(0, shape[0] - 1), path[:, 0].astype(int).clip(0, shape[1] - 1)]
        points = _smooth_path(path, p.line_smooth * 0.22 * unit, closed)
        tolerance = p.line_simplify * 0.09 * unit
        if tolerance > 0.2:
            index = _corners(points, tolerance)
            points, weight = points[index], weight[index]
        if closed:
            points, weight = np.vstack([points, points[:1]]), np.append(weight, weight[0])
        width = np.full(len(points), width_px) if closed else _widths(len(points), width_px, character, weight)
        spots = np.round((points * 2 + 0.5) * 16).astype(int)
        for (x1, y1), (x2, y2), wide in zip(spots[:-1].tolist(), spots[1:].tolist(), (width[:-1] + width[1:]).tolist(),
                                            strict=True):
            cv2.line(canvas, (x1, y1), (x2, y2), 255, max(1, round(wide)), cv2.LINE_AA, 4)
    return np.where(cv2.resize(canvas, (shape[1], shape[0]), interpolation=cv2.INTER_AREA) > 127, 255, 0).astype(np.uint8)


def _corners(points: np.ndarray, tolerance: float) -> list[int]:
    """The points to keep so that straight lines between them stay within `tolerance` (Douglas-Peucker)."""
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        first, last = todo.pop()
        if last - first < 2:
            continue
        way, rest = points[last] - points[first], points[first + 1:last] - points[first]
        length = float(np.hypot(*way))
        # A loop starts and ends at the same place, so there the distance to that place counts.
        away = np.hypot(*rest.T) if length < 1e-3 else np.abs(way[0] * rest[:, 1] - way[1] * rest[:, 0]) / length
        far = int(np.argmax(away))
        if away[far] > tolerance:
            middle = first + 1 + far
            keep.add(middle)
            todo += [(first, middle), (middle, last)]
    return sorted(keep)


def _outline(mask: np.ndarray) -> list[np.ndarray]:
    contours, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    return [c[:, 0].astype(np.float32) for c in contours if len(c) >= 12]


def _inner_lines(c: Composition, p, smooth, amount: float, longest: float):
    """The structural lines worth drawing. `amount` 0..1 decides how many: the strongest and longest stay."""
    lines, strength = structure(smooth, c, p)
    sigma = DETAIL[p.detail][0] * c.scale
    paths = trace_lines(lines, max(6, sigma * 4))
    scored = []
    for path in paths:
        at = strength[path[:, 1].astype(int).clip(0, strength.shape[0] - 1),
                      path[:, 0].astype(int).clip(0, strength.shape[1] - 1)]
        scored.append(float(at.mean()) * min(1.0, len(path) / longest) ** 0.5)
    least = 0.75 * (1 - amount) ** 1.6
    return [path for path, score in zip(paths, scored, strict=True) if score >= least], strength, lines


# ---- the three ways to draw --------------------------------------------------------


def _subject_shape(c: Composition, p, light) -> np.ndarray:
    """The silhouette: the mask, or without one the darker part of the picture."""
    if c.mask is not None and p.background_treatment != "keep":
        return c.mask
    return _dark(cv2.GaussianBlur(light, (0, 0), 6 * c.scale), c, p)


def _dark(light: np.ndarray, c: Composition, p) -> np.ndarray:
    """Black where the picture is dark for its surroundings, measured on the subject only."""
    inside = c.inside
    values = light[inside].astype(np.uint8).reshape(-1, 1)
    level, _ = cv2.threshold(values, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    weight = inside.astype(np.float32)
    reach = 90 * c.scale
    small = 0.125
    size = (max(1, round(light.shape[1] * small)), max(1, round(light.shape[0] * small)))
    top = cv2.GaussianBlur(cv2.resize(light * weight, size, interpolation=cv2.INTER_AREA), (0, 0), reach * small)
    below = cv2.GaussianBlur(cv2.resize(weight, size, interpolation=cv2.INTER_AREA), (0, 0), reach * small)
    near = cv2.resize(top / np.maximum(below, 1e-3), (light.shape[1], light.shape[0]))
    limit = 0.55 * level + 0.45 * near + p.balance * 1.6
    return np.where((light < limit) & c.drawable, 255, 0).astype(np.uint8)


def smallest(c: Composition, p) -> float:
    """Area in pixels of the smallest mark to keep."""
    return max(6.0, np.pi / 4 * (p.min_detail_mm * c.px_per_mm) ** 2 * DETAIL[p.detail][1] * (3 if p.look == "bold" else 1))


def _line_widths(c: Composition, p) -> tuple[float, float]:
    """(inner lines, outline) in pixels. The bold look draws both heavier than the sizes chosen."""
    heavier = 1.7 if p.look == "bold" else 1.0
    return p.stroke_mm * c.px_per_mm * heavier, p.outer_mm * c.px_per_mm * heavier


def _finish_shapes(ink: np.ndarray, c: Composition, p) -> np.ndarray:
    """The style's own way of cutting outlines."""
    if p.look == "clean":
        return ink
    if p.look == "storybook":
        return rounded(ink, 5 * c.scale)
    if p.look == "bold":
        return rounded(padded(cv2.MORPH_CLOSE, ink, disc(27 * c.scale), 0), 7 * c.scale)
    faceted = np.zeros_like(ink)                          # woodcut: straight knife cuts
    contours, _ = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    cuts = [q for q in (cv2.approxPolyDP(k, 4.5 * c.scale, True) for k in contours) if len(q) >= 3]
    cv2.drawContours(faceted, cuts, -1, 255, cv2.FILLED)
    return faceted


def _hatching(light: np.ndarray, dark: np.ndarray, c: Composition, p) -> np.ndarray:
    """Carved lines in the half-tones: thicker where the picture is darker."""
    pitch = max(9 * c.scale, 2.4 * max(p.min_detail_mm, p.stroke_mm * 0.8) * c.px_per_mm)
    height, width = light.shape
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    calm = cv2.GaussianBlur(light, (0, 0), 9 * c.scale)
    bend = cv2.GaussianBlur(light, (0, 0), 30 * c.scale) * 0.12 * c.scale      # lines follow the form a little
    wave = np.abs((((x * 0.45 + y * 0.9 + bend) / pitch) % 1) - 0.5) * 2       # 0 at the middle of a line
    limit = calm[dark > 0].max() if (dark > 0).any() else 60
    share = ((limit + 45 - calm) / 90).clip(0, 0.62)
    lines = np.where((wave < share) & (share > 0.16) & c.drawable, 255, 0).astype(np.uint8)
    return drop_specks(lines, pitch * pitch * 0.8)


def silhouette(c: Composition, p, steps: dict) -> np.ndarray:
    smooth = _smooth_photo(c, p)
    light = _lightness(smooth, c, p)
    ink = _subject_shape(c, p, light)
    sigma = DETAIL[p.detail][0] * c.scale
    ink = rounded(ink, sigma * (0.5 + p.simplification / 25))
    ink = _tidy(ink, smallest(c, p) * 3)
    if p.interior_detail:
        # Large light areas open up first, then the most important lines inside.
        amount = p.interior_detail / 100
        inner = cv2.erode(ink, disc(max(p.outer_mm * c.px_per_mm, 3) * 2), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        calm = cv2.GaussianBlur(light, (0, 0), sigma * 2.5)
        open_ = np.where((calm > 255 - 130 * amount + p.balance) & (inner > 0), 255, 0).astype(np.uint8)
        open_ = drop_specks(rounded(open_, sigma * 2), smallest(c, p) * 12)
        paths, _, _ = _inner_lines(c, p, smooth, amount * 0.6, 200 * c.scale)
        cuts = draw_strokes(ink.shape, paths, _line_widths(c, p)[0], p, c.scale, character="even")
        ink = cv2.subtract(ink, cv2.bitwise_or(open_, cv2.bitwise_and(cuts, inner)))
    steps["subject_shape"] = 255 - ink
    return _finish_shapes(ink, c, p)


def detailed(c: Composition, p, steps: dict) -> np.ndarray:
    smooth = _smooth_photo(c, p)
    steps["simplified_photo"] = smooth
    light = _lightness(smooth, c, p)
    sigma = DETAIL[p.detail][0] * c.scale
    least = smallest(c, p)

    calm = cv2.GaussianBlur(light, (0, 0), sigma * (0.6 + p.simplification / 40))
    lower = (50 - p.shadows) * 2.6                        # fewer shadows: only the darkest parts stay black
    dark = _dark(calm + lower, c, p) if p.shadows else np.zeros(light.shape, np.uint8)
    dark = _tidy(rounded(dark, sigma * (0.5 + p.simplification / 60)), least)
    steps["shadows"] = dark
    ink = _finish_shapes(dark, c, p)
    if p.look == "woodcut":
        ink = cv2.bitwise_or(ink, _hatching(light, dark, c, p))

    stroke, band = _line_widths(c, p)
    if p.interior_detail:
        paths, strength, edges = _inner_lines(c, p, smooth, p.interior_detail / 100, 160 * c.scale)
        steps["edges"] = edges
        lines = draw_strokes(ink.shape, paths, stroke, p, c.scale, strength)
        # Black lines on light areas, white lines through dark ones: both stay visible.
        core = cv2.erode(ink, disc(stroke * 1.6))
        ink = cv2.subtract(cv2.bitwise_or(ink, lines), cv2.bitwise_and(lines, core))
    if c.mask is not None and p.background_treatment != "keep":
        if p.look == "storybook":                         # a light rim between the outline and the inside
            ink = cv2.bitwise_and(ink, cv2.erode(c.mask, disc((band + stroke * 0.8) * 2),
                                                 borderType=cv2.BORDER_CONSTANT, borderValue=255))
        ink = cv2.bitwise_or(ink, contour_band(c.mask, band))
        if p.background_treatment == "remove":
            ink = cv2.bitwise_and(ink, c.mask)
    return _tidy(ink, least)


def contour_band(mask: np.ndarray, width: float) -> np.ndarray:
    """The outline, drawn inside the subject's edge so the size stays the same."""
    if width < 0.5:
        return np.zeros_like(mask)
    return cv2.subtract(mask, cv2.erode(mask, disc(width * 2), borderType=cv2.BORDER_CONSTANT, borderValue=255))


def line_art(c: Composition, p, steps: dict) -> np.ndarray:
    smooth = _smooth_photo(c, p)
    steps["simplified_photo"] = smooth
    paths, strength, edges = _inner_lines(c, p, smooth, p.line_density / 100, 160 * c.scale)
    steps["edges"] = edges
    size, outline = _line_widths(c, p)
    ink = draw_strokes(edges.shape, paths, size, p, c.scale, strength)
    # Solid black only appears in the upper half of the range, so that line art stays line art. Hatching uses all of it.
    shadows = p.shadows if p.look == "woodcut" else 2 * p.shadows - 100
    if shadows > 0:
        light = _lightness(smooth, c, p)
        sigma = DETAIL[p.detail][0] * c.scale
        dark = _dark(cv2.GaussianBlur(light, (0, 0), sigma) + (100 - shadows) * 1.7, c, p)
        dark = _tidy(rounded(dark, sigma), smallest(c, p) * 2)
        ink = cv2.bitwise_or(ink, _hatching(light, dark, c, p) if p.look == "woodcut" else _finish_shapes(dark, c, p))
    if c.mask is not None and p.background_treatment != "keep":
        outer = draw_strokes(ink.shape, _outline(c.mask), outline, p, c.scale, closed=True)
        if p.background_treatment == "remove":
            ink = cv2.bitwise_and(ink, c.mask)
        ink = cv2.bitwise_or(ink, outer)
    return drop_specks(ink, smallest(c, p) * 0.5)


MODES = {"silhouette": silhouette, "detailed": detailed, "line_art": line_art}


def draw(c: Composition, p) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """(ink with 255 = black, pictures of the steps in between)."""
    steps = {}
    if c.mask is not None:
        steps["subject_mask"] = c.mask
    return MODES[p.mode](c, p, steps), steps
