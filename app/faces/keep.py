"""Keeps faces true to the photo in AI artwork.

SDXL works on a coarse grid, eight pixels to a cell. A face 100 pixels high is about twelve cells, far too few for eyes and a
mouth, so it makes something up. Each face is therefore cut out of the photo, drawn in the same style at full size, refined
gently by the AI there, and set into the picture. What is set in is always artwork, never a piece of the photo.
"""

from dataclasses import dataclass, replace

import cv2
import numpy as np

from ..pipelines import charcoal, oil, pencil
from . import find

ROOM = 1.75                     # the square around a face is this much larger than the face
SIDE = 768                      # pixels a face is drawn at. Tested with SDXL: enough for eyes and mouth, and half the time of 1024
MOST = 6                        # faces per picture; the largest come first
LEAST = 40                      # a face smaller than this in the finished picture has no room for features


@dataclass
class Spot:
    """One face and the square of the picture that is drawn again."""
    photo: np.ndarray                       # the square, cut from the photo at its best size
    square: tuple[float, float, float, float]      # x, y, width, height as parts of the picture
    mask: np.ndarray                        # the face in that square


def spots(photo: np.ndarray, finished: tuple[int, int]) -> list[Spot]:
    """The faces worth drawing again in a picture whose finished size is `finished` (height, width)."""
    height, width = photo.shape[:2]
    scale = max(finished) / max(height, width)
    found = []
    for face in find.find(photo):
        if face.size * scale < LEAST:
            continue
        x, y, w, h = find.around(face, (height, width), ROOM)
        side = min(w, h)
        if side < max(w, h):              # near an edge of a narrow photo there may be no room for a square
            x, y = x + (w - side) // 2, y + (h - side) // 2
        mask = find.region(face, (height, width), grow=0.03)[y:y + side, x:x + side]
        found.append(Spot(photo[y:y + side, x:x + side].copy(), (x / width, y / height, side / width, side / height), mask))
    return found[:MOST]


def change_amount(strength: int) -> float:
    """How far the AI may go when it refines a face: 0.42 at strength 0, 0.14 at 100."""
    return round(0.42 - 0.28 * strength / 100, 3)


def with_tones(drawn: np.ndarray, photo: np.ndarray, settings, share: float = 0.35) -> np.ndarray:
    """Our own drawing or painting with some of the photo's tones, so the AI can see what the strokes stand for. A simple line
    drawing goes to the AI as it is: with tones, it would come back shaded."""
    if isinstance(settings, pencil.PencilParams):
        return drawn
    tones = cv2.resize(photo, drawn.shape[1::-1], interpolation=cv2.INTER_AREA if photo.shape[0] > drawn.shape[0] else cv2.INTER_CUBIC)
    if isinstance(settings, charcoal.CharcoalParams):
        tones = charcoal.recolored(tones, settings, stretch=True)
    else:
        tones = oil.toned(tones, settings.palette)
    return cv2.addWeighted(drawn, 1 - share, tones, share, 0)


def close_up(spot: Spot, settings, checkpoint=lambda: None) -> np.ndarray:
    """One face in the chosen style, with strokes fine enough for a face. This is what the AI starts from."""
    if isinstance(settings, charcoal.CharcoalParams):
        fine = replace(settings, detail=max(settings.detail, 95), outline=60, line_width=45, sketchiness=min(settings.sketchiness, 10),
                       stroke_size=min(settings.stroke_size, 30), layers=max(settings.layers, 90), follow_shapes=max(settings.follow_shapes, 80),
                       paper_grain=min(settings.paper_grain, 35), grain_size=max(settings.grain_size, 60), highlights=min(settings.highlights, 30),
                       edge_fade=0, dust=0)
        drawn = charcoal.process(spot.photo, fine, checkpoint, side=SIDE).rgb
    elif isinstance(settings, pencil.PencilParams):
        # Lines as thick as they'll look in the picture, seen this much larger.
        fine = replace(settings, face_detail=max(settings.face_detail, 60), line_width=min(100, settings.line_width + 25))
        drawn = pencil.process(spot.photo, fine, checkpoint, side=SIDE).rgb
    else:
        fine = replace(settings, technique="strokes", detail=max(settings.detail, 90), stroke_size=min(settings.stroke_size, 25),
                       looseness=min(settings.looseness, 15))
        drawn, _ = oil.process(spot.photo, fine, checkpoint, side=SIDE)
    return with_tones(cv2.resize(drawn, (SIDE, SIDE), interpolation=cv2.INTER_AREA), spot.photo, settings)


def finished(drawn: np.ndarray, settings, checkpoint=lambda: None) -> np.ndarray:
    """The AI's answer, ready to be set in. The AI smooths paint away at this size, so a painted face gets its strokes back."""
    if not isinstance(settings, oil.OilParams):
        return drawn                     # charcoal's grain depends on the picture around it, see set_in
    plain = replace(settings, technique="strokes", palette="natural", stroke_size=45, detail=75, looseness=10, colored_light=20, color_variation=45,
                    canvas_texture=0, brightness=0, vibrance=0, contrast=0)       # the colors were settled before the AI
    painted, _ = oil.process(drawn, plain, checkpoint, side=max(drawn.shape[:2]))
    return cv2.addWeighted(cv2.resize(painted, drawn.shape[1::-1], interpolation=cv2.INTER_AREA), 0.75, drawn, 0.25, 0)


def set_in(picture: np.ndarray, drawn: np.ndarray, spot: Spot, strength: int, settings) -> np.ndarray:
    """The finished picture with a face that was drawn separately.

    Shrinking the large drawing averages its strokes and grain away, and what is left looks like a photo. So the face takes on
    the light and dark of the picture there, the picture's own finest strokes, and for charcoal fresh paper grain."""
    height, width = picture.shape[:2]
    x, y = round(spot.square[0] * width), round(spot.square[1] * height)
    w, h = min(round(spot.square[2] * width), width - x), min(round(spot.square[3] * height), height - y)
    there = cv2.cvtColor(picture[y:y + h, x:x + w].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    small = cv2.resize(drawn, (w, h), interpolation=cv2.INTER_AREA if w < drawn.shape[1] else cv2.INTER_CUBIC)
    new = cv2.cvtColor(small.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    inside = np.where(cv2.resize(spot.mask, (w, h), interpolation=cv2.INTER_AREA) > 127, 255, 0).astype(np.uint8)
    face, unit = inside > 0, max(height, width) / 1000
    size = max(cv2.boundingRect(inside)[2:])
    if face.sum() < 50:
        return picture.copy()
    if isinstance(settings, pencil.PencilParams):         # lines on bare paper: there are no tones to match
        soft = cv2.GaussianBlur(inside, (0, 0), max(1.0, size * 0.03)).astype(np.float32)[..., None] / 255 * min(1.0, strength / 50)
        out = picture.copy()
        old = picture[y:y + h, x:x + w].astype(np.float32)
        out[y:y + h, x:x + w] = np.round(old + (small - old) * soft).astype(np.uint8)
        return out
    sketch = isinstance(settings, charcoal.CharcoalParams)
    new[..., 0] = _tones_like(new[..., 0], there[..., 0], face, 0.8 if sketch else 0.6)
    new[..., 0] += (new[..., 0] - cv2.GaussianBlur(new[..., 0], (0, 0), 1.6 * unit)) * (0.35 if sketch else 0.2)
    strokes = _finest(there[..., 0], unit)
    new[..., 0] += np.clip(strokes, -15, 15) * 0.8
    if sketch:
        new[..., 0] = _with_grain(new[..., 0], settings, unit, face, _roughness(strokes, face))
    ring = (cv2.dilate(inside, np.ones((3, 3), np.uint8), iterations=max(2, round(size * 0.12))) > 0) & ~face
    if ring.sum() > 50:
        for channel in (1, 2):
            new[..., channel] += np.clip(there[..., channel][ring].mean() - new[..., channel][ring].mean(), -10, 10) * 0.7
    soft = cv2.GaussianBlur(inside, (0, 0), max(1.0, size * 0.045)).astype(np.float32)[..., None] / 255
    soft *= min(1.0, strength / 50)
    new = cv2.cvtColor(np.clip(new, (0, -127, -127), (100, 127, 127)).astype(np.float32), cv2.COLOR_LAB2RGB) * 255
    old = picture[y:y + h, x:x + w].astype(np.float32)
    out = picture.copy()
    out[y:y + h, x:x + w] = np.round(np.clip(old + (new - old) * soft, 0, 255)).astype(np.uint8)
    return out


def _tones_like(new: np.ndarray, there: np.ndarray, face: np.ndarray, share: float) -> np.ndarray:
    """`new` with the spread of light and dark that `there` has inside the face. Darker stays darker, so features survive."""
    wanted = cv2.GaussianBlur(np.sort(there[face])[None], (0, 0), max(1, face.sum() / 30))[0]
    have = np.sort(new[face])
    # An almost flat spot in the picture must not flatten the face as well.
    share *= float(np.clip(wanted.std() / max(have.std(), 1e-3) / 0.7, 0, 1))
    return (new * (1 - share) + np.interp(new, have, wanted) * share).astype(np.float32)


def _finest(light: np.ndarray, unit: float) -> np.ndarray:
    return light - cv2.GaussianBlur(light, (0, 0), 1.5 * unit)


def _roughness(fine: np.ndarray, face: np.ndarray) -> float:
    """The usual size of the finest marks. The median, so that eyes and mouth hardly count."""
    return float(np.median(np.abs(fine[face])))


def _with_grain(light: np.ndarray, settings, unit: float, face: np.ndarray, wanted: float) -> np.ndarray:
    """Paper grain, just enough to be as rough as the drawing was there."""
    chalk = settings.paper == "black"
    paper, stick = (float(np.mean(c)) / 2.55 for c in
                    (charcoal.PAPERS[settings.paper], charcoal.CHALK if chalk else charcoal.STICKS[settings.stick]))
    laid = np.clip((light - paper) / (stick - paper), 0, 1)
    grain = (charcoal.grainy(laid, replace(settings, grain_size=min(settings.grain_size, 15)), unit * 0.8) - laid) * (stick - paper)
    amounts = np.linspace(0, 0.5, 11)
    best = min(amounts, key=lambda a: abs(_roughness(_finest(light + grain * a, unit), face) - wanted))
    return light + grain * best
