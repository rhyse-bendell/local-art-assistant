"""What Training Studio needs from any local trainer. One adapter exists so far: sd_scripts.py."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

STARTING, RUNNING, FINISHED, STOPPED, FAILED = "starting", "running", "finished", "stopped", "failed"
ENDED = (FINISHED, STOPPED, FAILED)


class TrainerError(Exception):
    """A problem with a message fit for the user."""


@dataclass
class TrainingSettings:
    steps: int = 1500
    versions: int = 6              # how many checkpoints to keep along the way, to compare
    resolution: int = 1024
    rank: int = 16
    learning_rate: float = 1e-4
    seed: int = 42
    prompts: list[str] = field(default_factory=list)    # drawn at every checkpoint, always with the same seed

    def __post_init__(self):
        for name, low, high, label in (("steps", 1, 20000, "Steps"), ("versions", 1, 20, "Versions to compare"),
                                       ("resolution", 256, 1536, "Picture size"), ("rank", 1, 128, "LoRA size"),
                                       ("learning_rate", 1e-7, 1e-2, "Learning rate")):
            if not low <= getattr(self, name) <= high:
                raise TrainerError(f"{label} must be between {low} and {high}.")
        if self.versions > self.steps:
            raise TrainerError("There can't be more versions to compare than steps.")

    @property
    def every(self) -> int:
        return max(1, self.steps // self.versions)


@dataclass
class Environment:
    installed: bool = False
    message: str = ""              # what's missing, or what was found
    version: str = ""
    gpu: str = ""                  # empty: no usable graphics card
    vram_gb: float = 0
    free_vram_gb: float = 0
    bf16: bool = False


@dataclass
class Progress:
    state: str = STARTING
    step: int = 0
    steps: int = 0
    loss: float | None = None
    seconds_left: float | None = None
    vram_gb: float | None = None
    message: str = ""


@dataclass
class Checkpoint:
    file: Path
    step: int
    samples: list[Path]            # one per prompt, in order
    final: bool = False


class TrainerAdapter(ABC):
    """One object looks after one run at a time."""

    @abstractmethod
    def inspect_environment(self) -> Environment: ...

    @abstractmethod
    def validate_dataset(self, folder: Path) -> dict:
        """The dataset's manifest. Raises if anything in it changed since it was made."""

    @abstractmethod
    def build_config(self, run_folder: Path, dataset: Path, checkpoint: Path, settings: TrainingSettings,
                     environment: Environment) -> None:
        """Write everything the run needs into its folder."""

    @abstractmethod
    def start(self, run_folder: Path) -> None: ...

    @abstractmethod
    def progress(self) -> Progress: ...

    @abstractmethod
    def cancel(self, now: bool = False) -> None:
        """Save and stop after the current step, or stop at once without saving."""

    @abstractmethod
    def resume_if_supported(self, run_folder: Path) -> bool:
        """Whether a stopped run can go on where it was. If so, start() does that."""

    @abstractmethod
    def list_checkpoints(self, run_folder: Path) -> list[Checkpoint]: ...
