"""Finds faces and 468 points on each, with two small models inside OpenCV that come with the app.

Points are numbered as in MediaPipe's face mesh. x and y are photo pixels; z is depth in the same unit, smaller is nearer.
"""

import threading
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(__file__).parent / "models"
OVAL = (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
        172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109)
RIGHT, LEFT, TOP, CHIN = 234, 454, 10, 152          # the person's own right and left
SMALLEST = 24                # pixels across; below this there is nothing to work with
MOST = 30
_lock = threading.Lock()     # a network can't be shared by two threads
_mesh = None


@dataclass
class Face:
    points: np.ndarray                       # (468, 3)
    score: float
    problems: list[str] = field(default_factory=list)      # readable reasons to expect a poor result

    @property
    def box(self) -> tuple[int, int, int, int]:
        """x, y, width and height around the points."""
        low, high = self.points[:, :2].min(0), self.points[:, :2].max(0)
        return (*np.floor(low).astype(int).tolist(), *np.ceil(high - low).astype(int).tolist())

    @property
    def size(self) -> float:
        return float(max(self.box[2:]))

    @property
    def axes(self) -> np.ndarray:
        """The face's own directions in the photo, as rows: to its left, down to the chin, and into the head."""
        across = self.points[LEFT] - self.points[RIGHT]
        across /= np.linalg.norm(across)
        down = self.points[CHIN] - self.points[TOP]
        down -= across * (down @ across)
        down /= np.linalg.norm(down)
        return np.stack([across, down, np.cross(across, down)])

    @property
    def turned(self) -> float:
        """Degrees the head is turned to the side. 0 looks at the camera."""
        across = self.axes[0]
        return float(np.degrees(np.arctan2(across[2], np.hypot(across[0], across[1]))))


def _boxes(rgb: np.ndarray, least: float) -> list[np.ndarray]:
    """What YuNet finds: x, y, width, height, five points and a score. It is asked at two sizes, for large and small faces."""
    found = []
    longest = max(rgb.shape[:2])
    for side in dict.fromkeys(min(s, longest) for s in (640, 1600)):
        scale = side / longest
        small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
        detector = cv2.FaceDetectorYN.create(str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (small.shape[1], small.shape[0]), least)
        faces = detector.detect(small[..., ::-1].copy())[1]
        for face in faces if faces is not None else []:
            found.append(np.concatenate([face[:14] / scale, face[14:]]))
    found.sort(key=lambda f: -f[14])
    kept: list[np.ndarray] = []
    for face in found:
        if all(_overlap(face, other) < 0.35 for other in kept):
            kept.append(face)
    return kept[:MOST]


def _overlap(a, b) -> float:
    wide = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    high = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    shared = max(0, wide) * max(0, high)
    return shared / max(1e-6, min(a[2] * a[3], b[2] * b[3]))


def _points(rgb: np.ndarray, center: np.ndarray, side: float, tilt: float) -> tuple[np.ndarray, float]:
    """The mesh of the face in a turned square, and how sure the model is that a face is there."""
    global _mesh
    if _mesh is None:
        _mesh = cv2.dnn.readNetFromTFLite(str(MODELS / "face_landmark.tflite"))
    size = 192
    to_photo = cv2.getRotationMatrix2D((size / 2, size / 2), -np.degrees(tilt), side / size)
    to_photo[:, 2] += center - size / 2
    shrink = max(1.0, side / size / 2)          # warping skips pixels when it shrinks a lot, so large faces are softened first
    source = cv2.GaussianBlur(rgb, (0, 0), shrink * 0.5) if shrink > 1 else rgb
    crop = cv2.warpAffine(source, to_photo, (size, size), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    _mesh.setInput(crop.astype(np.float32).transpose(2, 0, 1)[None] / 255)
    points, score = _mesh.forward(_mesh.getUnconnectedOutLayersNames())
    points = points.reshape(468, 3).astype(np.float64)
    flat = np.c_[points[:, :2], np.ones(468)] @ to_photo.T
    return np.c_[flat, points[:, 2] * side / size], float(score.ravel()[0])


def find(rgb: np.ndarray, least: float = 0.6) -> list[Face]:
    """All faces in a photo, the largest first."""
    faces = []
    with _lock:
        for x, y, w, h, *rest in _boxes(rgb, least):
            if max(w, h) < SMALLEST:
                continue
            right, left = np.array(rest[0:2]), np.array(rest[2:4])
            tilt = float(np.arctan2(*(left - right)[::-1]))
            points, score = _points(rgb, np.array([x + w / 2, y + h / 2]), max(w, h) * 1.5, tilt)
            if score > 0.5:         # look again, now that it's known where the face really is
                low, high = points[:, :2].min(0), points[:, :2].max(0)
                across = points[263] - points[33]
                points, score = _points(rgb, (low + high) / 2, float((high - low).max()) * 1.5, float(np.arctan2(across[1], across[0])))
            if score > 0.5:
                faces.append(_judged(Face(points, float(rest[-1])), rgb))
    return sorted(faces, key=lambda f: -f.size)


def _judged(face: Face, rgb: np.ndarray) -> Face:
    x, y, w, h = face.box
    if face.size < 90:
        face.problems.append(f"The face is only {round(face.size)} pixels high, so there is little detail to go by.")
    if abs(face.turned) > 50:
        face.problems.append("The face is seen from the side. Faces turned this far often come out wrong.")
    elif abs(face.turned) > 32:
        face.problems.append("The head is turned. A made-up face may look in another direction, or still resemble this person.")
    if x < 0 or y < 0 or x + w > rgb.shape[1] or y + h > rgb.shape[0]:
        face.problems.append("Part of the face is outside the photo.")
    inside = rgb[max(0, y):y + h, max(0, x):x + w]
    if face.size >= 90 and inside.size:
        gray = cv2.cvtColor(inside, cv2.COLOR_RGB2GRAY)
        gray = cv2.resize(gray, (160, 160), interpolation=cv2.INTER_AREA)
        if cv2.Laplacian(gray, cv2.CV_64F).var() < 12:
            face.problems.append("The face is blurred.")
    return face


def region(face: Face, shape: tuple[int, int], grow: float = 0.0, forehead: float = 0.13) -> np.ndarray:
    """A mask of the face: 255 inside its outline, which is made larger by `grow` times the face's size. The mesh ends in the
    middle of the forehead, so `forehead` lifts its upper edge towards the hairline."""
    points = face.points[list(OVAL)]
    middle = points.mean(0)
    size = np.linalg.norm(face.points[CHIN] - face.points[TOP])
    down = face.axes[1]
    height = (points - middle) @ down / size                       # about -0.5 at the top to 0.5 at the chin
    lift = np.clip((-height - 0.1) / 0.35, 0, 1) ** 0.8
    lifted = points - lift[:, None] * down * size * forehead
    # All points, not only the outline: on a turned head the nose reaches past it.
    outline = cv2.convexHull(np.concatenate([lifted, face.points])[:, :2].astype(np.float32))[:, 0]
    outline = middle[:2] + (outline - middle[:2]) * (1 + 2 * grow)
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.round(outline * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return mask


def around(face_or_mask, shape: tuple[int, int], room: float = 1.9) -> tuple[int, int, int, int]:
    """A square around a face or a mask, `room` times its size, inside the photo where possible: x, y, side, side."""
    if isinstance(face_or_mask, Face):
        x, y, w, h = face_or_mask.box
    else:
        x, y, w, h = cv2.boundingRect((face_or_mask > 127).astype(np.uint8))
    side = min(round(max(w, h) * room), max(shape))
    left, top = round(x + w / 2 - side / 2), round(y + h / 2 - side / 2)
    left = min(max(left, 0), max(0, shape[1] - side))
    top = min(max(top, 0), max(0, shape[0] - side))
    return left, top, min(side, shape[1]), min(side, shape[0])
