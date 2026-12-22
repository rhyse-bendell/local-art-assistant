"""The AI client against a fake server. Passing here says nothing about real AI output."""

import json
import time

import cv2
import httpx
import numpy as np
import pytest
from conftest import CAT
from test_scheduler import finish, job

from app import styles
from app.backends.comfy_client import ComfyClient, ComfyError, build_workflow
from app.backends.comfy_runtime import ComfyRuntime, find_installation
from app.core.metadata import read_json
from app.core.projects import CANCELED, COMPLETED, FAILED
from app.core.scheduler import RunScheduler
from app.pipelines.stencil_validation import island_count


@pytest.fixture
def lab(settings, project, fake_comfy):
    scheduler = RunScheduler(ComfyRuntime(settings), lambda j: None)
    image_id = project.import_paths([CAT]).added[0]
    yield fake_comfy, scheduler, lambda *a, **k: job(project, image_id, *a, **k)
    scheduler.shutdown()


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "8.8.8.8"])
def test_only_this_computer_is_allowed(host):
    with pytest.raises(ValueError):
        ComfyClient(8188, host)


def test_proxies_are_ignored(monkeypatch, fake_comfy):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    assert ComfyClient(fake_comfy.port).system_stats()["system"]["comfyui_version"] == "fake"


def test_ai_stencil_records_everything(lab):
    fake, scheduler, new = lab
    ai = new(styles.STENCIL, styles.AI)
    scheduler.submit([ai])
    finish(scheduler)
    run = ai.run
    assert run.status == COMPLETED, run.data["error"]
    for name in ("ai_raw.png", "ai_line_art.png", "ai_stencil_cut_safe.png", "ai_stencil_cut_safe.svg"):
        assert (run.folder / "outputs" / name).is_file()
    d = run.data
    assert d["effective_prompt"].startswith("bold shapes, ") and d["user_guidance"] == "bold shapes"
    assert isinstance(d["seed"], int) and d["checkpoint_name"] == "sd_xl_base_1.0.safetensors"
    assert [d[k] for k in ("denoise", "steps", "sampler")] == [0.45, 24, "dpmpp_2m"]
    sent = read_json(run.folder / "workflow_api.json")
    assert sent == fake.prompts[d["prompt_id"]][1]
    assert sent["6"]["inputs"]["seed"] == d["seed"] and sent["4"]["inputs"]["text"] == d["effective_prompt"]
    assert all(side % 8 == 0 for side in d["resolution"])
    assert fake.forgotten == [d["prompt_id"]]
    from app.core.imaging import load_rgb
    assert island_count(load_rgb(run.primary_output())[..., 0]) == 0
    assert b"secret prompt text" not in (run.folder / "outputs" / "ai_raw.png").read_bytes()


def test_guidance_reaches_only_ai(lab):
    _, scheduler, new = lab
    both = [new(styles.OIL, styles.CLASSICAL), new(styles.OIL, styles.AI)]
    scheduler.submit(both)
    finish(scheduler)
    assert both[0].run.data["effective_prompt"] is None
    assert "bold shapes" in both[1].run.data["effective_prompt"]


def test_ai_painting_starts_from_the_brushwork(lab, project):
    fake, scheduler, new = lab
    project.images[0]["description"] = "a tabby cat"
    ai = new(styles.OIL, styles.AI)
    scheduler.submit([ai])
    finish(scheduler)
    d = ai.run.data
    assert ai.run.status == COMPLETED, d["error"]
    assert d["effective_prompt"].startswith("a tabby cat, bold shapes, impressionist")
    assert (d["denoise"], d["cfg"]) == (0.38, 6.0)
    from app.core.imaging import load_rgb
    staged = load_rgb(ai.run.path("inputs/staged.png"))
    photo = cv2.resize(load_rgb(CAT), staged.shape[1::-1])
    assert np.abs(staged.astype(int) - photo.astype(int)).mean() > 4
    assert max(staged.shape) == 1024


@pytest.mark.parametrize(("error", "expected"), [
    ({"exception_type": "torch.OutOfMemoryError", "exception_message": "CUDA out of memory"}, "768 px"),
    ({"node_type": "KSampler", "exception_type": "RuntimeError", "exception_message": "boom"}, "KSampler: RuntimeError: boom"),
])
def test_engine_errors_are_explained_and_the_queue_continues(lab, error, expected):
    fake, scheduler, new = lab
    fake.error = error
    first = new(styles.OIL, styles.AI)
    scheduler.submit([first])
    finish(scheduler)
    assert first.run.status == FAILED and expected in first.run.data["error"]
    fake.error = None
    second = new(styles.OIL, styles.AI)
    scheduler.submit([second])
    finish(scheduler)
    assert second.run.status == COMPLETED


def test_validation_errors_name_the_node(lab):
    fake, scheduler, new = lab
    fake.reject = {"error": {"message": "Prompt outputs failed validation"}, "node_errors": {
        "1": {"class_type": "CheckpointLoaderSimple", "errors": [{"message": "Value not in list", "details": "ckpt"}]}}}
    ai = new(styles.OIL, styles.AI)
    scheduler.submit([ai])
    finish(scheduler)
    assert ai.run.status == FAILED and "node 1 (CheckpointLoaderSimple): Value not in list" in ai.run.data["error"]


def test_cancel_interrupts_only_our_job(lab):
    fake, scheduler, new = lab
    fake.delay = 60
    running, waiting = new(styles.OIL, styles.AI), new(styles.OIL, styles.AI)
    scheduler.submit([running, waiting])
    while not fake.prompts:
        time.sleep(0.01)
    scheduler.cancel_all()
    finish(scheduler, 20)
    assert running.run.status == waiting.run.status == CANCELED
    assert fake.interrupted == {running.run.data["prompt_id"]} and len(fake.prompts) == 1


def test_a20_server_vanishes_mid_job(lab):
    fake, scheduler, new = lab
    fake.delay = 60
    ai, classical = new(styles.OIL, styles.AI), new(styles.OIL, styles.CLASSICAL)
    scheduler.submit([ai, classical])
    while not fake.prompts:
        time.sleep(0.01)
    fake.close()
    finish(scheduler, 60)
    assert ai.run.status == FAILED and "isn't responding" in ai.run.data["error"]
    assert classical.run.status == COMPLETED


def test_missing_model_is_explained(settings, fake_comfy):
    fake_comfy.checkpoints = ["other.safetensors"]
    status = ComfyRuntime(settings).status()
    assert not status.ready and "isn't installed" in status.message


def test_port_used_by_another_program(settings):
    def other(request):
        return httpx.Response(200, text="<html>hello</html>")

    client = ComfyClient(8188, transport=httpx.MockTransport(other))
    with pytest.raises(ComfyError, match="other than ComfyUI"):
        client.system_stats()


def test_no_engine_configured(settings):
    status = ComfyRuntime(settings).start()
    assert status.state == "not_configured" and not status.ready


def test_our_launch_command_stays_local(settings, tmp_path):
    for name in ("python_embeded/python.exe", "ComfyUI/main.py"):
        (tmp_path / "p" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "p" / name).write_text("")
    install = find_installation(str(tmp_path / "p" / "ComfyUI"))
    command = ComfyRuntime(settings).command(install)
    assert command[command.index("--listen") + 1] == "127.0.0.1"
    assert {"--offline", "--disable-all-custom-nodes", "--disable-auto-launch"} <= set(command)


def test_stop_leaves_other_peoples_servers_alone(settings, fake_comfy):
    runtime = ComfyRuntime(settings)
    assert runtime.status().ready and not runtime.owned
    runtime.stop()
    assert runtime.status().ready


def test_changed_template_is_detected(monkeypatch, tmp_path):
    from app import paths
    name = styles.AI_PRESETS[styles.OIL]["workflow"]
    workflow = read_json(paths.WORKFLOWS_DIR / name)
    workflow["6"]["class_type"] = "Other"
    (tmp_path / name).write_text(json.dumps(workflow))
    monkeypatch.setattr(paths, "WORKFLOWS_DIR", tmp_path)
    with pytest.raises(ComfyError, match="was changed"):
        build_workflow(name, seed=1)
