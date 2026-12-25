"""Variations, the pictures folder, and settings that travel with a picture. ComfyUI is pretend here (see FakeComfy)."""

import json

import numpy as np
import pytest
from conftest import CAT, COFFEE
from PIL import Image
from test_gui import idle, make_window, start
from test_things import paint

from app import styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core import pictures, variations
from app.core.jobs import default_parameters
from app.core.imaging import load_rgb
from app.core.projects import COMPLETED, Project
from app.core.scheduler import RunScheduler
from app.pipelines import oil

ALL = [(s, m) for s in (styles.STENCIL, styles.OIL, styles.CHARCOAL) for m in (styles.CLASSICAL, styles.AI)]


@pytest.mark.parametrize(("style", "method"), ALL)
@pytest.mark.parametrize("reach", variations.REACH)
def test_mixes_are_valid_different_and_repeatable(style, method, reach):
    now = default_parameters(style, method)
    before = json.dumps(now)
    made = variations.think_up(style, method, now, 20, reach, 7)
    assert len(made) == 20 and len({json.dumps(v.params) for v in made}) == 20 and json.dumps(now) == before
    assert [v.params for v in variations.think_up(style, method, now, 20, reach, 7)] == [v.params for v in made]
    assert variations.think_up(style, method, now, 3, reach, 8)[0].params != made[0].params


def test_what_the_user_chose_stays():
    now = default_parameters(styles.STENCIL, styles.AI)
    now.update(mode="line_art", subject="person", width_mm=120.0, bridge_mm=2.0, background_treatment="keep")
    now["ai"].update(seed=5, lora={"model_id": "a", "name": "b", "strength": 0.7})
    for v in variations.think_up(styles.STENCIL, styles.AI, now, 10, variations.CLEAR, 1):
        assert all(v.params[k] == now[k] for k in ("mode", "subject", "width_mm", "bridge_mm", "background_treatment"))
        assert v.params["ai"]["seed"] == 5 and v.params["ai"]["lora"] == now["ai"]["lora"]


def test_very_different_stencils_mix_all_kinds():
    now = default_parameters(styles.STENCIL, styles.CLASSICAL)
    made = variations.think_up(styles.STENCIL, styles.CLASSICAL, now, 8, variations.VERY, 1)
    assert {v.params["mode"] for v in made} == {"silhouette", "detailed", "line_art"}
    assert all((v.params["cut_safety"] == "off") == (v.params["mode"] == "line_art") for v in made)


def test_every_mood_changes_the_colors_but_not_light_and_dark():
    rgb = load_rgb(CAT)
    pictures_made = {name: oil.toned(rgb, name) for name in oil.PALETTES}
    assert pictures_made["natural"] is rgb
    gray = rgb.mean(axis=2).ravel()
    for name, picture in pictures_made.items():
        if name != "natural":
            assert np.abs(picture.astype(int) - rgb).mean() > 5, name
            assert np.corrcoef(picture.mean(axis=2).ravel(), gray)[0, 1] > 0.95, name


def test_high_fidelity_keeps_the_change_amount_safe_for_people():
    now = default_parameters(styles.CHARCOAL, styles.AI)
    made = variations.think_up(styles.CHARCOAL, styles.AI, now, 30, variations.VERY, 1)
    assert max(v.params["ai"]["denoise"] for v in made) <= 0.46 and all(v.params["ai"]["faces"] == 70 for v in made)
    assert len({v.params["ai"]["seed"] for v in made}) == 30 and all(v.words for v in made)


def test_further_apart_means_more_different():
    now = default_parameters(styles.OIL, styles.CLASSICAL)
    def apart(reach):
        return np.mean([np.abs(variations._place(styles.OIL, v.params, "") - variations._place(styles.OIL, now, "")).mean()
                        for v in variations.think_up(styles.OIL, styles.CLASSICAL, now, 10, reach, 3)])
    assert apart(variations.LITTLE) * 1.5 < apart(variations.CLEAR) < apart(variations.VERY)


def finish(settings, project, run):
    """As the app does it, with the queue."""
    from app.core.jobs import Job
    scheduler = RunScheduler(ComfyRuntime(settings), lambda job: None)
    scheduler.submit([Job(project, run)])
    import time
    while scheduler.active():
        time.sleep(0.05)
    scheduler.shutdown()
    return run


@pytest.fixture
def cat(project):
    project.import_paths([CAT])
    return project.images[0]["image_id"]


@pytest.mark.parametrize(("style", "method"), ALL)
def test_every_result_has_a_picture_with_its_settings(settings, project, cat, fake_comfy, style, method):
    project.image(cat)["description"] = "my secret cat"
    params = default_parameters(style, method) | ({"subject": "whole"} if style == styles.STENCIL else {})
    run = finish(settings, project, project.create_run(cat, style, method, params, "bold lines"))
    assert run.status == COMPLETED, run.data["error"]
    file = project.folder / run.data["picture"]
    assert file.parent == pictures.folder_of(project, cat)
    with Image.open(file) as copy, Image.open(run.primary_output()) as original:
        assert np.array_equal(np.asarray(copy), np.asarray(original))
        assert copy.info.get("dpi") == original.info.get("dpi")
    aside = file.parent / "settings" / f"{file.stem}.json"
    found = pictures.load(file)
    assert found == pictures.load(aside) and found["user_guidance"] == "bold lines"
    assert "secret" not in aside.read_text() and "secret" not in str(Image.open(file).text)
    if method == styles.AI:
        assert found["parameters"]["ai"]["seed"] == run.data["seed"] is not None
    assert (file.parent / "for cutting" / f"{file.stem}.svg").is_file() == (style == styles.STENCIL)
    again = finish(settings, project, project.create_run(cat, style, method, found["parameters"], found["user_guidance"]))
    with Image.open(again.primary_output()) as a, Image.open(run.primary_output()) as b:
        assert np.array_equal(np.asarray(a), np.asarray(b)), "the saved settings make the same picture again"

    project.delete_run(run)
    assert not file.exists() and not aside.exists() and (project.folder / again.data["picture"]).is_file()
    project.delete_run(again)
    assert not file.parent.exists() and (project.folder / "pictures").is_dir()


def test_a_tampered_path_deletes_nothing(settings, project, cat):
    run = finish(settings, project, project.create_run(cat, styles.OIL, styles.CLASSICAL, default_parameters(styles.OIL, styles.CLASSICAL)))
    run.data["picture"] = "pictures/../project.json"
    project.delete_run(run)
    assert (project.folder / "project.json").is_file()


def test_older_results_are_brought_in_once(settings, project, cat):
    run = paint(settings, project, cat, styles.CLASSICAL)
    (project.folder / run.data.pop("picture")).unlink()          # as in version 0.7
    pictures.keep_all(project, cat)
    file = project.folder / run.data["picture"]
    file.unlink()                       # the user didn't like it
    pictures.keep_all(Project.open(project.folder), cat)
    assert not file.exists()


def test_a_full_pictures_folder_never_fails_a_result(settings, project, cat, monkeypatch):
    monkeypatch.setattr(pictures, "keep", lambda *a: (_ for _ in ()).throw(OSError("full")))
    run = finish(settings, project, project.create_run(cat, styles.OIL, styles.CLASSICAL, default_parameters(styles.OIL, styles.CLASSICAL)))
    assert run.status == COMPLETED


@pytest.mark.parametrize("change", [{"style": "x"}, {"faerie_art_lab_settings": 2}, {"parameters": {"detail": "a"}}, {"parameters": 3},
                                    {"method": "ai"}, {"parameters": {"evil": 1}}])
def test_files_with_bad_settings_are_refused(tmp_path, change):
    good = {"faerie_art_lab_settings": 1, "style": styles.OIL, "method": styles.CLASSICAL, "guidance": "", "parameters": {}}
    file = tmp_path / "a.json"
    file.write_text(json.dumps(good))
    assert pictures.load(file)["style"] == styles.OIL
    file.write_text(json.dumps(good | change))
    with pytest.raises(pictures.RecipeError):
        pictures.load(file)


def test_an_ordinary_picture_has_no_settings():
    with pytest.raises(pictures.RecipeError, match="no Faerie Art Lab settings"):
        pictures.load(CAT)


# ---- in the window ---------------------------------------------------------------------------------


@pytest.fixture
def opened(monkeypatch):
    found = []
    monkeypatch.setattr("app.main_window.show_in_file_manager", found.append)
    return found


def test_a_batch_in_the_window(qtbot, settings, tmp_path, fake_comfy, opened):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [CAT, COFFEE])
    qtbot.waitUntil(lambda: w.ai.ready, timeout=20000)
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    c = w.controls
    c.style_buttons.button(c.style_buttons.keys.index(styles.CHARCOAL)).setChecked(True)
    c.method_buttons.button(c.method_buttons.keys.index("both")).setChecked(True)
    c.save_mode.setCurrentIndex(c.save_mode.findData("replace"))          # variations are new results all the same
    c.variation_count.setValue(5)
    c.guidance.setPlainText("keep the ears")
    c.variation_button.click()
    assert len(w.scheduler.active()) >= 4 and not w.warnings
    w.open_pictures()
    batch = opened[-1] if opened[-1].is_dir() else opened[-1].parent
    assert batch.name.startswith("variations_")
    idle(qtbot, w)
    files = sorted(f.name for f in batch.glob("*.png"))
    assert [f[:4] for f in files] == ["01_c", "02_a", "03_c", "04_a", "05_c"], files
    assert len(list((batch / "settings").glob("*.json"))) == 5
    newest = max(w.project.runs.values(), key=lambda r: r.data["completed_at"])
    assert w.shown_runs[-1] is newest, "the last one finished is on screen"
    w.open_pictures()
    assert opened[-1] == w.project.folder / newest.data["picture"]

    # Load one of them for the other photo.
    w.gallery.setCurrentRow(1)
    file = next(batch.glob("04_ai*.png"))
    saved = pictures.load(file)
    assert w.load_settings_from(file)
    assert c.parameters(styles.AI) == saved["parameters"] and c.guidance.toPlainText().startswith("keep the ears, ")
    assert not w.load_settings_from(CAT) and "Can't load" in w.warnings[-1]


def test_canceling_keeps_what_is_done(qtbot, settings, tmp_path, opened):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [CAT])
    c = w.controls
    c.style_buttons.button(c.style_buttons.keys.index(styles.CHARCOAL)).setChecked(True)
    c.variation_count.setValue(8)
    assert w.make_variations() == 8
    qtbot.waitUntil(lambda: any(r.status == COMPLETED for r in w.project.runs.values()), timeout=60000)
    w.cancel_jobs()
    idle(qtbot, w)
    done = [r for r in w.project.runs.values() if r.status == COMPLETED]
    assert 1 <= len(done) < 8 and all((w.project.folder / r.data["picture"]).is_file() for r in done)
