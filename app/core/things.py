"""The things found in a photo, and which of them matter. Kept with the photo's masks:

  masks/<photo>/things.json       what was found, by whom, and what is picked
  masks/<photo>/things/<id>.png   the exact shape of each part, so picking needs no AI

The picked parts together become an ordinary mask of the kind PICKED (see masks.py).
"""

import io
import logging

import cv2
import numpy as np
from PIL import Image

from ..backends.vision import Part, Vision, clean_name
from ..pipelines.drawing import disc, drop_specks
from ..pipelines.stencil import PICKED
from ..pipelines.subject import SubjectError
from . import imaging, masks
from .metadata import atomic_write_bytes, atomic_write_json, new_id, now_iso, read_json
from .projects import Project

log = logging.getLogger(__name__)
SAME = 0.85          # two shapes that overlap this much are the same thing under two names
SMALLEST = 0.0002    # of the picture


class Things:
    """What was found in one photo. Changes are written with save()."""

    def __init__(self, project: Project, image_id: str):
        self.project, self.image_id = project, image_id
        self.folder = project.folder / "masks" / image_id / "things"
        self.description, self.found, self.models = "", [], {}
        self.looked = False                 # the AI has listed what is in the photo
        self._shapes: dict[str, np.ndarray] = {}
        try:
            data = read_json(self.folder.with_suffix(".json"))
            if data["source_sha256"] == project.image(image_id)["sha256"]:
                self.description, self.looked, self.models = data["description"], data["looked"], data["models"]
                self.found = [t for t in data["things"] if all(self._file(p["id"]).is_file() for p in t["parts"])]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _file(self, part_id: str):
        return self.folder / f"{part_id}.png"

    def save(self) -> None:
        atomic_write_json(self.folder.with_suffix(".json"), {
            "source_sha256": self.project.image(self.image_id)["sha256"], "description": self.description,
            "looked": self.looked, "models": self.models, "changed_at": now_iso(), "things": self.found})
        used = {p["id"] for p in self.parts()}
        for file in self.folder.glob("*.png"):
            if file.stem not in used:
                file.unlink(missing_ok=True)

    def parts(self) -> list[dict]:
        return [p for t in self.found for p in t["parts"]]

    def shape(self, part_id: str) -> np.ndarray:
        if part_id not in self._shapes:
            with Image.open(io.BytesIO(self._file(part_id).read_bytes())) as picture:
                self._shapes[part_id] = np.asarray(picture.convert("L"))
        return self._shapes[part_id]

    def at(self, x: int, y: int) -> dict | None:
        """The part at a point of the photo; the smallest if several lie there, so a staff wins from the person behind it."""
        here = [p for p in self.parts() if self.shape(p["id"])[y, x] > 127]
        return min(here, key=lambda p: p["area"], default=None)

    def add(self, name: str, parts: list[Part], picked: bool, source: str) -> list[dict]:
        """Record what was found under a name. Returns its parts; one that is there already isn't added twice."""
        new, all_parts = [], []
        for part in parts:
            part.mask = _clean(part.mask)
            if (part.mask > 127).mean() < SMALLEST:
                continue
            twin = next((p for p in self.parts() + new if _overlap(self.shape(p["id"]), part.mask) > SAME), None)
            if twin:
                twin["picked"] = twin["picked"] or picked
                all_parts.append(twin)
                continue
            record = {"id": new_id(8), "score": part.score, "picked": picked, "area": round(float((part.mask > 127).mean()), 5)}
            atomic_write_bytes(self._file(record["id"]), imaging.encode(part.mask))
            self._shapes[record["id"]] = part.mask
            new.append(record)
            all_parts.append(record)
        if new:
            known = next((t for t in self.found if t["name"].lower() == name.lower()), None)
            if known:
                known["parts"] += new
            else:
                self.found.append({"name": name, "from": source, "parts": new})
        return all_parts

    def clear(self) -> None:
        """Forget everything. The files stay until save(), so that nothing is lost if this is called off."""
        self.description, self.found, self.models, self.looked = "", [], {}, False
        self._shapes.clear()

    # ---- with the AI -----------------------------------------------------------------

    def look(self, vision: Vision, rgb: np.ndarray, tell=lambda text: None) -> None:
        """List what is in the photo and cut each thing out. The subject's things start out picked."""
        tell("Looking at the photo…")
        seen = vision.look(rgb)
        tell(f"Cutting out {len(seen.things)} things…")
        cut = vision.cut_out(rgb, [name for name, _ in seen.things], around=tuple(n for n, main in seen.things if not main))
        self.clear()
        self.description, self.looked = seen.description, True
        self.models = {"look": seen.model, "cut": vision.models["cut"]}
        for (name, main), parts in zip(seen.things, cut, strict=True):
            self.add(name, parts, main, "look")
        self._pick_what_is_worn()
        log.info("Looked at photo %s: %s things listed, %s found", self.image_id, len(seen.things), len(self.found))

    def _pick_what_is_worn(self) -> None:
        """Things that lie mostly within a picked one, such as a backpack or a cup in the hand, belong to it. Left out, they
        would leave holes in the person."""
        picked = [self.shape(p["id"]) for p in self.parts() if p["picked"]]
        for part in self.parts():
            if not part["picked"]:
                part["picked"] = any(_belongs(self.shape(part["id"]), whole) for whole in picked)

    def ask(self, vision: Vision, rgb: np.ndarray, words: str) -> list[str]:
        """Find what the user typed, with commas between things. Returns the names that weren't found."""
        names = [n for n in dict.fromkeys(clean_name(w) for w in words.split(",")) if n]
        if not names:
            raise SubjectError("Type what to look for, such as: dog, red umbrella.")
        self.models["cut"] = vision.models["cut"]
        return [name for name, parts in zip(names, vision.cut_out(rgb, names), strict=True)
                if not self.add(name, parts, True, "words")]

    def point(self, vision: Vision, rgb: np.ndarray, x: int, y: int) -> bool:
        """Cut out whatever is at a point of the photo."""
        self.models["cut"] = vision.models["cut"]
        number = sum(t["from"] == "click" for t in self.found) + 1
        return bool(self.add(f"clicked thing {number}", vision.cut_out(rgb, point=(x, y))[0], True, "click"))

    # ---- the result ------------------------------------------------------------------

    def picked_names(self) -> list[str]:
        return [t["name"] for t in self.found if any(p["picked"] for p in t["parts"])]

    def mask(self) -> np.ndarray | None:
        """All picked parts as one mask, without the hairline gaps between neighbours."""
        shapes = [self.shape(p["id"]) for p in self.parts() if p["picked"]]
        if not shapes:
            return None
        together = np.maximum.reduce(shapes)
        pad = max(3, round(max(together.shape) * 0.004)) | 1
        closed = cv2.morphologyEx(cv2.copyMakeBorder(together, pad, pad, pad, pad, cv2.BORDER_REPLICATE), cv2.MORPH_CLOSE, disc(pad))
        return closed[pad:-pad, pad:-pad]

    def use(self) -> dict:
        """Make the picked things the photo's mask. Returns the mask's record."""
        mask = self.mask()
        if mask is None:
            raise SubjectError("Nothing is picked. Tick at least one thing.")
        self.save()
        return masks.save(self.project, self.image_id, mask, PICKED, things=self.picked_names(), model=self.models.get("cut"),
                          looked_with=self.models.get("look"))


def _clean(mask: np.ndarray) -> np.ndarray:
    """Without the specks and pinholes that SAM leaves along busy edges."""
    least = mask.size * 0.0001
    solid = np.where(cv2.medianBlur(mask, 3) > 127, 255, 0).astype(np.uint8)
    return 255 - drop_specks(255 - drop_specks(solid, least), least)


def _belongs(shape: np.ndarray, whole: np.ndarray) -> bool:
    points = cv2.findNonZero(whole)
    around = cv2.fillConvexPoly(np.zeros_like(whole), cv2.convexHull(points), 255)
    if (shape[around > 0] > 127).sum() < 0.6 * (shape > 127).sum():
        return False
    outline = cv2.morphologyEx(shape, cv2.MORPH_GRADIENT, disc(3)) > 0
    touching = outline & (cv2.dilate(whole, disc(max(5, max(shape.shape) / 150))) > 0)
    return bool(touching.sum() > 0.25 * outline.sum())


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a > 127, b > 127
    return float((a & b).sum() / max(1, (a | b).sum()))


def photo(project: Project, image_id: str) -> np.ndarray:
    """The photo at the size things and masks are kept in."""
    return imaging.load_rgb(project.source_path(image_id), masks.SIDE)


def identify(project: Project, image_id: str, runtime, tell=lambda text: None, canceled=lambda: False) -> None:
    """Let the AI decide what matters in a photo nobody picked anything in yet, and make that its mask."""
    things = Things(project, image_id)
    if not any(p["picked"] for p in things.parts()):
        with Vision(runtime, canceled) as vision:
            things.look(vision, photo(project, image_id), tell)
        things.save()
    if things.mask() is None:
        raise SubjectError("The AI found no clear subject in this photo. Open Pick What Matters and point at it.")
    things.use()
    if things.description and not project.image(image_id).get("description"):
        project.image(image_id)["description"] = things.description       # helps the AI keep what is there
