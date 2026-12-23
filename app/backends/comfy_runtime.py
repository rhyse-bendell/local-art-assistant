"""Find, start and stop the local ComfyUI process. Only a process this app started is ever stopped."""

import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from ..core.metadata import atomic_write_json, read_json
from ..core.settings import DEFAULT_CHECKPOINT, Settings
from .comfy_client import ComfyClient, ComfyError, ComfyUnavailable

log = logging.getLogger(__name__)


@dataclass
class AIStatus:
    state: str                   # not_configured, stopped, starting, ready, problem
    message: str
    ready: bool = False
    owned: bool = False
    device: str = ""
    vram_gb: float | None = None
    version: str = ""
    checkpoints: list[str] = field(default_factory=list)
    checkpoint: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class Installation:
    python: Path
    main: Path
    cwd: Path

    @property
    def checkpoints_dir(self) -> Path:
        return self.main.parent / "models" / "checkpoints"


def find_installation(folder: str, python: str = "") -> Installation | None:
    """Accept a portable folder (python_embeded + ComfyUI), or a checkout plus its Python."""
    if not folder:
        return None
    base = Path(folder)
    if base.name == "ComfyUI" and (base.parent / "python_embeded").is_dir():
        base = base.parent
    embedded = base / "python_embeded" / "python.exe"
    if embedded.is_file() and (base / "ComfyUI" / "main.py").is_file():
        return Installation(embedded, base / "ComfyUI" / "main.py", base)
    if (base / "main.py").is_file() and (base / "comfy").is_dir():
        candidates = [Path(python)] if python else [
            base / ".venv" / "Scripts" / "python.exe", base / "venv" / "Scripts" / "python.exe",
            base / ".venv" / "bin" / "python"]
        for candidate in candidates:
            if candidate.is_file():
                return Installation(candidate, base / "main.py", base)
    return None


def port_in_use(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


class ComfyRuntime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self._adopted_pid: int | None = None
        self._lock = threading.Lock()
        self._stopping = False

    @property
    def io_dir(self) -> Path:
        return paths.runtime_dir() / "comfyui_io"

    @property
    def lora_dir(self) -> Path:
        """Our ComfyUI looks for LoRAs here too. A LoRA is only here while it's being used."""
        return paths.runtime_dir() / "comfyui_loras"

    @property
    def _pid_file(self) -> Path:
        return paths.runtime_dir() / "comfyui_owned.json"

    def client(self) -> ComfyClient:
        return ComfyClient(self.settings.comfy_port)

    def installation(self) -> Installation | None:
        return find_installation(self.settings.comfy_dir, self.settings.comfy_python)

    @property
    def owned(self) -> bool:
        return (self.process is not None and self.process.poll() is None) or self._adopted_pid is not None

    def command(self, install: Installation) -> list[str]:
        args = [str(install.python), "-s", "-X", "utf8", str(install.main),
                "--listen", "127.0.0.1", "--port", str(self.settings.comfy_port),
                "--disable-auto-launch", "--offline", "--disable-all-custom-nodes", "--disable-metadata",
                "--input-directory", str(self.io_dir / "input"),
                "--output-directory", str(self.io_dir / "output"),
                "--temp-directory", str(self.io_dir),
                "--extra-model-paths-config", str(self.lora_dir / "folders.yaml")]
        if self.settings.comfy_cpu:
            args.append("--cpu")
        elif self.settings.comfy_low_vram:
            args.append("--lowvram")
        return args

    # ---- status --------------------------------------------------------------------

    def status(self) -> AIStatus:
        """Probe the server. Never starts anything."""
        client = self.client()
        try:
            stats = client.system_stats()
            return self._describe(client, stats)
        except ComfyUnavailable as exc:
            if self.process is not None and self.process.poll() is None:
                return AIStatus("starting", "The local AI engine is starting…", owned=True)
            if port_in_use(self.settings.comfy_port):
                return AIStatus("problem", f"Port {self.settings.comfy_port} is in use by another program. Close "
                                           f"it, or choose another port in Settings. ({exc})")
            if self.installation():
                return AIStatus("stopped", "The local AI engine is installed but not running.")
            if self.settings.comfy_dir:
                return AIStatus("problem", f"No ComfyUI was found in {self.settings.comfy_dir}. Pick the folder "
                                           "that contains 'python_embeded' and 'ComfyUI'.")
            return AIStatus("not_configured", "AI engine not configured. Classical transforms remain available.")
        except ComfyError as exc:
            return AIStatus("problem", str(exc))
        finally:
            client.close()

    def _describe(self, client: ComfyClient, stats: dict) -> AIStatus:
        device = (stats.get("devices") or [{}])[0]
        vram = device.get("vram_total")
        argv = stats["system"].get("argv") or []
        status = AIStatus("problem", "", device=device.get("name", "unknown"),
                          vram_gb=round(vram / 2**30, 1) if vram else None,
                          version=stats["system"]["comfyui_version"])
        if not self.owned and str(self.io_dir / "output") in argv:
            self._adopt()
        status.owned = self.owned
        if not status.owned:
            status.notes.append("This ComfyUI was started outside Faerie Art Lab, so its own custom nodes and "
                                "settings decide what it does with images.")
        missing = client.missing_nodes()
        if missing:
            status.message = f"This ComfyUI lacks required nodes: {', '.join(missing)}."
            return status
        other = read_json(paths.MODEL_MANIFEST)["vision_models"]["cut"]["filename"]      # shares the folder, but can't paint
        status.checkpoints = [c for c in client.checkpoints() if not c.endswith(other)]
        wanted = self.settings.checkpoint
        # Windows may list the file inside a subfolder.
        match = next((c for c in status.checkpoints if c == wanted), None) or next(
            (c for c in status.checkpoints if c.replace("\\", "/").rsplit("/", 1)[-1] == wanted), None)
        if not match:
            status.message = (f"The AI model {wanted} isn't installed. Close the app and double-click "
                              "scripts\\Setup_Art_Lab.bat to get it, or choose another model in Settings.")
            return status
        status.checkpoint = match
        if wanted != DEFAULT_CHECKPOINT:
            status.notes.append(f"{wanted} hasn't been tested with this app. Only {DEFAULT_CHECKPOINT} is supported.")
        if device.get("type") == "cpu":
            status.notes.append("Running without a supported graphics card: each image can take a very long time.")
        elif status.vram_gb and status.vram_gb < 11:
            status.notes.append(f"{status.vram_gb} GB of graphics memory: use the 768 px size.")
        status.ready = True
        status.state, status.message = "ready", f"Ready (local, 127.0.0.1:{self.settings.comfy_port})"
        return status

    def _adopt(self) -> None:
        """Reclaim our own server if the app was closed abruptly last time."""
        try:
            self._adopted_pid = int(read_json(self._pid_file)["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            self._adopted_pid = None

    # ---- start and stop ------------------------------------------------------------

    def start(self, timeout: float = 240) -> AIStatus:
        """Attach to a running ComfyUI, or start the configured one, and wait for it."""
        with self._lock:
            self._stopping = False
            status = self.status()
            if status.state not in ("stopped", "starting"):
                return status
            if status.state == "stopped":
                install = self.installation()
                for sub in ("input", "output"):
                    (self.io_dir / sub).mkdir(parents=True, exist_ok=True)
                self.lora_dir.mkdir(parents=True, exist_ok=True)
                # JSON is valid YAML, and it takes care of odd characters in the path.
                atomic_write_json(self.lora_dir / "folders.yaml", {
                    "faerie_art_lab": {"base_path": str(self.lora_dir), "loras": "."}})
                command = self.command(install)
                env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
                env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                           DO_NOT_TRACK="1")
                log_path = paths.logs_dir() / "comfyui.log"
                with open(log_path, "w", encoding="utf-8") as handle:
                    handle.write(subprocess.list2cmdline(command) + "\n\n")
                    handle.flush()
                    try:
                        self.process = subprocess.Popen(
                            command, cwd=install.cwd, env=env, stdin=subprocess.DEVNULL, stdout=handle,
                            stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                    except OSError as exc:
                        return AIStatus("problem", f"The local AI engine couldn't be started: {exc}")
                atomic_write_json(self._pid_file, {"pid": self.process.pid, "command": command})
                log.info("Started ComfyUI, pid %s", self.process.pid)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and not self._stopping:
                if self.process is not None and self.process.poll() is not None:
                    code = self.process.returncode
                    self.process = None
                    return AIStatus("problem", f"The local AI engine stopped while starting (code {code}). "
                                               f"See {paths.logs_dir() / 'comfyui.log'}.")
                status = self.status()
                if status.state != "starting":
                    return status
                time.sleep(1)
            return AIStatus("problem", "The local AI engine took too long to start. "
                                       f"See {paths.logs_dir() / 'comfyui.log'}.")

    def stop(self) -> None:
        """Stop the server only if this app started it."""
        self._stopping = True
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(10)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(5)
            self.process = None
        elif self._adopted_pid:
            try:
                os.kill(self._adopted_pid, signal.SIGTERM)
            except OSError:
                pass
            self._adopted_pid = None
        else:
            return
        self._pid_file.unlink(missing_ok=True)

    def stage_lora(self, file: Path, model_id: str, client: ComfyClient) -> str:
        """Let ComfyUI see this one LoRA. Returns the name it goes by there."""
        if not self.owned:
            raise ComfyError("This ComfyUI was started outside Faerie Art Lab, so it can't be given a LoRA. Close it and "
                             "let Faerie Art Lab start its own, or set the LoRA to None.")
        self.lora_dir.mkdir(parents=True, exist_ok=True)
        for old in self.lora_dir.glob("*.safetensors"):
            self.unstage_lora(old.name)
        name = f"{model_id}.safetensors"
        target = self.lora_dir / name
        if not target.exists():
            try:
                os.link(file, target)       # the same file under a second name: no copy, no space
            except OSError:
                shutil.copyfile(file, target)
        if name not in client.loras():
            raise ComfyError("The AI engine can't see the LoRA yet. Close Faerie Art Lab, open it again and try once more.")
        return name

    def unstage_lora(self, name: str) -> None:
        try:
            (self.lora_dir / name).unlink(missing_ok=True)
        except OSError:
            pass        # ComfyUI may still have it open; it goes next time

    def remove_staged(self, uploaded: str, output: dict | None) -> None:
        """Delete the temporary copies inside our own ComfyUI folders. External servers are left alone."""
        if not self.owned:
            return
        targets = [self.io_dir / "input" / uploaded]
        if output:
            targets.append(self.io_dir / "output" / output["subfolder"] / output["filename"])
        for target in targets:
            if self.io_dir.resolve() in target.resolve().parents:
                target.unlink(missing_ok=True)
