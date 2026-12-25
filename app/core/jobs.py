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
from PIL import Image

from shared import lora_registry

from .. import styles
from ..backends.comfy_client import ComfyError, add_lora, add_subject_mask, build_workflow
from ..backends.comfy_runtime import ComfyRuntime
from ..faces import keep
from ..pipelines import charcoal, drawing, oil, painter, pencil, scene, stencil
from . import imaging, masks, things
from .gpu_lock import training_is_running
from .metadata import atomic_write_bytes, atomic_write_json, cached_sha256, sha256_file
from .projects import Project, ProjectError, Run

log = logging.getLogger(__name__)
MAX_SEED = 2**48
HIGH, FREE = "high", "free"
SOURCE_SIDE = 4000       # stencils crop to the subject, so more of the photo is read than is drawn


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
    from_strokes: bool = False     # start from our own painting or drawing, not the bare photo
    lora: dict | None = None       # model_id, name and strength
    fidelity: str = FREE           # HIGH: our drawing keeps some of the photo's tones, so the AI sees what the strokes stand for
    faces: int = 0                 # how closely each face is kept, 0 to 100. 0: faces aren't drawn separately

    def __post_init__(self):
        if not 0.05 <= self.denoise <= 1:
            raise ValueError("Denoise must be between 0.05 and 1.")
        if not 1 <= self.steps <= 100:
            raise ValueError("Steps must be between 1 and 100.")
        if not 1 <= self.cfg <= 20:
            raise ValueError("Prompt strength must be between 1 and 20.")
        if self.max_side not in (768, 1024):
            raise ValueError("The AI size must be 768 or 1024.")
        if self.fidelity not in (HIGH, FREE):
            raise ValueError(f"Unknown fidelity: {self.fidelity}")
        if not 0 <= self.faces <= 100:
            raise ValueError("Keeping faces true must be between 0 and 100.")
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


SETTINGS = {styles.STENCIL: stencil.StencilParams, styles.OIL: oil.OilParams, styles.CHARCOAL: charcoal.CharcoalParams,
            styles.PENCIL: pencil.PencilParams}
# How each kind of drawing is made: the code, what it says meanwhile, and the file name.
DRAWN = {styles.CHARCOAL: (charcoal, "Drawing with charcoal", "charcoal_sketch"),
         styles.PENCIL: (pencil, "Drawing with pencil", "pencil_sketch")}

PaintParams = oil.OilParams | charcoal.CharcoalParams | pencil.PencilParams


def default_ai(style: str) -> dict:
    preset = styles.AI_PRESETS[style]
    return dataclasses.asdict(AIParams(**{k: preset[k] for k in ("denoise", "cfg", "from_strokes")},
                                       **({} if style == styles.STENCIL else {"fidelity": HIGH, "faces": 70})))


def default_parameters(style: str, method: str) -> dict:
    params = dataclasses.asdict(SETTINGS[style]())
    if method == styles.AI:
        params["ai"] = default_ai(style)
    return params


def check_parameters(style: str, method: str, params: dict) -> None:
    """Raise ValueError with a readable message if the settings can't work."""
    params = dict(params)
    if method == styles.AI:
        AIParams(**params.pop("ai"))
    if style == styles.STENCIL:
        stencil.StencilParams.from_saved(params)
    else:
        SETTINGS[style](**params)


def execute(job: Job, runtime: ComfyRuntime) -> None:
    """Do the work and record the artifacts. The scheduler records the final status."""
    run, project = job.run, job.project
    job.stage("Preprocessing")
    source = _changed_photo(project, run) or project.source_path(run.data["source_image_id"])
    if not source.is_file():
        raise imaging.ImageError("the project's copy of this photo is missing")
    if not run.data.get("reference") and sha256_file(source) != run.data["source_sha256"]:
        run.log("The project's copy of this photo has changed since it was imported.")
        run.data["warnings"]["source_changed"] = "The project's copy of this photo changed since import."
    for sub in ("inputs", "intermediates", "outputs", "logs"):
        (run.folder / sub).mkdir(exist_ok=True)
    if job.uses_gpu:
        _run_ai(job, source, runtime)
    else:
        _run_classical(job, source, runtime)


def _changed_photo(project: Project, run: Run) -> Path | None:
    """The version with a changed face this run is to be made from. The original never takes its place."""
    wanted = run.data.get("reference")
    if not wanted:
        return None
    from ..faces import store          # here, because the store builds on this package
    found = store.reference(project, wanted["reference_id"])
    if not found or sha256_file(found.file) != wanted["sha256"]:
        raise ProjectError(f"The changed photo {wanted['name']} is missing or damaged, so nothing was made. The original wasn't "
                           "used instead.")
    run.log(f"Made from the changed photo {wanted['name']} ({wanted['reference_id']}), not from the original.")
    return found.file


def _run_classical(job: Job, source, runtime: ComfyRuntime) -> None:
    run = job.run
    params = run.data["parameters"]
    run.update(backend={"name": "opencv", "version": cv2.__version__, "python": platform.python_version()},
               durable=False)
    if run.data["style"] == styles.STENCIL:
        settings = stencil.StencilParams.from_saved(params)
        if run.data.get("made_from"):
            _make_cut_safe_copy(job, settings)
            return
        rgb = imaging.load_rgb(source, SOURCE_SIDE)
        mask = _subject_mask(job, settings.subject, rgb, runtime)
        job.stage("Classical processing")
        result = stencil.process(rgb, settings, SVG_TITLE, checkpoint=job.checkpoint, mask=mask)
        _save_stencil(job, result, prefix="")
        return
    full, _ = imaging.open_upright(source)
    if run.data["style"] in DRAWN:
        _run_drawing(job, full, SETTINGS[run.data["style"]](**params), runtime)
        return
    settings = oil.OilParams(**params)
    limit = painter.WORKING_SIDE if settings.technique == "strokes" else oil.WORKING_SIDE
    rgb, mask = _to_paint(job, lambda side: np.asarray(imaging.fit(imaging.flatten(full), side)), settings, limit, runtime)
    job.stage("Classical processing")
    painted, steps = oil.process(rgb, settings, job.checkpoint)
    job.stage("Saving")
    for name, image in steps.items():
        imaging.save(run.path(f"intermediates/{name}.png"), image)
    painted = _without_background(run, painted, mask, settings, "outputs/oil_paint_effect")
    imaging.save(run.path("outputs/oil_paint_effect.png"), painted)
    height, width = painted.shape[:2]
    _finish(run, "outputs/oil_paint_effect.png",
            output_size={"pixels": [width, height], "source_pixels": list(full.size),
                         "reduced_from_source": max(full.size) > limit})


def _run_drawing(job: Job, full, settings: charcoal.CharcoalParams | pencil.PencilParams, runtime: ComfyRuntime) -> None:
    run = job.run
    kind, stage, name = DRAWN[run.data["style"]]
    limit = kind.WORKING_SIDE
    rgb, mask = _to_paint(job, lambda side: np.asarray(imaging.fit(imaging.flatten(full), side)), settings, limit, runtime)
    job.stage(stage)
    alone = mask if settings.background_treatment == scene.REMOVE else None
    drawn = kind.process(rgb, settings, job.checkpoint, mask=alone)
    job.stage("Saving")
    for step, image in drawn.steps.items():
        imaging.save(run.path(f"intermediates/{step}.png"), image)
    imaging.save(run.path(f"outputs/{name}.png"), drawn.rgb)
    if drawn.clear is not None:
        imaging.save(run.path(f"outputs/{name}_transparent.png"), drawn.clear)
    height, width = drawn.rgb.shape[:2]
    _finish(run, f"outputs/{name}.png",
            output_size={"pixels": [width, height], "source_pixels": list(full.size), "reduced_from_source": max(full.size) > limit})


SVG_TITLE = "Faerie Art Lab stencil"  # no file names or people's names inside exported files


def _subject_mask(job: Job, kind: str, rgb, runtime: ComfyRuntime) -> np.ndarray | None:
    """The mask for this run. Its exact version is recorded, and a copy is kept with the result."""
    if kind == stencil.WHOLE:
        return None
    job.stage("Finding the subject")
    project, image_id = job.project, job.run.data["source_image_id"]
    chosen = (job.run.data.get("mask") or {}).get("mask_id")
    if kind == stencil.PICKED and not chosen and not masks.load(project, image_id, masks.current_id(project, image_id, kind)):
        things.identify(project, image_id, runtime, job.stage, job.canceled.is_set)
        if not job.run.data.get("subject"):
            job.run.update(subject=project.image(image_id).get("description", ""), durable=False)
    mask, record = masks.get(project, image_id, kind, rgb, chosen)
    job.run.update(mask={k: record.get(k) for k in ("mask_id", "kind", "sha256", "model", "things") if k in record}, durable=False)
    imaging.save(job.run.path("inputs/subject_mask.png"), mask)
    return mask


def _to_paint(job: Job, load, params: PaintParams, side: int, runtime: ComfyRuntime):
    """(photo to paint, mask or None): at most `side` pixels, with the background treated as chosen."""
    alone = params.needs_mask and params.background_treatment == scene.REMOVE      # it is cropped, so start with more pixels
    rgb = load(SOURCE_SIDE if alone else side)
    mask = _subject_mask(job, params.subject, rgb, runtime) if params.needs_mask else None
    rgb, mask = scene.prepare(rgb, mask, params.background_treatment, params.softness)
    if max(rgb.shape[:2]) > side:
        rgb = np.asarray(imaging.fit(Image.fromarray(rgb), side))
    if mask is not None:
        imaging.save(job.run.path("intermediates/prepared_photo.png"), rgb)
    return rgb, mask


def _without_background(run: Run, painted, mask, params: PaintParams, name: str):
    """The finished picture. If the background was to go, the subject on plain paper, and a transparent copy beside it."""
    if mask is None or params.background_treatment != scene.REMOVE:
        return painted
    kind, *_ = DRAWN.get(run.data["style"], (None,))
    painted, clear = scene.cut(painted, mask, kind.PAPERS[params.paper] if kind else (255, 255, 255))
    imaging.save(run.path(f"{name}_transparent.png"), clear)
    return painted


def _make_cut_safe_copy(job: Job, params: stencil.StencilParams) -> None:
    """Turn the line art of an earlier result into a cut-safe stencil, without drawing it again."""
    earlier = job.project.runs.get(job.run.data["made_from"])
    art_file = earlier and next((f for f in earlier.files() if f.name in ("line_art.png", "ai_line_art.png")), None)
    if art_file is None:
        raise ProjectError("The line art this should be made from is no longer in the project.")
    job.stage("Making it safe to cut")
    art = np.where(imaging.load_rgb(art_file)[..., 0] > 127, 255, 0).astype(np.uint8)
    _save_stencil(job, stencil.finish(art, params, SVG_TITLE, checkpoint=job.checkpoint), prefix="")


def _save_stencil(job: Job, result: stencil.StencilResult, prefix: str) -> None:
    run = job.run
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
        atomic_write_bytes(run.path(f"outputs/{prefix}line_art.svg"), result.svg.encode("utf-8"), durable=False)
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

    drawing_settings = mask = None
    if style == styles.STENCIL:
        drawing_settings = stencil.StencilParams.from_saved(params)
        rgb, mask = _ai_starting_picture(job, source, drawing_settings, ai, runtime)
    else:
        painting = SETTINGS[style](**params)
        if style == styles.OIL and not ai.from_strokes:       # the panel hides the paint settings then
            painting = dataclasses.replace(painting, palette="natural")
        # Faces are cut out of the photo at its best size, with the background already treated.
        full, mask = _to_paint(job, lambda side: imaging.load_rgb(source, side), painting, SOURCE_SIDE if ai.faces else ai.max_side, runtime)
        rgb = np.asarray(imaging.fit(Image.fromarray(full), ai.max_side)) if max(full.shape[:2]) > ai.max_side else full
    grow = ai.max_side / max(rgb.shape[:2])
    if grow > 1:  # SDXL draws poorly below the size it was trained at, so small photos are enlarged
        rgb = cv2.resize(rgb, None, fx=grow, fy=grow, interpolation=cv2.INTER_CUBIC)
    height, width = (max(64, round(v / 8) * 8) for v in rgb.shape[:2])  # the model works in blocks of 8
    close_ups, photo = [], rgb
    if style != styles.STENCIL and ai.faces:
        job.stage("Finding faces")
        close_ups = [(spot, keep.close_up(spot, painting, job.checkpoint)) for spot in keep.spots(full, (height, width))]
    if style == styles.OIL and ai.from_strokes:
        job.stage("Laying down brushstrokes")
        rgb, _ = oil.process(rgb, painting, job.checkpoint, side=ai.max_side)
    if style in DRAWN and ai.from_strokes:
        kind, stage, _ = DRAWN[style]
        job.stage(stage)
        alone = mask if painting.background_treatment == scene.REMOVE else None
        rgb = kind.process(rgb, painting, job.checkpoint, side=ai.max_side, mask=alone).rgb
    if style != styles.STENCIL and ai.from_strokes and ai.fidelity == HIGH:
        rgb = keep.with_tones(rgb, photo, painting)
    staged = cv2.resize(rgb, (width, height), interpolation=cv2.INTER_AREA)
    imaging.save(run.path("inputs/staged.png"), staged)

    seed = ai.seed if ai.seed is not None else random.randrange(MAX_SEED)
    mode, look = (drawing_settings.mode, drawing_settings.look) if drawing_settings else ("", "")
    positive = styles.assemble_prompt(style, run.data["user_guidance"], run.data.get("subject", ""), mode, look)
    if lora and lora.trigger_word and lora.trigger_word not in positive:
        positive = f"{lora.trigger_word}, {positive}"
    negative = ai.negative.strip() or styles.ai_words(style, mode)[1]
    client = runtime.client()
    uploaded = uploaded_mask = output = prompt_id = staged_lora = None
    faces = []
    try:
        uploaded = client.upload_image(f"{run.id}.png", imaging.encode(staged))
        workflow = build_workflow(preset["workflow"], checkpoint=status.checkpoint, image=uploaded,
                                  positive=positive, negative=negative, seed=seed, steps=ai.steps,
                                  denoise=ai.denoise, cfg=ai.cfg)
        if mask is not None and drawing_settings and drawing_settings.background_treatment == "remove":
            # The AI may work a little past the subject's edge, and leaves the white around it alone.
            reach = cv2.dilate(mask, stencil.disc(ai.max_side * 0.03))
            reach = cv2.resize(reach, (width, height), interpolation=cv2.INTER_LINEAR)
            imaging.save(run.path("inputs/ai_may_change.png"), reach)
            uploaded_mask = client.upload_image(f"{run.id}_mask.png", imaging.encode(imaging.gray_to_rgb(reach)))
            workflow = add_subject_mask(workflow, uploaded_mask)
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
        for number, (spot, start) in enumerate(close_ups, 1):
            _announce(job, f"Drawing face {number} of {len(close_ups)}")
            faces.append((spot, _draw_face(job, client, runtime, workflow, start, number, ai)))
    finally:
        _tidy(client, runtime, prompt_id, uploaded, output)
        if uploaded_mask:
            _tidy(client, runtime, None, uploaded_mask, None)
        if staged_lora:
            runtime.unstage_lora(staged_lora)
        client.close()

    raw_path = run.path("outputs/ai_raw.png")
    atomic_write_bytes(raw_path, data, durable=False)
    raw = imaging.load_rgb(raw_path)
    imaging.save(raw_path, raw)  # re-encoded, so no workflow text stays inside the file
    job.stage("Postprocessing")
    for spot, drawn in faces:
        raw = keep.set_in(raw, keep.finished(drawn, painting, job.checkpoint), spot, ai.faces, painting)
    if close_ups:
        run.update(durable=False, faces_kept={"count": len(faces), "strength": ai.faces, "denoise": keep.change_amount(ai.faces)})
    if style == styles.STENCIL:
        result = stencil.process(raw, drawing_settings, SVG_TITLE, already_drawn=True, checkpoint=job.checkpoint, mask=mask)
        _save_stencil(job, result, prefix="ai_")
    else:
        name = "outputs/ai_painting"
        finished = raw
        if style in DRAWN:
            kind, _, file = DRAWN[style]
            name = f"outputs/ai_{file}"
            finished = kind.recolored(raw, painting, stretch=not ai.from_strokes)
        finished = _without_background(run, finished, mask, painting, name)
        same = finished is raw and not faces
        if not same:
            imaging.save(run.path(f"{name}.png"), finished)
        _finish(run, "outputs/ai_raw.png" if same else f"{name}.png", output_size={"pixels": [width, height]})


def _draw_face(job: Job, client, runtime: ComfyRuntime, workflow: dict, start: np.ndarray, number: int, ai: AIParams) -> np.ndarray:
    """One face, refined by the AI at full size with the words, LoRA and seed of the whole picture."""
    run = job.run
    imaging.save(run.path(f"inputs/face_{number}.png"), start)
    uploaded = output = prompt_id = None
    try:
        uploaded = client.upload_image(f"{run.id}_face{number}.png", imaging.encode(start))
        workflow = json.loads(json.dumps(workflow))
        workflow["2"]["inputs"]["image"] = uploaded
        workflow["6"]["inputs"]["denoise"] = keep.change_amount(ai.faces)
        prompt_id = client.submit(workflow)
        data, output = client.fetch_output(client.wait(prompt_id, job.canceled.is_set))
    finally:
        _tidy(client, runtime, prompt_id, uploaded, output)
    path = run.path(f"intermediates/face_{number}.png")
    atomic_write_bytes(path, data, durable=False)
    drawn = imaging.load_rgb(path)
    imaging.save(path, drawn)            # without the workflow text
    return drawn


def _ai_starting_picture(job: Job, source, params: stencil.StencilParams, ai: AIParams, runtime: ComfyRuntime):
    """(picture, mask) for an AI stencil: the subject alone on white, already partly drawn, so the AI can't lose it."""
    photo = imaging.load_rgb(source, SOURCE_SIDE)
    mask = _subject_mask(job, params.subject, photo, runtime)
    job.stage("Preparing the subject")
    composition = drawing.compose(photo, mask, params, ai.max_side)
    job.checkpoint()
    gray = cv2.cvtColor(composition.rgb, cv2.COLOR_RGB2GRAY)
    if ai.from_strokes:
        ink, _ = drawing.draw(composition, params)
        # Mostly our drawing, with enough of the photo's tones left for the AI to see what it is.
        gray = cv2.addWeighted(255 - cv2.GaussianBlur(ink, (0, 0), 1.0), 0.65, gray, 0.35, 0)
    if composition.mask is not None and params.background_treatment == "remove":
        gray = np.where(composition.mask > 127, gray, 255).astype(np.uint8)
    return imaging.gray_to_rgb(gray), composition.mask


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
