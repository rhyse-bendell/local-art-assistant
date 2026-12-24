"""Faces of a project's photos, and the photos made from them. All of it stays in the project's folder:

  faces/<photo>/faces.json            the faces found or marked, each with its points and the ID of its mask
  masks/<photo>/<mask>.png            face masks, kept like subject masks (kind "face-<id>"): a correction adds a new one
  references/<id>/reference.json      a changed photo: what was done to which face, by what, from which photo
  references/<id>/photo.png           the picture itself. Artwork can be made from it instead of from the original
  identities/<id>/                    a made-up person that can be used again (profile.json and portrait.png)

A reference never changes. Trying again adds another one, and the original photo is never touched.
"""

import shutil
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..core import imaging, masks
from ..core.metadata import atomic_write_json, new_id, now_iso, read_json, sha256_file
from ..core.projects import Project, ProjectError, Run
from . import find

SIDE = 4000                 # a reference is at most this large, as much as any style reads of a photo
FORMAT = 1
MORPH, REPLACE = "morph", "replace"
MODE_NAMES = {MORPH: "Morph", REPLACE: "Made-up face"}
PRESERVE = "preserve"


class FaceError(ValueError):
    """Something about faces that can't be done, with a message fit for the user."""


# ---- the faces of a photo -------------------------------------------------------------


@dataclass
class Known:
    """A face of one photo. Points are kept as parts of the photo's longer side, so any size of it can be used."""
    id: str
    points: np.ndarray | None        # None: marked by hand where the finder saw nothing
    score: float
    problems: list[str]
    mask_id: str | None = None

    def at(self, shape: tuple[int, ...]) -> find.Face | None:
        return None if self.points is None else find.Face(self.points * max(shape[:2]), self.score, list(self.problems))


class Faces:
    """The faces of one photo."""

    def __init__(self, project: Project, image_id: str):
        self.project, self.image_id = project, image_id
        self.file = project.folder / "faces" / image_id / "faces.json"
        self.looked, self.known = False, []
        try:
            data = read_json(self.file)
            if data["source_sha256"] == project.image(image_id)["sha256"]:
                self.looked = data["looked"]
                self.known = [Known(f["id"], None if f["points"] is None else np.array(f["points"], float).reshape(-1, 3),
                                    f["score"], f["problems"], f.get("mask_id")) for f in data["faces"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self) -> None:
        atomic_write_json(self.file, {
            "format": FORMAT, "source_sha256": self.project.image(self.image_id)["sha256"], "looked": self.looked,
            "changed_at": now_iso(),
            "faces": [{"id": f.id, "points": None if f.points is None else np.round(f.points, 5).ravel().tolist(),
                       "score": round(f.score, 3), "problems": f.problems, "mask_id": f.mask_id} for f in self.known]})

    def look(self, rgb: np.ndarray) -> None:
        """Find the faces. Ones marked by hand stay."""
        by_hand = [f for f in self.known if f.points is None]
        faces = sorted(find.find(rgb), key=lambda f: f.box[0])          # numbered from left to right
        self.known = [Known(new_id(6), f.points / max(rgb.shape[:2]), f.score, f.problems) for f in faces] + by_hand
        self.looked = True
        self.save()

    def get(self, face_id: str) -> Known:
        for face in self.known:
            if face.id == face_id:
                return face
        raise FaceError("This face is no longer in the photo's list. Look for faces again.")

    def mask(self, face: Known, shape: tuple[int, int]) -> np.ndarray:
        """Where the face is: the corrected mask if there is one, or the outline of its points."""
        found = masks.load(self.project, self.image_id, face.mask_id)
        if found is not None:
            return cv2.resize(found[0], (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
        if face.points is None:
            raise FaceError("The mask of this face is missing. Mark the face again.")
        return find.region(face.at(shape), shape)

    def correct(self, face: Known, mask: np.ndarray) -> None:
        """Keep a mask painted by hand. The earlier one stays, for the references made with it."""
        if not (mask > 127).any():
            raise FaceError("The mask is empty.")
        face.mask_id = masks.save(self.project, self.image_id, mask, f"face-{face.id}")["mask_id"]
        self.save()

    def mark(self, rgb: np.ndarray, mask: np.ndarray) -> Known:
        """Add a face the finder missed. It is asked once more, looking only there; without points a face can't be reshaped."""
        if not (mask > 127).any():
            raise FaceError("The mask is empty.")
        x, y, w, h = find.around(mask, rgb.shape[:2], 2.4)
        near = find.find(rgb[y:y + h, x:x + w].copy(), least=0.3)
        scale = max(rgb.shape[:2])
        points = (near[0].points + [x, y, 0]) / scale if near else None
        problems = near[0].problems if near else ["No face was recognized here, so it can be replaced but not reshaped."]
        face = Known(new_id(6), points, near[0].score if near else 0.0, problems)
        self.known.append(face)
        self.correct(face, mask)
        return face

    def forget(self, face: Known) -> None:
        self.known.remove(face)
        self.save()


# ---- changed photos ---------------------------------------------------------------------


class Reference:
    def __init__(self, folder: Path, data: dict):
        self.folder, self.data = folder, data

    id = property(lambda self: self.data["reference_id"])
    name = property(lambda self: self.data["name"])
    mode = property(lambda self: self.data["changes"][-1]["mode"])
    file = property(lambda self: self.folder / "photo.png")

    def record(self) -> dict:
        """What a result keeps about the reference it was made from."""
        return {"reference_id": self.id, "name": self.name, "sha256": self.data["sha256"],
                "changes": [{k: c.get(k) for k in ("face_id", "mode", "seed", "identity")} for c in self.data["changes"]]}


def _references(project: Project) -> Path:
    return project.folder / "references"


def reference(project: Project, reference_id: str | None) -> Reference | None:
    if not reference_id:
        return None
    folder = _references(project) / reference_id
    try:
        found = Reference(folder, read_json(folder / "reference.json"))
        return found if found.file.is_file() and found.data["status"] == "completed" else None
    except (OSError, ValueError, KeyError):
        return None


def references(project: Project, image_id: str) -> list[Reference]:
    """All references of a photo, oldest first."""
    folder = _references(project)
    found = [reference(project, f.name) for f in folder.iterdir()] if folder.is_dir() else []
    return sorted((r for r in found if r and r.data["source_image_id"] == image_id), key=lambda r: r.data["number"])


def mode(project: Project, image_id: str) -> str:
    """What the user wants for this photo's faces: PRESERVE, MORPH or REPLACE."""
    return project.image(image_id).get("face_mode", PRESERVE)


def set_mode(project: Project, image_id: str, wanted: str) -> None:
    """Choose a mode. The newest version of that kind is taken along, so switching back and forth loses nothing."""
    image = project.image(image_id)
    image["face_mode"] = wanted
    fitting = [r for r in references(project, image_id) if r.mode == wanted]
    if wanted == PRESERVE or not fitting:
        image.pop("reference_id", None)
    elif image.get("reference_id") not in [r.id for r in fitting]:
        image["reference_id"] = fitting[-1].id
    project.save()


def chosen(project: Project, image_id: str) -> Reference | None:
    """The reference that artwork of this photo is made from. None: the original. The original is never used unasked in
    place of a changed photo: if there is none yet, that is an error."""
    if mode(project, image_id) == PRESERVE:
        return None
    wanted = project.image(image_id).get("reference_id")
    if not wanted:
        raise FaceError("No changed face is chosen for this photo yet. Press Make or Choose a Face, or choose Preserve Original.")
    found = reference(project, wanted)
    if not found:
        raise FaceError("The changed photo chosen for this artwork is missing or damaged. Choose another one under Face & "
                        "Identity, or the original.")
    return found


def choose(project: Project, image_id: str, reference_id: str | None) -> None:
    found = reference(project, reference_id)
    if reference_id and not found:
        raise FaceError("This changed photo is missing or damaged.")
    image = project.image(image_id)
    image["face_mode"] = found.mode if found else PRESERVE
    if reference_id:
        image["reference_id"] = reference_id
    else:
        image.pop("reference_id", None)
    project.save()


def base(project: Project, image_id: str, on: Reference | None) -> np.ndarray:
    """The picture to change next: the original, or a reference, so that several faces can be changed one after another."""
    return imaging.load_rgb(on.file if on else project.source_path(image_id), SIDE)


def keep(project: Project, image_id: str, rgb: np.ndarray, change: dict, on: Reference | None, backend: dict) -> Reference:
    """Store a changed photo. It counts once its record is written, so a crash leaves nothing half done."""
    reference_id = new_id(8)
    folder = _references(project) / reference_id
    folder.mkdir(parents=True)
    try:
        imaging.save(folder / "photo.png", rgb)
        changes = [*(on.data["changes"] if on else []), change]
        # Counted for good, so that a number isn't used again after its reference was deleted.
        image = project.image(image_id)
        number = image["reference_count"] = image.get("reference_count", 0) + 1
        data = {"format": FORMAT, "reference_id": reference_id, "name": f"{MODE_NAMES[change['mode']]} {number}",
                "number": number, "status": "completed", "created_at": now_iso(), "source_image_id": image_id,
                "source_sha256": image["sha256"], "based_on": on.id if on else None, "changes": changes, "backend": backend,
                "size": [rgb.shape[1], rgb.shape[0]], "sha256": sha256_file(folder / "photo.png")}
        atomic_write_json(folder / "reference.json", data)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    project.save()
    return Reference(folder, data)


def used_by(project: Project, reference_id: str) -> list[Run]:
    return [r for r in project.runs.values() if (r.data.get("reference") or {}).get("reference_id") == reference_id]


def delete(project: Project, ref: Reference) -> None:
    """Remove a changed photo for good. Finished artwork made from it stays."""
    if any(r.status in ("queued", "running") for r in used_by(project, ref.id)):
        raise ProjectError("Artwork is being made from this photo right now. Wait until it's done, or cancel it.")
    _remove(project, ref.folder)
    image = project.image(ref.data["source_image_id"])
    if image.get("reference_id") == ref.id:         # the mode stays, so that the original isn't used without being asked for
        del image["reference_id"]
        project.save()


def delete_all(project: Project, image_id: str) -> None:
    """Remove everything about the faces of a photo: points, masks and changed photos. Artwork and the original stay."""
    for ref in references(project, image_id):
        delete(project, ref)
    for record in (project.folder / "masks" / image_id).glob("*.json"):
        if record.stem != "things" and read_json(record).get("kind", "").startswith("face-"):
            record.with_suffix(".png").unlink(missing_ok=True)
            record.unlink(missing_ok=True)
    image = project.image(image_id)
    for kind in [k for k in image.get("auto_masks", {}) if k.startswith("face-")]:
        del image["auto_masks"][kind]
    image.pop("face_mode", None)
    folder = project.folder / "faces" / image_id
    if folder.is_dir():
        _remove(project, folder)
    project.save()


def _remove(project: Project, folder: Path) -> None:
    trash = project.folder / ".deleting"
    trash.mkdir(exist_ok=True)
    try:                                        # one step, so nothing is ever half gone
        folder.rename(trash / f"{folder.name}_{new_id(4)}")
    except OSError as exc:
        raise ProjectError(f"It is in use by another program, so nothing was deleted ({exc}).") from exc
    shutil.rmtree(trash, ignore_errors=True)


# ---- made-up people that can be used again -------------------------------------------------


class Identity:
    def __init__(self, folder: Path, data: dict):
        self.folder, self.data = folder, data

    id = property(lambda self: self.data["identity_id"])
    name = property(lambda self: self.data["name"])
    portrait = property(lambda self: self.folder / "portrait.png")

    def record(self) -> dict:
        return {k: self.data[k] for k in ("identity_id", "name", "version")}


def identities(project: Project) -> list[Identity]:
    found = []
    for file in (project.folder / "identities").glob("*/profile.json"):
        try:
            one = Identity(file.parent, read_json(file))
            if one.portrait.is_file() and one.data["name"]:
                found.append(one)
        except (OSError, ValueError, KeyError):
            continue
    return sorted(found, key=lambda i: i.name.lower())


def identity(project: Project, identity_id: str) -> Identity:
    for one in identities(project):
        if one.id == identity_id:
            return one
    raise FaceError("This made-up person is no longer in the project.")


def keep_identity(project: Project, name: str, portrait: np.ndarray, **about) -> Identity:
    """Keep a made-up person. Only faces this app made up can become one; there is no way to bring in somebody's photo."""
    name = name.strip()
    if not name:
        raise FaceError("Give the person a name, such as Forest Muse 01.")
    if any(i.name.lower() == name.lower() for i in identities(project)):
        raise FaceError(f"There is already a made-up person called {name}.")
    folder = project.folder / "identities" / new_id(8)
    folder.mkdir(parents=True)
    imaging.save(folder / "portrait.png", portrait)
    data = {"format": FORMAT, "identity_id": folder.name, "name": name, "version": 1, "created_at": now_iso(),
            "project_id": project.data["project_id"], "portrait_sha256": sha256_file(folder / "portrait.png"), **about}
    atomic_write_json(folder / "profile.json", data)
    return Identity(folder, data)


def delete_identity(project: Project, one: Identity) -> None:
    _remove(project, one.folder)
