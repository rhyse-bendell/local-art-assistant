"""Trains SDXL LoRAs with kohya-ss/sd-scripts, which has a Python environment of its own.

The trainer writes its state to files and takes commands from files (its --run_control option), so nothing here
depends on reading its console output.
"""

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from app import paths
from app.core.metadata import atomic_write_json, read_json

from . import datasets
from .trainer import (ENDED, FAILED, FINISHED, RUNNING, STARTING, STOPPED, Checkpoint, Environment, Progress,
                      TrainerAdapter, TrainerError, TrainingSettings)

log = logging.getLogger(__name__)
SETUP = "scripts\\Setup_Training_Studio.bat"
PROBE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import torch, accelerate, transformers, diffusers, safetensors, library.train_util
out = {"torch": torch.__version__}
if torch.cuda.is_available():
    free, total = torch.cuda.mem_get_info()
    out.update(gpu=torch.cuda.get_device_name(0), total=total, free=free,
               bf16=torch.cuda.is_bf16_supported(including_emulation=False))
print(json.dumps(out))
"""
STATES = {"starting": STARTING, "running": RUNNING, "paused": RUNNING, "finished": FINISHED, "stopped": STOPPED,
          "failed": FAILED, "interrupted": FAILED, "aborted": FAILED}
NEGATIVE = "blurry, low quality, watermark, text"
PART = re.compile(r"part(\d+)$")


def trainer_dir() -> Path:
    return paths.runtime_dir() / "trainer"


def environment_variables() -> dict:
    """No downloads, no telemetry, no update checks."""
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy") and k != "PYTHONPATH"}
    return env | {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                  "DO_NOT_TRACK": "1", "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}


def no_window() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class Attached:
    """A trainer left running by a window that ended unexpectedly. It can be watched, and asked to stop."""

    def __init__(self, pid: int):
        self.pid = pid

    def poll(self):
        return None if process_exists(self.pid) else 0


def process_exists(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = wintypes.DWORD()
    kernel.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel.CloseHandle(handle)
    return code.value == 259      # STILL_ACTIVE


class SdScripts(TrainerAdapter):
    name = "sd-scripts"

    def __init__(self):
        self.process: subprocess.Popen | Attached | None = None
        self.folder: Path | None = None
        self._part = ""
        self._stop_asked = False

    # ---- what's installed ----------------------------------------------------------

    def _installed(self) -> dict | None:
        """Written by the setup script once everything is in place and has been tried."""
        try:
            data = read_json(trainer_dir() / "installed.json")
            found = {k: trainer_dir() / data[k] for k in ("python", "scripts", "tokenizers")}
            if all(p.exists() for p in found.values()):
                return {**found, "version": data["version"], "commit": data["commit"]}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def inspect_environment(self) -> Environment:
        found = self._installed()
        if found is None:
            return Environment(message=f"The trainer isn't installed. Everything else here works without it. To add it, "
                                       f"close Faerie Art Lab and double-click {SETUP}. It shows the size, source and "
                                       "license of each download and asks first.")
        try:
            done = subprocess.run([str(found["python"]), "-c", PROBE, str(found["scripts"])], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=180,
                                  env=environment_variables(), cwd=found["scripts"], **no_window())
            facts = json.loads(done.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as exc:
            log.warning("The trainer's environment doesn't work: %s", exc)
            return Environment(message=f"The trainer is installed but doesn't start. Run {SETUP} again to repair it.")
        version = f"sd-scripts {found['version']}"
        if "gpu" not in facts:
            return Environment(True, "The trainer is installed, but it can't find an NVIDIA graphics card. "
                                     "Training needs one.", version)
        gb = 2**30
        return Environment(True, f"{version} is ready.", version, facts["gpu"], round(facts["total"] / gb, 1),
                           round(facts["free"] / gb, 1), facts["bf16"])

    # ---- preparing a run -----------------------------------------------------------

    def validate_dataset(self, folder: Path) -> dict:
        return datasets.verify_version(folder)

    def build_config(self, run_folder: Path, dataset: Path, checkpoint: Path, settings: TrainingSettings,
                     environment: Environment) -> None:
        manifest = self.validate_dataset(dataset)
        size = settings.resolution

        def subset(name, **more):
            return {**more, "subsets": [{"image_dir": str(dataset / name), "num_repeats": 1}]}

        found = [subset("train")]
        if any(p["state"] == "holdout" for p in manifest["photos"]):
            found.append(subset("holdout", validation_split=1.0, validation_seed=settings.seed))
        atomic_write_json(run_folder / "dataset.json", {
            "general": {"caption_extension": ".txt", "resolution": size, "batch_size": 1, "enable_bucket": True,
                        "min_bucket_reso": size // 4, "max_bucket_reso": size * 2, "bucket_reso_steps": 32,
                        "bucket_no_upscale": False},
            "datasets": found})
        # Drawing needs more graphics memory than training, so it's done smaller on cards that have less.
        side = min(size, 1024 if environment.vram_gb >= 14 else 768)
        atomic_write_json(run_folder / "prompts.json", [
            {"prompt": p, "negative_prompt": NEGATIVE, "width": side, "height": side, "scale": 6.0,
             "sample_steps": 24, "seed": settings.seed} for p in settings.prompts])
        gpu, precision = bool(environment.gpu), "bf16" if environment.bf16 or not environment.gpu else "fp16"
        every = str(settings.every)
        args = ["--pretrained_model_name_or_path", str(checkpoint),
                "--dataset_config", str(run_folder / "dataset.json"),
                "--output_dir", str(run_folder / "output"), "--save_model_as", "safetensors",
                "--network_module", "networks.lora", "--network_dim", str(settings.rank),
                "--network_alpha", str(max(1, settings.rank // 2)), "--network_train_unet_only",
                "--learning_rate", str(settings.learning_rate), "--optimizer_type", "AdamW8bit" if gpu else "AdamW",
                "--max_train_steps", str(settings.steps), "--save_every_n_steps", every,
                "--cache_latents", "--cache_text_encoder_outputs", "--gradient_checkpointing",
                "--mixed_precision", precision, "--save_precision", precision, "--seed", str(settings.seed),
                "--sdpa", "--no_half_vae", "--max_data_loader_n_workers", "0",
                "--run_control", "--console_log_simple",
                "--no_metadata"]     # otherwise captions and folder names would be written into the LoRA file
        if settings.prompts:
            args += ["--sample_prompts", str(run_folder / "prompts.json"), "--sample_every_n_steps", every,
                     "--sample_at_first", "--sample_sampler", "euler_a"]
        if len(found) > 1:
            args += ["--validate_every_n_steps", every]
        atomic_write_json(run_folder / "trainer_arguments.json", args)

    # ---- running -------------------------------------------------------------------

    def start(self, run_folder: Path) -> None:
        if self.active:
            raise TrainerError("A training run is already going.")
        found = self._installed()
        if found is None:
            raise TrainerError("The trainer isn't installed.")
        args = read_json(run_folder / "trainer_arguments.json")
        state = self._last_state(run_folder)
        # Each start gets a name of its own, so its files never mix with those of an earlier part.
        part = f"part{1 + max([int(m[1]) for p in self._parts(run_folder) if (m := PART.search(p.name[:-4]))], default=0)}"
        args += ["--output_name", part, "--tokenizer_cache_dir", str(found["tokenizers"])]
        if state:
            args += ["--resume", str(state)]
        command = [str(found["python"]), "-u", str(found["scripts"] / "sdxl_train_network.py"), *args]
        with open(run_folder / "train.log", "a", encoding="utf-8") as handle:
            try:
                self.process = subprocess.Popen(command, cwd=found["scripts"], env=environment_variables(),
                                                stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                                                **no_window())
            except OSError as exc:
                raise TrainerError(f"The trainer couldn't be started: {exc}") from exc
        self.folder, self._part, self._stop_asked = Path(run_folder), part, False
        log.info("Training started, process %s", self.process.pid)

    def attach(self, run_folder: Path) -> bool:
        """Take up a run that's still going although the window that started it is gone."""
        parts = self._parts(run_folder)
        try:
            status = read_json(parts[-1] / "status.json")
            alive = status["state"] in ("starting", "running", "paused") and process_exists(status["pid"])
        except (IndexError, OSError, ValueError, KeyError):
            return False
        if alive:
            self.process, self.folder = Attached(status["pid"]), Path(run_folder)
            self._part, self._stop_asked = parts[-1].name[:-4], False
        return alive

    @property
    def active(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _control(self) -> Path:
        return self.folder / "output" / f"{self._part}_run"

    def progress(self) -> Progress:
        ended = not self.active
        try:
            status = read_json(self._control() / "status.json")
        except (OSError, ValueError):
            status = {}       # it only exists once the model is loaded and the photos are prepared
        now = Progress(STATES.get(status.get("state"), STARTING))
        if status:
            now.step, now.steps = status["progress"]["global_step"] or 0, status["progress"]["max_train_steps"] or 0
            now.loss = (status.get("loss") or {}).get("average")
            now.seconds_left = (status.get("speed") or {}).get("eta_sec")
            now.vram_gb = max([v.get("peak_allocated_mb") or 0 for v in status.get("vram") or []], default=0) / 1024 or None
        if not ended:
            now.state = now.state if now.state == STARTING else RUNNING   # it isn't over until the program has ended
            now.message = "Stopping after this step, and saving…" if self._stop_asked else ""
            return now
        self._tidy_log()
        if now.state not in ENDED:
            now.state = STOPPED if self._stop_asked else FAILED
        if now.state == FAILED:
            now.message = self._why(status)
        return now

    def cancel(self, now: bool = False) -> None:
        if not self.active:
            return
        self._stop_asked = True
        commands = self._control() / "commands"
        ours = isinstance(self.process, subprocess.Popen)
        if ours and (now or not (self._control() / "status.json").is_file()):
            self.process.terminate()        # only ever the process started above
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(15)
            return
        commands.mkdir(parents=True, exist_ok=True)
        waiting = commands / f"{time.time_ns()}_stop.json"
        part = waiting.with_suffix(".tmp")
        part.write_text(json.dumps({"command": "stop", "save": True, "save_state": True}), "utf-8")
        part.replace(waiting)

    def _why(self, status: dict) -> str:
        error = status.get("error") or {}
        text = f"{error.get('type', '')}: {error.get('message', '')}".strip(": ")
        try:
            tail = (self.folder / "train.log").read_text("utf-8", errors="replace")[-6000:]
        except OSError:
            tail = ""
        if not text:
            lines = [line.strip() for line in tail.splitlines() if re.match(r"\s*[\w.]*(Error|Exception)\b.*:", line)]
            text = lines[-1] if lines else "The trainer ended without saying why."
        if "out of memory" in (text + tail).lower():
            return ("The graphics card ran out of memory. Close other programs that use it, or choose 768 px under "
                    f"Advanced. ({text[:200]})")
        return f"{text[:500]}\nDetails: {self.folder / 'train.log'}"

    def _tidy_log(self):
        """The trainer prints the sample prompts. They're kept with the run's settings, not in a log."""
        file = self.folder / "train.log"
        try:
            text = file.read_text("utf-8", errors="replace")
            clean = re.sub(r"(?m)^.*\b(negative_)?prompt: .*\n?", "", text)
            if clean != text:
                file.write_text(clean, "utf-8")
        except OSError as exc:
            log.warning("The training log wasn't tidied: %s", exc)

    # ---- results -------------------------------------------------------------------

    def _parts(self, run_folder: Path) -> list[Path]:
        return sorted((run_folder / "output").glob("part*_run"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0))

    def _events(self, run_folder: Path):
        for part in self._parts(run_folder):
            try:
                lines = (part / "events.jsonl").read_text("utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    yield part, json.loads(line)
                except ValueError:
                    continue        # the last line may still be being written

    def _last_state(self, run_folder: Path) -> Path | None:
        states = [Path(e["path"]) for _p, e in self._events(run_folder) if e["event"] == "state_saved"]
        states = [s for s in states if (s / "train_state.json").is_file()]
        return states[-1] if states else None

    def resume_if_supported(self, run_folder: Path) -> bool:
        return self._last_state(run_folder) is not None

    def list_checkpoints(self, run_folder: Path) -> list[Checkpoint]:
        found: dict[int, Checkpoint] = {}
        samples: dict[int, list[Path]] = {}
        for part, event in self._events(run_folder):
            if event["event"] == "checkpoint_saved" and Path(event["path"]).is_file():
                final = Path(event["path"]).stem == part.name[:-4]
                found[event["step"]] = Checkpoint(Path(event["path"]), event["step"], [], final)
            elif event["event"] == "samples_generated":
                samples[event["step"]] = _pictures(event)
        for step, checkpoint in found.items():
            checkpoint.samples = samples.get(step, [])
        return [found[s] for s in sorted(found)]

    def first_samples(self, run_folder: Path) -> list[Path]:
        """The same prompts before any training, to compare with."""
        return next((_pictures(e) for _p, e in self._events(run_folder)
                     if e["event"] == "samples_generated" and e["step"] == 0), [])


def _pictures(event: dict) -> list[Path]:
    files = [Path(event["dir"]) / f for f in event["files"]]
    return [f for f in files if f.is_file()]
