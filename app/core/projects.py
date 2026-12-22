"""Projects on disk: immutable source copies, run records and their artifacts.

run.json is the authority for a run; project.json lists images and run paths.
"""

import logging
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import imaging
from .metadata import (ascii_slug, atomic_write_json, new_id, now_iso, read_json,
                       sha256_file, utc_stamp)

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MAX_IMAGES = 100
QUEUED, RUNNING, COMPLETED = "queued", "running", "completed"
FAILED, CANCELED, INTERRUPTED = "failed", "canceled", "interrupted"


class ProjectError(Exception):
    pass


@dataclass
class ImportReport:
    added: list[str] = field(default_factory=list)          # image ids
    rejected: list[tuple[str, str]] = field(default_factory=list)  # file name, reason
    ignored: int = 0                                        # non-image files in folders


class Run:
    """One immutable image x method x style run folder."""

    def __init__(self, folder: Path, data: dict):
        self.folder = folder
        self.data = data
        self._lock = threading.Lock()

    @property
    def id(self) -> str:
        return self.data["run_id"]

    @property
    def status(self) -> str:
        return self.data["status"]

    def update(self, durable: bool = True, **changes) -> None:
        with self._lock:
            self.data.update(changes)
            atomic_write_json(self.folder / "run.json", self.data, durable)

    def path(self, relative: str) -> Path:
        return self.folder / relative

    def log(self, message: str) -> None:
        path = self.folder / "logs" / "process.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{now_iso()}  {message}\n")

    def files(self) -> list[Path]:
        """Every viewable file of the run, final outputs first."""
        found = []
        for sub in ("outputs", "intermediates", "inputs"):
            folder = self.folder / sub
            if folder.is_dir():
                found += sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))
        return found

    def primary_output(self) -> Path | None:
        """The image that best represents the result."""
        name = self.data.get("primary_artifact")
        if name and self.path(name).is_file():
            return self.path(name)
        return None


class Project:
    def __init__(self, folder: Path, data: dict):
        self.folder = Path(folder)
        self.data = data
        self.runs: dict[str, Run] = {}
        self._lock = threading.RLock()

    # ---- lifecycle -----------------------------------------------------------------

    @classmethod
    def create(cls, name: str, root: Path) -> "Project":
        name = name.strip()
        if not name:
            raise ProjectError("Please give the project a name.")
        project_id = new_id()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = Path(root) / f"{stamp}_{ascii_slug(name)}_{project_id}"
        try:
            for sub in ("sources", "thumbnails", "runs", "exports", "logs"):
                (folder / sub).mkdir(parents=True)
        except OSError as exc:
            raise ProjectError(f"Can't create a project in {root}: {exc}") from exc
        created = now_iso()
        project = cls(folder, {
            "schema_version": SCHEMA_VERSION, "project_id": project_id, "display_name": name,
            "created_at": created, "updated_at": created, "images": [], "runs": [],
            "import_errors": [], "ui_state": {},
        })
        project.save()
        return project

    @classmethod
    def open(cls, folder: Path) -> "Project":
        folder = Path(folder)
        if folder.name == "project.json":
            folder = folder.parent
        manifest = folder / "project.json"
        if not manifest.is_file():
            raise ProjectError(f"{folder} isn't a Faerie Art Lab project (no project.json).")
        try:
            data = read_json(manifest)
            version = data["schema_version"]
            data["images"], data["project_id"], data["display_name"]
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ProjectError(f"The project file is damaged and can't be read: {manifest} ({exc})") from exc
        if version > SCHEMA_VERSION:
            raise ProjectError("This project was made by a newer version of Faerie Art Lab.")
        data.setdefault("ui_state", {})
        data.setdefault("import_errors", [])
        project = cls(folder, data)
        project._load_runs()
        return project

    def _load_runs(self) -> None:
        for record in sorted((self.folder / "runs").glob("*/run.json")):
            try:
                run = Run(record.parent, read_json(record))
                if run.status in (QUEUED, RUNNING):
                    run.update(status=INTERRUPTED, stage="Interrupted",
                               error="The app closed before this finished. You can run it again.")
                self.runs[run.id] = run
            except (ValueError, KeyError, OSError) as exc:
                log.warning("Skipping unreadable run record %s: %s", record, exc)

    def save(self) -> None:
        with self._lock:
            self.data["updated_at"] = now_iso()
            atomic_write_json(self.folder / "project.json", self.data)

    @property
    def name(self) -> str:
        return self.data["display_name"]

    # ---- images --------------------------------------------------------------------

    @property
    def images(self) -> list[dict]:
        return self.data["images"]

    def image(self, image_id: str) -> dict:
        return next(i for i in self.images if i["image_id"] == image_id)

    def source_path(self, image_id: str) -> Path:
        return self.folder / self.image(image_id)["relative_path"]

    def thumbnail_path(self, image_id: str) -> Path:
        return self.folder / "thumbnails" / f"{image_id}.jpg"

    def import_paths(self, inputs, progress=None) -> ImportReport:
        """Copy photos in. Folders are scanned one level deep. Originals are only ever read."""
        report = ImportReport()
        files: list[Path] = []
        for item in map(Path, inputs):
            if item.is_dir():
                for child in sorted(item.iterdir()):
                    if child.suffix.lower() in imaging.SUPPORTED and child.is_file():
                        files.append(child)
                    elif child.is_file():
                        report.ignored += 1
            else:
                files.append(item)
        try:
            for index, path in enumerate(files):
                if progress:
                    progress(index, len(files), path.name)
                try:
                    report.added.append(self._import_one(path))
                except (imaging.ImageError, ProjectError, OSError) as exc:
                    report.rejected.append((path.name, str(exc)))
                    log.warning("Import rejected one file: %s", exc)
        finally:
            with self._lock:
                self.data["import_errors"] += [
                    {"file": name, "reason": reason, "at": now_iso()} for name, reason in report.rejected]
                self.save()
        return report

    def _import_one(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix in (".heic", ".heif"):
            raise ProjectError("HEIC photos aren't supported yet; save or export the photo as JPG first")
        if suffix not in imaging.SUPPORTED:
            raise ProjectError("not a JPG, PNG or WEBP image")
        if len(self.images) >= MAX_IMAGES:
            raise ProjectError(f"this project already has the maximum of {MAX_IMAGES} photos; "
                               "start another project for more")
        with self._lock:
            image_id = new_id()
            while any(i["image_id"] == image_id for i in self.images):
                image_id = new_id()
        relative = f"sources/{image_id}__{ascii_slug(path.stem, 40)}{suffix}"
        target = self.folder / relative
        try:
            shutil.copyfile(path, target)
            digest = sha256_file(target)
            if any(i["sha256"] == digest for i in self.images):
                raise ProjectError("this photo is already in the project")
            image, orientation = imaging.open_upright(target)
            imaging.save(self.thumbnail_path(image_id), imaging.fit(imaging.flatten(image), 256))
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        with self._lock:
            self.images.append({
                "image_id": image_id, "original_name": path.name, "relative_path": relative,
                "sha256": digest, "width": image.width, "height": image.height,
                "original_exif_orientation": orientation, "exif_orientation_normalized": True,
                "imported_at": now_iso(),
            })
        return image_id

    # ---- runs ----------------------------------------------------------------------

    def create_run(self, image_id: str, style: str, method: str, parameters: dict,
                   user_guidance: str = "") -> Run:
        self.image(image_id)
        run_id = f"{utc_stamp()}_{image_id}_{method}_{style}_{new_id(4)}"
        folder = self.folder / "runs" / run_id
        folder.mkdir(parents=True)
        run = Run(folder, {
            "schema_version": SCHEMA_VERSION, "run_id": run_id, "source_image_id": image_id,
            "source_sha256": self.image(image_id)["sha256"], "style": style, "method": method,
            "status": QUEUED, "stage": "Queued", "created_at": now_iso(), "completed_at": None,
            "user_guidance": user_guidance, "subject": self.image(image_id).get("description", ""),
            "effective_prompt": None, "parameters": dict(parameters),
            "backend": None, "artifacts": [], "primary_artifact": None, "warnings": {}, "error": None,
        })
        run.update(durable=False)
        with self._lock:
            self.runs[run_id] = run
            self.data["runs"].append(f"runs/{run_id}/run.json")
        return run

    def runs_for(self, image_id: str, style: str | None = None, method: str | None = None,
                 completed_only: bool = False) -> list[Run]:
        """Newest first."""
        with self._lock:
            # Reversed, because sorting keeps the order of runs created in the same second.
            found = [r for r in reversed(self.runs.values()) if r.data["source_image_id"] == image_id
                     and (style is None or r.data["style"] == style)
                     and (method is None or r.data["method"] == method)
                     and (not completed_only or r.status == COMPLETED)]
        return sorted(found, key=lambda r: r.data["created_at"], reverse=True)


def list_projects(root: Path) -> list[tuple[Path, str, str]]:
    """(folder, name, updated_at) for each project under `root`, newest first."""
    found = []
    if Path(root).is_dir():
        for manifest in Path(root).glob("*/project.json"):
            try:
                data = read_json(manifest)
                found.append((manifest.parent, data["display_name"], data["updated_at"]))
            except (ValueError, KeyError, OSError):
                continue
    return sorted(found, key=lambda item: item[2], reverse=True)
