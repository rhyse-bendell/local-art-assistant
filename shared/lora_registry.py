"""The project's LoRAs: what model family each is for, where it is, and which other projects may use it.

The family is read from the file itself, never from its name, so a wrong one is refused before any GPU work.
"""

import json
import logging
import re
import shutil
import sqlite3
import struct
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from app.core.metadata import ascii_slug, now_iso, read_json, sha256_file
from hub.project_registry import registry_file

from .catalog import Catalog, CatalogError

log = logging.getLogger(__name__)
SDXL, SD15, SD2, OTHER = "sdxl", "sd15", "sd2", "other"
FAMILY_NAMES = {SDXL: "SDXL", SD15: "Stable Diffusion 1.5", SD2: "Stable Diffusion 2", OTHER: "another kind of model"}
CONTEXT = {2048: SDXL, 768: SD15, 1024: SD2}     # size of the text input that the cross-attention layers expect
MAX_HEADER = 100_000_000


@dataclass(frozen=True)
class LoraFile:
    family: str
    rank: int | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Lora:
    model_id: str
    name: str
    family: str
    trigger_word: str
    sha256: str
    file: Path
    project: str = ""        # set if it's shared from another project

    @property
    def label(self) -> str:
        return f"{self.name} (from {self.project})" if self.project else self.name


def read_header(path: Path) -> dict:
    """The table of contents of a safetensors file. Nothing in it is executed."""
    try:
        with open(path, "rb") as file:
            size = struct.unpack("<Q", file.read(8))[0]
            if not 2 <= size <= MAX_HEADER:
                raise ValueError("bad header size")
            header = json.loads(file.read(size))
            end = max((v["data_offsets"][1] for k, v in header.items() if k != "__metadata__"), default=0)
            if end + 8 + size != file.seek(0, 2):
                raise ValueError("the file isn't complete")
        return header
    except (ValueError, KeyError, TypeError, AttributeError, struct.error) as exc:
        raise CatalogError(f"{Path(path).name} isn't a complete safetensors file ({exc}).") from exc


def inspect_lora(path: Path) -> LoraFile:
    header = read_header(path)
    metadata = header.pop("__metadata__", None) or {}
    down = {k: v["shape"] for k, v in header.items()
            if re.search(r"(lora_down|lora_A|lora\.down)(\.\w+)?\.weight$", k) and len(v.get("shape", ())) >= 2}
    if not down:
        raise CatalogError(f"{Path(path).name} isn't a LoRA. It may be a full model or another kind of add-on.")
    rank = next(iter(down.values()))[0]
    for name, shape in down.items():
        if re.search(r"attn2[._](processor[._])?to_[kv]", name) and shape[1] in CONTEXT:
            return LoraFile(CONTEXT[shape[1]], rank, metadata)
    if any(k.startswith("lora_te2_") for k in down) or str(metadata.get("ss_base_model_version", "")).startswith("sdxl"):
        return LoraFile(SDXL, rank, metadata)
    return LoraFile(OTHER, rank, metadata)


def checkpoint_family(path: Path) -> str:
    names = read_header(path).keys()
    for start, family in (("conditioner.embedders.1.", SDXL), ("cond_stage_model.transformer.", SD15),
                          ("cond_stage_model.model.", SD2)):
        if any(n.startswith(start) for n in names):
            return family
    return OTHER


# ---- one project's LoRAs ---------------------------------------------------------------

def register(catalog: Catalog, source: Path, name: str, trigger: str = "", training_run: str = "",
             metadata: dict | None = None) -> str:
    """Copy a LoRA into <project>/models/loras and list it. The source file is left as it is."""
    name = " ".join(name.split())
    if not name:
        raise CatalogError("Please give the LoRA a name.")
    if catalog.rows("SELECT 1 FROM models WHERE name = ?", (name,)):
        raise CatalogError("This project already has a LoRA with that name.")
    found, digest = inspect_lora(source), sha256_file(source)
    same = catalog.rows("SELECT name FROM models WHERE sha256 = ?", (digest,))
    if same:
        raise CatalogError(f"That LoRA is already in this project's Model Library as “{same[0]['name']}”.")
    model_id = str(uuid.uuid4())
    target = catalog.folder / "models" / "loras" / f"{ascii_slug(name)}_{model_id[:8]}.safetensors"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        shutil.copyfile(source, part)
        if sha256_file(part) != digest:
            raise CatalogError("The copy of the LoRA didn't match the original. Try again.")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    catalog.db.execute(
        "INSERT INTO models (model_id, project_id, name, family, path, sha256, bytes, trigger_word, training_run, "
        "created_at, metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (model_id, catalog.project_id, name, found.family, target.relative_to(catalog.folder).as_posix(), digest,
         target.stat().st_size, trigger, training_run or None, now_iso(),
         json.dumps({"rank": found.rank, **(metadata or {})})))
    return model_id


def models(catalog: Catalog) -> list[dict]:
    return catalog.rows("SELECT * FROM models ORDER BY created_at DESC, name")


def share(catalog: Catalog, model_id: str, on: bool):
    """Shared means: other projects on this PC may use it. Nothing is copied or sent."""
    catalog.db.execute("UPDATE models SET visibility = ? WHERE model_id = ?", ("shared" if on else "project", model_id))


def remove(catalog: Catalog, model_id: str, delete_file: bool) -> Path:
    """Take it out of the library. Its file stays unless `delete_file`; only a file inside models/loras can go."""
    row = catalog.rows("SELECT * FROM models WHERE model_id = ?", (model_id,))[0]
    file = (catalog.folder / row["path"]).resolve()
    catalog.db.execute("DELETE FROM models WHERE model_id = ?", (model_id,))
    if delete_file and file.parent == (catalog.folder / "models" / "loras").resolve():
        file.unlink(missing_ok=True)
    return file


# ---- for Art Studio --------------------------------------------------------------------

def available(folder: Path) -> list[Lora]:
    """This project's LoRAs, then those that other projects on this PC share. Only reads."""
    folder = Path(folder)
    found = _read(folder, "")
    known = {lora.sha256 for lora in found}
    try:
        projects = read_json(registry_file())["projects"]
        others = [(Path(p["folder"]), p["name"]) for p in projects]
    except (OSError, ValueError, KeyError, TypeError):
        others = []
    for other, name in others:
        if other != folder:
            for lora in _read(other, name):
                if lora.sha256 not in known:
                    known.add(lora.sha256)
                    found.append(lora)
    return found


def _read(folder: Path, shared_from: str) -> list[Lora]:
    file = folder / "library" / "assets.sqlite"
    if not file.is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True, timeout=5)) as db:
            rows = db.execute("SELECT model_id, name, family, trigger_word, sha256, path FROM models"
                              + (" WHERE visibility = 'shared'" if shared_from else "") + " ORDER BY name").fetchall()
    except sqlite3.Error as exc:
        log.warning("Could not read the LoRAs of %s: %s", folder, exc)
        return []
    return [Lora(*row[:5], folder / row[5], shared_from) for row in rows]


def find(folder: Path, model_id: str, name: str, family: str = SDXL) -> Lora:
    """The LoRA, after checking that its file is there, unchanged and made for this model family."""
    lora = next((x for x in available(folder) if x.model_id == model_id), None)
    if lora is None:
        raise CatalogError(f"The LoRA “{name}” isn't in the Model Library any more. Choose another one, or None.")
    if not lora.file.is_file():
        raise CatalogError(f"The file of the LoRA “{name}” can't be found: {lora.file}")
    actual = inspect_lora(lora.file).family
    if actual != family:
        raise CatalogError(f"The LoRA “{name}” was made for {FAMILY_NAMES[actual]}, but the AI model in use is "
                           f"{FAMILY_NAMES[family]}. Choose another LoRA, or None.")
    if sha256_file(lora.file) != lora.sha256:
        raise CatalogError(f"The file of the LoRA “{name}” was changed since it was added. Add it again.")
    return lora
