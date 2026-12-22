"""Saving, replacing, archiving, restoring and deleting results on disk."""

import json
import os

import pytest
from conftest import CAT, COFFEE

from app import styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core import projects
from app.core.jobs import Job, JobCanceled, default_parameters
from app.core.metadata import read_json, sha256_file
from app.core.projects import (ARCHIVED, CANCELED, COMPLETED, CURRENT, FAILED, SUPERSEDED, Project, ProjectError)
from app.core.scheduler import RunScheduler
from shared.catalog import Catalog

KIND = (styles.STENCIL, styles.CLASSICAL)


@pytest.fixture
def photos(project):
    return project.import_paths([CAT, COFFEE]).added


def begin(project, image_id, replaces=None, kind=KIND):
    run = project.create_run(image_id, *kind, default_parameters(*kind), replaces=replaces)
    run.path("outputs").mkdir()
    run.path("outputs/picture.png").write_bytes(CAT.read_bytes())
    return run


def made(project, image_id, replaces=None, kind=KIND):
    run = begin(project, image_id, replaces, kind)
    project.complete_run(run, primary_artifact="outputs/picture.png")
    return run


def contents(folder):
    return {p.relative_to(folder).as_posix(): sha256_file(p) for p in folder.rglob("*") if p.is_file()}


def work(settings, project, run, execute, cancel=False):
    scheduler = RunScheduler(ComfyRuntime(settings), lambda job: None, execute)
    job = Job(project, run)
    if cancel:
        job.canceled.set()
    scheduler.submit([job])
    scheduler._queues[False].put(None)
    scheduler._threads[0].join(20)
    scheduler.shutdown(1)


def test_new_results_never_touch_earlier_ones(project, photos):
    first = made(project, photos[0])
    before = contents(first.folder)
    second = made(project, photos[0])
    assert (first.version, second.version) == (1, 2)
    assert contents(first.folder) == before and first.folder != second.folder
    assert made(project, photos[1]).version == 1, "versions count per photo"


def test_replacing_keeps_the_old_version_and_can_be_reversed(project, photos):
    old, other = made(project, photos[0]), made(project, photos[0])
    pictures = contents(old.folder / "outputs")
    new = made(project, photos[0], replaces=old.id)
    assert (old.state, new.state, other.state) == (SUPERSEDED, CURRENT, CURRENT)
    assert old.data["superseded_by"] == new.id and new.data["replaces"] == old.id and new.version == 3
    assert contents(old.folder / "outputs") == pictures
    assert [r.id for r in project.runs_for(photos[0], state=CURRENT)] == [new.id, other.id]
    project.set_state(old, CURRENT)
    project.set_state(new, ARCHIVED)
    again = Project.open(project.folder)
    assert (again.runs[old.id].state, again.runs[new.id].state) == (CURRENT, ARCHIVED), "opening must not undo a restore"


@pytest.mark.parametrize("ending", ["fails", "canceled", "canceled in the queue"])
def test_a_replacement_that_does_not_finish_changes_nothing(settings, project, photos, ending):
    old = made(project, photos[0])
    before = contents(old.folder)
    new = begin(project, photos[0], replaces=old.id)

    def execute(_job, _runtime):
        raise JobCanceled if ending == "canceled" else ValueError("broken on purpose")

    work(settings, project, new, execute, cancel=ending == "canceled in the queue")
    assert new.status == (FAILED if ending == "fails" else CANCELED)
    assert old.state == CURRENT and contents(old.folder) == before
    assert Project.open(project.folder).runs[old.id].state == CURRENT
    assert not project.replacement_problem(photos[0], *KIND, old.id), "the old result can be chosen again"


def test_a_crash_while_drawing_leaves_the_old_result_current(project, photos):
    old = made(project, photos[0])
    new = begin(project, photos[0], replaces=old.id)
    new.update(status="running")
    again = Project.open(project.folder)
    assert again.runs[new.id].status == "interrupted" and again.runs[old.id].state == CURRENT


def test_a_crash_between_the_two_writes_is_finished_on_opening(project, photos, monkeypatch):
    old = made(project, photos[0])
    new = begin(project, photos[0], replaces=old.id)
    monkeypatch.setattr(Project, "_finish_replacement", lambda self, run: (_ for _ in ()).throw(OSError("power cut")))
    project.complete_run(new, primary_artifact="outputs/picture.png")
    assert read_json(old.folder / "run.json").get("state", CURRENT) == CURRENT
    monkeypatch.undo()
    again = Project.open(project.folder)
    assert (again.runs[old.id].state, again.runs[new.id].state) == (SUPERSEDED, CURRENT)


def test_a_result_that_cannot_be_recorded_does_not_replace(settings, project, photos, monkeypatch):
    old = made(project, photos[0])
    new = begin(project, photos[0], replaces=old.id)
    write = projects.atomic_write_json

    def full(path, data, durable=True):
        if data.get("status") == COMPLETED and data.get("run_id") == new.id:
            raise OSError(28, "No space left on device")
        write(path, data, durable)

    monkeypatch.setattr(projects, "atomic_write_json", full)
    work(settings, project, new, lambda job, runtime: None)
    assert new.status == FAILED and old.state == CURRENT
    assert Project.open(project.folder).runs[old.id].state == CURRENT


def test_only_the_right_result_can_be_replaced(project, photos):
    one = made(project, photos[0])
    oil = made(project, photos[0], kind=(styles.OIL, styles.CLASSICAL))
    ai = made(project, photos[0], kind=(styles.STENCIL, styles.AI))
    for wrong in (oil, ai, made(project, photos[1])):
        with pytest.raises(ProjectError, match="another photo or type"):
            project.create_run(photos[0], *KIND, {}, replaces=wrong.id)
    count = len(project.runs)
    for target, message in ((None, "Choose which"), ("gone", "Choose which")):
        assert message in project.replacement_problem(photos[0], *KIND, target)
    waiting = begin(project, photos[0], replaces=one.id)
    assert "already being replaced" in project.replacement_problem(photos[0], *KIND, one.id)
    with pytest.raises(ProjectError, match="still running"):
        project.delete_run(one)
    with pytest.raises(ProjectError, match="still running"):
        project.set_state(one, ARCHIVED)
    project.complete_run(waiting)
    assert "already superseded" in project.replacement_problem(photos[0], *KIND, one.id)
    assert len(project.runs) == count + 1


def test_archive_restore_names_and_notes_survive_reopening(project, photos):
    run = made(project, photos[0])
    pictures = contents(run.folder / "outputs")
    project.set_state(run, ARCHIVED)
    project.annotate(run, name="  Final ", notes="Cut twice\nat 3 in")
    again = Project.open(project.folder).runs[run.id]
    assert (again.state, again.data["name"], again.data["notes"]) == (ARCHIVED, "Final", "Cut twice\nat 3 in")
    assert contents(run.folder / "outputs") == pictures


def test_delete_removes_one_result_and_never_reuses_its_number(project, photos):
    keep, gone = made(project, photos[0]), made(project, photos[0])
    before = contents(keep.folder)
    exported = project.folder / "exports" / "copy.png"
    exported.write_bytes(b"exported")
    project.delete_run(gone)
    assert not gone.folder.exists() and not (project.folder / ".deleting").exists()
    assert contents(keep.folder) == before and exported.is_file()
    again = Project.open(project.folder)
    assert set(again.runs) == {keep.id} and made(again, photos[0]).version == 3


def test_delete_that_is_blocked_deletes_nothing(project, photos, monkeypatch):
    run = made(project, photos[0])
    before = contents(run.folder)

    def in_use(*_):
        raise PermissionError("in use")

    monkeypatch.setattr(type(run.folder), "rename", in_use)
    with pytest.raises(ProjectError, match="nothing was deleted"):
        project.delete_run(run)
    assert contents(run.folder) == before and run.id in project.runs


def test_an_interrupted_delete_is_finished_on_opening(project, photos):
    run = made(project, photos[0])
    trash = project.folder / ".deleting"
    trash.mkdir()
    os.rename(run.folder, trash / run.id)
    again = Project.open(project.folder)
    assert not trash.exists() and run.id not in again.runs


def test_projects_from_earlier_versions_open_unchanged(project, photos, tmp_path):
    """Records without any of the new fields load, get version numbers, and aren't rewritten."""
    runs = [made(project, photos[0]) for _ in range(3)]
    for index, run in enumerate(runs):
        data = read_json(run.folder / "run.json")
        for new in ("version", "state"):
            data.pop(new, None)
        data["created_at"] = f"2026-12-0{index + 1}T10:00:00+00:00"
        data["parameters"] = {"detail": "balanced", "width_mm": 76.2, "min_detail_mm": 1.0, "balance": 0, "cut_safe": True,
                              "islands": "bridge", "background": "transparent"}
        (run.folder / "run.json").write_text(json.dumps(data))
    before = contents(project.folder)
    again = Project.open(project.folder)
    assert [again.runs[r.id].version for r in runs] == [1, 2, 3]
    assert all(r.state == CURRENT for r in again.runs.values())
    assert contents(project.folder) == before, "opening an older project must not change it"
    new = made(again, photos[0], replaces=runs[1].id)
    assert new.version == 4 and again.runs[runs[1].id].state == SUPERSEDED
    again.delete_run(new)
    assert [Project.open(project.folder).runs[r.id].version for r in runs] == [1, 2, 3]


def test_an_older_app_can_still_read_new_projects(project, photos):
    made(project, photos[0], replaces=made(project, photos[0]).id)
    data = read_json(project.folder / "project.json")
    assert data["schema_version"] == 1
    assert all(read_json(project.folder / r)["schema_version"] == 1 for r in data["runs"])


def test_library_follows_replaced_and_deleted_results(project, photos, tmp_path):
    """The Project Library reads the same folder and must not lose or keep the wrong things."""
    old = made(project, photos[0])
    for run in (old, new := made(project, photos[0], replaces=old.id)):
        run.update(artifacts=["outputs/picture.png"])
    library = Catalog(project.folder)
    library.scan_art_studio()
    known = {a["path"] for a in library.assets()}
    assert {f"runs/{r.id}/outputs/picture.png" for r in (old, new)} <= known
    project.delete_run(new)
    library.scan_art_studio()
    there = {a["path"] for a in library.assets()}
    library.close()
    assert f"runs/{old.id}/outputs/picture.png" in there and f"runs/{new.id}/outputs/picture.png" not in there
