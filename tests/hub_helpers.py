import hashlib
import json
import shutil
from pathlib import Path

from app import paths

LEGACY = paths.FIXTURES_DIR / "legacy_project"
DRIVER = Path(__file__).with_name("drive_art_studio.py")


def legacy_copy(target: Path, **manifest) -> Path:
    """A project made before the Hub existed. `manifest` changes entries of its project.json."""
    shutil.copytree(LEGACY, target)
    for name in ("logs", "exports"):   # Git doesn't keep empty folders
        (target / name).mkdir(exist_ok=True)
    if manifest:
        file = target / "project.json"
        file.write_text(json.dumps({**json.loads(file.read_text("utf-8")), **manifest}), "utf-8")
    return target


def snapshot(folder: Path, skip=("hub.json",)) -> dict:
    """Contents and times of every file, to prove that nothing was touched."""
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*")) if p.is_file() and p.name not in skip}
