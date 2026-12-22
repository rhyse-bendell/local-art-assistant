"""Training Studio's photo work (T01 to T06). None of it needs a graphics card or a trainer."""

import json
import shutil
import subprocess
import sys

import pytest
from hub_helpers import legacy_copy, snapshot
from PIL import Image
from PySide6.QtCore import Qt
from test_library import pictures

from app import paths
from shared import analysis
from shared.catalog import EXCLUDE, HOLDOUT, TRAIN, Catalog, CatalogError
from training_studio import datasets
from training_studio.curate import NO_TAGS
from training_studio.main_window import DATASET, PHOTOS, TAGS, TrainingWindow


@pytest.fixture
def folder(tmp_path):
    return legacy_copy(tmp_path / "faerie")


@pytest.fixture
def photos(tmp_path):
    return pictures(tmp_path / "my photos", 12, (900, 800))


@pytest.fixture
def open_window(qtbot, folder):
    opened = []

    def make():
        w = TrainingWindow(folder)
        w.warnings, w.answer = [], True
        w.warn = lambda title, text: w.warnings.append(text)
        w.confirm = lambda title, text: w.answer
        opened.append(w)
        qtbot.addWidget(w)
        w.show()
        settle(qtbot, w)
        return w

    yield make
    for w in opened:
        if not w.is_closed:
            w.close()


def settle(qtbot, w):
    qtbot.waitUntil(lambda: not w.tasks, timeout=60000)


def pick(w, *names):
    grid = w.curate.grid
    grid.select([a["asset_id"] for a in grid.assets.assets if a["name"] in names])
    assert len(grid.selected()) == len(names)


def tag_item(w, label):
    tree = w.curate.tree
    for g in range(tree.topLevelItemCount()):
        group = tree.topLevelItem(g)
        for i in range(group.childCount()):
            if group.child(i).text(0).split(" (")[0] == label:
                return group.child(i)
    raise AssertionError(label)


def click_tag(qtbot, w, label, on=True):
    tag_item(w, label).setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
    qtbot.wait(20)


def labels(w, name):
    return [t["label"] for t in w.catalog.rows(
        "SELECT label FROM asset_tags JOIN tags USING (tag_id) JOIN assets USING (asset_id) WHERE name = ? "
        "ORDER BY position", (name,))]


def test_t01_t02_t03_photos_tags_and_states_persist_with_undo(qtbot, open_window, photos):
    before = snapshot(photos[0].parent)
    w = open_window()
    w.add_photos([photos[0].parent])
    settle(qtbot, w)
    assert w.curate.count.text() == "14 of 14"

    w.steps.setCurrentIndex(TAGS)
    a, b, c = (p.name for p in photos[:3])
    pick(w, a, b, c)
    click_tag(qtbot, w, "forest")
    click_tag(qtbot, w, "smiling")
    pick(w, a)
    click_tag(qtbot, w, "forest", False)
    w.curate.new_tag("My tags", "blue wings")
    assert labels(w, a) == ["smiling", "blue wings"] and labels(w, b) == ["smiling", "forest"]
    pick(w, a, b)
    assert tag_item(w, "forest").checkState(0) == Qt.CheckState.PartiallyChecked
    click_tag(qtbot, w, "forest")
    w.undo()
    assert "forest" not in labels(w, a) and "forest" in labels(w, b)      # undo only touches what changed
    w.undo()
    w.undo()
    assert labels(w, a) == ["smiling", "forest"]

    w.new_dataset("Faerie", "faer1_subject")
    w.steps.setCurrentIndex(DATASET)
    assert len(w.curate.grid.selected()) == 2                              # the selection carries over
    pick(w, a, b)
    w.curate.state_buttons[TRAIN].click()
    pick(w, c)
    w.curate.state_buttons[HOLDOUT].click()
    pick(w, a)
    w.curate.state_buttons[EXCLUDE].click()
    w.undo()
    w.close()

    again = open_window()                                                  # as after Return to Hub, or a restart
    assert again.dataset_box.currentText() == "Faerie"
    states = datasets.states(again.catalog, again.dataset_id)
    names = {x["asset_id"]: x["name"] for x in again.catalog.assets()}
    assert {names[k]: v for k, v in states.items()} == {a: TRAIN, b: TRAIN, c: HOLDOUT}
    assert labels(again, b) == ["smiling", "forest"]
    again.curate.show_box.setCurrentIndex(again.curate.show_box.findData(NO_TAGS))
    again.curate.reload()
    assert len(again.curate.grid.assets.assets) == 11
    assert snapshot(photos[0].parent) == before


def test_captions_are_drafts_until_approved_and_notes_stay_private(qtbot, open_window, photos):
    w = open_window()
    w.add_photos(photos[:3])
    settle(qtbot, w)
    w.new_dataset("Faerie", "faer1_subject")
    w.steps.setCurrentIndex(TAGS)
    a, b, _c = (p.name for p in photos[:3])
    pick(w, a, b)
    click_tag(qtbot, w, "forest")
    click_tag(qtbot, w, "best shot")
    w.curate.draft_button.click()
    pick(w, a)
    assert w.curate.caption.toPlainText() == "forest"                      # "best shot" is for sorting only
    assert w.curate.written.text() == "Written as: faer1_subject, forest"
    w.curate.caption.setPlainText("a girl with wings,  forest")
    w.curate.note.setPlainText("taken at Anna's house")
    w.curate.approve_button.click()
    assert "Approved" in w.curate.caption_state.text()
    pick(w, b)                                                             # typed text is kept without a Save button
    w.curate.caption.setPlainText("trees")
    pick(w, a)
    row = {r["name"]: r for r in w.catalog.assets()}
    assert (row[a]["caption"], row[a]["caption_reviewed"]) == ("a girl with wings, forest", 1)
    assert (row[b]["caption"], row[b]["caption_reviewed"]) == ("trees", 0)
    assert row[a]["note"] == "taken at Anna's house"
    w.curate.caption.setPlainText("something else")                        # an edit needs approval again
    pick(w, b)
    assert w.catalog.asset(row[a]["asset_id"])["caption_reviewed"] == 0
    w.undo()
    assert w.catalog.asset(row[a]["asset_id"])["caption"] == "a girl with wings, forest"

    w.steps.setCurrentIndex(DATASET)
    pick(w, a, b)
    w.curate.state_buttons[TRAIN].click()
    assert "1 captions haven't been approved" in w.curate.findings.toPlainText()
    assert not w.curate.make_button.isEnabled()


def ready_dataset(catalog, photos, holdout=2):
    catalog.add_references(photos)
    analysis.refresh(catalog)
    dataset = datasets.create(catalog, "Faerie", "faer1_subject")
    rows = [a for a in catalog.assets(newest_first=False) if a["storage_mode"] == "reference"]
    forest = catalog.tag_id("Environment", "forest")
    catalog.set_tag(forest, [r["asset_id"] for r in rows], True)
    for asset_id, text in datasets.caption_from_tags(catalog, [r["asset_id"] for r in rows]).items():
        catalog.set_text(asset_id, caption=text, caption_reviewed=1, note="PRIVATE")
    datasets.set_state(catalog, dataset, [r["asset_id"] for r in rows[:-holdout]], TRAIN)
    datasets.set_state(catalog, dataset, [r["asset_id"] for r in rows[-holdout:]], HOLDOUT)
    return dataset, rows


def test_t04_t05_versions_match_the_choices_and_never_change(folder, photos):
    exif = Image.Exif()
    exif[0x010E] = "secret place"
    with Image.open(photos[0]) as image:
        copy = image.copy()
    copy.save(photos[0], exif=exif)
    originals = snapshot(photos[0].parent)
    catalog = Catalog(folder)
    dataset, rows = ready_dataset(catalog, photos)
    first = datasets.make_version(catalog, dataset)
    base = datasets.folder_of(catalog, datasets.get(catalog, dataset))
    v1 = base / "v001"
    assert sorted(p.name for p in v1.iterdir()) == ["holdout", "manifest.json", "train"]
    assert len(list((v1 / "train").glob("*.png"))) == 10 and len(list((v1 / "holdout").glob("*.txt"))) == 2
    assert {t.read_text("utf-8") for t in v1.rglob("*.txt")} == {"faer1_subject, forest"}
    assert "PRIVATE" not in (v1 / "manifest.json").read_text("utf-8")
    assert not any(b"secret place" in p.read_bytes() for p in v1.rglob("*.png"))
    assert datasets.verify_version(v1) == first

    kept = snapshot(v1)
    catalog.set_text(rows[0]["asset_id"], caption="a new caption")
    datasets.update(catalog, dataset, "other_word", "photo of {trigger}, {caption}")
    datasets.set_state(catalog, dataset, [rows[1]["asset_id"]], EXCLUDE)
    second = datasets.make_version(catalog, dataset)
    assert (second["version"], len(second["photos"])) == (2, 11)
    assert second["photos"][0]["caption"] == "photo of other_word, a new caption"
    assert snapshot(v1) == kept and snapshot(photos[0].parent) == originals
    (v1 / "train" / "0001.txt").write_text("changed", "utf-8")
    with pytest.raises(CatalogError, match="changed"):
        datasets.verify_version(v1)
    assert datasets.verify_version(base / "v002") == second

    shutil.rmtree(base / "v002")                    # a number is never used twice
    assert datasets.make_version(catalog, dataset)["version"] == 3
    photos[2].write_bytes(photos[3].read_bytes())
    with pytest.raises(CatalogError, match="has changed since"):
        datasets.make_version(catalog, dataset)
    assert sorted(p.name for p in base.iterdir()) == ["v001", "v003"]      # nothing half-made is left
    catalog.close()


def test_checks_find_lookalikes_blur_and_missing_photos(folder, photos, tmp_path):
    catalog = Catalog(folder)
    Image.effect_mandelbrot((900, 800), (-2, -1.5, 1, 1.5), 60).convert("RGB").save(photos[0])
    with Image.open(photos[0]) as image:
        smaller = image.resize((450, 400))
    smaller.save(photos[-1])
    Image.linear_gradient("L").resize((900, 800)).convert("RGB").save(photos[1])
    dataset, _rows = ready_dataset(catalog, photos)
    photos[4].unlink()
    catalog.check_references()
    found = datasets.check(catalog, dataset)
    assert any("can't be read or found: photo 0004.jpg" in p for p in found.problems)
    text = "\n".join(found.warnings)
    assert "both Train and Holdout: photo 0000.jpg, photo 0011.jpg" in text
    assert "may be blurry: photo 0001.jpg" in text and "Only 10" not in text
    with pytest.raises(CatalogError):
        datasets.make_version(catalog, dataset)
    with pytest.raises(CatalogError):
        datasets.create(catalog, "Another", "two words")
    catalog.close()


def test_versions_are_made_from_the_window_without_a_trainer(qtbot, open_window, folder, photos):
    catalog = Catalog(folder)
    ready_dataset(catalog, photos)
    catalog.close()
    w = open_window()
    assert w.steps.currentIndex() == PHOTOS
    w.steps.setCurrentIndex(DATASET)
    assert w.curate.make_button.isEnabled(), w.curate.findings.toPlainText()
    w.curate.make_button.click()
    settle(qtbot, w)
    assert w.curate.version_list.item(0).text().startswith("Version 1: 10 train, 2 holdout")
    assert not w.warnings
    w.curate.review_button.click()
    w.curate.end_review()


def test_training_studio_does_not_load_the_editor_or_a_trainer():
    code = ("import sys, json, training_studio.main_window; print(json.dumps([m for m in sys.modules if m in "
            "('app.main_window', 'torch', 'diffusers', 'transformers')]))")
    done = subprocess.run([sys.executable, "-c", code], cwd=paths.REPO_ROOT, capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == []
