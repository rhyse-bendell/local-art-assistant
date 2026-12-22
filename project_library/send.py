"""Copy chosen photos into Art Studio, through Art Studio's own import."""

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QLockFile

from app.core.projects import MAX_IMAGES, Project, ProjectError
from shared.catalog import CatalogError


@dataclass
class Sent:
    added: int = 0
    already: int = 0
    problems: list = field(default_factory=list)


def free_slots(folder: Path) -> int:
    from hub.project_summary import read_manifest

    return MAX_IMAGES - len(read_manifest(folder)["images"])


def send_to_art_studio(folder: Path, files: list[Path], progress=lambda done, total: None) -> Sent:
    lock = QLockFile(str(Path(folder) / ".in_use.lock"))   # Art Studio's own lock
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        raise CatalogError("This project is open in an Art Studio window. Close it first, then send the photos.")
    try:
        project = Project.open(folder)
        room = MAX_IMAGES - len(project.images)
        if len(files) > room:
            raise CatalogError(f"Art Studio has room for {room} more photos in this project, "
                               f"and you chose {len(files)}. Choose fewer.")
        sent = Sent()
        for done, file in enumerate(files):
            progress(done, len(files))
            report = project.import_paths([file])
            sent.added += len(report.added)
            for name, reason in report.rejected:
                if "already in the project" in reason:
                    sent.already += 1
                else:
                    sent.problems.append(f"{name}: {reason}")
        return sent
    except ProjectError as exc:
        raise CatalogError(str(exc)) from exc
    finally:
        lock.unlock()
