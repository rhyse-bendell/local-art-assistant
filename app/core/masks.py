"""Subject masks, kept with the project: masks/<photo>/<mask>.png and .json.

A mask file never changes. Saving a correction adds a new one, so older results still have the mask they were made with.
"""

import io
import threading

import cv2
import numpy as np
from PIL import Image

from ..pipelines import subject
from ..pipelines.stencil import MANUAL, PICKED
from . import imaging
from .metadata import atomic_write_bytes, atomic_write_json, new_id, now_iso, read_json, sha256_file
from .projects import Project

SIDE = 1600            # long side of a stored mask
_finding = threading.Lock()
NONE_YET = {MANUAL: "This photo has no mask of its own yet. Choose Edit Mask to make one.",
            PICKED: "Nothing is picked in this photo yet. Press Pick What Matters, or Process to let the AI decide."}


def _file(project: Project, image_id: str, mask_id: str):
    return project.folder / "masks" / image_id / f"{mask_id}.png"


def save(project: Project, image_id: str, mask: np.ndarray, kind: str, **about) -> dict:
    """Store a mask and make it the photo's current one of this kind. Returns its record."""
    image = project.image(image_id)
    mask_id = new_id(8)
    file = _file(project, image_id, mask_id)
    atomic_write_bytes(file, imaging.encode(mask))
    record = {"mask_id": mask_id, "image_id": image_id, "source_sha256": image["sha256"], "kind": kind,
              "size": [mask.shape[1], mask.shape[0]], "sha256": sha256_file(file), "created_at": now_iso(), **about}
    atomic_write_json(file.with_suffix(".json"), record)
    if kind == MANUAL:
        image["mask_id"] = mask_id
    else:
        image.setdefault("auto_masks", {})[kind] = mask_id
    project.save()
    return record


def load(project: Project, image_id: str, mask_id: str | None) -> tuple[np.ndarray, dict] | None:
    """(mask, record), or None if there is none or its files are damaged."""
    if not mask_id:
        return None
    file = _file(project, image_id, mask_id)
    try:
        record = read_json(file.with_suffix(".json"))
        with Image.open(io.BytesIO(file.read_bytes())) as picture:
            return np.asarray(picture.convert("L")), record
    except (OSError, ValueError):
        return None


def current_id(project: Project, image_id: str, kind: str) -> str | None:
    image = project.image(image_id)
    return image.get("mask_id") if kind == MANUAL else image.get("auto_masks", {}).get(kind)


def get(project: Project, image_id: str, kind: str, rgb: np.ndarray | None = None,
        mask_id: str | None = None) -> tuple[np.ndarray, dict]:
    """The mask to use for a photo. An automatic one is worked out the first time and then kept.

    `mask_id` asks for one particular version. Raises SubjectError with a readable reason.
    """
    if mask_id or kind in (MANUAL, PICKED):
        found = load(project, image_id, mask_id or current_id(project, image_id, kind))
        if found is None:
            raise subject.SubjectError("The mask chosen for this photo is missing or damaged." if mask_id else NONE_YET[kind])
        return found
    with _finding:
        found = load(project, image_id, current_id(project, image_id, kind))
        model = subject.model(kind)
        if found and found[1].get("model_sha256") == model.sha256:
            return found
        if rgb is None:
            rgb = imaging.load_rgb(project.source_path(image_id), SIDE)
        elif max(rgb.shape[:2]) > SIDE:
            scale = SIDE / max(rgb.shape[:2])
            rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        mask = subject.find(rgb, kind)
        record = save(project, image_id, mask, kind, model=model.file.name, model_sha256=model.sha256)
        return mask, record
