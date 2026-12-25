"""Photo -> simple pencil drawing without AI. Repeatable, CPU only.

A small network that comes with the app marks where a person would draw a line. Its marks are fuzzy, so they are only a guide:
they are thinned to paths, joined into long strokes, sorted by how much they matter, smoothed, and drawn again with a pencil.

Sizes are relative to the picture, so a small preview looks like the full drawing.
"""

import hashlib
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path

import cv2
import numpy as np

from . import scene
from .charcoal import Drawing, grain_of, smooth_noise
from .drawing import smooth_path, trace_lines
from .painter import SEED
from .stencil import AUTO, SUBJECTS, WHOLE

MODEL = Path(__file__).parent / "models" / "line_drawing.onnx"
WORKING_SIDE = 2000
GUIDE_SIDE = 1000               # paths are found and sorted at this size, and drawn at the size asked for
PAPERS = {"white": (252, 251, 248), "cream": (243, 233, 212), "gray": (188, 186, 182), "kraft": (194, 160, 118)}
PENCILS = {"graphite": (62, 63, 68), "black": (24, 23, 25), "blue": (44, 76, 142), "sepia": (92, 58, 38), "red": (164, 58, 44)}

PRESETS = {
    "clean": {},
    "minimal": {"detail": 22, "simplify": 75, "busy_areas": 5, "smoothness": 80, "line_width": 45, "face_detail": 45},
    "fine": {"detail": 80, "simplify": 20, "busy_areas": 55, "smoothness": 35, "line_width": 18, "face_detail": 80},
    "shaded": {"shading": 45, "detail": 50, "line_width": 30},
    "loose": {"looseness": 60, "smoothness": 65, "line_variation": 80, "detail": 45, "pencil_grain": 50},
    "bold": {"line_width": 80, "pressure": 95, "pencil": "black", "detail": 35, "simplify": 60, "line_variation": 70, "pencil_grain": 20},
    "blue": {"pencil": "blue", "paper": "cream", "shading": 25},
}


@dataclass
class PencilParams:
    paper: str = "white"
    pencil: str = "graphite"
    detail: int = 50               # how many lines are drawn; the strongest and longest come first
    simplify: int = 45             # how much fine texture is ignored
    busy_areas: int = 25           # how close together lines may be
    face_detail: int = 60          # faces are looked at up close
    smoothness: int = 55
    line_width: int = 35
    line_variation: int = 50       # strokes swell and taper
    pressure: int = 75
    looseness: int = 10            # lines run on a little, wander, and are drawn again
    shading: int = 0
    shading_softness: int = 35     # 0: separate pencil lines; 100: rubbed smooth
    hatch_angle: int = 45          # degrees
    pencil_grain: int = 35
    background_treatment: str = scene.KEEP
    subject: str = AUTO            # only used when the background is softened or removed
    softness: int = 60

    def __post_init__(self):
        if self.paper not in PAPERS or self.pencil not in PENCILS:
            raise ValueError("Unknown paper or pencil.")
        if self.background_treatment not in (scene.KEEP, scene.SOFTEN, scene.REMOVE) or self.subject not in SUBJECTS:
            raise ValueError("Unknown choice for the background or the subject.")
        for f in fields(self):
            value = getattr(self, f.name)
            high = 180 if f.name == "hatch_angle" else 100
            if not isinstance(value, str) and not 0 <= value <= high:
                raise ValueError(f"{f.name.replace('_', ' ').capitalize()} must be between 0 and {high}.")

    @property
    def needs_mask(self) -> bool:
        return self.background_treatment != scene.KEEP and self.subject != WHOLE


@dataclass
class Stroke:
    points: np.ndarray             # x and y in the guide's pixels
    strength: float                # how sure the network is, 0 to 1
    closed: bool = False
    fine: float = 1.0              # below 1 for the small lines of a face


@dataclass
class FaceLines:
    strokes: list[Stroke]
    region: np.ndarray             # the face in the whole picture, 0 to 1
    marks: np.ndarray              # its features as the network drew them, 0 to 1
    box: tuple[float, float, float, float]       # where those belong: x, y, width, height in the guide's pixels


def process(rgb: np.ndarray, params: PencilParams, checkpoint: Callable[[], None] = lambda: None, side: int = WORKING_SIDE,
            mask: np.ndarray | None = None) -> Drawing:
    """`mask` limits the drawing to the subject. Leave it out to draw the whole picture."""
    longest = max(rgb.shape[:2])
    size, small = ((max(16, round(rgb.shape[1] * s / longest)), max(16, round(rgb.shape[0] * s / longest))) for s in (side, GUIDE_SIDE))
    inside = None if mask is None else cv2.resize(mask, small, interpolation=cv2.INTER_LINEAR)
    photo = hashlib.sha256(rgb.tobytes()).hexdigest() + str(rgb.shape)
    guide = _remembered(("guide", photo, params.simplify), lambda: _guide(rgb, small, params))
    checkpoint()
    faces = _remembered(("faces", photo, params.simplify, params.face_detail), lambda: _faces(rgb, photo, small, params, checkpoint))
    if inside is not None:         # its outline comes from the mask itself
        within = cv2.GaussianBlur(cv2.erode(inside, np.ones((9, 9), np.uint8)), (0, 0), 1.5) / 255.0
        guide = (guide * within).astype(np.float32)
    strokes = _chosen(_joined(_paths(guide)), faces, params, inside)
    if inside is not None:
        strokes += _rim(inside)
    checkpoint()

    rng = np.random.default_rng(SEED)
    unit = side / 1000
    lines = _drawn(strokes, size, params, unit, rng, checkpoint)
    for face in faces:
        _set_in(lines, face, inside, params, side / GUIDE_SIDE)
    checkpoint()
    tones = _shading(rgb, size, mask, params, unit, rng)
    grain = grain_of(size, 25, unit, rng)
    rough = params.pencil_grain / 100
    # A pencil line breaks up only a little on the paper. Light shading shows the grain much more.
    lines = lines * (1 - rough * 0.75 * np.clip(1.25 * grain - 0.25, 0, 1))
    tones = tones * (1 - rough * 0.95 * grain)
    dark = 1 - (1 - np.clip(lines, 0, 1)) * (1 - np.clip(tones, 0, 1))
    paper = np.array(PAPERS[params.paper], np.float32) + (grain[..., None] - 0.5) * 5 * rough
    out = paper + (np.array(PENCILS[params.pencil], np.float32) - paper) * dark[..., None].astype(np.float32)
    out = np.round(np.clip(out, 0, 255)).astype(np.uint8)
    clear = None
    if mask is not None:
        alone = scene.edge(cv2.resize(mask, size, interpolation=cv2.INTER_LINEAR))
        clear = np.dstack([out, np.round(np.maximum(alone, np.clip(dark * 1.5, 0, 1)) * 255).astype(np.uint8)])
    return Drawing(out, clear, {"guide": _picture(guide), "lines": _picture(lines)})


def recolored(rgb: np.ndarray, params: PencilParams, stretch: bool) -> np.ndarray:
    """An AI picture in only the colors of the chosen paper and pencil. `stretch`: it wasn't started from our drawing, so its
    black and white still have to become the pencil's and the paper's."""
    light = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    paper, lead = np.array(PAPERS[params.paper], np.float32), np.array(PENCILS[params.pencil], np.float32)
    low, high = (0.0, 1.0) if stretch else (lead @ (0.299, 0.587, 0.114) / 255, paper @ (0.299, 0.587, 0.114) / 255)
    share = np.clip((light - low) / (high - low), 0, 1)[..., None]
    return np.round(lead + (paper - lead) * share).astype(np.uint8)


def _picture(dark: np.ndarray) -> np.ndarray:
    return np.repeat(np.round(255 * (1 - np.clip(dark, 0, 1))).astype(np.uint8)[..., None], 3, axis=2)


# ---- where lines belong ---------------------------------------------------------------

_lock = threading.Lock()         # a network can't be shared by two threads
_network = None
_known: OrderedDict = OrderedDict()       # what was found in the last photos, so that other sliders respond at once
_known_lock = threading.Lock()
REMEMBERED = 12


def _remembered(key: tuple, find: Callable):
    """The answer for `key`, worked out only the first time. Nothing may change it afterwards."""
    with _known_lock:
        if key in _known:
            _known.move_to_end(key)
            return _known[key]
    found = find()
    with _known_lock:
        _known[key] = found
        while len(_known) > REMEMBERED:
            _known.popitem(last=False)
    return found


def _marks(rgb: np.ndarray, side: int) -> np.ndarray:
    """The network's drawing of a picture, 0 to 1 with 1 for a line, at the picture's own size."""
    global _network
    height, width = rgb.shape[:2]
    scale = side / max(height, width)
    small = cv2.resize(rgb, [max(32, round(v * scale / 4) * 4) for v in (width, height)],
                       interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    with _lock:
        if _network is None:
            _network = cv2.dnn.readNetFromONNX(str(MODEL))
        _network.setInput(small.astype(np.float32).transpose(2, 0, 1)[None] / 255)
        drawn = _network.forward()[0, 0].copy()
    return cv2.resize(np.clip(1 - drawn, 0, 1), (width, height), interpolation=cv2.INTER_LINEAR)


def _calmed(rgb: np.ndarray, amount: float) -> np.ndarray:
    """Without fine texture such as stubble, leaves and knitwear. The edges of shapes stay sharp."""
    if amount < 0.05:
        return rgb
    return cv2.ximgproc.rollingGuidanceFilter(rgb, d=-1, sigmaColor=12 + 22 * amount, sigmaSpace=0.8 + 3.4 * amount, numOfIter=4)


def _guide(rgb, size, params: PencilParams) -> np.ndarray:
    """The marks for the whole picture."""
    amount = params.simplify / 100
    photo = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA if rgb.shape[1] > size[0] else cv2.INTER_CUBIC)
    calm = _calmed(photo, amount)
    # Seen from further away the network draws the large shapes only. Up close it adds the small ones.
    share = 0.4 + 0.35 * amount
    return (_marks(calm, 512) * share + _marks(calm, 896) * (1 - share)).astype(np.float32)


# Points of the face mesh along the lines that make a face: lids, brows, nose and lips.
FEATURES = (
    (33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7, 33),
    (263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249, 263),
    (70, 63, 105, 66, 107), (46, 53, 52, 65, 55), (300, 293, 334, 296, 336), (276, 283, 282, 295, 285),
    (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146, 61),
    (78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95, 78),
    (129, 98, 97, 2, 326, 327, 358), (129, 49, 48, 115), (358, 279, 278, 344), (4, 45, 220), (4, 275, 440),
)
FACE_SIDE = 700                 # pixels across the square around a face in which its lines are found


def _faces(rgb, photo: str, size, params: PencilParams, checkpoint) -> list[FaceLines]:
    """The lines of each face, found up close. In the whole picture an eye is only a few pixels wide."""
    from ..faces import find       # here, because that package builds on this one

    if not params.face_detail:
        return []
    amount, wanted = params.simplify / 100, params.face_detail / 100
    to_guide = size[0] / rgb.shape[1]
    out = []
    for face in _remembered(("found", photo), lambda: find.find(rgb))[:8]:
        if face.size * to_guide < 22:
            continue
        x, y, w, h = find.around(face, rgb.shape[:2], 1.5)
        zoom = FACE_SIDE / max(w, h)
        crop = cv2.resize(rgb[y:y + h, x:x + w], None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA if zoom < 1 else cv2.INTER_CUBIC)
        # Calm skin and stubble strongly, but the features only a little.
        near = np.zeros(crop.shape[:2], np.uint8)
        points = (face.points[:, :2] - (x, y)) * zoom
        long = face.size * zoom
        for line in FEATURES:
            cv2.polylines(near, [np.round(points[list(line)]).astype(np.int32)], False, 255, max(3, round(long * 0.055)))
        close = cv2.GaussianBlur(near, (0, 0), long * 0.012).astype(np.float32)[..., None] / 255
        calm = _calmed(crop, 0.3 + 0.2 * amount) * close + _calmed(crop, 0.75 + 0.25 * amount).astype(np.float32) * (1 - close)
        guide = _marks(np.round(calm).astype(np.uint8), 400 + round(1.6 * params.face_detail))
        region = find.region(face, rgb.shape[:2], grow=0.02)
        within = cv2.resize(region[y:y + h, x:x + w], crop.shape[1::-1], interpolation=cv2.INTER_AREA)
        mouth = np.zeros_like(near)            # single teeth make a grin, not a smile
        cv2.fillPoly(mouth, [np.round(points[list(FEATURES[7])]).astype(np.int32)], 255)
        mouth = cv2.erode(mouth, np.ones((3, 3), np.uint8), iterations=max(1, round(long * 0.006)))
        guide *= 1 - 0.9 * cv2.GaussianBlur(mouth, (0, 0), 1.5).astype(np.float32) / 255
        around_mouth = np.zeros_like(near)
        cv2.polylines(around_mouth, [np.round(points[list(FEATURES[6])]).astype(np.int32)], True, 255, max(3, round(long * 0.14)))
        between_lips = np.zeros_like(near)
        cv2.polylines(between_lips, [np.round(points[list(FEATURES[7])]).astype(np.int32)], True, 255, max(3, round(long * 0.045)))
        strokes, features = [], np.zeros_like(near)
        for stroke in _joined(_paths(guide)):
            at = tuple(stroke.points.T[::-1].astype(int).clip(0, np.array(crop.shape[:2])[:, None] - 1))
            if (within[at] > 127).mean() < 0.6:
                continue
            feature = float(close[at].mean())
            if around_mouth[at].mean() > 127 and between_lips[at].mean() < 127 and len(stroke.points) < 0.09 * long:
                continue               # stubble. The edges of lips are longer
            length = min(1.0, len(stroke.points) / long / (0.12 + 0.3 * (1 - feature)))
            score = stroke.strength * length ** 0.6 * (0.35 + 0.65 * feature) * _flowing(stroke.points, long * 0.05)
            if score > 0.06 + 0.42 * (1 - wanted) ** 1.3:
                if feature > 0.6:          # too small to be drawn again without losing the likeness
                    cv2.polylines(features, [np.round(stroke.points).astype(np.int32)], stroke.closed, 255, max(5, round(long * 0.022)))
                    continue
                stroke.points = (stroke.points / zoom + (x, y)) * to_guide
                stroke.fine = float(np.clip(face.size * to_guide / 260, 0.45, 1))
                strokes.append(stroke)
        area = cv2.resize(region, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        marks = guide * cv2.GaussianBlur(features, (0, 0), 1.5) / 255
        out.append(FaceLines(strokes, area, marks, (x * to_guide, y * to_guide, w * to_guide, h * to_guide)))
        checkpoint()
    return out


def _flowing(points: np.ndarray, reach: float) -> float:
    """1 for a line that goes somewhere, towards 0 for a scribble that keeps turning, such as stubble or lace."""
    step = max(3, round(reach / 3))
    some = points[::step]
    if len(some) < 4:
        return 1.0
    ways = np.diff(some, axis=0)
    turns = np.diff(np.unwrap(np.arctan2(ways[:, 1], ways[:, 0])))
    back_and_forth = np.abs(turns).sum() - abs(turns.sum())        # a steady curve turns, but in one direction
    return float(1 / (1 + max(0.0, back_and_forth / len(turns) - 0.15) * 3.0))


# ---- from marks to strokes ------------------------------------------------------------


def _paths(guide: np.ndarray) -> list[Stroke]:
    """The middle of every mark. Faint parts count where they continue a clear line."""
    soft = cv2.GaussianBlur(guide, (0, 0), 1.1)
    # Compared with their surroundings, lines that run side by side, as in hair, stay apart.
    ridge = soft - cv2.GaussianBlur(guide, (0, 0), 4.5)
    faint, clear = ridge > 0.035, (ridge > 0.09) & (soft > 0.16)
    _, labels = cv2.connectedComponents(faint.astype(np.uint8), connectivity=8)
    good = np.zeros(labels.max() + 1, bool)
    good[labels[clear]] = True
    good[0] = False
    lines = np.where(good[labels], 255, 0).astype(np.uint8)
    strokes = []
    for path in trace_lines(lines, 5):
        at = soft[path[:, 1].astype(int).clip(0, soft.shape[0] - 1), path[:, 0].astype(int).clip(0, soft.shape[1] - 1)]
        strokes.append(Stroke(path, float(min(1.0, at.mean() * 1.6))))
    return strokes


def _heading(points: np.ndarray, reach: int = 9) -> np.ndarray:
    """The direction in which a path leaves its first point, backwards: where it would go on."""
    away = points[0] - points[min(reach, len(points) - 1)]
    return away / max(float(np.hypot(*away)), 1e-6)


def _joined(strokes: list[Stroke], gap: float = 7.0) -> list[Stroke]:
    """Long strokes, made by linking paths that meet, or almost meet, and go on in the same direction."""
    ends = np.array([s.points[e] for s in strokes for e in (0, -1)], np.float32).reshape(-1, 2)
    heads = np.array([_heading(s.points if e == 0 else s.points[::-1]) for s in strokes for e in (0, 1)], np.float32).reshape(-1, 2)
    if len(ends) < 2:
        return strokes
    offers = []
    for i, end in enumerate(ends):
        between = ends[i + 1:] - end
        far = np.hypot(*between.T)
        for j in np.flatnonzero(far < gap):
            other = i + 1 + int(j)
            if other // 2 == i // 2 and len(strokes[i // 2].points) < 20:
                continue
            straight = -float(heads[i] @ heads[other])                 # 1: the second goes on exactly where the first pointed
            along = 1.0 if far[j] < 2.5 else float(between[j] @ heads[i]) / float(far[j])
            if straight > 0.55 and along > 0.5:
                offers.append((straight - far[j] * 0.04, i, other))
    partner: dict[int, int] = {}
    for _, i, j in sorted(offers, reverse=True):
        if i not in partner and j not in partner:
            partner[i], partner[j] = j, i
    done, out = set(), []
    # Begin at ends without a partner, then what is left are loops.
    for first in [e for e in range(len(ends)) if e not in partner] + list(range(len(ends))):
        if first // 2 in done:
            continue
        chain, weight, end, closed = [], [], first, False
        while True:
            index = end // 2
            done.add(index)
            points = strokes[index].points if end % 2 == 0 else strokes[index].points[::-1]
            chain.append(points)
            weight.append(strokes[index].strength * len(points))
            following = partner.get(end ^ 1)
            if following is None:
                break
            if following // 2 in done:
                closed = following == first
                break
            end = following
        points = np.concatenate(chain)
        out.append(Stroke(points, sum(weight) / len(points), closed))
    return out


def _chosen(strokes: list[Stroke], faces: list[FaceLines], params: PencilParams, inside: np.ndarray | None) -> list[Stroke]:
    """The strokes that matter: strong, long and flowing ones first, and no more than fit in each area."""
    width, height = GUIDE_SIDE + 1, GUIDE_SIDE + 1
    taken = np.zeros((height, width), np.uint8)
    kept = []
    for face in faces:
        for stroke in face.strokes:
            at = np.round(stroke.points).astype(int)
            if inside is None or (inside[at[:, 1].clip(0, inside.shape[0] - 1), at[:, 0].clip(0, inside.shape[1] - 1)] > 127).mean() > 0.7:
                kept.append(stroke)
                cv2.polylines(taken, [at.astype(np.int32)], False, 255, 3)
    least = 0.62 * (1 - params.detail / 100) ** 1.5 + 0.03
    apart = 1.5 + 11 * (1 - params.busy_areas / 100) ** 1.5
    heads = []
    for x, y, w, h in (f.box for f in faces):
        heads.append((np.array([x + w / 2, y + h * 0.42]), np.array([w * 0.62, h * 0.68]) * 0.95))
    crowd = np.zeros((height, width), np.uint8)
    for stroke in strokes:
        cv2.polylines(crowd, [np.round(stroke.points).astype(np.int32)], stroke.closed, 255, 1)
    crowd = cv2.GaussianBlur(crowd.astype(np.float32) / 255, (0, 0), 22)
    ranked = []
    for stroke in strokes:
        x, y = stroke.points[:, 0].astype(int).clip(0, width - 1), stroke.points[:, 1].astype(int).clip(0, height - 1)
        if any((f.region[y.clip(0, f.region.shape[0] - 1), x.clip(0, f.region.shape[1] - 1)] > 0.5).mean() > 0.6 for f in faces):
            continue                   # drawn from close up instead
        score = stroke.strength * min(1.0, len(stroke.points) / 90) ** 0.6 * _flowing(stroke.points, 24)
        spread = float(np.hypot(*np.ptp(stroke.points, axis=0)))
        score *= min(1.0, 0.45 + spread / 90)                       # small loops and hooks say little
        # One line among many alike, as in fur or a flower pattern, matters less than one that stands alone.
        score /= 1 + 1.3 * (1 - params.busy_areas / 100) * max(0.0, float(crowd[y, x].mean()) / 0.035 - 1)
        middle = stroke.points.mean(0)
        if any(np.hypot(*((middle - center) / reach)) < 1 for center, reach in heads):
            score *= 1.6                                            # hair and ears belong to the likeness
        ranked.append((score, stroke, x, y))
    ranked.sort(key=lambda r: -r[0])
    # In a soft photo all lines are faint. What counts is how they compare with its clearest ones.
    best = ranked[min(5, len(ranked) - 1)][0] if ranked else 1.0
    least *= float(np.clip(best / 0.75, 0.45, 1.0))
    for score, stroke, x, y in ranked:
        if score < least:
            break
        if (taken[y, x] > 0).mean() > 0.35:
            continue
        kept.append(stroke)
        cv2.polylines(taken, [np.round(stroke.points).astype(np.int32)], False, 255, max(1, round(apart * 2)))
    return kept


def _rim(inside: np.ndarray) -> list[Stroke]:
    """The subject's outline from its mask, except where the picture's own edge cuts it off."""
    height, width = inside.shape
    clean = np.where(cv2.GaussianBlur(inside, (0, 0), 2.5) > 127, 255, 0).astype(np.uint8)
    contours, _ = cv2.findContours(clean, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    strokes = []
    for contour in contours:
        points = contour[:, 0].astype(np.float32)
        if len(points) < 40:
            continue
        cut = (points[:, 0] < 2) | (points[:, 1] < 2) | (points[:, 0] > width - 3) | (points[:, 1] > height - 3)
        if not cut.any():
            strokes.append(Stroke(points, 1.0, closed=True))
            continue
        start = int(np.flatnonzero(cut)[0])
        points, cut = np.roll(points, -start, axis=0), np.roll(cut, -start)
        for piece in np.split(np.arange(len(points)), np.flatnonzero(np.diff(cut.astype(int))) + 1):
            if not cut[piece[0]] and len(piece) > 12:
                strokes.append(Stroke(points[piece], 1.0))
    return strokes


# ---- the pencil -------------------------------------------------------------------------


def _drawn(strokes: list[Stroke], size, params: PencilParams, unit: float, rng, checkpoint) -> np.ndarray:
    """Every stroke as a smooth line, 0 to 1. Drawn at twice the size and reduced, so that thin lines stay smooth."""
    width, height = size
    over = 2
    scale = max(size) / GUIDE_SIDE
    canvas = np.zeros((height * over, width * over), np.uint8)
    loose = params.looseness / 100
    base = (1.0 + 5.0 * (params.line_width / 100) ** 1.3) * unit
    again = np.zeros_like(canvas) if loose > 0.05 else None
    for number, stroke in enumerate(strokes):
        if number % 100 == 0:
            checkpoint()
        points, closed = stroke.points, stroke.closed
        # Long lines can be smoothed a lot. Small shapes, such as an eye, would shrink away.
        soft = min(1.0 + 11 * (params.smoothness / 100) ** 1.4, len(points) / (16 if stroke.fine < 1 else 9))
        points = smooth_path(points, max(1.2, soft), closed)
        points = points[np.unique(np.r_[np.arange(0, len(points), 2), len(points) - 1])] * scale
        if closed:
            points = np.vstack([points, points[:2]])
        importance = (0.55 + 0.45 * min(1.0, stroke.strength * min(1.0, len(stroke.points) / 120) ** 0.4)) * stroke.fine ** 0.6
        _line(canvas, points, base * importance, closed, params, over, rng, wander=loose * 2.2 * unit)
        if again is not None and len(points) > 8 and rng.random() < 0.25 + 0.75 * loose:
            first, last = sorted(rng.integers(0, len(points), 2)) if not closed and loose < 0.5 else (0, len(points))
            if last - first > 6:
                part = _run_on(points[first:last], 14 * loose * unit)
                _line(again, part, base * 0.75, False, params, over, rng, wander=(1.0 + 6 * loose) * unit)
    lines = cv2.resize(canvas, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    if again is not None:
        second = cv2.resize(again, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        lines = 1 - (1 - lines) * (1 - second * 0.6)
    lines = cv2.GaussianBlur(lines, (0, 0), max(0.4, 0.35 * scale))       # lead leaves a soft edge
    return lines * (0.35 + 0.62 * params.pressure / 100)


def _set_in(lines: np.ndarray, face: FaceLines, inside, params: PencilParams, scale: float) -> None:
    """The features of a face, as thick and dark as the other lines."""
    x, y, w, h = (round(v * scale) for v in face.box)
    w, h = min(w, lines.shape[1] - x), min(h, lines.shape[0] - y)
    marks = face.marks
    thick = (params.line_width - 35) / 100 * 1.6 * max(marks.shape) / FACE_SIDE
    if thick > 0.1:
        marks = cv2.GaussianBlur(marks, (0, 0), thick * 1.5) * (1 + 0.9 * thick)
    marks = np.clip((marks - 0.07) * (2.3 + 1.2 * params.pressure / 100), 0, 1)
    marks = cv2.resize(marks, (w, h), interpolation=cv2.INTER_AREA if w < marks.shape[1] else cv2.INTER_CUBIC)
    marks = marks * (0.35 + 0.62 * params.pressure / 100)
    if inside is not None:
        marks = marks * cv2.resize(inside, lines.shape[1::-1])[y:y + h, x:x + w] / 255
    lines[y:y + h, x:x + w] = np.maximum(lines[y:y + h, x:x + w], marks)


def _run_on(points: np.ndarray, far: float) -> np.ndarray:
    """A little longer at both ends."""
    return np.vstack([points[0] + _heading(points, 4) * far, points, points[-1] + _heading(points[::-1], 4) * far])


def _line(canvas, points, wide: float, closed: bool, params: PencilParams, over: int, rng, wander: float) -> None:
    """One stroke. How hard it is pressed changes its width and its darkness."""
    count = len(points)
    if count < 2:
        return
    knots = max(4, count // 25 + 3)
    if wander > 0.05:
        sway = cv2.resize(rng.normal(size=(knots, 2)).astype(np.float32), (2, count), interpolation=cv2.INTER_CUBIC)
        points = points + sway * wander
    vary = params.line_variation / 100
    at = np.linspace(0, 1, count)
    lean = cv2.resize(rng.normal(size=(knots, 1)).astype(np.float32), (1, count), interpolation=cv2.INTER_CUBIC)[:, 0]
    press = 1 + 0.16 * vary * lean
    if not closed:
        taper = np.clip(np.minimum(at, 1 - at) * count / 22, 0, 1) ** 0.6
        press = press * (1 - vary * 0.85 * (1 - taper))
    widths = np.maximum(wide * over * press, 1.0)
    shades = np.clip(255 * (0.72 + 0.28 * press) * np.minimum(1, wide * over * press), 40, 255)
    spots = np.round((points * over + 0.5) * 16).astype(int)
    # Overlapping pieces of a stroke must not lighten each other, so each is kept at its darkest.
    low = np.maximum(np.floor(points.min(0) * over - widths.max() - 3).astype(int), 0)
    high = np.minimum(np.ceil(points.max(0) * over + widths.max() + 4).astype(int), canvas.shape[1::-1])
    if (high <= low).any():
        return
    own = np.zeros((high[1] - low[1], high[0] - low[0]), np.uint8)
    spots -= low * 16
    for (x1, y1), (x2, y2), w, shade in zip(spots[:-1].tolist(), spots[1:].tolist(), widths[:-1].tolist(), shades[:-1].tolist(), strict=True):
        cv2.line(own, (x1, y1), (x2, y2), shade, max(1, round(w)), cv2.LINE_AA, 4)
    spot = canvas[low[1]:high[1], low[0]:high[0]]
    np.maximum(spot, own, out=spot)


def _shading(rgb, size, mask, params: PencilParams, unit: float, rng) -> np.ndarray:
    """Light, even pencil tones in the darker shapes: a few steps, not every shadow of the photo."""
    if not params.shading:
        return np.zeros(size[::-1], np.float32)
    small = (max(16, round(size[0] / max(size) * 700)), max(16, round(size[1] / max(size) * 700)))
    light = cv2.cvtColor(_calmed(cv2.resize(rgb, small, interpolation=cv2.INTER_AREA), 1.0), cv2.COLOR_RGB2LAB)[..., 0]
    inside = None if mask is None else cv2.resize(mask, small, interpolation=cv2.INTER_LINEAR)
    seen = light if inside is None or not (inside > 127).any() else light[inside > 127]
    low, high = np.percentile(seen, (2, 98))
    dark = 1 - np.clip((light.astype(np.float32) - low) / max(high - low, 40), 0, 1)
    # A wall or a night sky stays paper. Shapes that are darker than what surrounds them get the tone.
    dark = np.clip(dark * 1.25 - 0.55 * cv2.GaussianBlur(dark, (0, 0), 75), 0, 1)
    steps = sum(cv2.GaussianBlur((dark > edge).astype(np.float32), (0, 0), 3.0) for edge in (0.30, 0.48, 0.66)) / 3
    if inside is not None:
        steps = steps * (inside / 255)
    tones = cv2.resize(steps.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)
    height, width = tones.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    turn = np.deg2rad(params.hatch_angle)
    across = x * np.sin(turn) + y * np.cos(turn) + smooth_noise(size, 90 * unit, rng) * 1.6 * unit
    pitch = 6.0 * unit
    row = np.floor(across / pitch).astype(int)
    shift = rng.uniform(0, 1, 4096).astype(np.float32)[row % 4096]
    away = np.abs(across / pitch - np.floor(across / pitch) - 0.5) * 2
    pressed = np.clip(0.85 + 0.16 * smooth_noise(size, 25 * unit, rng), 0.4, 1.1)
    wide = 0.25 + 0.6 * tones
    hatch = np.clip((wide - away) * pitch / 2 + 0.5, 0, 1) * pressed * (0.7 + 0.3 * shift)
    soft = params.shading_softness / 100
    laid = hatch * (1 - soft) + 0.5 * soft
    return (np.clip(tones * 3, 0, 1) * laid * (0.25 + 0.75 * tones) * 0.95 * params.shading / 100).astype(np.float32)
