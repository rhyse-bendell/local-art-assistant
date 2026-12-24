"""Reshapes a face by moving its mesh points and bending the photo along with them. Works on the processor, in moments.

The movements are defined in the face's own directions, so they follow a turned or tilted head. Skin, light and expression are
the photo's own. This changes a face's shape only; the person may well stay recognizable.
"""

from dataclasses import asdict, dataclass, fields

import cv2
import numpy as np

from .find import CHIN, OVAL, TOP, Face

LIPS = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185,
        78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191)
EYES = ((33, 133, 159, 145), (263, 362, 386, 374))        # corner, corner, upper lid, lower lid
BROWS = ((70, 63, 105, 66, 107, 46, 53, 52, 65, 55), (300, 293, 334, 296, 336, 276, 283, 282, 295, 285))
NOSE_TIP, NOSE_WINGS, NOSE_BRIDGE = 4, (129, 358), 168
CHEEKS = (50, 280)
RANDOM_SEEDS = 2**31
SIDEWAYS = ("face_width", "jaw", "cheeks", "eye_distance", "nose_width")


@dataclass
class Shape:
    """Each from -100 to 100; 0 leaves that part as it is."""
    face_width: int = 0
    jaw: int = 0
    chin: int = 0
    cheeks: int = 0
    nose_width: int = 0
    nose_length: int = 0
    eye_size: int = 0
    eye_distance: int = 0
    brows: int = 0
    mouth_width: int = 0
    lips: int = 0

    def __post_init__(self):
        for f in fields(self):
            if not -100 <= getattr(self, f.name) <= 100:
                raise ValueError(f"{f.name.replace('_', ' ').capitalize()} must be between -100 and 100.")


LOOKS = {
    "softer": Shape(face_width=10, jaw=-45, chin=-30, cheeks=45, nose_width=-15, eye_size=35, brows=15, lips=35),
    "sharper": Shape(face_width=-25, jaw=20, chin=35, cheeks=-40, nose_width=-30, nose_length=20, eye_size=-15, brows=-20, lips=-20),
    "rounder": Shape(face_width=45, jaw=25, chin=-45, cheeks=50, nose_width=25, nose_length=-20, mouth_width=15),
    "longer": Shape(face_width=-35, chin=60, nose_length=35, cheeks=-20, eye_distance=-15, brows=20),
}


def varied(seed: int) -> Shape:
    """A chance mix. The same number always gives the same shape."""
    rng = np.random.default_rng(seed)
    return Shape(**{name: int(np.clip(rng.normal(0, 45), -85, 85)) for name in asdict(Shape())})


def _hill(points: np.ndarray, center: np.ndarray, radius: float) -> np.ndarray:
    return np.exp(-((points[:, :2] - center[:2]) ** 2).sum(1) / (2 * radius**2))


def _rise(values: np.ndarray, start: float, end: float) -> np.ndarray:
    t = np.clip((values - start) / (end - start), 0, 1)
    return t * t * (3 - 2 * t)


def moved(face: Face, shape: Shape, strength: float) -> np.ndarray:
    """The mesh points after reshaping. `strength` is 0 to 1."""
    axes = face.axes
    middle = face.points[list(OVAL)].mean(0)
    size = np.linalg.norm(face.points[CHIN] - face.points[TOP])
    p = (face.points - middle) @ axes.T / size                    # x to its left, y down, both about -0.5 to 0.5
    # Widening a turned face pushes its nose out sideways, so turned faces are changed less.
    turned = max(0.45, np.cos(np.radians(face.turned)) ** 2)
    amount = {k: 1.6 * v / 100 * strength * (turned if k in SIDEWAYS else 1) for k, v in asdict(shape).items()}
    d = np.zeros_like(p)
    x, y = p[:, 0], p[:, 1]
    eyes = [p[list(e)].mean(0) for e in EYES]
    mouth, wings = p[list(LIPS)].mean(0), p[list(NOSE_WINGS)].mean(0)
    eye_y, chin_y = (eyes[0][1] + eyes[1][1]) / 2, p[CHIN][1]
    inner = 1 - _rise(np.abs(x), 0.16, 0.34)                      # 1 over the features, 0 at the outline

    d[:, 0] += 0.16 * amount["face_width"] * x * (1 - 0.55 * inner)
    d[:, 0] += 0.24 * amount["jaw"] * x * _rise(y, wings[1], chin_y * 0.75) * (1 - 0.8 * inner)
    d[:, 1] += 0.085 * amount["chin"] * _rise(y, mouth[1] + 0.03, chin_y)
    for index in CHEEKS:
        d[:, 0] += 0.040 * amount["cheeks"] * np.sign(p[index][0]) * _hill(p, p[index] * [1.25, 1, 1], 0.13)
    nose = _hill(p, wings, 0.075)
    d[:, 0] += 0.34 * amount["nose_width"] * (x - wings[0]) * nose
    d[:, 1] += 0.050 * amount["nose_length"] * _hill(p, (p[NOSE_TIP] + wings) / 2, 0.085)
    for sign, eye in zip((-1, 1), eyes, strict=True):
        near = _hill(p, eye, 0.085)
        d[:, :2] += 0.24 * amount["eye_size"] * (p - eye)[:, :2] * near[:, None]
        d[:, 0] += 0.026 * amount["eye_distance"] * sign * _hill(p, eye, 0.10)
    for brow in BROWS:
        center = p[list(brow)].mean(0)
        d[:, 1] -= 0.034 * amount["brows"] * _hill(p, center, 0.075) * (1 - _rise(y, center[1] + 0.015, eye_y))
    on_mouth = _hill(p, mouth, 0.105)
    d[:, 0] += 0.24 * amount["mouth_width"] * (x - mouth[0]) * on_mouth
    line = p[[13, 14]].mean(0)                                      # where the lips meet; an open mouth keeps its opening
    away = np.sign(y - line[1]) * np.maximum(0, np.abs(y - line[1]) - abs(p[14][1] - p[13][1]) / 2)
    d[:, 1] += 0.42 * amount["lips"] * away * _hill(p, mouth, 0.07)
    return face.points + d @ axes * size


def reshape(rgb: np.ndarray, face: Face, shape: Shape, strength: float) -> np.ndarray:
    """The photo with this one face reshaped. Everything a little away from the face stays exactly as it was."""
    target = moved(face, shape, strength)
    if np.abs(target - face.points).max() < 0.05:
        return rgb.copy()
    x, y, w, h = face.box
    pad = 0.4 * max(w, h)
    x0, y0 = max(0, int(x - pad)), max(0, int(y - pad))
    x1, y1 = min(rgb.shape[1], int(x + w + pad)), min(rgb.shape[0], int(y + h + pad))
    width, height = x1 - x0, y1 - y0
    # Where each pixel of the new picture comes from: known at the points, and nothing moves on a ring around the face.
    ring = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    middle = face.points[list(OVAL), :2].mean(0)
    reach = np.array([w, h]) * 0.5 + pad * 0.7
    still = middle + np.c_[np.cos(ring), np.sin(ring)] * reach
    known = np.concatenate([target[:, :2], still])
    shift = np.concatenate([(face.points - target)[:, :2], np.zeros((len(ring), 2))])
    size = max(w, h)
    grid = 72
    gx, gy = np.meshgrid(np.linspace(x0, x1 - 1, grid), np.linspace(y0, y1 - 1, grid))
    field_ = _plate(known / size, shift, np.c_[gx.ravel(), gy.ravel()] / size).reshape(grid, grid, 2)
    away = np.hypot((gx - middle[0]) / reach[0], (gy - middle[1]) / reach[1])
    field_ *= (1 - _rise(away, 0.72, 0.98))[..., None]
    field_ = cv2.resize(field_.astype(np.float32), (width, height), interpolation=cv2.INTER_CUBIC)
    px, py = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    crop = rgb[y0:y1, x0:x1]
    bent = cv2.remap(crop, px + field_[..., 0], py + field_[..., 1], cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    bent = np.where(np.abs(field_).max(2, keepdims=True) < 0.02, crop, bent)
    out = rgb.copy()
    out[y0:y1, x0:x1] = bent
    return out


def _plate(known: np.ndarray, values: np.ndarray, wanted: np.ndarray, stiff: float = 2e-4) -> np.ndarray:
    """Values between known points, as smooth as a bent metal plate. A little give keeps close points from fighting."""
    def bend(a, b):
        far = ((a[:, None] - b[None]) ** 2).sum(2)
        return far * np.log(far + 1e-9) / 2

    n = len(known)
    flat = np.c_[np.ones(n), known]
    system = np.zeros((n + 3, n + 3))
    system[:n, :n] = bend(known, known) + stiff * np.eye(n)
    system[:n, n:], system[n:, :n] = flat, flat.T
    weights = np.linalg.solve(system, np.r_[values, np.zeros((3, 2))])
    return bend(wanted, known) @ weights[:n] + np.c_[np.ones(len(wanted)), wanted] @ weights[n:]
