"""The shared catalog and the Library (L01 to L06)."""

import json
import os
import shutil
import sqlite3
import time

import numpy as np
import pytest
from hub_helpers import legacy_copy, snapshot
from PIL import Image

from app.core.projects import MAX_IMAGES, Project
from project_library.details import describe
from project_library.main_window import LibraryWindow
from project_library.send import send_to_art_studio
from shared import analysis, catalog as catalog_module
from shared.catalog import ARTWORK, MISSING, PHOTO, REFERENCE, STENCIL, SVG, Catalog, CatalogError

SKIP = ("hub.json", "assets.sqlite", "assets.sqlite-wal", "assets.sqlite-shm")


def pictures(folder, count, size=(48, 32)):
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(3)
    files = []
    for n in range(count):
        files.append(folder / f"photo {n:04}.jpg")
        Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), np.uint8)).save(files[-1])
    return files


@pytest.fixture
def folder(tmp_path):
    return legacy_copy(tmp_path / "faerie")


@pytest.fixture
def catalog(folder):
    c = Catalog(folder)
    yield c
    c.close()


def art_studio_files(folder):
    return {k: v for k, v in snapshot(folder, SKIP).items() if not k.startswith("library")}


def test_l02_l04_index_is_repeatable_and_shows_where_results_came_from(folder, catalog):
    before = art_studio_files(folder)
    analysis.refresh(catalog)
    assert catalog.counts() == {PHOTO: 2, ARTWORK: 1, STENCIL: 1, SVG: 1}
    first = catalog.rows("SELECT * FROM assets ORDER BY asset_id")
    links = catalog.rows("SELECT * FROM asset_links ORDER BY 1, 2")
    analysis.refresh(catalog)
    assert catalog.rows("SELECT * FROM assets ORDER BY asset_id") == first
    assert catalog.rows("SELECT * FROM asset_links ORDER BY 1, 2") == links
    assert art_studio_files(folder) == before
    assert all(a["analyzed"] and analysis.thumbnail_file(folder, a["asset_id"]).is_file() for a in first)

    painting = catalog.assets(kinds=(ARTWORK,))[0]
    facts = dict(describe(catalog, painting))
    assert facts["Made from"] == "cat.jpg" and facts["Method"] == "Classical" and facts["Note"] == "soft light"
    cat = catalog.assets(kinds=(PHOTO,), text="cat")[0]
    assert {a["kind"] for a in catalog.related(cat["asset_id"])[1]} == {ARTWORK, STENCIL, SVG}
    assert [a["kind"] for a in catalog.assets(text="soft light")] == [ARTWORK]


def test_l04_unknown_history_is_called_unknown(folder):
    record = next(folder.glob("runs/*oil*/run.json"))
    data = json.loads(record.read_text("utf-8")) | {"source_image_id": "gone", "method": "ai"}
    record.write_text(json.dumps(data), "utf-8")
    c = Catalog(folder)
    c.scan_art_studio()
    facts = dict(describe(c, c.assets(kinds=(ARTWORK,))[0]))
    assert facts["Made from"].startswith("unknown") and facts["Seed"] == facts["Prompt"] == "unknown"
    c.close()


def test_references_are_not_copied_and_inner_folders_are_only_searched_when_asked(tmp_path, folder, catalog):
    outside = tmp_path / "Fotos ü"
    pictures(outside, 3)
    pictures(outside / "inner", 2)
    (outside / "notes.txt").write_text("x")
    before = snapshot(outside)
    assert catalog.add_references([outside]) == {"added": 3, "known": 0, "ignored": 1}
    assert catalog.add_references([outside], recursive=True) == {"added": 2, "known": 3, "ignored": 1}
    analysis.refresh(catalog)
    assert snapshot(outside) == before and catalog.counts()[PHOTO] == 7
    # The project's own files can't be added as if they were outside photos.
    assert catalog.add_references([folder], recursive=True)["added"] == 0


def test_l03_moved_photos_are_reported_and_can_be_located(tmp_path, catalog):
    outside = tmp_path / "out"
    files = pictures(outside, 3)
    catalog.add_references([outside])
    analysis.refresh(catalog)
    shutil.move(outside, tmp_path / "elsewhere")
    analysis.refresh(catalog)
    lost = catalog.assets(availability=MISSING)
    assert len(lost) == 3
    one = next(a for a in lost if a["name"] == files[0].name)
    with pytest.raises(CatalogError, match="isn't the same picture"):
        catalog.relocate(one["asset_id"], tmp_path / "elsewhere" / files[1].name)
    catalog.relocate(one["asset_id"], tmp_path / "elsewhere" / files[0].name)
    assert catalog.relocate_folder(str(outside), str(tmp_path / "elsewhere")) == 2
    assert not catalog.assets(availability=MISSING)


def test_l05_projects_do_not_mix(tmp_path, folder, catalog):
    other = Catalog(legacy_copy(tmp_path / "ironwood", project_id="other"))
    shared = pictures(tmp_path / "out", 1)
    for c in (catalog, other):
        c.add_references(shared)
        analysis.refresh(c)
    mine = catalog.assets(storage=REFERENCE)[0]
    catalog.set_tag(catalog.tag_id("Pose", "standing"), [mine["asset_id"]], True)
    assert catalog.project_id != other.project_id and not other.tags()
    catalog.forget([mine["asset_id"]])
    assert other.assets(storage=REFERENCE) and shared[0].is_file()
    other.close()


def test_l06_sending_uses_art_studios_import_and_limit(tmp_path, folder, catalog):
    files = pictures(tmp_path / "out", MAX_IMAGES)
    before = snapshot(tmp_path / "out")
    with pytest.raises(CatalogError, match="room for 98 more"):
        send_to_art_studio(folder, files)
    assert len(Project.open(folder).images) == 2
    catalog.add_references(files[:3])
    sent = send_to_art_studio(folder, files[:3])
    assert (sent.added, sent.already, sent.problems) == (3, 0, [])
    assert send_to_art_studio(folder, files[:1]).already == 1
    analysis.refresh(catalog)
    assert snapshot(tmp_path / "out") == before and len(Project.open(folder).images) == 5
    copy = next(a for a in catalog.assets(kinds=(PHOTO,), storage="managed") if a["name"] == files[0].name)
    assert [a["role"] for a in catalog.related(copy["asset_id"])[0]] == ["copy_of"]


def test_removing_is_only_for_outside_photos_and_never_deletes_files(tmp_path, catalog):
    files = pictures(tmp_path / "out", 1)
    catalog.add_references(files)
    catalog.scan_art_studio()
    everything = [a["asset_id"] for a in catalog.assets()]
    assert catalog.forget(everything) == 1 and files[0].is_file() and catalog.counts()[PHOTO] == 2


def test_changed_and_broken_photos(tmp_path, catalog):
    good, bad = pictures(tmp_path / "out", 2)
    bad.write_bytes(b"not a picture")
    catalog.add_references([good, bad])
    analysis.refresh(catalog)
    assert [a["name"] for a in catalog.assets(availability="unreadable")] == [bad.name]
    first = next(a for a in catalog.assets() if a["name"] == good.name)
    Image.new("RGB", (99, 50), "red").save(good)
    os.utime(good, (time.time() + 5,) * 2)
    analysis.refresh(catalog)
    again = catalog.asset(first["asset_id"])
    assert again["width"] == 99 and again["sha256"] != first["sha256"]


def test_similar_photos_are_grouped(tmp_path, catalog):
    from conftest import CAT, COFFEE
    image = Image.open(CAT).convert("RGB")
    image.save(tmp_path / "a.jpg", quality=95)
    image.resize((300, 200)).save(tmp_path / "b.jpg", quality=60)
    Image.open(COFFEE).convert("RGB").save(tmp_path / "c.jpg")
    catalog.add_references([tmp_path / n for n in ("a.jpg", "b.jpg", "c.jpg")])
    analysis.analyze_new(catalog)
    names = {a["asset_id"]: a["name"] for a in catalog.assets()}
    groups = analysis.similar_groups(catalog.assets(storage=REFERENCE))
    assert [sorted(names[i] for i in g) for g in groups] == [["a.jpg", "b.jpg"]]


def test_damaged_newer_and_older_libraries(folder, monkeypatch):
    c = Catalog(folder)
    c.scan_art_studio()
    c.close()
    monkeypatch.setattr(catalog_module, "MIGRATIONS", [catalog_module.SCHEMA_1, "ALTER TABLE assets ADD COLUMN extra TEXT;"])
    c = Catalog(folder)
    assert "extra" in c.assets()[0] and len(c.assets()) == 5
    c.close()
    backups = list((folder / "library").glob("assets.before-v2-*.sqlite"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 5
    db.close()
    monkeypatch.undo()
    with pytest.raises(CatalogError, match="newer version"):
        Catalog(folder)
    (folder / "library" / "assets.sqlite").write_bytes(b"garbage" * 1000)
    c = Catalog(folder)
    assert "damaged" in c.problem and list((folder / "library").glob("assets.damaged-*.sqlite"))
    c.scan_art_studio()
    assert len(c.assets()) == 5
    c.close()


@pytest.fixture
def library(qtbot, settings, folder):
    settings.save()
    w = LibraryWindow(folder)
    w.warnings = []
    w.warn = lambda title, text: w.warnings.append(text)
    w.confirm = lambda title, text: True
    qtbot.addWidget(w)
    w.show()
    qtbot.waitUntil(lambda: not w.tasks, timeout=30000)
    yield w
    w.close()


def test_l01_a_thousand_photos_stay_responsive(qtbot, library, tmp_path):
    files = pictures(tmp_path / "many", 1200)
    library.add_photos([tmp_path / "many"])
    gaps, last, partial = [], time.monotonic(), 0
    while library.tasks:
        qtbot.wait(5)
        bar = library.grid.verticalScrollBar()
        bar.setValue((bar.value() + 400) % max(1, bar.maximum()))
        gaps.append(time.monotonic() - last)
        last = time.monotonic()
        partial += 0 < len(library.grid.assets.assets) and bool(library.tasks)
    assert len(library.grid.assets.assets) == 5 + len(files) and partial
    assert max(gaps) < 1.0, f"the window froze for {max(gaps):.2f} s"
    assert len(Project.open(library.folder).images) == 2
    library.search.setText("0777")
    qtbot.waitUntil(lambda: len(library.grid.assets.assets) == 1, timeout=3000)


def test_library_window_filters_details_and_sending(qtbot, library, tmp_path):
    names = lambda: [a["name"] for a in library.grid.assets.assets]  # noqa: E731
    library.show_box.setCurrentText("Paintings")
    library.reload()
    assert names() == ["Oil Paint Effect"]
    library.grid.selectAll()
    assert "Made from" in library.details.toPlainText() and "cat.jpg" in library.details.toPlainText()
    library.buttons["related"].click()
    assert sorted(names()) == ["Oil Paint Effect", "cat.jpg"] and library.back.isVisible()
    library.back.click()

    library.show_box.setCurrentText("Photos left in their folders")
    library.add_photos(pictures(tmp_path / "out", 2))
    qtbot.waitUntil(lambda: not library.tasks, timeout=20000)
    library.grid.selectAll()
    assert library.buttons["send"].isEnabled() and library.buttons["forget"].isEnabled()
    library.buttons["send"].click()
    qtbot.waitUntil(lambda: not library.tasks, timeout=20000)
    assert len(Project.open(library.folder).images) == 4 and not library.warnings
    library.grid.selectAll()
    library.buttons["forget"].click()
    assert not names() and len(list((tmp_path / "out").iterdir())) == 2
