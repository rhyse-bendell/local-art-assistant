"""Masks in a project: kept, reused, corrected, and recorded with each result."""

import time

import numpy as np
import pytest
from conftest import CAT
from scenes import fairy

from app import styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core import masks
from app.core.jobs import Job, default_parameters
from app.core.projects import COMPLETED, FAILED, Project
from app.core.scheduler import RunScheduler
from app.pipelines import subject
from app.pipelines.stencil import AUTO, MANUAL, PERSON


@pytest.fixture
def photo(project, scene_file):
    return project.import_paths([scene_file]).added[0]


def process(settings, project, image_id, extra=None, **params):
    run = project.create_run(image_id, styles.STENCIL, styles.CLASSICAL,
                             {**default_parameters(styles.STENCIL, styles.CLASSICAL), **params}, **(extra or {}))
    scheduler = RunScheduler(ComfyRuntime(settings), lambda job: None)
    scheduler.submit([Job(project, run)])
    until = time.monotonic() + 60
    while scheduler.active() and time.monotonic() < until:
        time.sleep(0.02)
    scheduler.shutdown()
    return run


def test_a_mask_is_worked_out_once_and_kept(project, photo, known_subject):
    first, about = masks.get(project, photo, AUTO)
    again, same = masks.get(Project.open(project.folder), photo, AUTO)
    assert known_subject == [AUTO] and about == same and (first == again).all()
    masks.get(project, photo, PERSON)
    assert known_subject == [AUTO, PERSON]


def test_changing_settings_reuses_the_mask(settings, project, photo, known_subject):
    runs = [process(settings, project, photo, subject=AUTO, detail=d) for d in ("simplified", "detailed")]
    assert known_subject == [AUTO] and [r.status for r in runs] == [COMPLETED] * 2
    assert runs[0].data["mask"] == runs[1].data["mask"] and runs[0].data["mask"]["kind"] == AUTO
    assert runs[0].path("inputs/subject_mask.png").is_file()


def test_a_new_finder_model_finds_the_subject_again(project, photo, known_subject, monkeypatch):
    masks.get(project, photo, AUTO)
    newer = subject.Model(subject.model(AUTO).file, "another", 320, (0,), (1,))
    monkeypatch.setattr(subject, "model", lambda kind: newer)
    masks.get(project, photo, AUTO)
    assert known_subject == [AUTO, AUTO]


def test_a_correction_adds_a_version_and_old_results_keep_theirs(settings, project, photo, known_subject):
    whole, person = fairy()[1]["all"], fairy()[1]["person"]
    one = masks.save(project, photo, whole, MANUAL)
    first = process(settings, project, photo, {"mask": {"mask_id": one["mask_id"]}}, subject=MANUAL)
    kept = first.path("inputs/subject_mask.png").read_bytes()
    two = masks.save(project, photo, person, MANUAL)
    second = process(settings, project, photo, {"mask": {"mask_id": two["mask_id"]}}, subject=MANUAL)
    assert first.data["mask"]["mask_id"] == one["mask_id"] != second.data["mask"]["mask_id"]
    assert first.path("inputs/subject_mask.png").read_bytes() == kept
    assert (masks.load(project, photo, one["mask_id"])[0] == whole).all()
    assert (masks.get(project, photo, MANUAL)[0] == person).all()
    assert not known_subject, "a corrected mask needs no finder"


def test_damaged_or_missing_masks(settings, project, photo, known_subject):
    _, about = masks.get(project, photo, AUTO)
    (project.folder / "masks" / photo / f"{about['mask_id']}.png").write_bytes(b"broken")
    masks.get(project, photo, AUTO)
    assert known_subject == [AUTO, AUTO], "a damaged automatic mask is worked out again"
    run = process(settings, project, photo, subject=MANUAL)
    assert run.status == FAILED and "no mask of its own" in run.data["error"]


def test_without_the_models_the_message_says_what_to_do(project, photo):
    with pytest.raises(subject.SubjectError, match="Setup_Art_Lab.bat"):
        masks.get(project, photo, AUTO)


def test_person_keeps_what_touches_the_person():
    whole, core = np.zeros((2, 100, 100), np.uint8)
    whole[10:90, 20:40] = whole[40:50, 40:70] = whole[10:30, 80:95] = 255
    core[10:90, 20:40] = 255
    found = subject.attached_to(whole, core)
    assert found[45, 60] == 255 and found[20, 90] == 0


def test_the_photo_itself_is_never_changed(settings, project, known_subject):
    image_id = project.import_paths([CAT]).added[0]
    before = project.source_path(image_id).read_bytes()
    process(settings, project, image_id, subject=AUTO)
    assert project.source_path(image_id).read_bytes() == before
