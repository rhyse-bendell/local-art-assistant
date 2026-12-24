"""Replaces one face of a photo with a made-up one, in the local ComfyUI, with FLUX.2 klein 4B.

Only a square around the face is sent, and only the face's mask may change; every other pixel of the photo stays the same.
The model never sees the original face: it is reshaped by chance and blurred first, so that only the pose, the light and the
place of the features are left. The expression is read from the mesh and told in words.
"""

import dataclasses
import io
from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .. import paths
from ..backends.comfy_client import ComfyClient, ComfyError, ComfyUnavailable
from ..backends.comfy_runtime import ComfyRuntime
from ..core.gpu_lock import training_is_running
from ..core.metadata import new_id, read_json
from . import find, morph

SETUP_HINT = "Close the app and double-click scripts\\Setup_Art_Lab.bat to add it (about 8 GB, asked first)."
NODES = ("UNETLoader", "CLIPLoader", "VAELoader", "Flux2Scheduler", "ReferenceLatent", "BasicGuider", "SamplerCustomAdvanced",
         "SetLatentNoiseMask", "ConditioningZeroOut", "RandomNoise", "KSamplerSelect")
STEPS = 4                       # the number this model was made for
SIDES = (768, 1024)
PORTRAIT = 512                  # a kept person is shown to the model at this size
ROOM = 2.0                      # the square is this much larger than the face
MAX_SEED = 2**48
# Said by chance, so that each new face differs from the last and from the one that was there.
FEATURES = (
    ("a round face", "a long, narrow face", "a square jaw", "a heart-shaped face", "a broad, strong jaw", "high cheekbones",
     "soft, full cheeks"),
    ("a broad nose", "a narrow, straight nose", "a slightly hooked nose", "a small, upturned nose", "a long nose"),
    ("full lips", "thin lips", "a wide mouth", "a small mouth"),
    ("wide-set eyes", "deep-set eyes", "large, round eyes", "narrow, almond-shaped eyes", "hooded eyes"),
    ("green eyes", "dark brown eyes", "gray eyes", "blue eyes", "hazel eyes"),
    ("thick, straight eyebrows", "thin, arched eyebrows", "soft, light eyebrows"),
)


@dataclass
class SynthParams:
    seed: int
    who: str = ""                     # the user's own words, such as "a woman of about fifty with freckles"
    side: int = 1024

    def __post_init__(self):
        if self.side not in SIDES:
            raise ValueError("The size of the new face must be 768 or 1024.")
        self.who = " ".join(self.who.split())[:300]


def manifest() -> dict:
    return read_json(paths.MODEL_MANIFEST)["synthetic_face_models"]


def chance_features(seed: int) -> str:
    rng = np.random.default_rng(seed)
    return ", ".join(str(rng.choice(choices)) for choices in FEATURES)


def expression(face: find.Face) -> str:
    """The expression in words, measured on the mesh."""
    p = face.points @ face.axes.T
    size = p[find.CHIN][1] - p[find.TOP][1]
    corners = (p[61][1] + p[291][1]) / 2
    middle = (p[13][1] + p[14][1]) / 2
    lifted, opened = (middle - corners) / size, (p[14][1] - p[13][1]) / size
    words = []
    if opened > 0.036 and lifted > 0.012:
        words.append("a wide smile showing the teeth")
    elif opened > 0.055:
        words.append("the mouth open")
    elif lifted > 0.008:
        words.append("a gentle smile with closed lips")
    elif lifted < -0.010:
        words.append("a serious expression, the corners of the mouth turned down")
    else:
        words.append("a calm, relaxed expression")
    apertures = [np.linalg.norm(p[up] - p[low]) / np.linalg.norm(p[a] - p[b]) for a, b, up, low in morph.EYES]
    if max(apertures) < 0.13:
        words.append("both eyes closed")
    return " and ".join(words)


def request(seed: int, who: str, mood: str, known: bool) -> str:
    """What the model is asked for."""
    if known:
        person = "the same person as in image 2, with exactly the same facial features"
        start = f"Replace the blurred face in image 1 with the sharp, natural face of {person}"
    else:
        person = f"{who}, with {chance_features(seed)}" if who else f"a different person of the same age, with {chance_features(seed)}"
        start = f"Replace the blurred face with the sharp, natural face of {person}"
    return (f"{start}. The face has {mood}. Keep the head pose, the direction of the eyes, the hair, the skin tone, the lighting "
            "and everything else exactly the same. Realistic photograph with natural skin.")


def without_identity(crop: np.ndarray, mask: np.ndarray, face: find.Face | None, seed: int) -> np.ndarray:
    """The picture with the face reshaped by chance and blurred, so the original can't show through."""
    size = face.size if face else float(max(cv2.boundingRect((mask > 127).astype(np.uint8))[2:]))
    changed = morph.reshape(crop, face, morph.varied(seed), 1.0) if face else crop
    soft = cv2.GaussianBlur(cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=max(1, round(size * 0.035))), (0, 0), max(1.0, size * 0.015))
    blurred = cv2.GaussianBlur(changed, (0, 0), size * 0.07)
    share = soft[..., None].astype(np.float32) / 255
    return np.round(changed * (1 - share) + blurred * share).astype(np.uint8)


def workflow(models: dict, image: str, mask: str, prompt: str, seed: int, side: int, portrait: str | None = None) -> dict:
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}

    flow = {
        "model": node("UNETLoader", unet_name=models["picture"], weight_dtype="default"),
        "text": node("CLIPLoader", clip_name=models["text"], type="flux2", device="default"),
        "coder": node("VAELoader", vae_name=models["coder"]),
        "photo": node("LoadImage", image=image),
        "mask": node("LoadImageMask", image=mask, channel="red"),
        "words": node("CLIPTextEncode", clip=["text", 0], text=prompt),
        "start": node("VAEEncode", pixels=["photo", 0], vae=["coder", 0]),
        "seen": node("ReferenceLatent", conditioning=["words", 0], latent=["start", 0]),
        "masked": node("SetLatentNoiseMask", samples=["start", 0], mask=["mask", 0]),
        "noise": node("RandomNoise", noise_seed=seed),
        "sampler": node("KSamplerSelect", sampler_name="euler"),
        "steps": node("Flux2Scheduler", steps=STEPS, width=side, height=side),
        "guider": node("BasicGuider", model=["model", 0], conditioning=["seen", 0]),
        "draw": node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                     sigmas=["steps", 0], latent_image=["masked", 0]),
        "picture": node("VAEDecode", samples=["draw", 0], vae=["coder", 0]),
        "save": node("SaveImage", images=["picture", 0], filename_prefix="faerie_art_lab/face"),
    }
    if portrait:
        flow["portrait"] = node("LoadImage", image=portrait)
        flow["portrait_coded"] = node("VAEEncode", pixels=["portrait", 0], vae=["coder", 0])
        flow["seen_too"] = node("ReferenceLatent", conditioning=["seen", 0], latent=["portrait_coded", 0])
        flow["guider"]["inputs"]["conditioning"] = ["seen_too", 0]
    return flow


@dataclass
class Made:
    photo: np.ndarray              # the whole photo with the new face
    portrait: np.ndarray           # the new face with some room around it, for keeping the made-up person
    prompt: str
    problems: list[str]


class Maker:
    """A connection to the local engine. Use it in a `with` block."""

    def __init__(self, runtime: ComfyRuntime, canceled: Callable[[], bool] = lambda: False):
        self.runtime, self.canceled = runtime, canceled
        self.client: ComfyClient | None = None
        self.models: dict[str, str] = {}

    def __enter__(self) -> "Maker":
        if training_is_running():
            raise ComfyError("A LoRA is being trained on the graphics card. Wait until it's done, or stop it in Training Studio.")
        status = self.runtime.status()
        if status.state in ("stopped", "starting"):
            status = self.runtime.start()
        self.client = self.runtime.client()
        try:
            self.version = self.client.system_stats()["system"]["comfyui_version"]
            if lacking := self.client.missing_nodes(NODES):
                raise ComfyError(f"This ComfyUI is too old to make faces: it lacks {', '.join(lacking)}. {SETUP_HINT}")
            self.models = installed(self.client)
        except ComfyError as exc:
            self.client.close()
            raise ComfyError(status.message) from exc if isinstance(exc, ComfyUnavailable) else exc
        return self

    def __exit__(self, *_exc) -> None:
        self.client.close()

    def backend(self) -> dict:
        about = manifest()["picture"]
        return {"name": "comfyui", "version": self.version, "model": self.models["picture"], "model_sha256": about["sha256"],
                "steps": STEPS}

    def replace(self, rgb: np.ndarray, mask: np.ndarray, face: find.Face | None, params: SynthParams,
                portrait: np.ndarray | None = None) -> Made:
        """`mask` marks the face, `face` has its points if they are known. `portrait` shows a made-up person to use again."""
        x, y, w, h = find.around(mask, rgb.shape[:2], ROOM)
        side = params.side
        shape = (side, side)
        crop = _resized(rgb[y:y + h, x:x + w], shape)
        where = np.where(cv2.resize(mask[y:y + h, x:x + w], shape[::-1], interpolation=cv2.INTER_LINEAR) > 127, 255, 0).astype(np.uint8)
        scale = np.array([side / w, side / h, side / w])
        near = find.Face((face.points - [x, y, 0]) * scale, face.score) if face else None
        size = max(cv2.boundingRect(where)[2:])
        mood = expression(face) if face else "a natural expression"
        prompt = request(params.seed, params.who, mood, portrait is not None)
        start = without_identity(crop, where, near, params.seed)
        reach = cv2.dilate(where, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (round(size * 0.06) * 2 + 1,) * 2))
        drawn = self._run(start, reach, prompt, params, portrait)
        # The model's picture is used only where it was asked to draw, with a soft edge.
        soft = cv2.GaussianBlur(cv2.erode(reach, np.ones((3, 3), np.uint8), iterations=max(1, round(size * 0.02))), (0, 0), max(1.0, size * 0.02)).astype(np.float32) / 255
        soft = np.minimum(soft, cv2.dilate(reach, np.ones((3, 3), np.uint8)) / 255)
        soft[[0, -1], :] = soft[:, [0, -1]] = 0
        share = cv2.resize(soft, (w, h), interpolation=cv2.INTER_AREA if w < side else cv2.INTER_LINEAR)[..., None]
        new = _resized(drawn, (h, w)).astype(np.float32)
        out = rgb.copy()
        old = rgb[y:y + h, x:x + w]
        out[y:y + h, x:x + w] = np.where(share > 0, np.round(new * share + old * (1 - share)), old).astype(np.uint8)
        problems = []
        if not find.find(drawn, least=0.5):
            problems.append("No face can be recognized in the result. Try again, or correct the face's mask first.")
        return Made(out, drawn, prompt, problems)

    def _run(self, start, reach, prompt, params: SynthParams, portrait) -> np.ndarray:
        lacking = [m["title"] for k, m in manifest().items() if not self.models[k]]
        if lacking:
            raise ComfyError(f"Made-up faces need {len(lacking)} more model file{'s' * (len(lacking) > 1)}. {SETUP_HINT}")
        staged, prompt_id, output = [], None, None
        try:
            for rgb in [start, cv2.merge([reach] * 3)] + ([_resized(portrait, (PORTRAIT, PORTRAIT))] if portrait is not None else []):
                data = io.BytesIO()
                Image.fromarray(rgb).save(data, "PNG", compress_level=1)
                staged.append(self.client.upload_image(f"face_{new_id(8)}.png", data.getvalue()))
            prompt_id = self.client.submit(workflow(self.models, staged[0], staged[1], prompt, params.seed, params.side,
                                                    staged[2] if portrait is not None else None))
            data, output = self.client.fetch_output(self.client.wait(prompt_id, self.canceled))
            with Image.open(io.BytesIO(data)) as picture:
                return np.asarray(picture.convert("RGB")).copy()
        finally:
            for name in staged:
                try:
                    self.runtime.remove_staged(name, output)
                except OSError:
                    pass
                output = None
            if prompt_id:
                try:
                    self.client.forget(prompt_id)
                except ComfyError:
                    pass


def installed(client: ComfyClient) -> dict[str, str]:
    """The name ComfyUI has for each model, or an empty string if it isn't there."""
    found, folders = {}, {}
    for key, model in manifest().items():
        folder = model["folder"]
        if folder not in folders:
            folders[folder] = {n.replace("\\", "/").rsplit("/", 1)[-1]: n for n in client.models(folder)}
        found[key] = folders[folder].get(model["filename"], "")
    return found


def described(params: SynthParams) -> dict:
    return dataclasses.asdict(params)


def _resized(rgb: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    shrinking = shape[0] < rgb.shape[0]
    return cv2.resize(rgb, (shape[1], shape[0]), interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC)
