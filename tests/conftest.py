import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest
from PIL import Image

if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import paths  # noqa: E402
from app.core.projects import Project  # noqa: E402
from app.core.settings import Settings  # noqa: E402

FIXTURES = paths.FIXTURES_DIR
CAT = paths.FIXTURES_DIR / "cat.png"
COFFEE = paths.FIXTURES_DIR / "coffee.png"


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("FAERIE_ART_LAB_RUNTIME", str(tmp_path / "runtime"))


@pytest.fixture
def settings(tmp_path):
    s = Settings.load()
    s.projects_root = str(tmp_path / "projects")
    s.comfy_port = 1  # nothing listens here
    return s


@pytest.fixture
def project(tmp_path):
    return Project.create("Test project", tmp_path / "projects")


def make_photos(folder, count, size=(60, 40)):
    """Distinct small images in all three supported formats."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    files = []
    for n in range(count):
        path = folder / f"photo {n:03}{('.jpg', '.png', '.webp')[n % 3]}"
        Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), np.uint8)).save(path)
        files.append(path)
    return files


class FakeComfy:
    """A stand-in for ComfyUI's HTTP API. It tests this app's client, NOT real AI generation."""

    checkpoints = ["sd_xl_base_1.0.safetensors"]

    def __init__(self):
        self.prompts, self.uploads, self.forgotten = {}, {}, []
        self.delay, self.error, self.reject = 0.0, None, None
        self.interrupted = set()
        self.lora_dir = None
        # What the pretend photo models answer: their text, and for each name the shapes it stands for.
        self.models = {"text_encoders": ["qwen3vl_4b_fp8_scaled.safetensors"],
                       "checkpoints": ["sam3.1_multiplex_fp16.safetensors"]}
        self.answer, self.shapes, self.cuts = "", {}, {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, value, code=200, kind="application/json"):
                body = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/system_stats":
                    self.reply({"system": {"comfyui_version": "fake", "argv": []},
                                "devices": [{"name": "fake gpu", "type": "cuda", "vram_total": 12 * 2**30}]})
                elif url.path.removeprefix("/models/") in fake.models:
                    folder = url.path.removeprefix("/models/")
                    self.reply((fake.checkpoints if folder == "checkpoints" else []) + fake.models[folder])
                elif url.path == "/models/loras":
                    self.reply([f.name for f in fake.lora_dir.glob("*.safetensors")] if fake.lora_dir else [])
                elif url.path.startswith("/object_info/"):
                    self.reply({url.path.rsplit("/", 1)[1]: {}})
                elif url.path == "/queue":
                    self.reply({"queue_running": [[0, p] for p in fake.prompts if not fake.finished(p)],
                                "queue_pending": []})
                elif url.path.startswith("/history/"):
                    self.reply(fake.history(url.path.rsplit("/", 1)[1]))
                elif url.path == "/view":
                    name = parse_qs(url.query)["filename"][0]
                    self.reply(fake.picture(name), kind="image/png")
                else:
                    self.reply({}, 404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/upload/image":
                    name = re.search(rb'filename="([^"]+)"', body).group(1).decode()
                    start = body.index(b"\x89PNG")
                    fake.uploads[name] = body[start:body.index(b"IEND", start) + 8]
                    return self.reply({"name": name, "subfolder": "faerie_art_lab", "type": "input"})
                data = json.loads(body)
                if self.path == "/prompt":
                    if fake.reject:
                        return self.reply(fake.reject, 400)
                    prompt_id = f"job-{len(fake.prompts)}"
                    fake.prompts[prompt_id] = (time.monotonic(), data["prompt"])
                    return self.reply({"prompt_id": prompt_id})
                if self.path == "/interrupt":
                    fake.interrupted.add(data["prompt_id"])
                if self.path == "/history":
                    fake.forgotten += data["delete"]
                self.reply({})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def finished(self, prompt_id):
        return prompt_id in self.interrupted or time.monotonic() - self.prompts[prompt_id][0] >= self.delay

    def history(self, prompt_id):
        if prompt_id not in self.prompts or not self.finished(prompt_id):
            return {}
        if prompt_id in self.interrupted:
            messages, status = [["execution_interrupted", {}]], "error"
        elif self.error:
            messages, status = [["execution_error", self.error]], "error"
        else:
            messages, status = [], "success"
        workflow = self.prompts[prompt_id][1]
        if not messages and "answer" in workflow:
            return {prompt_id: {"outputs": {"answer": {"text": [self.answer]}}, "status": {"status_str": status, "messages": []}}}
        if not messages and "find0" in workflow:
            return {prompt_id: {"outputs": self.cut(prompt_id, workflow), "status": {"status_str": status, "messages": []}}}
        outputs = {} if messages else {"save" if "save" in workflow else "8": {"images": [
            {"filename": f"{prompt_id}.png", "subfolder": "faerie_art_lab", "type": "output"}]}}
        return {prompt_id: {"outputs": outputs, "status": {"status_str": status, "messages": messages}}}

    def cut(self, prompt_id, workflow):
        """Like the real nodes: an empty picture first, then one for each thing found."""
        photo = Image.open(BytesIO(self.uploads[workflow["photo"]["inputs"]["image"].split("/")[1]]))
        assert (workflow["none"]["inputs"]["width"], workflow["none"]["inputs"]["height"]) == photo.size
        outputs = {}
        for n in range(sum(k.startswith("find") for k in workflow)):
            name = workflow[f"words{n}"]["inputs"]["text"].split(":")[0] if f"words{n}" in workflow else "point"
            shapes = [np.zeros((photo.height, photo.width), np.uint8), *self.shapes.get(name, [])]
            files = []
            for i, shape in enumerate(shapes):
                out = BytesIO()
                Image.fromarray(shape).resize(photo.size).convert("RGB").save(out, "PNG")
                files.append({"filename": f"{prompt_id}_{n}_{i}.png", "subfolder": "faerie_art_lab", "type": "output"})
                self.cuts[files[-1]["filename"]] = out.getvalue()
            outputs[f"save{n}"] = {"images": files}
            outputs[f"scores{n}"] = {"text": [json.dumps([[{"score": 0.9}] * (len(shapes) - 1)] if name != "point" else [[]])]}
        return outputs

    def picture(self, name):
        if name in self.cuts:
            return self.cuts[name]
        return self._inverted(name)

    def _inverted(self, name):
        """The uploaded picture with its colours inverted, plus embedded text like ComfyUI adds."""
        from PIL.PngImagePlugin import PngInfo
        workflow = self.prompts[name.removesuffix(".png")][1]
        source = Image.open(BytesIO(self.uploads[workflow["2" if "2" in workflow else "photo"]["inputs"]["image"].split("/")[1]])).convert("RGB")
        info = PngInfo()
        info.add_text("prompt", "secret prompt text")
        out = BytesIO()
        Image.fromarray(255 - np.asarray(source)).save(out, "PNG", pnginfo=info)
        return out.getvalue()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_comfy(settings):
    fake = FakeComfy()
    settings.comfy_port = fake.port
    yield fake
    fake.close()


@pytest.fixture
def known_subject(monkeypatch, tmp_path):
    """Stands in for the subject finder and answers with the drawn scene's true mask, so these tests check what the app
    does with a mask. test_subject_real.py checks the real models. Returns the list of calls."""
    import cv2
    from scenes import fairy

    from app.pipelines import subject
    calls = []

    def find(rgb, kind):
        calls.append(kind)
        mask = fairy()[1]["all" if kind == subject.AUTO else "person"]
        return cv2.resize(mask, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA)

    monkeypatch.setattr(subject, "available", lambda kind=subject.AUTO: True)
    monkeypatch.setattr(subject, "find", find)
    return calls


@pytest.fixture
def scene_file(tmp_path):
    from scenes import fairy
    path = tmp_path / "fairy.png"
    Image.fromarray(fairy()[0]).save(path)
    return path
