"""What this computer can do: hardware, libraries, storage and the AI backend."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from .. import __version__, paths
from .settings import Settings

_HIDE = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def _run(command: list[str]) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=20, **_HIDE).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ram_gb() -> float | None:
    if sys.platform == "win32":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "tpage", "apage", "tvirt", "avirt", "ext")]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return round(status.total / 2**30, 1)
    return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)


def nvidia_gpus() -> list[dict]:
    text = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap",
                 "--format=csv,noheader,nounits"])
    gpus = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 4 and parts[1].isdigit():
            gpus.append({"name": parts[0], "vram_gb": round(int(parts[1]) / 1024, 1),
                         "driver": parts[2], "compute_capability": parts[3]})
    return gpus


def other_gpus() -> list[str]:
    if sys.platform != "win32":
        return []
    text = _run(["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_VideoController).Name -join \"`n\""])
    return [line.strip() for line in text.splitlines() if line.strip()]


def free_gb(path: Path) -> float | None:
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        return round(shutil.disk_usage(path).free / 2**30, 1)
    except OSError:
        return None


def folder_writable(path: Path) -> bool:
    probe = Path(path) / ".write_test"
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except OSError:
        return False


def libraries() -> dict:
    import cv2
    import numpy
    import PIL
    import PySide6

    return {"PySide6": PySide6.__version__, "opencv-contrib-python": cv2.__version__,
            "numpy": numpy.__version__, "Pillow": PIL.__version__,
            "oil_painting_available": hasattr(cv2, "xphoto") and hasattr(cv2.xphoto, "oilPainting")}


def gpu_advice(gpus: list[dict], others: list[str]) -> str:
    if not gpus:
        seen = f" Found: {', '.join(others)}." if others else ""
        return ("No NVIDIA graphics card (or its driver) was detected, so the AI styles can't be set up "
                f"automatically. Classical styles are unaffected.{seen}")
    gpu = max(gpus, key=lambda g: g["vram_gb"])
    if gpu["vram_gb"] >= 11:
        return f"{gpu['name']} ({gpu['vram_gb']} GB) should handle the AI styles at 768 to 1024 px."
    if gpu["vram_gb"] >= 7.5:
        return f"{gpu['name']} ({gpu['vram_gb']} GB) may handle the AI styles at 768 px. This isn't guaranteed."
    return f"{gpu['name']} ({gpu['vram_gb']} GB) probably has too little memory for the AI styles."


def collect(settings: Settings) -> dict:
    root = Path(settings.projects_root)
    gpus = nvidia_gpus()
    others = [] if gpus else other_gpus()
    report = {
        "app_version": __version__, "os": platform.platform(), "python": platform.python_version(),
        "cpu_threads": os.cpu_count(), "ram_gb": ram_gb(), "nvidia_gpus": gpus, "other_gpus": others,
        "gpu_advice": gpu_advice(gpus, others), "libraries": libraries(),
        "projects_root": str(root), "projects_root_writable": folder_writable(root),
        "projects_disk_free_gb": free_gb(root), "runtime_disk_free_gb": free_gb(paths.runtime_dir()),
        "notes": [],
    }
    sync = paths.cloud_sync_name(root)
    if sync:
        report["notes"].append(f"Your projects folder is inside {sync}, which uploads files to the internet. "
                               "Choose another folder in Settings to keep photos on this computer.")
    if report["projects_disk_free_gb"] is not None and report["projects_disk_free_gb"] < 2:
        report["notes"].append("Less than 2 GB is free on the projects drive.")
    return report
