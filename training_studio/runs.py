"""Training runs: one folder each in <project>/training/runs, with everything needed to know how it was made."""

import shutil
import uuid
from pathlib import Path

from app.backends.comfy_client import ComfyError
from app.backends.comfy_runtime import ComfyRuntime
from app.core.jobs import checkpoint_file
from app.core.metadata import ascii_slug, atomic_write_json, cached_sha256, now_iso, read_json, sha256_file, utc_stamp
from app.core.settings import Settings
from shared.catalog import Catalog
from shared.lora_registry import FAMILY_NAMES, SDXL, checkpoint_family

from . import datasets
from .trainer import Environment, TrainerAdapter, TrainerError, TrainingSettings

RECORD = "run.json"


def runs_dir(folder: Path) -> Path:
    return Path(folder) / "training" / "runs"


def all_runs(folder: Path) -> list[dict]:
    """Newest first. Each has its folder under 'folder'."""
    found = []
    for record in runs_dir(folder).glob(f"*/{RECORD}"):
        try:
            found.append({**read_json(record), "folder": record.parent})
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda r: r["created_at"], reverse=True)


def update(run_folder: Path, **changes) -> dict:
    data = read_json(run_folder / RECORD) | changes
    atomic_write_json(run_folder / RECORD, data)
    return data


def base_model(settings: Settings) -> Path:
    """The SDXL model Art Studio already uses, so the LoRA fits it and nothing more is downloaded."""
    file = checkpoint_file(ComfyRuntime(settings), settings.checkpoint)
    if file is None:
        raise TrainerError("Training starts from the same SDXL model that Art Studio's AI uses, and that isn't installed "
                           "yet. Close Faerie Art Lab and double-click scripts\\Setup_Art_Lab.bat to add the AI engine.")
    family = checkpoint_family(file)
    if family != SDXL:
        raise TrainerError(f"{file.name} is a model for {FAMILY_NAMES[family]}. Only SDXL can be trained here. "
                           "Choose an SDXL model in Art Studio's Settings.")
    return file


def suggested_steps(photos: int) -> int:
    return min(3000, max(800, photos * 100))


def suggested_prompts(manifest: dict) -> list[str]:
    """What to draw at every checkpoint. The captions of unseen photos come first: they can be compared."""
    held = [p["caption"] for p in manifest["photos"] if p["state"] == "holdout"]
    trigger = manifest["trigger_word"] or "a portrait"
    return list(dict.fromkeys([*held[:2], f"{trigger}, impressionist oil painting, garden, daylight"]))


def create(catalog: Catalog, adapter: TrainerAdapter, environment: Environment, name: str, dataset: Path,
           checkpoint: Path, settings: TrainingSettings) -> Path:
    name = " ".join(name.split())
    if not name:
        raise TrainerError("Please give the LoRA a name.")
    manifest = adapter.validate_dataset(dataset)
    train = [p for p in manifest["photos"] if p["state"] == "train"]
    root = runs_dir(catalog.folder)
    root.mkdir(parents=True, exist_ok=True)
    needed = 1 + (settings.versions + 2) * settings.rank * 0.006      # GB, from the size of real SDXL LoRAs
    free = shutil.disk_usage(root).free / 1e9
    if free < needed:
        raise TrainerError(f"This needs about {needed:.0f} GB of free disk space, and there's {free:.1f} GB.")
    folder = root / f"{ascii_slug(name)}_{utc_stamp()}_{uuid.uuid4().hex[:6]}"
    folder.mkdir()
    atomic_write_json(folder / RECORD, {
        "schema_version": 1, "training_run_id": str(uuid.uuid4()), "project_id": catalog.project_id, "name": name,
        "status": "ready", "created_at": now_iso(), "ended_at": None, "problem": "",
        "trainer": environment.version, "graphics_card": environment.gpu,
        "dataset": {"id": manifest["dataset_id"], "name": manifest["name"], "version": manifest["version"],
                    "folder": dataset.relative_to(catalog.folder).as_posix(),
                    "manifest_sha256": sha256_file(dataset / "manifest.json"), "photos": len(train)},
        "trigger_word": manifest["trigger_word"],
        "base_model": {"file": checkpoint.name, "family": SDXL, "sha256": cached_sha256(checkpoint)},
        "settings": vars(settings)})
    adapter.build_config(folder, dataset, checkpoint, settings, environment)
    return folder


def comfy_in_the_way(settings: Settings) -> tuple[ComfyRuntime | None, bool]:
    """(the running ComfyUI or None, whether it's making something right now). `.owned` tells whose it is."""
    runtime = ComfyRuntime(settings)
    status = runtime.status()
    if status.state in ("stopped", "not_configured") or (status.state == "problem" and not status.version):
        return None, False
    client = runtime.client()
    try:
        return runtime, client.busy()
    except ComfyError:
        return runtime, False
    finally:
        client.close()


def holdout_picture(folder: Path, run: dict, prompt: str) -> Path | None:
    """The unseen photo that a prompt describes, to put next to what was drawn."""
    dataset = Path(folder) / run["dataset"]["folder"]
    try:
        photos = datasets.read_json(dataset / "manifest.json")["photos"]
    except (OSError, ValueError):
        return None
    return next((dataset / p["file"] for p in photos if p["state"] == "holdout" and p["caption"] == prompt), None)
