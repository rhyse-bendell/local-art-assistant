"""Saving modes, the list of results, masks and presets, used through the real window."""

import numpy as np
import pytest
from conftest import CAT, COFFEE
from PySide6.QtCore import QPoint, QPointF, Qt
from scenes import fairy
from test_gui import idle, make_window, start

from app import styles
from app.core import masks
from app.core.export import ExportOptions
from app.core.metadata import sha256_file
from app.core.projects import ARCHIVED, CURRENT, SUPERSEDED
from app.pipelines.stencil import AUTO, MANUAL, WHOLE
from app.widgets.mask_editor import REMOVE


@pytest.fixture
def window(qtbot, settings, tmp_path, known_subject):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [CAT, COFFEE])
    w.controls.choose_subject(WHOLE)
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    w.asked = []
    yield w
    w.close()


def choose(w, mode):
    w.controls.save_mode.setCurrentIndex(w.controls.save_mode.findData(mode))
    w.controls.saving_changed.emit()


def go(qtbot, w):
    count = w.process_selected()
    idle(qtbot, w)
    return count


def files(run):
    return {p.name: sha256_file(p) for p in run.files()}


def test_new_is_the_default_and_never_overwrites(qtbot, window):
    w = window
    assert w.save_mode() == "new" and "creates new results" in w.controls.save_note.text()
    go(qtbot, w)
    first = next(iter(w.project.runs.values()))
    before = files(first)
    assert go(qtbot, w) == 1 and len(w.project.runs) == 2
    assert files(first) == before and first.state == CURRENT
    assert w.results.table.rowCount() == 2 and w.results.table.item(0, 1).text() == "2"


def test_replace_needs_a_target_and_says_which(qtbot, window):
    w = window
    go(qtbot, w)
    old = next(iter(w.project.runs.values()))
    choose(w, "replace")
    assert "not chosen yet" in w.controls.save_note.text()
    w.ask_targets = lambda slots, chosen: w.asked.append(slots)          # closes the question without an answer
    assert w.process_selected() == 0 and w.asked and len(w.project.runs) == 1, "nothing is guessed"
    w.results.select(old.id)
    w.results.buttons["target"].click()
    note = w.controls.save_note.text()
    assert "Replaces Detailed stencil, version 1" in note and "cat" in note and "can be restored" in note
    assert go(qtbot, w) == 1
    new = next(r for r in w.project.runs.values() if r is not old)
    assert (old.state, new.state) == (SUPERSEDED, CURRENT) and new.data["replaces"] == old.id
    assert "version 2" in w.controls.save_note.text(), "the next one replaces the new version, not the old one"
    assert w.results.table.rowCount() == 1
    w.results.show_old.setChecked(True)
    assert w.results.table.rowCount() == 2
    w.results.select(old.id)
    w.results.buttons["restore"].click()
    assert old.state == CURRENT


def test_replace_a_batch_and_both_methods_one_by_one(qtbot, settings, fake_comfy, tmp_path, known_subject):
    """Two photos, two methods: four separate targets. The AI picture comes from the fake server."""
    w = make_window(qtbot, settings)
    qtbot.waitUntil(lambda: w.ai.ready, timeout=10000)
    start(qtbot, w, tmp_path, [CAT, COFFEE])
    w.controls.choose_subject(WHOLE)
    w.controls.method_buttons.button(2).setChecked(True)
    w.gallery.check_all(True)
    assert go(qtbot, w) == 4
    old = {r.kind: r for r in w.project.runs.values()}
    asked = []

    def answer(slots, chosen):
        asked.extend(slots)
        return {slot: runs[0].id for slot, _name, runs in slots}

    w.ask_targets = answer
    choose(w, "replace")
    assert go(qtbot, w) == 4
    assert len(asked) == len(old) == 4 and all({r.kind for r in runs} == {slot} for slot, _name, runs in asked)
    assert all(r.state == SUPERSEDED for r in old.values())
    for run in (r for r in w.project.runs.values() if r.state == CURRENT):
        assert run.data["replaces"] == old[run.kind].id
    w.controls.three.setChecked(True)
    assert w.process_selected() == 0 and "Three strengths" in w.warnings[-1]
    w.close()


def test_one_missing_target_stops_the_whole_batch(qtbot, window):
    w = window
    go(qtbot, w)
    w.gallery.check_all(True)
    choose(w, "replace")
    w.ask_targets = lambda slots, chosen: {slot: runs[0].id for slot, _name, runs in slots if runs}
    assert w.process_selected() == 0 and len(w.project.runs) == 1
    assert "Nothing was started" in w.warnings[-1]


def test_ask_every_time_and_remember(qtbot, window):
    w = window
    answers = [None, ("new", False), ("new", True)]
    w.ask_saving = lambda text: w.asked.append(text) or answers.pop(0)
    choose(w, "ask")
    assert [go(qtbot, w) for _ in range(4)] == [0, 1, 1, 1]
    assert len(w.asked) == 3, "the last run used the remembered answer"


def test_save_mode_for_one_project_or_all(qtbot, window, settings, tmp_path):
    w = window
    w.controls.save_here.setChecked(True)
    choose(w, "ask")
    assert w.project.data["save_mode"] == "ask" and settings.save_mode == "new"
    folder = w.project.folder
    assert w.create_project("Another", tmp_path / "projects")
    assert w.save_mode() == "new" and not w.controls.save_here.isChecked()
    assert w.open_project(folder)
    assert w.save_mode() == "ask" and w.controls.save_mode.currentData() == "ask" and w.controls.save_here.isChecked()


def test_archive_delete_name_and_notes(qtbot, window):
    w = window
    go(qtbot, w), go(qtbot, w)
    new, old = w.project.runs_for(w.gallery.current_id())
    answers = {"Name": "Napkin", "Notes": "Cut at 3 in"}
    w.ask_text = lambda title, label, value, long=False: answers[title]
    w.results.select(old.id)
    w.results.buttons["rename"].click()
    w.results.select(old.id)
    w.results.buttons["notes"].click()
    assert "Napkin" in w.results.table.item(1, 0).text() and w.results.table.item(1, 6).text() == "Cut at 3 in"
    w.results.select(old.id)
    w.results.buttons["archive"].click()
    assert old.state == ARCHIVED and w.results.table.rowCount() == 1 and old.folder.is_dir()
    assert w.runs_in_scope("all") == [new] or old not in w.runs_in_scope("all"), "archived results aren't exported with the rest"
    w.confirm = lambda title, text: w.asked.append(text)               # answers No
    w.results.select(new.id)
    w.results.buttons["delete"].click()
    assert new.folder.is_dir() and "can't be undone" in w.asked[-1] and "version 2" in w.asked[-1]
    w.confirm = lambda title, text: True
    w.results.buttons["delete"].click()
    assert not new.folder.exists() and old.folder.is_dir() and not w.warnings


def test_compare_and_reuse_settings(qtbot, window):
    w = window
    w.controls.apply_preset("small_cricut")
    go(qtbot, w)
    w.controls.apply_preset("contour_drawing")
    go(qtbot, w)
    line, small = w.project.runs_for(w.gallery.current_id())
    assert (line.data["preset"], small.data["preset"]) == ("contour_drawing", "small_cricut")
    w.results.table.selectAll()
    w.results.buttons["compare"].click()
    assert [r.id for r in w.shown_runs] == [line.id, small.id]
    w.results.select(small.id)
    w.results.buttons["reuse"].click()
    assert w.controls.preset_name() == "small_cricut" and w.controls.parameters(styles.CLASSICAL) == small.data["parameters"]


def test_line_art_becomes_a_cut_safe_copy(qtbot, window):
    w = window
    w.controls.apply_preset("contour_drawing")
    go(qtbot, w)
    art = next(iter(w.project.runs.values()))
    before = files(art)
    assert "line_art.svg" in before and not any("cut_safe" in name for name in before)
    w.results.select(art.id)
    w.results.buttons["cut_safe"].click()
    idle(qtbot, w)
    made = next(r for r in w.project.runs.values() if r is not art)
    assert made.data["made_from"] == art.id and made.data["warnings"]["loose_pieces_left"] == 0
    assert files(art) == before and "stencil_cut_safe.svg" in files(made)


def test_preview_is_marked_and_saves_nothing(qtbot, window):
    w = window
    go(qtbot, w)
    count = len(list((w.project.folder / "runs").iterdir()))
    w.live.setChecked(True)
    w.controls.apply_preset("high_detail")
    qtbot.waitUntil(lambda: "Live preview" in w._preview_title and w._preview is not None, timeout=20000)
    assert "not saved" in w._preview_title and "Cut check passed" in w._preview_title
    assert not w.shown_runs, "a preview can't be exported"
    assert len(w.project.runs) == len(list((w.project.folder / "runs").iterdir())) == count


def test_exports_never_overwrite(qtbot, window, tmp_path):
    w = window
    go(qtbot, w)
    for wanted in (3, 6):
        w.export(list(w.project.runs.values()), tmp_path / "out", ExportOptions())
        qtbot.waitUntil(lambda n=wanted: len(list((tmp_path / "out").glob("*"))) == n, timeout=10000)


def test_correct_a_mask_by_hand(qtbot, window, scene_file, known_subject):
    w = window
    w.import_files([scene_file])
    idle(qtbot, w)
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(2)
    w.controls.choose_subject(AUTO)
    image_id = w.gallery.current_id()
    seen = {}

    def edit(dialog):
        canvas = dialog.canvas
        dialog.show()
        seen["start"] = canvas.mask.copy()
        canvas.tool = REMOVE
        canvas.set_brush(200)
        spot = canvas._target()
        at = QPoint(round(spot.x() + spot.width() * 0.5), round(spot.y() + spot.height() * 0.5))
        qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=at)
        qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=at)
        seen["painted"] = canvas.mask.copy()
        canvas.undo()
        assert (canvas.mask == seen["start"]).all()
        canvas.redo()
        assert (canvas.mask == seen["painted"]).all()
        before = (canvas.mask > 0).sum()
        canvas.grow(4)
        grown = (canvas.mask > 0).sum()
        canvas.grow(-4)
        canvas.smooth()
        assert grown > before
        dialog.reset()
        assert (canvas.mask == seen["start"]).all(), "reset brings the automatic mask back"
        canvas.stroke(QPointF(10, 10), QPointF(200, 10))
        seen["saved"] = canvas.mask.copy()
        return True

    w.run_dialog = edit
    w.edit_mask()
    assert (seen["painted"] != seen["start"]).any()
    assert w.controls.subject_mode.currentData() == MANUAL
    assert (masks.get(w.project, image_id, MANUAL)[0] == seen["saved"]).all()
    assert go(qtbot, w) == 1
    run = w.project.runs_for(image_id)[0]
    assert run.data["mask"]["mask_id"] == w.project.image(image_id)["mask_id"]
    assert known_subject == [AUTO], "the automatic mask was found once and then reused"
    np.testing.assert_array_equal(fairy()[1]["all"] > 127, seen["start"] > 127)


def test_each_photo_in_a_batch_keeps_its_own_subject(qtbot, window):
    w = window
    ids = [i["image_id"] for i in w.project.images]
    masks.save(w.project, ids[0], np.full((451, 300), 255, np.uint8), MANUAL)
    w.controls.choose_subject(MANUAL)
    w._subject_mode_chosen()
    w.gallery.setCurrentRow(1)
    assert w.controls.subject_mode.currentData() == AUTO
    w.gallery.setCurrentRow(0)
    w.gallery.check_all(True)
    assert w.controls.subject_mode.currentData() == MANUAL and go(qtbot, w) == 2
    used = {r.data["source_image_id"]: r.data["parameters"]["subject"] for r in w.project.runs.values()}
    assert used == {ids[0]: MANUAL, ids[1]: AUTO}


def test_presets_and_hidden_controls(qtbot, window):
    c = window.controls
    c.apply_preset("contour_drawing")
    assert c.mode.currentData() == "line_art" and not c.stencil_controls["bridge_mm"].isVisibleTo(c.sections["Cutting"])
    c.apply_preset("small_cricut")
    assert c.preset_name() == "small_cricut"
    c.stencil_controls["bridge_mm"].setValue(2.4)
    assert c.preset_name() == "custom"
    state = c.state()
    c.apply_preset("clean_silhouette")
    c.restore(state)
    assert c.stencil_controls["bridge_mm"].value() == 2.4
