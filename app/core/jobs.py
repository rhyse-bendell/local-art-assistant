"""What a single run does, from source photo to saved artifacts."""

import dataclasses
import json
import logging
import platform
import random
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

import cv2
import numpy as np

from shared import lora_registry

from .. import styles
from ..backends.comfy_client import ComfyError, add_lora, build_workflow
from ..backends.comfy_runtime import ComfyRuntime
from ..pipelines import oil, painter, stencil
from . import imaging
from .gpu_lock import training_is_running
from .metadata import atomic_write_bytes, atomic_write_json, cached_sha256, sha256_file
from .projects import Project, Run

log = logging.getLogger(__name__)
MAX_SEED = 2**48


class JobCanceled(Exception):
    pass


@dataclass
class AIParams:
    denoise: float = 0.45
    steps: int = 24
    seed: int | None = None        # None: choose at random, then record it
    max_side: int = 1024
    negative: str = ""             # empty: the style's preset
    cfg: float = 7.0               # how strictly to follow the prompt
    from_strokes: bool = False     # paintings: start from the brushstroke version, not the bare photo
    lora: dict | None = None       # model_id, name and strength

    def __post_init__(self):
        if not 0.05 <= self.denoise <= 1:
            raise ValueError("Denoise must be between 0.05 and 1.")
        if not 1 <= self.steps <= 100:
            raise ValueError("Steps must be between 1 and 100.")
        if not 1 <= self.cfg <= 20:
            raise ValueError("Prompt strength must be between 1 and 20.")
        if self.max_side not in (768, 1024):
            raise ValueError("The AI size must be 768 or 1024.")
        if self.lora is not None and not (self.lora.get("model_id") and 0 <= self.lora.get("strength", -1) <= 2):
            raise ValueError("The LoRA's strength must be between 0 and 2.")


@dataclass
class Job:
    project: Project
    run: Run
    canceled: Event = field(default_factory=Event)
    notify: object = None          # callable(job), set by the scheduler

    @property
    def uses_gpu(self) -> bool:
        return self.run.data["method"] == styles.AI

    def stage(self, name: str) -> None:
        self.checkpoint()
        self.run.log(name)
        self.run.update(stage=name, durable=False)
        if self.notify:
            self.notify(self)

    def checkpoint(self) -> None:
        if self.canceled.is_set():
            raise JobCanceled


def default_ai(style: str) -> dict:
    preset = styles.AI_PRESETS[style]
    return dataclasses.asdict(AIParams(**{k: preset[k] for k in ("denoise", "cfg", "from_strokes")}))


def default_parameters(style: str, method: str) -> dict:
    params = dataclasses.asdict(stencil.StencilParams() if style == styles.STENCIL else oil.OilParams())
    if method == styles.AI:
        params["ai"] = default_ai(style)
    return params


def check_parameters(style: str, method: str, params: dict) -> None:
    """Raise ValueError with a readable message if the settings can't work."""
    params = dict(params)
    if method == styles.AI:
        AIParams(**params.pop("ai"))
    if style == styles.STENCIL:
        stencil.StencilParams(**params)
    else:
        oil.OilParams(**params)


def execute(job: Job, runtime: ComfyRuntime) -> None:
    """Do the work and record the artifacts. The scheduler records the final status."""
    run, project = job.run, job.project
    job.stage("Preprocessing")
    source = project.source_path(run.data["source_image_id"])
    if not source.is_file():
        raise imaging.ImageError("the project's copy of this photo is missing")
    if sha256_file(source) != run.data["source_sha256"]:
        run.log("The project's copy of this photo has changed since it was imported.")
        run.data["warnings"]["source_changed"] = "The project's copy of this photo changed since import."
    for sub in ("inputs", "intermediates", "outputs", "logs"):
        (run.folder / sub).mkdir(exist_ok=True)
    if job.uses_gpu:
        _run_ai(job, source, runtime)
    else:
        _run_classical(job, source)


def _run_classical(job: Job, source) -> None:
    run = job.run
    params = run.data["parameters"]
    run.update(backend={"name": "opencv", "version": cv2.__version__, "python": platform.python_version()},
               durable=False)
    if run.data["style"] == styles.STENCIL:
        rgb = imaging.load_rgb(source, stencil.WORKING_SIDE)
        job.stage("Classical processing")
        _save_stencil(job, rgb, stencil.StencilParams(**params), prefix="")
        return
    full, _ = imaging.open_upright(source)
    settings = oil.OilParams(**params)
    limit = painter.WORKING_SIDE if settings.technique == "strokes" else oil.WORKING_SIDE
    rgb = np.asarray(imaging.fit(imaging.flatten(full), limit))
    job.stage("Classical processing")
    painted, steps = oil.process(rgb, settings, job.checkpoint)
    job.stage("Saving")
    for name, image in steps.items():
        imaging.save(run.path(f"intermediates/{name}.png"), image)
    imaging.save(run.path("outputs/oil_paint_effect.png"), painted)
    height, width = painted.shape[:2]
    _finish(run, "outputs/oil_paint_effect.png",
            output_size={"pixels": [width, height], "source_pixels": list(full.size),
                         "reduced_from_source": max(full.size) > limit})


def _save_stencil(job: Job, rgb, params: stencil.StencilParams, prefix: str) -> None:
    run = job.run
    title = "Faerie Art Lab stencil"  # no file names or people's names inside exported files
    result = stencil.process(rgb, params, title, already_drawn=bool(prefix), checkpoint=job.checkpoint)
    job.stage("Saving")
    dpi = result.size["dpi"]
    for name, image in result.intermediates.items():
        imaging.save(run.path(f"intermediates/{name}.png"), image)
    line = f"outputs/{prefix}line_art.png"
    imaging.save(run.path(line), result.line_art, dpi)
    primary = line
    if result.cut_safe is not None:
        base = f"outputs/{prefix}stencil_cut_safe"
        primary = f"{base}.png"
        imaging.save(run.path(primary), result.cut_safe, dpi)
        imaging.save(run.path(f"{base}_transparent.png"), stencil.transparent(result.cut_safe), dpi)
        atomic_write_bytes(run.path(f"{base}.svg"), result.svg.encode("utf-8"), durable=False)
    else:
        imaging.save(run.path(f"outputs/{prefix}line_art_transparent.png"),
                     stencil.transparent(result.line_art), dpi)
    run.log(f"Stencil checks: {json.dumps(result.warnings)}")
    _finish(run, primary, output_size=result.size, warnings={**run.data["warnings"], **result.warnings})


def _finish(run: Run, primary: str, **extra) -> None:
    artifacts = [p.relative_to(run.folder).as_posix() for p in run.files()]
    run.update(artifacts=artifacts, primary_artifact=primary, durable=False, **extra)


def _run_ai(job: Job, source, runtime: ComfyRuntime) -> None:
    run = job.run
    style = run.data["style"]
    preset = styles.AI_PRESETS[style]
    params = dict(run.data["parameters"])
    ai = AIParams(**params.pop("ai"))
    if training_is_running():
        raise ComfyError("A LoRA is being trained on the graphics card. Wait until it's done, or stop it in Training Studio.")
    status = runtime.status()
    if not status.ready:
        raise ComfyError(status.message)
    lora = None
    if ai.lora:      # everything about it is checked here, before the graphics card has anything to do
        job.stage("Checking the LoRA")
        checkpoint = checkpoint_file(runtime, status.checkpoint)
        lora = lora_registry.find(job.project.folder, ai.lora["model_id"], ai.lora["name"],
                                  lora_registry.checkpoint_family(checkpoint) if checkpoint else lora_registry.SDXL)

    rgb = imaging.load_rgb(source, ai.max_side)
    grow = ai.max_side / max(rgb.shape[:2])
    if grow > 1:  # SDXL draws poorly below the size it was trained at, so small photos are enlarged
        rgb = cv2.resize(rgb, None, fx=grow, fy=grow, interpolation=cv2.INTER_CUBIC)
    height, width = (max(64, round(v / 8) * 8) for v in rgb.shape[:2])  # the model works in blocks of 8
    if style == styles.OIL and ai.from_strokes:
        job.stage("Laying down brushstrokes")
        rgb, _ = oil.process(rgb, oil.OilParams(**params), job.checkpoint, side=ai.max_side)
    staged = cv2.resize(rgb, (width, height), interpolation=cv2.INTER_AREA)
    imaging.save(run.path("inputs/staged.png"), staged)

    seed = ai.seed if ai.seed is not None else random.randrange(MAX_SEED)
    positive = styles.assemble_prompt(style, run.data["user_guidance"], run.data.get("subject", ""))
    if lora and lora.trigger_word and lora.trigger_word not in positive:
        positive = f"{lora.trigger_word}, {positive}"
    negative = ai.negative.strip() or preset["negative"]
    client = runtime.client()
    uploaded = output = prompt_id = staged_lora = None
    try:
        uploaded = client.upload_image(f"{run.id}.png", imaging.encode(staged))
        workflow = build_workflow(preset["workflow"], checkpoint=status.checkpoint, image=uploaded,
                                  positive=positive, negative=negative, seed=seed, steps=ai.steps,
                                  denoise=ai.denoise, cfg=ai.cfg)
        if lora:
            staged_lora = runtime.stage_lora(lora.file, lora.model_id, client)
            workflow = add_lora(workflow, staged_lora, ai.lora["strength"])
            run.data["parameters"]["ai"]["lora"] = {
                **ai.lora, "family": lora.family, "sha256": lora.sha256, "trigger_word": lora.trigger_word,
                "from_project": lora.project or None}
        sampler = workflow["6"]["inputs"]
        atomic_write_json(run.path("workflow_api.json"), workflow, durable=False)
        run.update(
            durable=False, effective_prompt=positive, positive_prompt=positive, negative_prompt=negative,
            seed=seed, denoise=ai.denoise, steps=ai.steps, cfg=sampler["cfg"], sampler=sampler["sampler_name"],
            scheduler=sampler["scheduler"], resolution=[width, height], workflow_file="workflow_api.json",
            staged_file=uploaded, checkpoint_name=status.checkpoint,
            checkpoint_sha256=checkpoint_hash(runtime, status.checkpoint),
            backend={"name": "comfyui", "version": status.version, "device": status.device,
                     "owned_by_app": status.owned})
        atomic_write_json(run.path("logs/comfy_status.json"), dataclasses.asdict(status), durable=False)
        job.checkpoint()
        prompt_id = client.submit(workflow)
        run.update(prompt_id=prompt_id, durable=False)
        _announce(job, "AI generating")
        entry = client.wait(prompt_id, job.canceled.is_set)
        data, output = client.fetch_output(entry)
    finally:
        _tidy(client, runtime, prompt_id, uploaded, output)
        if staged_lora:
            runtime.unstage_lora(staged_lora)
        client.close()

    raw_path = run.path("outputs/ai_raw.png")
    atomic_write_bytes(raw_path, data, durable=False)
    raw = imaging.load_rgb(raw_path)
    imaging.save(raw_path, raw)  # re-encoded, so no workflow text stays inside the file
    job.stage("Postprocessing")
    if style == styles.STENCIL:
        _save_stencil(job, raw, stencil.StencilParams(**params), prefix="ai_")
    else:
        _finish(run, "outputs/ai_raw.png", output_size={"pixels": [width, height]})


def _announce(job: Job, name: str) -> None:
    """Report a stage without the cancel check: once submitted, wait() handles cancellation."""
    job.run.log(name)
    job.run.update(stage=name, durable=False)
    if job.notify:
        job.notify(job)


def _tidy(client, runtime, prompt_id, uploaded, output) -> None:
    """Remove the temporary copies made for ComfyUI. A failure here never hides the real result."""
    try:
        if uploaded:
            runtime.remove_staged(uploaded, output)
        if prompt_id:
            client.forget(prompt_id)
    except (ComfyError, OSError) as exc:
        log.info("Temporary ComfyUI files were not cleaned up: %s", exc)


def checkpoint_hash(runtime: ComfyRuntime, name: str) -> str | None:
    """SHA-256 of the model file. None if the file isn't ours to read."""
    file = checkpoint_file(runtime, name)
    return cached_sha256(file) if file and runtime.owned else None


def checkpoint_file(runtime: ComfyRuntime, name: str) -> Path | None:
    install = runtime.installation()
    file = install and install.checkpoints_dir / name.replace("\\", "/")
    return file if file and file.is_file() else None
