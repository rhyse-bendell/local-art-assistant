"""What happens to the background of a painting: kept, softened, or removed so that only the subject is left.

Masks: 255 = subject. The photo is changed before it is painted, so that the brushwork itself follows the choice.
"""

import cv2
import numpy as np

KEEP, SOFTEN, REMOVE = "keep", "soften", "remove"
PADDING = 0.05           # space around a subject that is on its own, as a part of its longer side


def _fit(image: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    return image if image.shape[:2] == shape else cv2.resize(image, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _spread(rgb: np.ndarray, weight: np.ndarray, sigma: float) -> np.ndarray:
    """Blurred colors that come only from where `weight` is 1, so nothing from the other side of the edge glows into them.
    Wider and wider blurs fill what lies further away."""
    shrink = max(1.0, sigma / 6)
    size = (max(2, round(rgb.shape[1] / shrink)), max(2, round(rgb.shape[0] / shrink)))
    small = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    w = cv2.resize(weight, size, interpolation=cv2.INTER_AREA)
    colors, spread = small * w[..., None], sigma / shrink
    out, have = np.zeros_like(small), np.zeros(small.shape[:2], np.float32)
    while True:
        total = cv2.GaussianBlur(w, (0, 0), spread)
        share = np.clip(total * 50, 0, 1) * (1 - have)
        out += cv2.GaussianBlur(colors, (0, 0), spread) / np.maximum(total, 1e-6)[..., None] * share[..., None]
        have += share
        if have.min() > 0.99 or spread > max(size):
            break
        spread *= 2.5
    out += (1 - have)[..., None] * (colors.sum((0, 1)) / max(float(w.sum()), 1e-6))
    return cv2.resize(out, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)


def edge(mask: np.ndarray) -> np.ndarray:
    """The mask as 0 to 1, with a clean edge that is soft over about two pixels."""
    clean = cv2.GaussianBlur(np.where(mask > 127, 255, 0).astype(np.uint8), (0, 0), max(1.0, max(mask.shape) / 900))
    return np.clip((clean.astype(np.float32) / 255 - 0.5) * 1.8 + 0.5, 0, 1)


def prepare(rgb: np.ndarray, mask: np.ndarray | None, treatment: str, amount: int = 60) -> tuple[np.ndarray, np.ndarray | None]:
    """(picture to paint, mask of the same size). For REMOVE the picture is cropped to the subject."""
    if treatment == KEEP or mask is None:
        return rgb, None
    mask = _fit(mask, rgb.shape[:2])
    if treatment == REMOVE:
        ys, xs = np.where(mask > 127)
        if not len(ys):
            raise ValueError("The mask is empty, so nothing would be left of this photo.")
        pad = round(PADDING * max(np.ptp(ys), np.ptp(xs))) + 2
        rows = slice(max(0, ys.min() - pad), ys.max() + pad + 1)
        columns = slice(max(0, xs.min() - pad), xs.max() + pad + 1)
        rgb, mask = rgb[rows, columns], mask[rows, columns]
    inside = edge(mask)
    side = max(rgb.shape[:2])
    if treatment == REMOVE:       # the subject's own colors run on past its edge, so no trace of the background is painted in
        core = cv2.erode(np.where(mask > 127, 255, 0).astype(np.uint8), np.ones((5, 5), np.uint8))
        if core.any():            # the outermost pixels already have some background in them
            inside = edge(core)
        around = _spread(rgb, (inside > 0.99).astype(np.float32) if (inside > 0.99).any() else inside, side * 0.006)
    else:
        strength = amount / 100
        around = _spread(rgb, 1 - cv2.dilate(inside, np.ones((3, 3), np.uint8)), side * (0.003 + 0.022 * strength))
        gray = around.mean(axis=2, keepdims=True)
        around = around + (gray - around) * 0.3 * strength          # quieter colors
        around = around + (228 - around) * 0.18 * strength          # and paler, like things further away
    out = around + (rgb.astype(np.float32) - around) * inside[..., None]
    return np.round(np.clip(out, 0, 255)).astype(np.uint8), mask


def cut(painted: np.ndarray, mask: np.ndarray, paper=(255, 255, 255)) -> tuple[np.ndarray, np.ndarray]:
    """The painted subject alone: (on plain paper, with a transparent background)."""
    alpha = edge(_fit(mask, painted.shape[:2]))
    ground = np.array(paper, np.float32)
    alone = np.round(ground + (painted.astype(np.float32) - ground) * alpha[..., None]).astype(np.uint8)
    return alone, np.dstack([painted, np.round(alpha * 255).astype(np.uint8)])
