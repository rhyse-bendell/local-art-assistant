"""Check an installation end to end: python -m app.validate [--json FILE] [--ai]

Exit codes: 0 everything required works, 1 a required check failed, 2 only the AI checks failed.
"""

import argparse
import dataclasses
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

from . import paths, styles
from .core.metadata import atomic_write_json, now_iso
from .core.settings import DEFAULT_CHECKPOINT, Settings

PASS, FAIL, SKIP = "passed", "FAILED", "not run"


class Report:
    def __init__(self):
        self.checks = []

    def check(self, name: str, function, required: bool = True):
        try:
            status, detail = PASS, function() or ""
        except Exception as exc:
            status, detail = FAIL, str(exc) or traceback.format_exc(limit=1)
        self.add(name, status, detail, required)
        return status == PASS

    def add(self, name, status, detail, required=False):
        self.checks.append({"name": name, "status": status, "detail": detail, "required": required})
        print(f"  [{status:^7}] {name}" + (f": {detail}" if detail else ""), flush=True)


def _oil_available():
    import cv2
    if not (hasattr(cv2, "xphoto") and hasattr(cv2.xphoto, "oilPainting")):
        raise RuntimeError("cv2.xphoto.oilPainting is missing. Remove any other OpenCV package and reinstall "
                           "opencv-contrib-python by running Setup_Art_Lab.bat again.")
    return f"OpenCV {cv2.__version__}"


def _gui():
    import PySide6
    from PySide6 import QtWidgets  # noqa: F401
    return f"PySide6 {PySide6.__version__}"


def _stencil():
    from .core.imaging import load_rgb
    from .pipelines import stencil, svg
    from .pipelines.stencil_validation import agreement, island_count
    result = stencil.process(load_rgb(paths.FIXTURES_DIR / "cat.png"), stencil.StencilParams())
    if set(np.unique(result.cut_safe)) != {0, 255}:
        raise RuntimeError("the stencil isn't pure black and white")
    if island_count(result.cut_safe):
        raise RuntimeError("the stencil still has loose pieces")
    width, _, shapes = svg.parse(result.svg)
    match = agreement(result.cut_safe, svg.rasterize(result.svg, result.cut_safe.shape))
    if abs(width - 76.2) > 0.01 or not shapes or match < 0.98:
        raise RuntimeError(f"the SVG is wrong (width {width} mm, {len(shapes)} shapes, match {match:.3f})")
    return f"{len(shapes)} shapes, 76.2 mm wide, no loose pieces, SVG matches the picture {match:.1%}"


def _oil():
    from .core.imaging import load_rgb
    from .pipelines import oil
    photo = load_rgb(paths.FIXTURES_DIR / "coffee.png")
    side = max(photo.shape)
    first, _ = oil.process(photo, oil.OilParams(), side=side)
    second, _ = oil.process(photo, oil.OilParams(), side=side)
    if not np.array_equal(first, second):
        raise RuntimeError("two identical runs gave different pictures")
    change = float(np.abs(first.astype(int) - photo.astype(int)).mean())
    if change < 2:
        raise RuntimeError("the effect barely changed the photo")
    return "repeatable, visibly changed"


def _charcoal():
    from .core.imaging import load_rgb
    from .pipelines import charcoal
    photo = load_rgb(paths.FIXTURES_DIR / "coffee.png")
    first, second = (charcoal.process(photo, charcoal.CharcoalParams(), side=600).rgb for _ in range(2))
    if not np.array_equal(first, second):
        raise RuntimeError("two identical runs gave different pictures")
    if first.std() < 20:
        raise RuntimeError("the drawing is almost empty")
    return "repeatable, with clear lights and darks"


def _pencil():
    from .core.imaging import load_rgb
    from .pipelines import pencil
    photo = load_rgb(paths.FIXTURES_DIR / "cat.png")
    first, second = (pencil.process(photo, pencil.PencilParams(), side=600).rgb for _ in range(2))
    if not np.array_equal(first, second):
        raise RuntimeError("two identical runs gave different pictures")
    drawn = float((first.mean(axis=2) < 190).mean())
    if not 0.002 < drawn < 0.3:
        raise RuntimeError(f"lines cover {drawn:.1%} of the paper")
    return f"repeatable, lines cover {drawn:.1%} of the paper"


def _subject():
    from .core.imaging import load_rgb
    from .pipelines import stencil, subject
    photo = load_rgb(paths.FIXTURES_DIR / "cat.png")
    mask = subject.find(photo, subject.PERSON if subject.available(subject.PERSON) else subject.AUTO)
    stencil.process(photo, stencil.StencilParams(subject=subject.AUTO), mask=mask)
    return f"the subject covers {(mask > 127).mean():.0%} of the test photo"


def _faces():
    from .core.imaging import load_rgb
    from .faces import find
    found = find.find(load_rgb(paths.FIXTURES_DIR / "made_up_people.jpg"))
    if len(found) != 3:
        raise RuntimeError(f"{len(found)} faces were found in a test photo of three people")
    return "all three faces of the test photo were found"


def _workflows():
    from .backends.comfy_client import build_workflow
    for preset in styles.AI_PRESETS.values():
        build_workflow(preset["workflow"], checkpoint="x", image="x", positive="x", negative="x",
                       seed=1, steps=1, denoise=0.5)
    return "the AI templates are intact"


def _ai_run(runtime, style: str, folder: Path):
    from .core.jobs import Job, default_parameters
    from .core.projects import COMPLETED, Project
    from .core.scheduler import RunScheduler
    from .pipelines import subject
    project = Project.create(f"AI check {style}", folder)
    image_id = project.import_paths([paths.FIXTURES_DIR / "cat.png"]).added[0]
    params = default_parameters(style, styles.AI)
    if style == styles.STENCIL and subject.available():
        params["subject"] = subject.AUTO
    params["ai"].update(max_side=768, steps=12, seed=20261221)
    run = project.create_run(image_id, style, styles.AI, params, "")
    scheduler = RunScheduler(runtime, lambda job: None)
    started = time.monotonic()
    scheduler.submit([Job(project, run)])
    while scheduler.active():
        time.sleep(0.2)
    scheduler.shutdown()
    if run.status != COMPLETED:
        raise RuntimeError(run.data["error"] or run.status)
    return f"{time.monotonic() - started:.0f} s, saved in {run.folder}"


def _check_ai(report: Report, settings: Settings, smoke: bool) -> dict | None:
    from .backends.comfy_runtime import ComfyRuntime
    runtime = ComfyRuntime(settings)
    names = ["AI engine, nodes and model", "AI painting on this computer", "AI stencil on this computer"]
    status = runtime.status()
    if status.state == "not_configured":
        for name in names:
            report.add(name, SKIP, "GPU/model unavailable: no AI engine is set up")
        return dataclasses.asdict(status)
    try:
        if smoke and status.state == "stopped":
            print("  Starting the local AI engine. The first start can take a few minutes.", flush=True)
            status = runtime.start()
        if status.state == "stopped":
            for name in names:
                report.add(name, SKIP, "installed but not running; add -AI to start and test it")
        elif not status.ready:
            report.add(names[0], FAIL, status.message)
            for name in names[1:]:
                report.add(name, SKIP, "the AI engine isn't ready")
        else:
            report.add(names[0], PASS, f"ComfyUI {status.version} on {status.device}, {status.vram_gb} GB")
            if not smoke:
                for name in names[1:]:
                    report.add(name, SKIP, "add -AI to make a test picture")
            else:
                if status.checkpoint.replace("\\", "/").rsplit("/", 1)[-1] != DEFAULT_CHECKPOINT:
                    print(f"  Note: {status.checkpoint} isn't the supported model.")
                folder = paths.runtime_dir() / "validation"
                report.check(names[1], lambda: _ai_run(runtime, styles.OIL, folder), required=False)
                report.check(names[2], lambda: _ai_run(runtime, styles.STENCIL, folder), required=False)
        return dataclasses.asdict(status)
    finally:
        runtime.stop()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check the Faerie Art Lab installation")
    parser.add_argument("--json", type=Path, help="also save the report here")
    parser.add_argument("--ai", action="store_true", help="start the AI engine and make two test pictures")
    args = parser.parse_args(argv)
    settings = Settings.load()
    report = Report()
    print("Faerie Art Lab installation check")
    hardware = {}
    if report.check("Desktop window library", _gui) & report.check("Oil paint filter", _oil_available):
        report.check("Classical stencil", _stencil)
        report.check("Oil paint effect", _oil)
        report.check("Charcoal sketch", _charcoal)
        report.check("Pencil sketch", _pencil)
        report.check("Face finder", _faces)
        from .pipelines import subject
        if subject.available():
            report.check("Subject finder", _subject)
        else:
            report.add("Subject finder", SKIP, "not installed; Setup_Art_Lab.bat adds it")
        from .core import health
        hardware = health.collect(settings)
    report.check("AI workflow templates", _workflows)

    def storage():
        with tempfile.TemporaryDirectory(dir=settings.projects_root):
            pass
        return settings.projects_root

    Path(settings.projects_root).mkdir(parents=True, exist_ok=True)
    report.check("Projects folder is writable", storage)
    ai = _check_ai(report, settings, args.ai)
    if hardware:
        print(f"  Memory {hardware['ram_gb']} GB, {hardware['projects_disk_free_gb']} GB free for projects")
        print(f"  {hardware['gpu_advice']}")
        for note in hardware["notes"]:
            print(f"  Note: {note}")
    failed = [c for c in report.checks if c["status"] == FAIL]
    code = 0 if not failed else 1 if any(c["required"] for c in failed) else 2
    if args.json:
        atomic_write_json(args.json, {"checked_at": now_iso(), "exit_code": code, "checks": report.checks,
                                      "hardware": hardware, "ai": ai})
    print({0: "Everything that was checked works.", 1: "A required check failed. See the lines marked FAILED.",
           2: "Classical styles work, but the AI check failed."}[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
