"""Which projects the Hub knows about, and which one is active.

Each project folder carries its own identity in hub.json, next to the editor's project.json.
runtime/hub/projects.json only remembers where those folders are, so it can be rebuilt by adding them again.
"""

import dataclasses
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QLockFile

from app import paths
from app.core.metadata import atomic_write_json, now_iso, read_json, utc_stamp
from app.core.projects import Project, ProjectError

from .project_summary import HubError, read_manifest

log = logging.getLogger(__name__)
REGISTRY_VERSION = 1
SIDECAR = "hub.json"
SIDECAR_VERSION = 1
MOVED, COPY = "moved", "copy"


class NeedsDecision(HubError):
    """The folder carries the identity of a project already listed somewhere else."""

    def __init__(self, kind: str, entry: "Entry", folder: Path):
        super().__init__(f"{folder} has the same identity as {entry.name} in {entry.folder}.")
        self.kind, self.entry, self.folder = kind, entry, folder


@dataclass
class Entry:
    hub_project_id: str
    folder: str
    name: str                    # last known; project.json has the current one
    legacy_project_id: str
    last_used: str = ""


def canonical(folder) -> Path:
    """An absolute path. Links and mapped drives keep the form the user chose."""
    folder = Path(os.path.abspath(folder))
    return folder.parent if folder.name == "project.json" else folder


def same_folder(a, b) -> bool:
    if os.path.normcase(a) == os.path.normcase(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def set_aside(path: Path) -> Path:
    """Keep an unreadable file under another name, so nothing is lost by starting a new one."""
    backup = path.with_name(f"{path.stem}.damaged-{utc_stamp()}-{uuid.uuid4().hex[:4]}{path.suffix}")
    os.replace(path, backup)
    log.warning("Unreadable file kept as %s", backup)
    return backup


def registry_file() -> Path:
    return paths.runtime_dir() / "hub" / "projects.json"


class Registry:
    def __init__(self):
        self.path = registry_file()
        self.entries: list[Entry] = []
        self.active_id = ""
        self.window_geometry = ""
        self.problem = ""            # something to tell the user after loading
        self._load()

    # ---- storage -------------------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = read_json(self.path)
            version = data["hub_registry_version"]
            if version <= REGISTRY_VERSION:
                known = {f.name for f in dataclasses.fields(Entry)}
                self.entries = [Entry(**{k: str(v) for k, v in e.items() if k in known}) for e in data["projects"]]
                self.active_id = str(data.get("active") or "")
                self.window_geometry = str(data.get("window_geometry") or "")
        except OSError as exc:
            raise HubError(f"The project list can't be read: {self.path} ({exc})") from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self.entries = []
            backup = set_aside(self.path)
            log.warning("Project list was damaged: %s", exc)
            self.problem = ("The Hub's project list was damaged, so it starts empty. Your projects are not affected. "
                            f"Add them again with Open Existing. The damaged list was kept as {backup.name}.")
            return
        if version > REGISTRY_VERSION:
            raise HubError("The Hub's project list was made by a newer version of Faerie Art Lab. Update this copy, "
                           "or use scripts\\Start_Art_Studio.bat to open projects without the Hub.")

    def save(self) -> None:
        try:
            atomic_write_json(self.path, {
                "hub_registry_version": REGISTRY_VERSION, "active": self.active_id or None,
                "window_geometry": self.window_geometry,
                "projects": [dataclasses.asdict(e) for e in self.entries]})
        except OSError as exc:
            raise HubError(f"The project list can't be saved: {exc}") from exc

    # ---- lookup --------------------------------------------------------------------

    def get(self, hub_id: str) -> Entry | None:
        return next((e for e in self.entries if e.hub_project_id == hub_id), None)

    def at(self, folder) -> Entry | None:
        return next((e for e in self.entries if same_folder(e.folder, folder)), None)

    @property
    def active(self) -> Entry | None:
        return self.get(self.active_id)

    def by_recent_use(self) -> list[Entry]:
        return sorted(self.entries, key=lambda e: e.last_used, reverse=True)

    # ---- changes -------------------------------------------------------------------

    def create(self, name: str, root) -> Entry:
        """A new project in the editor's own format, added to the Hub and made active."""
        try:
            project = Project.create(name, canonical(root))
        except ProjectError as exc:
            raise HubError(str(exc)) from exc
        return self.activate(self.register(project.folder).hub_project_id)

    def register(self, folder, decision: str = "") -> Entry:
        """Add an existing project. Only hub.json is written to it, and only if it needs one.

        `decision` answers an earlier NeedsDecision: MOVED or COPY.
        """
        folder = canonical(folder)
        manifest = read_manifest(folder)
        sidecar = self._read_sidecar(folder)
        listed = self.at(folder)
        hub_id = sidecar["hub_project_id"] if sidecar else ""
        if hub_id and sidecar["legacy_art_studio"]["legacy_project_id"] != manifest["project_id"]:
            raise HubError(f"{folder / SIDECAR} belongs to a different project than project.json beside it. "
                           "This can happen when files from two projects are mixed. Nothing was changed.")
        other = self.get(hub_id) if hub_id else None
        if other and not same_folder(other.folder, folder):
            still_there = self._identity_at(other.folder) == hub_id
            if not decision:
                raise NeedsDecision(COPY if still_there else MOVED, other, folder)
            if decision == MOVED and not still_there:
                other.folder, other.name = str(folder), manifest["display_name"]
                self.save()
                return other
            hub_id = ""              # a copy gets an identity of its own
        if not hub_id:
            # A project whose hub.json was lost gets its old identity back.
            hub_id = (listed.hub_project_id if listed and listed.legacy_project_id == manifest["project_id"]
                      else str(uuid.uuid4()))
            self._write_sidecar(folder, {
                "hub_schema_version": SIDECAR_VERSION, "hub_project_id": hub_id,
                "display_name": manifest["display_name"], "registered_at": now_iso(),
                "legacy_art_studio": {"relative_project_path": ".", "legacy_project_id": manifest["project_id"]},
                "workspace_state": {"last_opened": None}})
        if listed and listed.hub_project_id != hub_id:
            self.entries.remove(listed)  # a different project now lives in this folder
        entry = self.get(hub_id)
        if entry is None:
            entry = Entry(hub_id, str(folder), manifest["display_name"], manifest["project_id"])
            self.entries.append(entry)
        entry.name = manifest["display_name"]
        self.save()
        return entry

    def locate(self, hub_id: str, folder) -> Entry:
        """Point a listed project at the folder it was moved to. Refuses any other project."""
        entry, folder = self.get(hub_id), canonical(folder)
        manifest = read_manifest(folder)
        sidecar = self._read_sidecar(folder)
        found = sidecar["hub_project_id"] if sidecar else None
        if (found or hub_id) != hub_id or manifest["project_id"] != entry.legacy_project_id:
            raise HubError(f"That folder holds a different project, {manifest['display_name']}, not {entry.name}.")
        entry.folder, entry.name = str(folder), manifest["display_name"]
        return self.register(folder)

    def activate(self, hub_id: str) -> Entry:
        entry = self.get(hub_id)
        self.active_id, entry.last_used = hub_id, now_iso()
        # The list is ordered by time, which only has whole seconds.
        self.entries.remove(entry)
        self.entries.insert(0, entry)
        self.save()
        return entry

    def forget(self, hub_id: str) -> None:
        """Take a project off the list. Its folder isn't touched."""
        self.entries = [e for e in self.entries if e.hub_project_id != hub_id]
        if self.active_id == hub_id:
            self.active_id = ""
        self.save()

    def rename(self, hub_id: str, name: str) -> Entry:
        """Change the displayed name. The folder keeps its name."""
        entry, name = self.get(hub_id), name.strip()
        if not name:
            raise HubError("Please give the project a name.")
        folder = Path(entry.folder)
        read_manifest(folder)
        # The editor rewrites project.json from memory. Holding its lock for this moment is
        # the only way to be sure that no editor has the project open.
        lock = QLockFile(str(folder / ".in_use.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(200):
            raise HubError(f"{entry.name} can't be renamed while it's open in Art Studio, "
                           "or if its folder is read-only.")
        try:
            manifest = read_manifest(folder)
            manifest["display_name"], manifest["updated_at"] = name, now_iso()
            atomic_write_json(folder / "project.json", manifest)
        except OSError as exc:
            raise HubError(f"The project can't be renamed: {exc}") from exc
        finally:
            lock.unlock()
        self._update_sidecar(folder, display_name=name)
        entry.name = name
        self.save()
        return entry

    def note_opened(self, hub_id: str, workspace: str) -> None:
        self._update_sidecar(Path(self.get(hub_id).folder), workspace_state={"last_opened": workspace})

    # ---- hub.json ------------------------------------------------------------------

    @staticmethod
    def _identity_at(folder) -> str | None:
        try:
            return read_json(Path(folder) / SIDECAR)["hub_project_id"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _read_sidecar(folder: Path) -> dict | None:
        path = folder / SIDECAR
        if not path.exists():
            return None
        try:
            data = read_json(path)
            version = data["hub_schema_version"]
            if version <= SIDECAR_VERSION:
                uuid.UUID(data["hub_project_id"])
                data["legacy_art_studio"]["legacy_project_id"]
        except OSError as exc:
            raise HubError(f"{path} can't be read: {exc}") from exc
        except (ValueError, KeyError, TypeError, AttributeError):
            try:
                set_aside(path)
            except OSError as exc:
                raise HubError(f"{path} is damaged and can't be replaced: {exc}") from exc
            return None
        if version > SIDECAR_VERSION:
            raise HubError(f"{path} was made by a newer version of Faerie Art Lab, so it was left alone.")
        return data

    @staticmethod
    def _write_sidecar(folder: Path, data: dict) -> None:
        try:
            atomic_write_json(folder / SIDECAR, data)
        except OSError as exc:
            raise HubError(f"The project can't be added, because its folder can't be written to: {exc}") from exc

    def _update_sidecar(self, folder: Path, **changes) -> None:
        """Best effort: the values kept here are conveniences, not the project's identity."""
        try:
            data = self._read_sidecar(folder)
            if data and any(data.get(k) != v for k, v in changes.items()):
                atomic_write_json(folder / SIDECAR, {**data, **changes})
        except (HubError, OSError) as exc:
            log.warning("hub.json was not updated: %s", exc)
