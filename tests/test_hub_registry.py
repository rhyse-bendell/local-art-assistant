"""Projects and identities. No windows."""

import json
import shutil

import pytest
from hub_helpers import LEGACY, legacy_copy, snapshot
from PySide6.QtCore import QLockFile

from app.core.projects import Project
from hub.project_registry import COPY, MOVED, NeedsDecision, Registry
from hub.project_summary import DAMAGED, MISSING, HubError, summarize


def sidecar(folder):
    return json.loads((folder / "hub.json").read_text("utf-8"))


def change(file, **values):
    file.write_text(json.dumps({**json.loads(file.read_text("utf-8")), **values}), "utf-8")


def test_h03_new_project_is_an_ordinary_art_studio_project(tmp_path):
    entry = Registry().create("Faërie & Friends", tmp_path / "Mein Übungsordner mit Leerzeichen")
    project = Project.open(entry.folder)
    assert project.name == "Faërie & Friends" and project.images == []
    data = sidecar(project.folder)
    assert data["hub_project_id"] == entry.hub_project_id != project.data["project_id"]
    assert data["legacy_art_studio"]["legacy_project_id"] == project.data["project_id"]
    assert Registry().active == entry


def test_h04_registering_an_old_project_changes_nothing_in_it(tmp_path):
    folder = legacy_copy(tmp_path / "old")
    # Unfinished runs are the trap: opening the project normally rewrites them.
    for record, status in zip(sorted(folder.glob("runs/*/run.json")), ("running", "queued"), strict=True):
        change(record, status=status)
    before = snapshot(folder)
    registry = Registry()
    first = registry.register(folder)
    summary = summarize(folder)
    assert (summary.name, summary.photos, summary.unfinished, summary.completed) == ("Old Faerie", 2, 2, 0)
    assert snapshot(folder) == before
    written = snapshot(folder, skip=())
    assert set(written) - set(before) == {"hub.json"}

    assert registry.register(folder / "project.json") is first
    assert Registry().register(str(folder)).hub_project_id == first.hub_project_id
    assert snapshot(folder, skip=()) == written and len(Registry().entries) == 1


def test_summary_counts_and_survives_damage(tmp_path):
    folder = legacy_copy(tmp_path / "old")
    assert summarize(folder).completed == 2
    next(folder.glob("sources/*")).unlink()
    next(folder.glob("runs/*/run.json")).write_text("{ half", "utf-8")
    summary = summarize(folder)
    assert (summary.photos, summary.photos_missing, summary.completed, summary.unreadable) == (2, 1, 1, 1)
    (folder / "project.json").write_text("nonsense", "utf-8")
    assert summarize(folder).state == DAMAGED
    assert summarize(tmp_path / "nowhere").state == MISSING


@pytest.mark.parametrize(("contents", "message"), [
    (None, "no project.json"), ("{}", "damaged"), ("[1]", "damaged"),
    (json.dumps({"schema_version": 99, "images": [], "project_id": "a", "display_name": "x"}), "newer version")])
def test_folders_that_are_not_usable_projects_are_refused(tmp_path, contents, message):
    if contents:
        (tmp_path / "project.json").write_text(contents, "utf-8")
    registry = Registry()
    with pytest.raises(HubError, match=message):
        registry.register(tmp_path)
    assert not registry.entries and not (tmp_path / "hub.json").exists()


def test_the_last_project_is_remembered_and_never_replaced(tmp_path):
    registry = Registry()
    faerie = registry.create("Faerie", tmp_path)
    ironwood = registry.create("Ironwood", tmp_path)
    assert Registry().active == ironwood
    registry.activate(faerie.hub_project_id)
    again = Registry()
    assert again.active == faerie and again.by_recent_use()[0] == faerie
    shutil.rmtree(faerie.folder)
    assert Registry().active == faerie


def test_moved_and_copied_projects_need_an_answer(tmp_path):
    registry = Registry()
    entry = registry.create("Faerie", tmp_path / "a")
    copy = tmp_path / "copy"
    shutil.copytree(entry.folder, copy)
    with pytest.raises(NeedsDecision) as need:
        registry.register(copy)
    assert need.value.kind == COPY
    second = registry.register(copy, COPY)
    assert second.hub_project_id != entry.hub_project_id and len(registry.entries) == 2
    assert sidecar(copy)["hub_project_id"] == second.hub_project_id

    moved = tmp_path / "moved"
    shutil.move(entry.folder, moved)
    with pytest.raises(NeedsDecision) as need:
        registry.register(moved)
    assert need.value.kind == MOVED
    assert registry.register(moved, MOVED).hub_project_id == entry.hub_project_id
    assert len(registry.entries) == 2 and registry.get(entry.hub_project_id).folder == str(moved)


def test_locate_accepts_only_the_same_project(tmp_path):
    registry = Registry()
    entry = registry.create("Faerie", tmp_path / "a")
    other = registry.create("Ironwood", tmp_path / "a")
    moved = tmp_path / "moved"
    shutil.move(entry.folder, moved)
    with pytest.raises(HubError, match="different project, Ironwood"):
        registry.locate(entry.hub_project_id, other.folder)
    registry.locate(entry.hub_project_id, moved)
    assert Registry().get(entry.hub_project_id).folder == str(moved)


def test_rename_reaches_the_editor_but_not_the_folder(tmp_path):
    folder = legacy_copy(tmp_path / "old", extra_from_the_future={"keep": "me"})
    registry = Registry()
    entry = registry.register(folder)
    before = snapshot(folder, skip=("hub.json", "project.json"))
    registry.rename(entry.hub_project_id, "  Fäerie  ")
    project = Project.open(folder)
    assert project.name == sidecar(folder)["display_name"] == Registry().entries[0].name == "Fäerie"
    assert project.data["extra_from_the_future"] == {"keep": "me"} and len(project.images) == 2
    assert snapshot(folder, skip=("hub.json", "project.json")) == before and folder.is_dir()

    lock = QLockFile(str(folder / ".in_use.lock"))   # what an open editor holds
    assert lock.tryLock(0)
    with pytest.raises(HubError, match="open in Art Studio"):
        registry.rename(entry.hub_project_id, "Other")
    lock.unlock()
    with pytest.raises(HubError, match="name"):
        registry.rename(entry.hub_project_id, "  ")
    assert Project.open(folder).name == "Fäerie"


def test_removing_from_the_list_keeps_the_folder_and_identity(tmp_path):
    folder = legacy_copy(tmp_path / "old")
    registry = Registry()
    entry = registry.register(folder)
    registry.activate(entry.hub_project_id)
    before = snapshot(folder, skip=())
    registry.forget(entry.hub_project_id)
    assert registry.active is None and not Registry().entries and snapshot(folder, skip=()) == before
    assert registry.register(folder).hub_project_id == entry.hub_project_id


def test_damaged_records_are_kept_and_identity_recovers(tmp_path):
    registry = Registry()
    entry = registry.create("Faerie", tmp_path / "a")
    folder = registry.path.parent
    (tmp_path / "a").joinpath(entry.folder, "hub.json").write_text("oops", "utf-8")
    assert registry.register(entry.folder).hub_project_id == entry.hub_project_id
    registry.path.write_text("oops", "utf-8")
    fresh = Registry()
    assert "Open Existing" in fresh.problem and not fresh.entries
    assert [p.read_text("utf-8") for p in folder.glob("projects.damaged-*.json")] == ["oops"]
    assert fresh.register(entry.folder).hub_project_id == entry.hub_project_id


def test_newer_and_mismatched_records_are_left_alone(tmp_path):
    from pathlib import Path
    registry = Registry()
    entry = registry.create("Faerie", tmp_path / "a")
    file = Path(entry.folder) / "hub.json"
    change(file, hub_schema_version=2)
    text = file.read_text("utf-8")
    with pytest.raises(HubError, match="newer version"):
        registry.register(entry.folder)
    assert file.read_text("utf-8") == text
    change(file, hub_schema_version=1, legacy_art_studio={"legacy_project_id": "someone-else"})
    with pytest.raises(HubError, match="different project"):
        registry.register(entry.folder)
    change(registry.path, hub_registry_version=2)
    text = registry.path.read_text("utf-8")
    with pytest.raises(HubError, match="Start_Art_Studio"):
        Registry()
    assert registry.path.read_text("utf-8") == text


def test_the_fixture_really_is_from_before_the_hub():
    assert not list(LEGACY.rglob("hub.json"))
