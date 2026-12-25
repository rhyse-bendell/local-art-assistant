"""A copy of every finished picture in one flat folder per photo, easy to click through, with the settings that made it.

The settings are inside each PNG and in a small file beside it. They can be loaded again for any photo. They don't say which
photo a picture was made from, what is in it, or whose face was changed. The originals in `runs` stay the authority.
"""

import copy
import json
import logging
from datetime import datetime
from pathlib import Path

from PIL import Image, PngImagePlugin

from .. import __version__, styles
from .jobs import check_parameters
from .metadata import ascii_slug, atomic_write_bytes, atomic_write_json
from .projects import COMPLETED, CUTTING, PICTURES, RECIPES, Project, Run

log = logging.getLogger(__name__)
KEY = "faerie_art_lab"
LARGEST = 2_000_000             # bytes of settings that are read from a file somebody chose


class RecipeError(ValueError):
    pass


def folder_of(project: Project, image_id: str) -> Path:
    name = Path(project.image(image_id)["original_name"]).stem
    return project.folder / PICTURES / f"{ascii_slug(name, 40)}_{image_id}"


def new_batch(project: Project, image_id: str, style: str) -> str:
    """Make the folder for a batch of variations, and return its name."""
    base = f"variations_{datetime.now():%Y-%m-%d_%H%M%S}_{style}"
    name, number = base, 2
    while (folder_of(project, image_id) / name).exists():
        name, number = f"{base}_{number}", number + 1
    (folder_of(project, image_id) / name).mkdir(parents=True)
    return name


def recipe(run: Run) -> dict:
    """The settings that make this style again."""
    data = run.data
    parameters = copy.deepcopy(data["parameters"])
    ai = parameters.get("ai")
    if ai:
        ai["seed"] = data.get("seed", ai["seed"])
        if ai.get("lora"):
            ai["lora"] = {k: ai["lora"][k] for k in ("model_id", "name", "strength")}
    return {"faerie_art_lab_settings": 1, "app_version": __version__, "style": data["style"], "method": data["method"],
            "label": (data.get("variation") or {}).get("label", ""), "guidance": data["user_guidance"], "parameters": parameters}


def keep(project: Project, run: Run) -> Path | None:
    """Put a finished result's picture in the folder, unless it is there already."""
    if run.status != COMPLETED or not (source := run.primary_output()):
        return None
    if run.data.get("picture") and (there := project.folder / run.data["picture"]).is_file():
        return there
    folder, batch = folder_of(project, run.data["source_image_id"]), run.data.get("variation")
    method = "ai" if run.data["method"] == styles.AI else "classical"
    if batch:
        folder = folder / batch["folder"]
        name = f"{batch['number']:02}_{method}_{ascii_slug(batch['label'], 40)}"
    else:
        name = f"{run.data['style']}_{method}_{run.version:03}"
    target, number = folder / f"{name}.png", 2
    while target.exists():
        target, number = folder / f"{name}_{number}.png", number + 1
    settings = recipe(run)
    info = PngImagePlugin.PngInfo()
    info.add_itxt(KEY, json.dumps(settings))
    folder.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as picture:
        picture.load()
        partial = target.with_suffix(".part")
        picture.save(partial, "PNG", pnginfo=info, **({"dpi": picture.info["dpi"]} if "dpi" in picture.info else {}))
        partial.replace(target)
    (folder / RECIPES).mkdir(exist_ok=True)
    atomic_write_json(folder / RECIPES / f"{target.stem}.json", settings, durable=False)
    if (vector := source.with_suffix(".svg")).is_file():
        (folder / CUTTING).mkdir(exist_ok=True)
        atomic_write_bytes(folder / CUTTING / f"{target.stem}.svg", vector.read_bytes(), durable=False)
    run.update(picture=target.relative_to(project.folder).as_posix(), durable=False)
    return target


def keep_all(project: Project, image_id: str) -> None:
    """Also bring in results from before this folder existed. A picture the user deleted there stays away."""
    for run in reversed(project.runs_for(image_id, completed_only=True)):
        if not run.data.get("picture"):
            try:
                keep(project, run)
            except OSError as exc:
                log.warning("The picture of %s couldn't be copied: %s", run.id, exc)


def load(path: Path) -> dict:
    """The settings in a picture or settings file. Everything is checked, because the file may come from anywhere."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".json":
            if path.stat().st_size > LARGEST:
                raise RecipeError("This file is too large to be a settings file.")
            text = path.read_text(encoding="utf-8")
        else:
            with Image.open(path) as picture:
                text = getattr(picture, "text", {}).get(KEY) or picture.info.get(KEY)
            if not text:
                raise RecipeError("There are no Faerie Art Lab settings in this picture. Use one from the pictures folder. "
                                  "Pictures that were edited or sent through a chat app usually lose them.")
        found = json.loads(text)
        if found["faerie_art_lab_settings"] != 1:
            raise RecipeError("These settings were made by a newer version of the app.")
        style, method = found["style"], found["method"]
        if (style, method) not in styles.RESULT_LABELS:
            raise RecipeError("The style in this file is unknown.")
        check_parameters(style, method, dict(found["parameters"]))
        ai = found["parameters"].get("ai") or {}
        if (method == styles.AI) != bool(ai) or not isinstance(ai.get("seed"), int | None):
            raise RecipeError("The AI settings in this file are incomplete.")
        if ai.get("lora") and not all(isinstance(ai["lora"].get(k), str) for k in ("model_id", "name")):
            raise RecipeError("The LoRA in this file is incomplete.")
        return {"style": style, "method": method, "parameters": found["parameters"], "user_guidance": str(found["guidance"])[:5000]}
    except RecipeError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RecipeError(f"No usable settings were found in this file ({exc}).") from exc
