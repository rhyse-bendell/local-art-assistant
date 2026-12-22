"""Look at a project folder without changing anything in it.

Project.open is deliberately not used: it marks unfinished runs as interrupted, which only
the workspace that has the project open may do.
"""

import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from app.core.metadata import read_json
from app.core.projects import COMPLETED, QUEUED, RUNNING, SCHEMA_VERSION

OK, MISSING, DAMAGED = "ok", "missing", "damaged"


class HubError(Exception):
    """A problem with a message fit for the user."""


@dataclass(frozen=True)
class Summary:
    state: str
    problem: str = ""
    name: str = ""
    photos: int = 0
    photos_missing: int = 0
    completed: int = 0
    unfinished: int = 0       # queued or running when last saved
    unreadable: int = 0
    datasets: int = 0
    loras: int = 0

    @property
    def studio_line(self) -> str:
        return f"Datasets: {self.datasets}     LoRAs: {self.loras}"


def read_manifest(folder: Path) -> dict:
    """The contents of project.json, checked just enough to know the editor can open it."""
    manifest = Path(folder) / "project.json"
    if not manifest.is_file():
        raise HubError(f"{folder} isn't a Faerie Art Lab project (no project.json).")
    try:
        data = read_json(manifest)
        newer = data["schema_version"] > SCHEMA_VERSION
        if not (isinstance(data["images"], list) and data["project_id"] and isinstance(data["display_name"], str)):
            raise ValueError("a required entry is missing")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise HubError(f"The project file is damaged and can't be read: {manifest} ({exc})") from exc
    if newer:
        raise HubError("This project was made by a newer version of Faerie Art Lab.")
    return data


def summarize(folder: Path) -> Summary:
    folder = Path(folder)
    if not (folder / "project.json").is_file():
        return Summary(MISSING, f"The project folder can't be found: {folder}")
    try:
        data = read_manifest(folder)
    except HubError as exc:
        return Summary(DAMAGED, str(exc))
    missing = sum(not (isinstance(image, dict) and (folder / str(image.get("relative_path", "?"))).is_file())
                  for image in data["images"])
    statuses = Counter()
    for record in (folder / "runs").glob("*/run.json"):
        try:
            statuses[read_json(record)["status"]] += 1
        except (ValueError, KeyError, TypeError, OSError):
            statuses["unreadable"] += 1
    return Summary(OK, "", data["display_name"], len(data["images"]), missing, statuses[COMPLETED],
                   statuses[QUEUED] + statuses[RUNNING], statuses["unreadable"], *_catalog_counts(folder))


def _catalog_counts(folder: Path) -> tuple[int, int]:
    file = folder / "library" / "assets.sqlite"
    if not file.is_file():
        return 0, 0
    try:
        with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True, timeout=1)) as db:
            return (db.execute("SELECT COUNT(*) FROM datasets").fetchone()[0],
                    db.execute("SELECT COUNT(*) FROM models").fetchone()[0])
    except sqlite3.Error:
        return 0, 0    # the workspaces explain what's wrong with it
