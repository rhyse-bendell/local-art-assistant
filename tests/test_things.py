"""Picking what matters in a photo. The two AI models are pretend here (see FakeComfy): these tests check what the app asks
them and what it does with their answers. docs/TEST_REPORT.md says what the real ones did."""

import json
import time

import cv2
import numpy as np
import pytest
from conftest import CAT, COFFEE
from PySide6.QtCore import QPoint, Qt
from scenes import fairy
from test_gui import idle, make_window, start
from test_masks import process

from app import styles
from app.backends import vision
from app.backends.comfy_client import ComfyCanceled, ComfyError
from app.backends.comfy_runtime import ComfyRuntime
from app.backends.vision import Vision, clean_name, read_answer
from app.core import gpu_lock, masks, things
from app.core.imaging import load_rgb
from app.core.jobs import Job, default_parameters
from app.core.projects import COMPLETED, FAILED, Project
from app.core.scheduler import RunScheduler
from app.core.things import Things
from app.pipelines import oil, scene
from app.pipelines.stencil import AUTO, MANUAL, PICKED, WHOLE
from app.widgets.picker import PickDialog

ANSWER = json.dumps({"description": "A fairy with a staff in front of leaves", "things": [
    {"name": "fairy", "main": True}, {"name": "wings", "main": True}, {"name": "stone", "main": False},
    {"name": "dragon", "main": True}]})


@pytest.fixture
def seen(fake_comfy):
    """The drawn fairy, as the models would report it. The stones are two, and there is no dragon."""
    person, extra = fairy()[1]["person"], fairy()[1]["accessories"]
    stones = np.zeros((2, *person.shape), np.uint8)
    stones[0][1120:1180, 40:140] = stones[1][1120:1180, 720:860] = 255
    fake_comfy.answer = f"```json\n{ANSWER}\n```"
    fake_comfy.shapes = {"fairy": [person], "wings": [extra], "stone": list(stones), "point": [stones[0]], "woman": [person]}
    return fake_comfy


@pytest.fixture
def photo(project, scene_file):
    return project.import_paths([scene_file]).added[0]


def looked(settings, project, photo):
    found = Things(project, photo)
    with Vision(ComfyRuntime(settings)) as v:
        found.look(v, things.photo(project, photo))
    found.save()
    return found


# ---- the models' answers --------------------------------------------------------------


@pytest.mark.parametrize("text", [ANSWER, f"Here you are:\n```json\n{ANSWER}\n```", ANSWER.replace("\n", ""), ANSWER[:-12]])
def test_a_list_is_read_even_with_slips(text):
    answer = read_answer(text)
    assert answer.description == "A fairy with a staff in front of leaves"
    assert answer.things[:3] == [("fairy", True), ("wings", True), ("stone", False)]


def test_an_answer_without_a_list_says_so():
    with pytest.raises(ComfyError, match="no usable list"):
        read_answer("I see a lovely picture.")


def test_something_is_always_the_subject():
    assert read_answer('{"things": [{"name": "tree", "main": false}, {"name": "Tree"}]}').things == [("tree", True)]


def test_names_are_safe_to_ask_for():
    assert clean_name("girl, in (green) dress:3") == "girl in green dress 3"
    flow = vision.cut_workflow("x", (10, 8), "sam", ["dog's bowl"])
    assert flow["words0"]["inputs"]["text"] == "dog's bowl:12"
    flow = vision.cut_workflow("x", (10, 8), "sam", ["dog", "leaf"], around=("leaf",))
    assert flow["words1"]["inputs"]["text"] == "leaf:4"


# ---- what is found ---------------------------------------------------------------------


def test_looking_lists_things_and_picks_the_subject(settings, project, photo, seen):
    looked(settings, project, photo)
    found = Things(Project.open(project.folder), photo)      # from the files
    assert [(t["name"], len(t["parts"]), t["parts"][0]["picked"]) for t in found.found] == [
        ("fairy", 1, True), ("wings", 1, True), ("stone", 2, False)]
    assert found.description.startswith("A fairy") and found.parts()[0]["score"] == 0.9
    whole = fairy()[1]["all"] > 127
    got = found.mask() > 127
    assert (whole & got).sum() / (whole | got).sum() > 0.97
    assert len(seen.forgotten) == 2, "neither question stays in the engine's history"


def test_your_own_words_and_clicks(settings, project, photo, seen):
    found, rgb = Things(project, photo), things.photo(project, photo)
    with Vision(ComfyRuntime(settings)) as v:
        assert found.ask(v, rgb, "stone, unicorn") == ["unicorn"]
        assert len(found.parts()) == 2 and all(p["picked"] for p in found.parts())
        assert found.point(v, rgb, 60, 1150) and len(found.parts()) == 2, "it was there already"
        found.found = found.found[:0]
        assert found.point(v, rgb, 60, 1150) and found.found[0]["name"] == "clicked thing 1"
    sent = list(seen.prompts.values())[-1][1]["find0"]["inputs"]
    assert json.loads(sent["positive_coords"]) == [{"x": 60, "y": 1150}] and "conditioning" not in sent


def test_one_shape_under_two_names_is_listed_once(settings, project, photo, seen):
    found = looked(settings, project, photo)
    with Vision(ComfyRuntime(settings)) as v:
        assert found.ask(v, things.photo(project, photo), "woman") == []
    assert [t["name"] for t in found.found] == ["fairy", "wings", "stone"]


def test_what_a_person_wears_is_picked_with_them(settings, project, photo, seen):
    """Real answers called a worn backpack surroundings, which left holes in the person."""
    seen.answer = json.dumps({"things": [{"name": "fairy", "main": True}, {"name": "belt", "main": False}, {"name": "sky", "main": False}]})
    person = seen.shapes["fairy"][0].copy()
    belt, sky = np.zeros_like(person), np.zeros_like(person)
    belt[640:700], sky[:240] = person[640:700], 255
    person[640:700] = 0
    sky[person > 0] = 0
    seen.shapes = {"fairy": [person], "belt": [belt], "sky": [sky]}
    found = looked(settings, project, photo)
    assert [(t["name"], t["parts"][0]["picked"]) for t in found.found] == [("fairy", True), ("belt", True), ("sky", False)]


def test_specks_are_cleaned_away():
    mask = np.zeros((400, 400), np.uint8)
    mask[100:300, 100:300] = 255
    clean = mask.copy()
    mask[20:22, 20:22], mask[200:203, 200:203] = 255, 0
    assert (things._clean(mask) != clean).sum() <= 4


def test_calling_it_off_loses_nothing(settings, project, photo, seen):
    looked(settings, project, photo)
    seen.delay = 30
    calls = []
    with Vision(ComfyRuntime(settings), lambda: calls.append(1) or len(calls) > 1) as v, pytest.raises(ComfyCanceled):
        Things(project, photo).look(v, things.photo(project, photo))
    assert len(Things(project, photo).parts()) == 4


def test_picks_become_a_mask_that_records_them(settings, project, photo, seen):
    found = looked(settings, project, photo)
    record = found.use()
    assert record["kind"] == PICKED and record["things"] == ["fairy", "wings"] and record["model"].startswith("sam3.1")
    for part in found.parts():
        part["picked"] = False
    with pytest.raises(ValueError, match="Nothing is picked"):
        found.use()


# ---- when it can't work ------------------------------------------------------------------


def test_missing_models_say_what_to_do(settings, project, photo, seen):
    seen.models["text_encoders"] = []
    with pytest.raises(ComfyError, match="Setup_Art_Lab.bat"):
        looked(settings, project, photo)
    seen.models["checkpoints"] = []
    with Vision(ComfyRuntime(settings)) as v, pytest.raises(ComfyError, match="cuts things out isn't installed"):
        v.cut_out(np.zeros((8, 8, 3), np.uint8), ["dog"])


def test_the_larger_model_is_used_if_it_is_there(settings, seen):
    seen.models["text_encoders"] = ["qwen3vl_4b_fp8_scaled.safetensors", "sub\\qwen3vl_8b_fp8_scaled.safetensors"]
    with Vision(ComfyRuntime(settings)) as v:
        assert v.models["look"] == "sub\\qwen3vl_8b_fp8_scaled.safetensors"


def test_not_while_a_lora_is_trained(settings, seen):
    lock = gpu_lock.training_lock()
    assert lock.tryLock(0)
    with pytest.raises(ComfyError, match="being trained"), Vision(ComfyRuntime(settings)):
        pass
    lock.unlock()


def test_the_cutting_model_is_not_offered_for_painting(settings, seen):
    assert ComfyRuntime(settings).status().checkpoints == ["sd_xl_base_1.0.safetensors"]


# ---- results -----------------------------------------------------------------------------


def paint(settings, project, photo, method=styles.CLASSICAL, style=styles.OIL, reference=None, **params):
    run = project.create_run(photo, style, method, {**default_parameters(style, method), **params},
                             **({"reference": reference} if reference else {}))
    scheduler = RunScheduler(ComfyRuntime(settings), lambda job: None)
    scheduler.submit([Job(project, run)])
    while scheduler.active():
        time.sleep(0.02)
    scheduler.shutdown()
    return run


def test_a_photo_nobody_looked_at_is_looked_at_for_the_stencil(settings, project, photo, seen):
    run = process(settings, project, photo, subject=PICKED, mode="line_art")
    assert run.status == COMPLETED, run.data["error"]
    assert run.data["mask"]["things"] == ["fairy", "wings"] and run.path("inputs/subject_mask.png").is_file()
    assert project.image(photo)["description"].startswith("A fairy")
    asked = len(seen.prompts)
    assert process(settings, project, photo, subject=PICKED).status == COMPLETED and len(seen.prompts) == asked


def test_without_the_engine_the_reason_is_shown(settings, project, photo):
    run = process(settings, project, photo, subject=PICKED)
    assert run.status == FAILED and "AI engine not configured" in run.data["error"]


@pytest.mark.parametrize("method", [styles.CLASSICAL, styles.AI])
def test_a_painting_of_only_the_picked_things(settings, project, photo, seen, method):
    looked(settings, project, photo).use()
    run = paint(settings, project, photo, method, subject=PICKED, background_treatment="remove")
    assert run.status == COMPLETED, run.data["error"]
    painting = load_rgb(run.primary_output())
    assert (painting[:4, :4] == 255).all(), "nothing is left of the background"
    from PIL import Image
    clear = np.asarray(Image.open(next(run.path("outputs").glob("*_transparent.png"))))
    assert clear.shape[2] == 4 and clear[0, 0, 3] == 0 and 0.15 < (clear[..., 3] > 127).mean() < 0.8


def test_a_soft_background_leaves_the_subject_alone():
    rgb, masks_ = fairy()
    out, mask = scene.prepare(rgb, masks_["all"], scene.SOFTEN, 60)
    inside, outside = cv2.erode(mask, np.ones((9, 9))) > 250, cv2.dilate(mask, np.ones((25, 25))) < 5
    detail = [cv2.Laplacian(cv2.cvtColor(p, cv2.COLOR_RGB2GRAY), cv2.CV_32F) for p in (rgb, out)]
    assert (out[inside] == rgb[inside]).all()
    assert np.abs(detail[1][outside]).mean() < 0.1 * np.abs(detail[0][outside]).mean()


def test_no_background_color_runs_into_a_subject_on_its_own():
    rgb = np.full((300, 300, 3), (0, 200, 0), np.uint8)
    mask = np.zeros((300, 300), np.uint8)
    cv2.circle(mask, (150, 150), 80, 255, -1)
    rgb[mask > 0] = (200, 0, 0)
    out, mask = scene.prepare(rgb, mask, scene.REMOVE)
    assert out[..., 1].max() < 12 and max(out.shape) < 190, "cropped, and red all over"


def test_keeping_the_background_needs_no_mask(settings, project, photo):
    run = paint(settings, project, photo, subject=PICKED)
    assert run.status == COMPLETED and "mask" not in run.data
    assert not oil.OilParams(subject=WHOLE, background_treatment="remove").needs_mask
    assert oil.OilParams(**{"technique": "oil", "brush": "small"}).background_treatment == "keep", "older results still load"


# ---- in the window -------------------------------------------------------------------------


@pytest.fixture
def window(qtbot, settings, tmp_path, known_subject, seen, scene_file):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [scene_file, CAT, COFFEE])
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    yield w
    w.close()


def ready(qtbot, dialog):
    qtbot.waitUntil(lambda: not dialog._busy, timeout=20000)


def test_pick_and_use(qtbot, window):
    w, image_id = window, window.gallery.current_id()

    def use(dialog):
        assert isinstance(dialog, PickDialog)
        dialog.show()
        ready(qtbot, dialog)
        assert [dialog.tree.topLevelItem(i).text(0) for i in range(3)] == ["Fairy", "Wings", "Stone (2)"]
        wings = dialog.tree.topLevelItem(1)
        wings.setCheckState(0, Qt.CheckState.Unchecked)
        stones = dialog.tree.topLevelItem(2)
        stones.setCheckState(0, Qt.CheckState.Checked)
        assert [p["picked"] for p in dialog.things.parts()] == [True, False, True, True]
        # A click in the photo leaves a stone out again.
        target, size = dialog.canvas._target(), dialog.canvas.photo.size()
        spot = QPoint(round(target.x() + 90 / size.width() * target.width()), round(target.y() + 1150 / size.height() * target.height()))
        qtbot.mouseMove(dialog.canvas, spot)
        qtbot.mouseClick(dialog.canvas, Qt.MouseButton.LeftButton, pos=spot)
        assert [p["picked"] for p in dialog.things.parts()] == [True, False, False, True]
        assert dialog.canvas.mask[1150, 60] == 0 and dialog.canvas.mask[1150, 800] == 255
        dialog.words.setText("unicorn")
        dialog.ask()
        ready(qtbot, dialog)
        assert "Not found: unicorn" in dialog.note.text()
        dialog.close()
        return True

    w.run_dialog = use
    w.controls.pick_button.click()
    assert w.controls.subject_mode.currentData() == PICKED == w.project.image(image_id)["subject_mode"]
    assert w.controls.subject.text().startswith("A fairy")
    w.process_selected()
    idle(qtbot, w)
    run = next(iter(w.project.runs.values()))
    assert run.status == COMPLETED and run.data["mask"]["things"] == ["fairy", "stone"]
    assert "fairy + stone" in w.results.table.item(0, 2).text() + w.results.table.item(0, 3).text() + w.results.table.item(0, 4).text()


def test_closing_the_picker_changes_nothing_but_keeps_the_list(qtbot, window):
    w, image_id = window, window.gallery.current_id()
    before = w.controls.subject_mode.currentData()

    def leave(dialog):
        ready(qtbot, dialog)
        dialog.reject()
        return False

    w.run_dialog = leave
    w.pick_what_matters()
    assert w.controls.subject_mode.currentData() == before and masks.current_id(w.project, image_id, PICKED) is None
    asked = len(w.runtime.client()._json("GET", "/queue")["queue_pending"])
    dialog = PickDialog(w, "x", things.photo(w.project, image_id), Things(w.project, image_id), w.runtime)
    assert not dialog._busy and dialog.tree.topLevelItemCount() == 3 and asked == 0
    dialog.close()


def test_the_problem_is_shown_in_the_picker(qtbot, window, seen):
    seen.models["text_encoders"] = []
    dialog = PickDialog(window, "x", things.photo(window.project, window.gallery.current_id()),
                        Things(window.project, window.gallery.current_id()), window.runtime)
    ready(qtbot, dialog)
    assert "Setup_Art_Lab.bat" in dialog.note.text() and not dialog.use_button.isEnabled()
    dialog.close()


def test_painting_controls_follow_the_background(qtbot, window):
    c = window.controls
    c.style_buttons.button(c.style_buttons.keys.index(styles.OIL)).setChecked(True)
    shown = lambda row: c.subject_form.isRowVisible(row)  # noqa: E731
    assert shown(c.oil_background) and not shown(c.pick_button) and not shown(c.softness_row)
    c.oil_background.setCurrentIndex(c.oil_background.findData("soften"))
    assert shown(c.pick_button) and shown(c.softness_row) and shown(c.subject_mode)
    c.choose_subject(WHOLE)
    assert not shown(c.softness_row) and "no background to change" in c.subject_note.text()
    c.choose_subject(AUTO)
    window.process_selected()
    idle(qtbot, window)
    run = next(iter(window.project.runs.values()))
    assert run.status == COMPLETED and run.data["mask"]["kind"] == AUTO, run.data["error"]
    c.oil_background.setCurrentIndex(0)
    window.reuse_settings(run)
    assert c.oil_background.currentData() == "soften"


def test_a_picked_mask_can_be_corrected(qtbot, window):
    w, image_id = window, window.gallery.current_id()
    looked(w.settings, w.project, image_id).use()
    w.controls.choose_subject(PICKED)

    def edit(dialog):
        assert (dialog.canvas.mask > 0).mean() > 0.1 and dialog.kind.currentData() == PICKED
        dialog.canvas.grow(3)
        return True

    w.run_dialog = edit
    w.edit_mask()
    assert w.controls.subject_mode.currentData() == MANUAL
