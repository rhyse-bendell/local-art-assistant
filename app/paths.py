"""Locations used by the app. FAERIE_ART_LAB_RUNTIME overrides the runtime folder (used by tests)."""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = REPO_ROOT / "workflows"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
MODEL_MANIFEST = REPO_ROOT / "config" / "model_manifest.json"


def runtime_dir() -> Path:
    return Path(os.environ.get("FAERIE_ART_LAB_RUNTIME") or REPO_ROOT / "runtime")


def logs_dir() -> Path:
    path = runtime_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_projects_root() -> Path:
    # Deliberately the literal profile folder, not the shell's "Documents", which
    # Windows often redirects into OneDrive (that would upload private photos).
    return Path.home() / "Documents" / "FaerieArtLab" / "Projects"


def cloud_sync_name(path: Path) -> str | None:
    """Name of the cloud-sync product whose folder contains `path`, if it looks like one."""
    for part in Path(path).parts:
        low = part.lower()
        for marker, name in (("onedrive", "OneDrive"), ("dropbox", "Dropbox"),
                             ("google drive", "Google Drive"), ("googledrive", "Google Drive"),
                             ("icloud", "iCloud Drive")):
            if low.startswith(marker):
                return name
    return None
