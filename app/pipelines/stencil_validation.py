"""Geometry checks for stencil masks.

Mask convention: 0 = black = an opening that gets cut out; 255 = white = stencil material.
White pixels must be joined edge-to-edge (4-connectivity) to count as one piece: material
touching only at a corner would fall apart. Black openings use 8-connectivity.
"""

import cv2
import numpy as np


def enclosed_islands(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Label white regions. Returns (labels, stats, ids of white regions not touching the border)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((mask == 255).astype(np.uint8), connectivity=4)
    border = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    attached = set(np.unique(border).tolist())
    return labels, stats, [i for i in range(1, count) if i not in attached]


def island_count(mask: np.ndarray) -> int:
    return len(enclosed_islands(mask)[2])


def small_features(mask: np.ndarray, min_px: float) -> int:
    """How many black openings are, at their widest, narrower than `min_px`."""
    black = (mask == 0).astype(np.uint8)
    count, labels = cv2.connectedComponents(black, connectivity=8)
    if count <= 1:
        return 0
    # Pad so an opening that runs off the picture isn't treated as infinitely wide.
    depth = cv2.distanceTransform(np.pad(black, 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    widest = np.zeros(count)
    np.maximum.at(widest, labels.ravel(), depth.ravel())
    return int(np.count_nonzero(2 * widest[1:] < min_px))


def agreement(a: np.ndarray, b: np.ndarray) -> float:
    """Intersection-over-union of the black areas of two masks (1.0 = identical)."""
    black_a, black_b = a == 0, b == 0
    union = np.count_nonzero(black_a | black_b)
    return 1.0 if union == 0 else np.count_nonzero(black_a & black_b) / union
