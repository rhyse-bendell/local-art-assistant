"""A drawn test scene like the photo that went wrong: a fairy with wings and a staff in front of dense leaves.

It is drawn rather than photographed, so the exact subject is known and no real person's picture is in the repository.
"""

from functools import lru_cache

import cv2
import numpy as np


def _shape(size, draw) -> np.ndarray:
    mask = np.zeros(size, np.uint8)
    draw(mask)
    return cv2.GaussianBlur(mask, (0, 0), 0.8)


def _paint(picture, mask, color, opacity=1.0):
    alpha = (mask.astype(np.float32) / 255 * opacity)[..., None]
    picture[:] = picture * (1 - alpha) + np.array(color, np.float32) * alpha


@lru_cache(1)
def fairy():
    """(photo, masks) with masks 'person', 'accessories' and 'all'. 255 = subject."""
    size = (1200, 900)
    rng = np.random.default_rng(11)
    photo = np.full((*size, 3), (28, 44, 24), np.float32)
    leaves = photo.astype(np.uint8)
    for _ in range(4200):
        x, y, long, angle = rng.integers(0, 900), rng.integers(0, 1200), rng.integers(10, 34), rng.integers(0, 360)
        light = rng.uniform(0.25, 1.25)
        color = tuple(float(v) for v in np.clip(np.array([70, 120, 45]) * light + rng.integers(-12, 12, 3), 0, 255))
        cv2.ellipse(leaves, (int(x), int(y)), (int(long), int(long // 3)), int(angle), 0, 360, color, -1, cv2.LINE_AA)
    for _ in range(26):
        a, b = rng.integers(0, 900, 2), rng.integers(0, 1200, 2)
        cv2.line(leaves, (int(a[0]), int(b[0])), (int(a[1]), int(b[1])), (52, 38, 26), int(rng.integers(3, 12)), cv2.LINE_AA)
    photo[:] = leaves

    wing = [_shape(size, lambda m, s=s, c=c, e=e, a=a: cv2.ellipse(m, (450 + s * c[0], c[1]), e, s * a, 0, 360, 255, -1, cv2.LINE_AA))
            for s in (-1, 1) for c, e, a in (((165, 430), (185, 80), -38), ((135, 610), (130, 58), 32))]
    staff = _shape(size, lambda m: (cv2.line(m, (690, 300), (640, 1110), 255, 15, cv2.LINE_AA), cv2.circle(m, (692, 270), 40, 255, -1, cv2.LINE_AA)))
    dress = _shape(size, lambda m: cv2.fillPoly(m, [np.array([[395, 420], [505, 420], [530, 620], [630, 900], [270, 900], [370, 620]])], 255, cv2.LINE_AA))
    legs = _shape(size, lambda m: [cv2.line(m, (x, 890), (x, 1110), 255, 44, cv2.LINE_AA) for x in (405, 495)])
    arms = _shape(size, lambda m: [cv2.polylines(m, [np.array(p)], False, 255, 36, cv2.LINE_AA)
                                   for p in ([[405, 440], [330, 580], [350, 720]], [[495, 440], [590, 520], [672, 560]])])
    head = _shape(size, lambda m: (cv2.ellipse(m, (450, 300), (66, 84), 0, 0, 360, 255, -1, cv2.LINE_AA), cv2.line(m, (450, 370), (450, 430), 255, 44)))
    hair = _shape(size, lambda m: (cv2.ellipse(m, (450, 268), (88, 80), 0, 180, 360, 255, -1, cv2.LINE_AA),
                                   [cv2.ellipse(m, (450 + s * 74, 340), (24, 96), 0, 0, 360, 255, -1, cv2.LINE_AA) for s in (-1, 1)]))
    for each in wing:
        _paint(photo, each, (205, 225, 245), 0.55)
        _paint(photo, cv2.morphologyEx(each, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)), (240, 245, 255), 0.8)
    for mask, color in ((legs, (222, 180, 155)), (dress, (150, 60, 140)), (arms, (228, 186, 160)), (head, (232, 190, 165)),
                        (hair, (150, 62, 24)), (staff, (225, 180, 70))):
        _paint(photo, mask, color)
    fold = _shape(size, lambda m: [cv2.line(m, (450 + d, 640), (450 + 3 * d, 890), 255, 7, cv2.LINE_AA) for d in (-40, -14, 14, 40)])
    face = _shape(size, lambda m: ([cv2.ellipse(m, (450 + d, 300), (13, 8), 0, 0, 360, 255, -1) for d in (-26, 26)],
                                   cv2.ellipse(m, (450, 340), (22, 9), 0, 0, 180, 255, -1)))
    _paint(photo, fold, (70, 20, 70))
    _paint(photo, face, (70, 30, 30))
    photo = cv2.GaussianBlur(photo, (0, 0), 1.1) + rng.normal(0, 5, photo.shape)

    def union(*parts):
        return np.where(np.max(parts, axis=0) > 127, 255, 0).astype(np.uint8)

    masks = {"person": union(dress, legs, arms, head, hair), "accessories": union(*wing, staff)}
    masks["all"] = union(*masks.values())
    return photo.clip(0, 255).astype(np.uint8), masks
