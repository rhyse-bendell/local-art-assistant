"""Finds the subject of a photo with small models that run on the processor, inside OpenCV. No internet, no PyTorch.

  auto    whatever stands out, including what a person holds or wears (IS-Net)
  person  people first (U²-Net), plus what the first model sees attached to them
"""

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .. import paths
from ..core.metadata import cached_sha256, read_json

log = logging.getLogger(__name__)
AUTO, PERSON = "auto", "person"
SETUP_HINT = "Close the app and double-click scripts\\Setup_Art_Lab.bat to add it (about 350 MB, asked first)."


class SubjectError(ValueError):
    """The subject can't be found, with a message fit for the user."""


@dataclass(frozen=True)
class Model:
    file: Path
    sha256: str
    side: int
    mean: tuple[float, ...]
    std: tuple[float, ...]


_networks: dict[Path, cv2.dnn.Net] = {}
_lock = threading.Lock()       # one photo at a time: a network can't be shared by two threads


def model(kind: str) -> Model:
    about = read_json(paths.MODEL_MANIFEST)["subject_models"][kind]
    return Model(paths.runtime_dir() / "models" / "subject" / about["filename"], about["sha256"], about["side"],
                 tuple(about["mean"]), tuple(about["std"]))


def available(kind: str = AUTO) -> bool:
    """Whether setup has installed what this needs. A person mask uses both models."""
    try:
        return all(model(k).file.is_file() for k in ((AUTO,) if kind == AUTO else (AUTO, PERSON)))
    except (OSError, KeyError, ValueError):
        return False


def _network(m: Model) -> cv2.dnn.Net:
    if m.file not in _networks:
        if not m.file.is_file():
            raise SubjectError(f"The subject finder isn't installed yet. {SETUP_HINT} "
                               "Until then, use Whole image or paint a mask yourself.")
        if cached_sha256(m.file) != m.sha256:
            raise SubjectError(f"The subject finder's file {m.file.name} is damaged. {SETUP_HINT}")
        _networks[m.file] = cv2.dnn.readNetFromONNX(str(m.file))
    return _networks[m.file]


def _run(rgb: np.ndarray, m: Model) -> np.ndarray:
    """How likely each pixel is part of the subject, 0 to 1."""
    small = cv2.resize(rgb, (m.side, m.side), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    small = (small - np.array(m.mean, np.float32)) / np.array(m.std, np.float32)
    net = _network(m)
    net.setInput(small.transpose(2, 0, 1)[None])
    found = net.forward(net.getUnconnectedOutLayersNames())[0].squeeze().astype(np.float32)
    low, high = float(found.min()), float(found.max())
    if high < 0.3:                       # stretching this would only turn noise into a subject
        return np.zeros(rgb.shape[:2], np.float32)
    found = (found - low) / max(high - low, 1e-6)
    return cv2.resize(found, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)


def attached_to(whole: np.ndarray, core: np.ndarray) -> np.ndarray:
    """The parts of `whole` that touch `core`, together with `core`. Both are masks with 255 = subject."""
    both = np.where((whole > 127) | (core > 127), 255, 0).astype(np.uint8)
    _, labels = cv2.connectedComponents(both, connectivity=8)
    wanted = np.unique(labels[core > 127])
    return np.where(np.isin(labels, wanted[wanted > 0]), np.maximum(whole, core), 0).astype(np.uint8)


def find(rgb: np.ndarray, kind: str) -> np.ndarray:
    """A mask the size of `rgb`: 255 = subject, with soft edges."""
    with _lock:
        whole = (_run(rgb, model(AUTO)) * 255).astype(np.uint8)
        if kind == PERSON:
            core = (_run(rgb, model(PERSON)) * 255).astype(np.uint8)
            whole = attached_to(whole, core)
    if (whole > 127).mean() < 0.002:
        what = "person" if kind == PERSON else "clear subject"
        raise SubjectError(f"No {what} was found in this photo. Choose Edit Mask and paint it, or use Whole image.")
    return whole
