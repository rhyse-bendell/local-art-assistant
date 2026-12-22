"""python -m training_studio.selftest: a very short but real training run, then a picture made with its LoRA.

It proves that the parts work together on this PC. A few steps can't teach the LoRA anything, so the pictures say
nothing about quality. Everything stays in runtime/trainer/selftest and is replaced by the next test.
"""

import argparse
import shutil
import sys
import time
from pathlib import Path

from PIL import Image

from app import paths, styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core.gpu_lock import training_lock
from app.core.jobs import Job, default_parameters, execute
from app.core.metadata import atomic_write_json
from app.core.projects import Project
from app.core.settings import Settings
from shared import analysis, lora_registry
from shared.catalog import HOLDOUT, TRAIN, Catalog

from . import datasets, runs
from .sd_scripts import SdScripts, trainer_dir
from .trainer import ENDED, FINISHED, TrainerError, TrainingSettings


def make_dataset(folder: Path) -> tuple[Project, Path]:
    """Five crops of the test pictures that come with the app. None of the user's photos are used."""
    photos = folder / "photos"
    photos.mkdir(parents=True)
    for index in range(5):
        with Image.open(paths.FIXTURES_DIR / ("cat.png" if index % 2 else "coffee.png")) as image:
            step = image.width // 20 * index
            image.convert("RGB").crop((step, 0, image.width - step, image.height)).save(photos / f"{index}.png")
    project = Project.create("Trainer test", folder)
    catalog = Catalog(project.folder)
    try:
        catalog.add_references([photos])
        analysis.refresh(catalog)
        dataset = datasets.create(catalog, "Trainer test", "fal_test")
        ids = [a["asset_id"] for a in catalog.assets(newest_first=False)]
        for asset_id in ids:
            catalog.set_text(asset_id, caption="test picture", caption_reviewed=1)
        datasets.set_state(catalog, dataset, ids[:4], TRAIN)
        datasets.set_state(catalog, dataset, ids[4:], HOLDOUT)
        datasets.make_version(catalog, dataset)
        return project, datasets.folder_of(catalog, datasets.get(catalog, dataset)) / "v001"
    finally:
        catalog.close()


def train(project: Project, dataset: Path, steps: int, resolution: int, settings: Settings):
    adapter = SdScripts()
    environment = adapter.inspect_environment()
    print(environment.message, environment.gpu, flush=True)
    if not environment.installed or not (environment.gpu or settings.comfy_cpu):
        raise TrainerError(environment.message)
    catalog = Catalog(project.folder)
    lock = training_lock()
    try:
        if not lock.tryLock(0):
            raise TrainerError("Faerie Art Lab is training a LoRA right now. Try again when it's done.")
        prompts = ["fal_test, test picture"]
        run = runs.create(catalog, adapter, environment, "Trainer test", dataset, runs.base_model(settings),
                          TrainingSettings(steps, 2, resolution, 4, prompts=prompts))
        adapter.start(run)
        shown = ""
        while (now := adapter.progress()).state not in ENDED:
            text = f"{now.state}, step {now.step} of {now.steps}"
            if text != shown:
                print(text, flush=True)
                shown = text
            time.sleep(1)
        runs.update(run, status=now.state, problem=now.message)
        print(f"Training {now.state}. {now.message}", flush=True)
        if now.state != FINISHED:
            raise TrainerError(now.message or f"Training {now.state}.")
        found = adapter.list_checkpoints(run)
        if len(found) != 2 or not all(c.samples for c in found) or not adapter.first_samples(run):
            raise TrainerError("The trainer finished, but some of its results are missing.")
        model_id = lora_registry.register(catalog, found[-1].file, "Trainer test", "fal_test")
        lora = lora_registry.find(project.folder, model_id, "Trainer test")
        print(f"The LoRA was saved and is for {lora_registry.FAMILY_NAMES[lora.family]}: {lora.file.stat().st_size / 1e6:.0f} MB",
              flush=True)
        return lora
    finally:
        lock.unlock()
        catalog.close()


def draw(project: Project, lora, settings: Settings, steps: int, side: int):
    """The same work Art Studio does, with and without the LoRA."""
    runtime = ComfyRuntime(settings)
    try:
        status = runtime.start()
        if not status.ready:
            raise TrainerError(f"The AI engine isn't ready: {status.message}")
        image_id = project.import_paths([paths.FIXTURES_DIR / "cat.png"]).added[0]
        pictures = []
        for chosen in (None, {"model_id": lora.model_id, "name": lora.name, "strength": 1.0}):
            parameters = default_parameters(styles.OIL, styles.AI)
            parameters["ai"].update(steps=steps, max_side=side, seed=7, lora=chosen)
            run = project.create_run(image_id, styles.OIL, styles.AI, parameters, "")
            execute(Job(project, run), runtime)
            with Image.open(run.path("outputs/ai_raw.png")) as image:
                pictures.append(image.tobytes())
            print(f"Made a picture {'with' if chosen else 'without'} the LoRA", flush=True)
        if pictures[0] == pictures[1]:
            raise TrainerError("The LoRA made no difference to the picture, so it wasn't really used.")
    finally:
        runtime.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--steps", type=int, default=6)
    parser.add_argument("--resolution", type=int, default=512)
    parser.add_argument("--drawing-steps", type=int, default=8)
    parser.add_argument("--skip-art-studio", action="store_true")
    args = parser.parse_args()
    settings, folder = Settings.load(), trainer_dir() / "selftest"
    shutil.rmtree(folder, ignore_errors=True)
    result = {"passed": False}
    try:
        project, dataset = make_dataset(folder)
        lora = train(project, dataset, args.steps, args.resolution, settings)
        if not args.skip_art_studio:
            draw(project, lora, settings, args.drawing_steps, 768)
        result["passed"] = True
        print("PASSED: the trainer, the Model Library and Art Studio work together on this PC.")
    except Exception as exc:      # a test reports everything
        result["problem"] = f"{type(exc).__name__}: {exc}"
        print(f"FAILED: {exc}")
    atomic_write_json(trainer_dir() / "selftest_result.json", result)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
