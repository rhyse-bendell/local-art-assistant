"""Looking at a photo and cutting things out of it, in the local ComfyUI.

  look      Qwen3-VL sees the photo and lists what is in it, the subject first
  cut out   SAM 3 finds each named thing, or the thing at a point, and gives its exact shape
"""

import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .. import paths
from ..core.gpu_lock import training_is_running
from ..core.metadata import new_id, read_json

from .comfy_client import ComfyClient, ComfyError, ComfyUnavailable
from .comfy_runtime import ComfyRuntime

SETUP_HINT = "Close the app and double-click scripts\\Setup_Art_Lab.bat to add it (asked first)."
NODES = ("CLIPLoader", "TextGenerateV2", "PreviewAny", "SAM3_Detect", "SolidMask", "BatchMasksNode", "MaskToImage")
MOST_THINGS, MOST_ALIKE = 12, 12
AROUND = 4               # of one kind in the surroundings: nobody needs every leaf, and each one takes time
THRESHOLD = 0.5

QUESTION = """Look at this photo for an artist who wants to cut things out of it. Answer with JSON only, on one line, in exactly this form:
{"description": "...", "things": [{"name": "...", "main": true}, {"name": "...", "main": false}]}

description: what the photo shows, in at most 25 plain words.
things: the separate things that can be seen, at most 10, the most important first. For each:
- name: 1 to 5 plain English words, singular, that point to it without doubt, such as "girl in green dress" or "wooden staff". \
If there are several people or animals, give each its own name that tells it from the others. Many small things of one kind get \
one entry.
- main: true if it belongs to the subject, the part the photo is about, and false for the surroundings.
Give things a person wears or holds that reach beyond the body their own entry, such as wings, a hat, a backpack or a staff, and \
mark them main: true if that person is main. Leave out parts of the body, clothes that fit the body, light and shadows. After the \
subject, list the larger things around it, such as "tree", "sofa" or "wall"."""


@dataclass
class Part:
    """One thing found in the photo."""
    mask: np.ndarray                 # 255 = belongs to it; the size of the picture that was sent
    score: float | None = None       # how sure the model is, 0 to 1


@dataclass
class Seen:
    description: str = ""
    things: list[tuple[str, bool]] = field(default_factory=list)      # (name, part of the subject)
    model: str = ""


def manifest() -> dict:
    return read_json(paths.MODEL_MANIFEST)["vision_models"]


def clean_name(text: str) -> str:
    """Words SAM 3 can be asked for. Commas, colons and brackets have a meaning in its prompts."""
    return " ".join(re.sub(r"[^\w\s'&-]", " ", str(text)).split()[:8])[:60].strip()


def read_answer(text: str) -> Seen:
    """What the model listed. It is asked for JSON, and small slips such as a cut-off end are forgiven."""
    description = re.search(r'"description"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    seen, names = Seen(), set()
    if description:
        seen.description = _unescaped(description.group(1))[:300]
    for block in re.findall(r"\{[^{}]*\"name\"[^{}]*\}", text):
        name = re.search(r'"name"\s*:\s*"((?:[^"\\]|\\.)*)"', block)
        name = clean_name(_unescaped(name.group(1))) if name else ""
        if name and name.lower() not in names:
            names.add(name.lower())
            seen.things.append((name, bool(re.search(r'"main"\s*:\s*true', block, re.IGNORECASE))))
    if not seen.things:
        raise ComfyError("The AI looked at the photo but gave no usable list. Try again, or type what you want below.")
    seen.things = seen.things[:MOST_THINGS]
    if not any(main for _, main in seen.things):
        seen.things[0] = (seen.things[0][0], True)
    return seen


def _unescaped(text: str) -> str:
    try:
        return json.loads(f'"{text}"')
    except ValueError:
        return text


def look_workflow(image: str, model: str) -> dict:
    return {
        "photo": {"class_type": "LoadImage", "inputs": {"image": image}},
        "model": {"class_type": "CLIPLoader", "inputs": {"clip_name": model, "type": "stable_diffusion"}},
        "look": {"class_type": "TextGenerateV2", "inputs": {
            "clip": ["model", 0], "prompt": QUESTION, "images.image1": ["photo", 0], "max_length": 700,
            "sampling_mode": "off", "thinking": False}},
        "answer": {"class_type": "PreviewAny", "inputs": {"source": ["look", 0]}},
    }


def cut_workflow(image: str, size: tuple[int, int], model: str, names: list[str], point: tuple[int, int] | None = None,
                 around: tuple[str, ...] = ()) -> dict:
    """One search per name, or one for the thing at `point`. Each saves an empty picture, then one per thing found: ComfyUI
    can't save a batch of none. Names in `around` are surroundings, which are cut out faster and less finely."""
    flow = {
        "photo": {"class_type": "LoadImage", "inputs": {"image": image}},
        "model": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": model}},
        "none": {"class_type": "SolidMask", "inputs": {"value": 0.0, "width": size[0], "height": size[1]}},
    }
    for number, name in enumerate(names or [""]):
        find = {"model": ["model", 0], "image": ["photo", 0], "threshold": THRESHOLD, "refine_iterations": 1 if name in around else 2,
                "individual_masks": True}
        if point:
            find["positive_coords"] = json.dumps([{"x": point[0], "y": point[1]}])
        else:
            flow[f"words{number}"] = {"class_type": "CLIPTextEncode", "inputs": {
                "text": f"{name}:{AROUND if name in around else MOST_ALIKE}", "clip": ["model", 1]}}
            find["conditioning"] = [f"words{number}", 0]
        flow |= {
            f"find{number}": {"class_type": "SAM3_Detect", "inputs": find},
            f"all{number}": {"class_type": "BatchMasksNode", "inputs": {
                "masks.mask0": ["none", 0], "masks.mask1": [f"find{number}", 0]}},
            f"picture{number}": {"class_type": "MaskToImage", "inputs": {"mask": [f"all{number}", 0]}},
            f"save{number}": {"class_type": "SaveImage", "inputs": {
                "images": [f"picture{number}", 0], "filename_prefix": "faerie_art_lab/cut"}},
            f"scores{number}": {"class_type": "PreviewAny", "inputs": {"source": [f"find{number}", 1]}},
        }
    return flow


class Vision:
    """A connection to the local engine for one photo at a time. Use it in a `with` block."""

    def __init__(self, runtime: ComfyRuntime, canceled: Callable[[], bool] = lambda: False):
        self.runtime, self.canceled = runtime, canceled
        self.client: ComfyClient | None = None

    def __enter__(self) -> "Vision":
        if training_is_running():
            raise ComfyError("A LoRA is being trained on the graphics card. Wait until it's done, or stop it in Training Studio.")
        status = self.runtime.status()
        if status.state in ("stopped", "starting"):
            status = self.runtime.start()
        self.client = self.runtime.client()
        try:
            self.client.system_stats()
            lacking = self.client.missing_nodes(NODES)
            if lacking:
                raise ComfyError(f"This ComfyUI is too old to look at photos: it lacks {', '.join(lacking)}. {SETUP_HINT}")
            self.models = {"look": self._installed("text_encoders", manifest()["look"]),
                           "cut": self._installed("checkpoints", [manifest()["cut"]])}
        except ComfyError as exc:
            self.client.close()
            if isinstance(exc, ComfyUnavailable):
                raise ComfyError(status.message) from exc
            raise
        return self

    def __exit__(self, *_exc) -> None:
        self.client.close()

    def _installed(self, folder: str, wanted: list[dict]) -> str:
        """The first of the wanted models that is there. They are listed best first."""
        there = {n.replace("\\", "/").rsplit("/", 1)[-1]: n for n in self.client.models(folder)}
        return next((there[m["filename"]] for m in wanted if m["filename"] in there), "")

    def _run(self, rgb: np.ndarray, build) -> tuple[dict, list]:
        """(outputs by node, pictures saved by each `save` node in order). Leaves nothing behind in ComfyUI."""
        uploaded = prompt_id = None
        outputs: dict = {}
        data = io.BytesIO()
        Image.fromarray(rgb).save(data, "PNG", compress_level=1)
        try:
            uploaded = self.client.upload_image(f"look_{new_id(8)}.png", data.getvalue())
            prompt_id = self.client.submit(build(uploaded))
            outputs = self.client.wait(prompt_id, self.canceled).get("outputs", {})
            pictures = {name: [self.client.fetch_picture(ref) for ref in out["images"]]
                        for name, out in outputs.items() if name.startswith("save") and out.get("images")}
            return outputs, pictures
        finally:
            for ref in [i for out in outputs.values() for i in out.get("images", [])] or [None]:
                self._forget(uploaded, ref)
            if prompt_id:
                try:
                    self.client.forget(prompt_id)
                except ComfyError:
                    pass

    def _forget(self, uploaded, ref) -> None:
        try:
            if uploaded:
                self.runtime.remove_staged(uploaded, ref)
        except OSError:
            pass

    def look(self, rgb: np.ndarray) -> Seen:
        model = self.models["look"]
        if not model:
            raise ComfyError(f"The model that looks at photos isn't installed yet. {SETUP_HINT}")
        outputs, _ = self._run(rgb, lambda image: look_workflow(image, model))
        seen = read_answer("".join(outputs.get("answer", {}).get("text", [])))
        seen.model = model
        return seen

    def cut_out(self, rgb: np.ndarray, names: list[str] = (), point: tuple[int, int] | None = None,
                around: tuple[str, ...] = ()) -> list[list[Part]]:
        """For each name, or for the one point, the separate things found, surest first."""
        model = self.models["cut"]
        if not model:
            raise ComfyError(f"The model that cuts things out isn't installed yet. {SETUP_HINT}")
        size = (rgb.shape[1], rgb.shape[0])
        outputs, pictures = self._run(rgb, lambda image: cut_workflow(image, size, model, list(names), point, around))
        found = []
        for number in range(len(names) or 1):
            shapes = [np.where(np.asarray(Image.open(io.BytesIO(p)).convert("L")) > 127, 255, 0).astype(np.uint8)
                      for p in pictures.get(f"save{number}", [])[1:]]
            scores = _scores(outputs.get(f"scores{number}", {}).get("text", []))
            scores += [None] * (len(shapes) - len(scores))
            found.append([Part(mask, score) for mask, score in zip(shapes, scores, strict=False) if mask.any()])
        return found


def _scores(text: list[str]) -> list[float | None]:
    try:
        boxes = json.loads("".join(text))
        return [round(float(b["score"]), 3) for b in (boxes[0] if boxes else [])]
    except (ValueError, KeyError, TypeError):
        return []
