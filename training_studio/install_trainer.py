"""Used by scripts/Setup_Training_Studio.ps1, after it has downloaded the parts:

    python -m training_studio.install_trainer SOURCE.zip TRAINER_PYTHON

Unpacks the trainer, gives it word lists from the AI engine (so it never has to download any), tries it, and only
then marks it as installed.
"""

import json
import os
import shutil
import sys
import uuid
import zipfile
from pathlib import Path

from app import paths
from app.backends.comfy_runtime import find_installation
from app.core.metadata import atomic_write_json, read_json, sha256_file
from app.core.settings import Settings

from .sd_scripts import SdScripts, trainer_dir
from .trainer import TrainerError

TOKENIZERS = ("openai_clip-vit-large-patch14", "laion_CLIP-ViT-bigG-14-laion2B-39B-b160k")
WORD_LISTS = ("vocab.json", "merges.txt", "special_tokens_map.json")


def unpack(archive: Path, target: Path, sha256: str):
    if sha256_file(archive) != sha256:
        raise TrainerError(f"{archive} isn't the expected file.")
    working = target.with_name(f"{target.name}.{uuid.uuid4().hex[:6]}")
    with zipfile.ZipFile(archive) as source:
        source.extractall(working)
    inner = next(working.iterdir())         # GitHub puts everything in one folder
    if target.exists():
        shutil.rmtree(target)               # an earlier copy of the trainer, never anything of the user's
    os.replace(inner, target)
    working.rmdir()


def copy_word_lists(comfy_main: Path, target: Path):
    source = comfy_main.parent / "comfy" / "sd1_tokenizer"
    config = json.loads((source / "tokenizer_config.json").read_text("utf-8"))
    config = {k: v for k, v in config.items() if k not in ("name_or_path", "special_tokens_map_file")}
    config["model_max_length"] = 77         # ComfyUI cuts long prompts itself, so its own file has another number
    for name in TOKENIZERS:
        folder = target / name
        folder.mkdir(parents=True, exist_ok=True)
        for file in WORD_LISTS:
            shutil.copyfile(source / file, folder / file)
        atomic_write_json(folder / "tokenizer_config.json", config)


def main(archive: str, python: str) -> int:
    about, home = read_json(paths.MODEL_MANIFEST)["trainer"], trainer_dir()
    settings = Settings.load()
    try:
        engine = find_installation(settings.comfy_dir, settings.comfy_python)
        if engine is None:
            raise TrainerError("The AI engine isn't set up. Run scripts\\Setup_Art_Lab.bat first.")
        (home / "installed.json").unlink(missing_ok=True)
        unpack(Path(archive), home / "sd-scripts", about["sha256"])
        copy_word_lists(engine.main, home / "tokenizers")
        atomic_write_json(home / "installed.json", {
            "python": os.path.relpath(os.path.abspath(python), home), "scripts": "sd-scripts",
            "tokenizers": "tokenizers", "version": about["version"], "commit": about["commit"]})
        found = SdScripts().inspect_environment()
        print(found.message, found.gpu)
        if not found.installed:
            raise TrainerError("The trainer was put in place, but it doesn't start.")
        if not found.gpu and not settings.comfy_cpu:
            raise TrainerError("The trainer works, but its PyTorch can't use the graphics card. Update the NVIDIA "
                               "driver, then run this setup again.")
    except (TrainerError, OSError, KeyError, zipfile.BadZipFile) as exc:
        (home / "installed.json").unlink(missing_ok=True)
        print(f"Trainer setup stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
