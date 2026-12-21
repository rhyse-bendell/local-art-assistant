import socket
import threading
import time

import numpy as np
import pytest
from conftest import CAT, COFFEE, make_photos
from PIL import Image

from app import styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core.export import ExportOptions, export_run
from app.core.jobs import Job, default_parameters
from app.core.metadata import sha256_file
from app.core.projects import CANCELED, COMPLETED, FAILED, Project
from app.core.scheduler import RunScheduler


@pytest.fixture
def scheduler(settings):
    s = RunScheduler(ComfyRuntime(settings), lambda job: None)
    yield s
    s.shutdown()


def finish(scheduler, timeout=90):
    deadline = time.monotonic() + timeout
    while scheduler.active():
        assert time.monotonic() < deadline, "jobs didn't finish"
        time.sleep(0.02)


def job(project, image_id, style=styles.STENCIL, method=styles.CLASSICAL, **changes):
    params = {**default_parameters(style, method), **changes}
    return Job(project, project.create_run(image_id, style, method, params, "bold shapes"))


def test_a09_batch_of_five_in_both_styles(project, scheduler, tmp_path):
    ids = project.import_paths(make_photos(tmp_path / "in", 5, (300, 200))).added
    jobs = [job(project, i, style) for style in (styles.STENCIL, styles.OIL) for i in ids]
    scheduler.submit(jobs)
    finish(scheduler)
    assert [j.run.status for j in jobs] == [COMPLETED] * 10
    assert len({j.run.folder for j in jobs}) == 10
    assert all(j.run.primary_output().is_file() for j in jobs)
    assert all((j.run.folder / "logs" / "process.log").is_file() for j in jobs)


def test_a11_rerun_makes_a_new_folder(project, scheduler):
    image_id = project.import_paths([CAT]).added[0]
    first = job(project, image_id, detail="simplified")
    scheduler.submit([first])
    finish(scheduler)
    before = {p: sha256_file(p) for p in first.run.files()}
    second = job(project, image_id, detail="detailed")
    scheduler.submit([second])
    finish(scheduler)
    assert first.run.folder != second.run.folder
    assert before == {p: sha256_file(p) for p in first.run.files()}


def test_a12_reopen_shows_everything(project, scheduler):
    image_id = project.import_paths([CAT]).added[0]
    done = job(project, image_id)
    scheduler.submit([done])
    finish(scheduler)
    project.save()
    again = Project.open(project.folder)
    run = again.runs[done.run.id]
    assert run.data == done.run.data and run.data["user_guidance"] == "bold shapes"
    assert run.data["effective_prompt"] is None  # classical never claims to follow a prompt
    assert run.primary_output().is_file() and again.source_path(image_id).is_file()
    assert all((run.folder / a).is_file() for a in run.data["artifacts"])


def test_a13_export_copies_without_overwriting(project, scheduler, tmp_path):
    image_id = project.import_paths([CAT]).added[0]
    stencil, oil = job(project, image_id), job(project, image_id, styles.OIL)
    scheduler.submit([stencil, oil])
    finish(scheduler)
    source = sha256_file(project.source_path(image_id))
    options = ExportOptions(jpg=True, suffix="Winter Napkin")
    out = tmp_path / "out"
    names = [p.name for run in (stencil.run, oil.run) for p in export_run(project, run, out, options)]
    base = "cat_stencil_classical_winter-napkin"
    assert names == [f"{base}.svg", f"{base}_transparent.png", f"{base}.png",
                     "cat_oil_classical_winter-napkin.png", "cat_oil_classical_winter-napkin.jpg"]
    export_run(project, stencil.run, out, options)
    assert (out / f"{base} (2).svg").is_file()
    with Image.open(out / f"{base}.png") as png:
        assert png.info["dpi"][0] == pytest.approx(png.width / 3, abs=0.1)   # prints 3 inches wide
    with Image.open(out / f"{base}_transparent.png") as png:
        assert png.mode == "RGBA" and set(np.unique(png.getchannel("A"))) == {0, 255}
    assert sha256_file(project.source_path(image_id)) == source


def test_a14_one_damaged_photo_doesnt_stop_the_rest(project, scheduler):
    ids = project.import_paths([CAT, COFFEE]).added
    project.source_path(ids[0]).write_bytes(b"damaged later")
    jobs = [job(project, i) for i in ids]
    scheduler.submit(jobs)
    finish(scheduler)
    assert [j.run.status for j in jobs] == [FAILED, COMPLETED]
    assert "can't be read" in jobs[0].run.data["error"]


def test_a15_cancel_keeps_finished_work(project, scheduler, tmp_path):
    ids = project.import_paths(make_photos(tmp_path / "in", 8, (300, 200))).added
    jobs = [job(project, i) for i in ids]
    scheduler.submit(jobs)
    while jobs[1].run.status != COMPLETED:
        time.sleep(0.01)
    scheduler.cancel_all()
    finish(scheduler)
    statuses = [j.run.status for j in jobs]
    assert statuses[:2] == [COMPLETED] * 2 and statuses[-1] == CANCELED
    assert set(statuses) == {COMPLETED, CANCELED}
    assert jobs[0].run.primary_output().is_file()


def test_a16_classical_work_opens_no_connections(project, scheduler, monkeypatch):
    calls = []
    monkeypatch.setattr(socket.socket, "connect", lambda self, address: calls.append(address))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: calls.append(a) or [])
    ids = project.import_paths([CAT]).added
    jobs = [job(project, ids[0]), job(project, ids[0], styles.OIL)]
    scheduler.submit(jobs)
    finish(scheduler)
    assert [j.run.status for j in jobs] == [COMPLETED] * 2 and calls == []


def test_cpu_work_continues_while_the_gpu_queue_is_busy(settings, project):
    release = threading.Event()

    def execute(item, runtime):
        if item.uses_gpu:
            assert release.wait(20)

    s = RunScheduler(ComfyRuntime(settings), lambda j: None, execute)
    image_id = project.import_paths([CAT]).added[0]
    ai, classical = job(project, image_id, method=styles.AI), job(project, image_id)
    s.submit([ai, classical])
    while classical.run.status != COMPLETED:
        time.sleep(0.01)
    assert ai.run.status == "running"
    release.set()
    finish(s)
    s.shutdown()
    assert ai.run.status == COMPLETED
