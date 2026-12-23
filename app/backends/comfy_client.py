"""Client for a ComfyUI server on this computer. It refuses any address that isn't loopback."""

import copy
import ipaddress
import json
import logging
import time
from collections.abc import Callable

import httpx

from .. import paths
from ..core.metadata import read_json

log = logging.getLogger(__name__)

REQUIRED_NODES = ("CheckpointLoaderSimple", "LoadImage", "VAEEncode", "CLIPTextEncode",
                  "KSampler", "VAEDecode", "SaveImage")
# Setting -> (node id, node class, input) in both workflow templates.
BINDINGS = {
    "checkpoint": ("1", "CheckpointLoaderSimple", "ckpt_name"),
    "image": ("2", "LoadImage", "image"),
    "positive": ("4", "CLIPTextEncode", "text"),
    "negative": ("5", "CLIPTextEncode", "text"),
    "seed": ("6", "KSampler", "seed"),
    "steps": ("6", "KSampler", "steps"),
    "cfg": ("6", "KSampler", "cfg"),
    "denoise": ("6", "KSampler", "denoise"),
}


class ComfyError(Exception):
    """An AI backend failure, with a message fit for the user."""


class ComfyUnavailable(ComfyError):
    pass


class ComfyCanceled(Exception):
    pass


def build_workflow(template_name: str, **values) -> dict:
    workflow = copy.deepcopy(read_json(paths.WORKFLOWS_DIR / template_name))
    for key, value in values.items():
        node_id, node_class, field = BINDINGS[key]
        node = workflow.get(node_id)
        if not node or node["class_type"] != node_class or field not in node["inputs"]:
            raise ComfyError(f"The workflow {template_name} was changed: node {node_id} should be a "
                             f"{node_class} with an input called '{field}'.")
        node["inputs"][field] = value
    return workflow


def add_lora(workflow: dict, file_name: str, strength: float) -> dict:
    """Put a LoRA between the model and everything that uses it. Without this call the workflow is as it always was."""
    model = BINDINGS["checkpoint"][0]
    for node in workflow.values():
        for field, value in node["inputs"].items():
            if value in ([model, 0], [model, 1]):       # the model and its text reader, not its picture coder
                node["inputs"][field] = ["lora", value[1]]
    workflow["lora"] = {"class_type": "LoraLoader", "_meta": {"title": "LoRA"}, "inputs": {
        "model": [model, 0], "clip": [model, 1], "lora_name": file_name, "strength_model": strength,
        "strength_clip": strength}}
    return workflow


def add_subject_mask(workflow: dict, file_name: str) -> dict:
    """Let the AI change only the masked part of the picture. White in the mask file means: may change."""
    sampler, encoder = workflow[BINDINGS["denoise"][0]]["inputs"], "3"
    workflow["mask"] = {"class_type": "LoadImageMask", "_meta": {"title": "Subject mask"},
                        "inputs": {"image": file_name, "channel": "red"}}
    workflow["masked"] = {"class_type": "SetLatentNoiseMask", "_meta": {"title": "Only the subject"},
                          "inputs": {"samples": [encoder, 0], "mask": ["mask", 0]}}
    assert sampler["latent_image"] == [encoder, 0]
    sampler["latent_image"] = ["masked", 0]
    return workflow


class ComfyClient:
    def __init__(self, port: int = 8188, host: str = "127.0.0.1", transport=None):
        if not ipaddress.ip_address(host).is_loopback:
            raise ValueError("Only a ComfyUI on this computer (127.0.0.1) can be used.")
        self.base_url = f"http://{host}:{port}"
        # trust_env=False: never route local requests (photos!) through a configured proxy.
        # follow_redirects stays False so nothing can send us elsewhere.
        self._http = httpx.Client(base_url=self.base_url, trust_env=False, transport=transport,
                                  timeout=httpx.Timeout(15, connect=2))

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            response = self._http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise ComfyUnavailable(f"The local AI engine at {self.base_url} isn't responding "
                                   f"({type(exc).__name__}).") from exc
        if response.status_code >= 300:
            raise ComfyError(f"The local AI engine answered {response.status_code} to {url}"
                             f"{_explain(response)}")
        return response

    def _json(self, method: str, url: str, **kwargs):
        response = self._request(method, url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise ComfyError(f"Unexpected reply from {url}: it isn't JSON. Is something other than "
                             "ComfyUI using this port?") from exc

    # ---- inspection ----------------------------------------------------------------

    def system_stats(self) -> dict:
        stats = self._json("GET", "/system_stats")
        if not isinstance(stats, dict) or "comfyui_version" not in stats.get("system", {}):
            raise ComfyError(f"Something other than ComfyUI is answering at {self.base_url}.")
        return stats

    def checkpoints(self) -> list[str]:
        return list(self._json("GET", "/models/checkpoints"))

    def loras(self) -> list[str]:
        return self.models("loras")

    def models(self, folder: str) -> list[str]:
        return list(self._json("GET", f"/models/{folder}"))

    def missing_nodes(self, wanted=REQUIRED_NODES) -> list[str]:
        return [n for n in wanted if n not in self._json("GET", f"/object_info/{n}")]

    # ---- jobs ----------------------------------------------------------------------

    def upload_image(self, name: str, data: bytes) -> str:
        reply = self._json("POST", "/upload/image", timeout=60,
                           files={"image": (name, data, "image/png")},
                           data={"type": "input", "subfolder": "faerie_art_lab", "overwrite": "true"})
        try:
            return f"{reply['subfolder']}/{reply['name']}" if reply["subfolder"] else reply["name"]
        except (KeyError, TypeError) as exc:
            raise ComfyError("The local AI engine didn't confirm the image upload.") from exc

    def submit(self, workflow: dict) -> str:
        # Not idempotent, so never retried.
        reply = self._json("POST", "/prompt", json={"prompt": workflow, "client_id": "faerie-art-lab"})
        if not reply.get("prompt_id"):
            raise ComfyError(f"The local AI engine didn't accept the job: {json.dumps(reply)[:500]}")
        return reply["prompt_id"]

    def state(self, prompt_id: str) -> str:
        """'running', 'pending' or 'absent'."""
        queue = self._json("GET", "/queue")
        for key, name in (("queue_running", "running"), ("queue_pending", "pending")):
            if any(item[1] == prompt_id for item in queue.get(key, [])):
                return name
        return "absent"

    def busy(self) -> bool:
        return bool(self._json("GET", "/queue").get("queue_running"))

    def wait(self, prompt_id: str, canceled: Callable[[], bool] = lambda: False,
             timeout: float = 3600, poll: float = 0.5) -> dict:
        """Block until the job ends. Returns its history entry; raises on failure or cancel."""
        deadline = time.monotonic() + timeout
        misses = 0
        interrupted_at = None
        while True:
            try:
                entry = self._json("GET", f"/history/{prompt_id}").get(prompt_id)
                if entry is None and self.state(prompt_id) == "absent":
                    # It may have finished between the two calls, so look once more.
                    entry = self._json("GET", f"/history/{prompt_id}").get(prompt_id)
                    if entry is None:
                        if interrupted_at:
                            raise ComfyCanceled
                        raise ComfyError("The local AI engine lost this job (was it restarted?).")
                misses = 0
            except ComfyUnavailable:
                misses += 1  # safe to retry: these are reads
                if misses >= 4:
                    raise
                entry = None
            if entry is not None:
                if interrupted_at or _was_interrupted(entry):
                    raise ComfyCanceled
                _raise_for_error(entry)
                return entry
            if canceled() and interrupted_at is None:
                interrupted_at = time.monotonic()
                self.cancel(prompt_id)
            if interrupted_at and time.monotonic() - interrupted_at > 120:
                raise ComfyError("Cancellation was requested, but the AI engine hasn't confirmed that it stopped.")
            if time.monotonic() > deadline:
                self.cancel(prompt_id)
                raise ComfyError(f"The AI job didn't finish within {timeout / 60:.0f} minutes, so it was stopped.")
            time.sleep(poll)

    def cancel(self, prompt_id: str) -> None:
        """Remove the job from the queue, or interrupt it if it's running. Other jobs are untouched."""
        self._request("POST", "/queue", json={"delete": [prompt_id]})
        self._request("POST", "/interrupt", json={"prompt_id": prompt_id})

    def fetch_output(self, entry: dict) -> tuple[bytes, dict]:
        images = [i for out in entry.get("outputs", {}).values() for i in out.get("images", [])
                  if i.get("type") == "output"]
        if not images:
            raise ComfyError("The AI job finished without producing an image.")
        ref = {k: images[0].get(k, "") for k in ("filename", "subfolder", "type")}
        return self.fetch_picture(ref), ref

    def fetch_picture(self, ref: dict) -> bytes:
        return self._request("GET", "/view", params={k: ref.get(k, "") for k in ("filename", "subfolder", "type")},
                             timeout=60).content

    def forget(self, prompt_id: str) -> None:
        """Drop the job (and its prompt text) from ComfyUI's in-memory history."""
        self._request("POST", "/history", json={"delete": [prompt_id]})


def _explain(response: httpx.Response) -> str:
    """Readable validation errors from a rejected /prompt."""
    try:
        body = response.json()
        lines = []
        error = body.get("error")
        if isinstance(error, dict):
            lines.append(error.get("message", ""))
        for node_id, node in (body.get("node_errors") or {}).items():
            for err in node.get("errors", []):
                lines.append(f"node {node_id} ({node.get('class_type')}): {err.get('message')} {err.get('details', '')}")
        text = "; ".join(line.strip() for line in lines if line.strip())
        return f": {text[:800]}" if text else "."
    except (ValueError, AttributeError, TypeError):
        return "."


def _messages(entry: dict) -> list:
    return (entry.get("status") or {}).get("messages") or []


def _was_interrupted(entry: dict) -> bool:
    return any(m[0] == "execution_interrupted" for m in _messages(entry))


def _raise_for_error(entry: dict) -> None:
    for name, data in _messages(entry):
        if name == "execution_error":
            text = f"{data.get('exception_type', '')}: {data.get('exception_message', '')}".strip()
            if "outofmemory" in text.lower() or "out of memory" in text.lower():
                raise ComfyError("The graphics card ran out of memory. Use the 768 px size, close other apps "
                                 f"that use the GPU, or turn on low-memory mode in Settings. ({text[:300]})")
            raise ComfyError(f"The AI engine failed in {data.get('node_type', 'the workflow')}: {text[:600]}")
    if (entry.get("status") or {}).get("status_str") == "error":
        raise ComfyError("The AI engine reported an error without details. See the ComfyUI log.")
