"""User preferences, stored in runtime/settings.json."""

import dataclasses
import logging
from dataclasses import dataclass, field

from .. import paths
from .metadata import atomic_write_json, read_json

log = logging.getLogger(__name__)
DEFAULT_CHECKPOINT = "sd_xl_base_1.0.safetensors"


@dataclass
class Settings:
    projects_root: str = ""
    recent_projects: list[str] = field(default_factory=list)
    units: str = "in"
    comfy_dir: str = ""          # portable folder, or a ComfyUI checkout
    comfy_python: str = ""       # only needed for a non-portable ComfyUI
    comfy_port: int = 8188
    comfy_autostart: bool = True
    comfy_low_vram: bool = False
    comfy_cpu: bool = False      # run without a graphics card (extremely slow)
    checkpoint: str = DEFAULT_CHECKPOINT
    model_license_accepted: str = ""   # timestamp
    save_mode: str = "new"       # new, replace or ask; a project may have its own
    window_geometry: str = ""
    splitters: dict = field(default_factory=dict)

    @classmethod
    def path(cls):
        return paths.runtime_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        try:
            data = read_json(cls.path())
            for f in dataclasses.fields(cls):
                if f.name in data and isinstance(data[f.name], type(getattr(settings, f.name))):
                    setattr(settings, f.name, data[f.name])
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as exc:
            log.warning("Could not read settings, using defaults: %s", exc)
        if not settings.projects_root:
            settings.projects_root = str(paths.default_projects_root())
        return settings

    def save(self) -> None:
        atomic_write_json(self.path(), dataclasses.asdict(self))

    def remember_project(self, path) -> None:
        path = str(path)
        self.recent_projects = [path] + [p for p in self.recent_projects if p != path][:9]
        self.save()
