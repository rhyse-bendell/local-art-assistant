"""Faces: finding, reshaping, replacing, storing, and what artwork is made from. ComfyUI is pretend here (see FakeComfy);
docs/TEST_REPORT.md says what the real models did. The face in the pictures is made up (tests/fixtures/README.md)."""

import json
import time
from dataclasses import asdict

import cv2
import numpy as np
import pytest
from conftest import CAT, COFFEE, FIXTURES
from PIL import Image
from PySide6.QtCore import Qt
from test_gui import idle, make_window, start
from test_things import paint

from app import styles
from app.backends.comfy_client import ComfyCanceled, ComfyError
from app.backends.comfy_runtime import ComfyRuntime
from app.core import jobs, masks
from app.core.export import ExportOptions, export_run
from app.core.imaging import load_rgb
from app.core.metadata import read_json, sha256_file
from app.core.projects import COMPLETED, FAILED, Project
from app.faces import find, keep, morph, store, synth
from app.pipelines.charcoal import CharcoalParams
from app.pipelines.charcoal import process as charcoal_process
from app.pipelines.oil import OilParams
from app.widgets.faces import FaceDialog

PEOPLE = FIXTURES / "made_up_people.jpg"


@pytest.fixture(scope="module")
def people():
    return load_rgb(PEOPLE)


@pytest.fixture(scope="module")
def found(people):
    return find.find(people)


@pytest.fixture
def photo(project):
    return project.import_paths([PEOPLE]).added[0]


@pytest.fixture
def engine(fake_comfy):
    """The pretend ComfyUI with the models for made-up faces."""
    for model in synth.manifest().values():
        fake_comfy.models.setdefault(model["folder"], []).append(model["filename"])
    return fake_comfy


def made(project, photo, mode=store.MORPH, on=None, face=0, tint=0):
    """A stored version, without any AI."""
    rgb = store.base(project, photo, on).copy()
    rgb[:8, :8] = tint
    return store.keep(project, photo, rgb, {"mode": mode, "face_id": f"f{face}", "seed": 5, "parameters": {"who": ""}, "prompt": "x"},
                      on, {"name": "test"})


# ---- finding ----------------------------------------------------------------------------------


def test_all_faces_are_found_the_right_way_up(people, found):
    assert len(found) == 3
    for face in found:
        eyes, mouth = face.points[[33, 263]].mean(0), face.points[[13, 14]].mean(0)
        assert eyes[1] < mouth[1] and abs(face.turned) < 25 and not face.problems
    turned = cv2.rotate(people, cv2.ROTATE_180)
    assert len(find.find(turned)) <= 3          # upside down it may miss some, but it must not fail
    assert find.find(load_rgb(COFFEE)) == [] and find.find(load_rgb(CAT)) == []


def test_the_mask_covers_eyes_and_mouth_but_no_other_face(people, found):
    first = find.region(found[0], people.shape[:2])
    x, y = found[0].points[[33, 263, 13, 152, 4], :2].round().astype(int).T
    assert (first[y - 2, x] > 127).all()
    for other in found[1:]:
        x, y = other.points[4, :2].astype(int)
        assert first[y, x] == 0


def test_a_small_face_is_found_with_a_warning(people):
    small = cv2.resize(people, None, fx=0.35, fy=0.35, interpolation=cv2.INTER_AREA)
    faces = find.find(small)
    assert faces and all("pixels high" in f.problems[0] for f in faces)


# ---- reshaping --------------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(asdict(morph.Shape())))
def test_every_slider_moves_the_face_both_ways(people, found, name):
    pictures = [morph.reshape(people, found[0], morph.Shape(**{name: v}), 1.0) for v in (-100, 100)]
    where = find.region(found[0], people.shape[:2], grow=0.1) > 0
    for picture in pictures:
        assert np.abs(picture.astype(int) - people)[where].mean() > 0.3
    assert np.abs(pictures[0].astype(int) - pictures[1])[where].mean() > 0.4


def test_strength_counts_and_the_rest_of_the_photo_stays(people, found):
    face = found[0]
    weak, strong = (morph.reshape(people, face, morph.LOOKS["rounder"], s) for s in (0.3, 1.0))
    change = [np.abs(p.astype(int) - people).mean() for p in (weak, strong)]
    assert 0 < change[0] < change[1]
    x, y, w, h = find.around(face, people.shape[:2], 1.9)
    outside = np.ones(people.shape[:2], bool)
    outside[y:y + h, x:x + w] = False
    assert np.array_equal(strong[outside], people[outside])
    assert np.array_equal(morph.reshape(people, face, morph.Shape(), 1.0), people)
    again = find.find(strong)
    assert len(again) == 3, "it is still a face"


def test_a_chance_mix_can_be_repeated():
    assert morph.varied(7) == morph.varied(7) != morph.varied(8)
    with pytest.raises(ValueError):
        morph.Shape(jaw=101)


# ---- replacing --------------------------------------------------------------------------------


def test_only_the_chosen_face_is_replaced(people, found, settings, engine):
    mask = find.region(found[1], people.shape[:2])
    with synth.Maker(ComfyRuntime(settings)) as maker:
        result = maker.replace(people, mask, found[1], synth.SynthParams(3, "a man with  a beard", side=768))
    x, y, w, h = find.around(mask, people.shape[:2], synth.ROOM)
    outside = np.ones(people.shape[:2], bool)
    outside[y:y + h, x:x + w] = False
    assert np.array_equal(result.photo[outside], people[outside])
    changed = np.abs(result.photo.astype(int) - people).max(2) > 0
    reach = cv2.dilate(mask, np.ones((61, 61), np.uint8)) > 0
    assert changed[mask > 200].mean() > 0.9 and not changed[~reach].any()
    for other in (found[0], found[2]):
        assert not changed[find.region(other, people.shape[:2]) > 0].any()
    assert "a man with a beard" in result.prompt and "smile" in result.prompt


def test_the_model_never_gets_to_see_the_original_face(people, found, settings, engine):
    face = found[0]
    with synth.Maker(ComfyRuntime(settings)) as maker:
        maker.replace(people, find.region(face, people.shape[:2]), face, synth.SynthParams(3, side=768))
    flow = next(iter(engine.prompts.values()))[1]
    sent = cv2.imdecode(np.frombuffer(engine.uploads[flow["photo"]["inputs"]["image"].split("/")[1]], np.uint8), cv2.IMREAD_COLOR)[..., ::-1]
    x, y, w, h = find.around(find.region(face, people.shape[:2]), people.shape[:2], synth.ROOM)
    original = cv2.resize(people[y:y + h, x:x + w], (768, 768), interpolation=cv2.INTER_CUBIC)
    eyes = (face.points[33] - [x, y, 0]) * 768 / w
    spot = (slice(int(eyes[1]) - 25, int(eyes[1]) + 25), slice(int(eyes[0]) - 5, int(eyes[0]) + 60))
    detail = [cv2.Laplacian(cv2.cvtColor(p[spot].copy(), cv2.COLOR_RGB2GRAY), cv2.CV_64F).std() for p in (original, sent)]
    assert detail[1] < 0.3 * detail[0]
    assert engine.forgotten, "nothing about it stays in the engine"


def test_chance_makes_different_people_and_the_seed_repeats_them():
    words = [synth.request(seed, "", "a calm expression", False) for seed in (1, 1, 2)]
    assert words[0] == words[1] != words[2]
    assert "image 2" in synth.request(1, "", "a calm expression", True)


def test_missing_models_say_what_to_do(people, found, settings, fake_comfy):
    fake_comfy.models |= {"diffusion_models": [], "vae": []}
    with pytest.raises(ComfyError, match="Setup_Art_Lab"), synth.Maker(ComfyRuntime(settings)) as maker:
        maker.replace(people, find.region(found[0], people.shape[:2]), found[0], synth.SynthParams(3))


def test_calling_it_off(people, found, settings, engine):
    engine.delay = 30
    with pytest.raises(ComfyCanceled), synth.Maker(ComfyRuntime(settings), lambda: True) as maker:
        maker.replace(people, find.region(found[0], people.shape[:2]), found[0], synth.SynthParams(3))


# ---- with the project -------------------------------------------------------------------------


def test_faces_and_corrected_masks_are_kept(project, photo, people):
    faces = store.Faces(project, photo)
    assert not faces.looked
    faces.look(people)
    shape = people.shape[:2]
    face = faces.known[0]
    mine = np.zeros(shape, np.uint8)
    mine[50:200, 60:180] = 255
    faces.correct(face, mine)
    first = face.mask_id
    again = store.Faces(Project.open(project.folder), photo)
    assert again.looked and len(again.known) == 3 and np.allclose(again.known[1].at(shape).points, faces.known[1].at(shape).points, atol=0.05)
    assert np.array_equal(again.mask(again.known[0], shape) > 127, mine > 127)
    faces.correct(face, 255 - mine)
    assert masks.load(project, photo, first), "the earlier version stays"


def test_a_face_marked_by_hand(project, photo, people, found):
    faces = store.Faces(project, photo)
    face = faces.mark(people, find.region(found[0], people.shape[:2]))
    assert face.points is not None
    nothing = np.zeros(people.shape[:2], np.uint8)
    nothing[-60:, :60] = 255
    grass = faces.mark(people, nothing)
    assert grass.points is None and "not reshaped" in grass.problems[0]
    faces.look(people)
    assert len(faces.known) == 4, "looking again keeps what was marked where no face was found"


def test_versions_never_replace_each_other(project, photo):
    original = sha256_file(project.source_path(photo))
    one = made(project, photo, tint=10)
    two = made(project, photo, store.REPLACE, on=one, face=1, tint=20)
    assert [r.name for r in store.references(project, photo)] == ["Morph 1", "Made-up face 2"]
    assert [c["face_id"] for c in two.data["changes"]] == ["f0", "f1"] and two.data["based_on"] == one.id
    assert sha256_file(project.source_path(photo)) == original
    store.delete(project, two)
    assert made(project, photo).name == "Morph 3", "numbers aren't used twice"
    reopened = Project.open(project.folder)
    assert len(store.references(reopened, photo)) == 2


@pytest.mark.parametrize("style", [styles.STENCIL, styles.OIL, styles.CHARCOAL])
@pytest.mark.parametrize("method", [styles.CLASSICAL, styles.AI])
def test_artwork_is_made_from_the_changed_photo(settings, project, photo, engine, style, method):
    """The changed photo is plain blue here, so a trace of the original could not go unnoticed."""
    ref = store.keep(project, photo, np.full((400, 600, 3), (30, 60, 200), np.uint8), {"mode": store.REPLACE, "face_id": "a", "seed": 1},
                     None, {"name": "test"})
    params = {"subject": "whole"} if style == styles.STENCIL else {}
    run = paint(settings, project, photo, method, style=style, reference=ref.record(), **params)
    assert run.status == COMPLETED, run.data["error"]
    seen = [f for f in run.files() if f.name in ("staged.png", "prepared_photo.png", "oil_paint_effect.png", "charcoal_sketch.png", "line_art.png")]
    assert seen
    for file in seen:
        assert load_rgb(file)[60:-60, 60:-60].std(axis=(0, 1)).max() < 40, file.name
    assert run.data["reference"]["reference_id"] == ref.id and run.data["reference"]["changes"][0]["seed"] == 1


def test_the_original_never_takes_the_place_of_a_missing_version(settings, project, photo):
    ref = made(project, photo, store.REPLACE)
    record = ref.record()
    store.choose(project, photo, ref.id)
    assert store.chosen(project, photo).id == ref.id
    store.delete(project, ref)
    run = paint(settings, project, photo, styles.CLASSICAL, style=styles.CHARCOAL, reference=record)
    assert run.status == FAILED and "wasn't used instead" in run.data["error"]
    with pytest.raises(store.FaceError):
        store.chosen(project, photo)
    store.set_mode(project, photo, store.PRESERVE)
    assert store.chosen(project, photo) is None


def test_a_mode_remembers_its_versions(project, photo):
    morphed, new = made(project, photo), made(project, photo, store.REPLACE)
    store.set_mode(project, photo, store.MORPH)
    assert store.chosen(project, photo).id == morphed.id
    store.set_mode(project, photo, store.REPLACE)
    assert store.chosen(project, photo).id == new.id


def test_made_up_people_are_kept(project, people):
    one = store.keep_identity(project, " Forest Muse 01 ", people[:200, :200], seed=4)
    assert [i.name for i in store.identities(Project.open(project.folder))] == ["Forest Muse 01"]
    assert one.record()["version"] == 1 and one.portrait.is_file()
    with pytest.raises(store.FaceError, match="already"):
        store.keep_identity(project, "forest muse 01", people[:200, :200])
    store.delete_identity(project, one)
    with pytest.raises(store.FaceError):
        store.identity(project, one.id)


def test_everything_about_faces_can_be_deleted(settings, project, photo, people):
    faces = store.Faces(project, photo)
    faces.look(people)
    faces.correct(faces.known[0], np.full(people.shape[:2], 255, np.uint8))
    ref = made(project, photo)
    store.choose(project, photo, ref.id)
    run = paint(settings, project, photo, style=styles.CHARCOAL, reference=ref.record())
    store.delete_all(project, photo)
    left = [p for p in project.folder.rglob("*") if p.is_file() and {"faces", "references", "masks"} & set(p.relative_to(project.folder).parts)]
    assert not left and store.chosen(project, photo) is None
    assert run.primary_output().is_file() and project.source_path(photo).is_file()
    assert "face-" not in json.dumps(read_json(project.folder / "project.json"))


def test_a_crash_while_saving_leaves_nothing_behind(project, photo, monkeypatch):
    monkeypatch.setattr(store, "atomic_write_json", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        made(project, photo)
    assert not list((project.folder / "references").iterdir()) and store.references(project, photo) == []


# ---- keeping faces true in AI artwork -----------------------------------------------------------


def test_each_face_gets_its_own_square(people):
    found = keep.spots(people, people.shape[:2])
    assert len(found) == 3
    for spot in found:
        height, width = spot.photo.shape[:2]
        assert height == width == spot.mask.shape[0] and 0.1 < (spot.mask > 127).mean() < 0.5
    assert keep.spots(people, (70, 100)) == [], "faces with no room for features are left alone"
    assert keep.change_amount(100) < keep.change_amount(20)


@pytest.mark.parametrize("style", [styles.CHARCOAL, styles.OIL])
def test_ai_artwork_draws_each_face_again(settings, project, photo, people, engine, style):
    run = paint(settings, project, photo, styles.AI, style=style)
    count = len(keep.spots(people, (704, 1024)))
    kept = run.data["faces_kept"]
    assert run.status == COMPLETED and count == 3, run.data["error"]
    assert kept == {"count": 3, "strength": 70, "denoise": keep.change_amount(70)}
    sent = [p[1]["6"]["inputs"] for p in engine.prompts.values()]
    assert len(sent) == 4 and len({s["seed"] for s in sent}) == 1 and all(s["denoise"] == kept["denoise"] for s in sent[1:])
    assert run.path("inputs/face_3.png").is_file() and b"secret" not in run.path("intermediates/face_1.png").read_bytes()
    raw, finished = (load_rgb(f) for f in (run.path("outputs/ai_raw.png"), run.primary_output()))
    assert finished.shape == raw.shape and not np.array_equal(finished, raw)

    ai = {**jobs.default_parameters(style, styles.AI)["ai"], "faces": 0, "fidelity": "free"}
    engine.prompts.clear()
    run = paint(settings, project, photo, styles.AI, style=style, ai=ai)
    assert len(engine.prompts) == 1 and "faces_kept" not in run.data


def test_an_export_holds_only_the_artwork(settings, project, photo, engine, tmp_path):
    ref = made(project, photo)
    run = paint(settings, project, photo, styles.AI, style=styles.CHARCOAL, reference=ref.record())
    files = export_run(project, run, tmp_path / "out", ExportOptions(jpg=True, photo_name=False))
    assert sorted(f.name for f in files) == ["artwork_charcoal_ai.jpg", "artwork_charcoal_ai.png"]
    for file in files:
        assert set(Image.open(file).info) <= {"dpi", "jfif", "jfif_version", "jfif_unit", "jfif_density"}
        assert b"people" not in file.read_bytes() and b"secret" not in file.read_bytes()


@pytest.mark.parametrize("settings_of", [CharcoalParams(), CharcoalParams(paper="black"), OilParams()])
def test_a_face_is_set_in_without_touching_the_rest(people, settings_of):
    spot = keep.spots(people, people.shape[:2])[0]
    gray = np.full_like(people, 128)
    out = keep.set_in(gray, np.full((512, 512, 3), 200, np.uint8), spot, 100, settings_of)
    x, y = (int(spot.square[i] * people.shape[1 - i]) for i in (0, 1))
    size = spot.photo.shape[0]
    rest = np.ones(people.shape[:2], bool)
    rest[y:y + size + 2, x:x + size + 2] = False
    assert (out[rest] == 128).all() and out[y + size // 2, x + size // 2, 0] > 140
    assert np.array_equal(keep.set_in(gray, np.zeros((512, 512, 3), np.uint8), spot, 0, settings_of), gray)


def test_a_face_takes_on_the_texture_around_it(people):
    """A smooth face in a grainy drawing would look like a pasted photo."""
    spot = keep.spots(people, people.shape[:2])[0]
    drawing = charcoal_process(people, CharcoalParams(), side=1024).rgb
    drawn = keep.close_up(spot, CharcoalParams())
    out = keep.set_in(drawing, cv2.GaussianBlur(drawn, (0, 0), 6), spot, 100, CharcoalParams())
    x, y = (round(spot.square[i] * people.shape[1 - i]) for i in (0, 1))
    size = spot.photo.shape[0]
    face = cv2.erode(spot.mask, np.ones((9, 9), np.uint8)) > 127
    roughness = [cv2.Laplacian(p[y:y + size, x:x + size].mean(axis=2), cv2.CV_64F)[face].std() for p in (out, drawing)]
    assert roughness[0] > 0.4 * roughness[1]


# ---- in the window -------------------------------------------------------------------------------


@pytest.fixture
def window(qtbot, settings, tmp_path, engine):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [PEOPLE, COFFEE])
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(0)
    c = w.controls
    c.style_buttons.button(c.style_buttons.keys.index(styles.CHARCOAL)).setChecked(True)
    w.show()
    yield w
    w.close()


def choose_mode(w, mode):
    w.controls.identity.setCurrentIndex(w.controls.identity.findData(mode))
    w.controls.identity.activated.emit(0)


def test_the_panel_starts_folded_and_only_shows_what_works(window):
    c = window.controls
    shown = lambda widget: c.identity_section.form.isRowVisible(widget)  # noqa: E731
    assert not c.identity_section.toggle.isChecked() and c.identity.currentData() == "preserve"
    assert not shown(c.version) and not shown(c.face_button) and not shown(c.face_strength_row) and "nothing to set" in c.face_note.text()
    c.set_ai_status(True, "")
    c.method_buttons.button(1).setChecked(True)
    assert shown(c.face_strength_row)


def test_morph_in_the_window(qtbot, window):
    w, image_id = window, window.gallery.current_id()
    warned = []
    w.warn = lambda title, text: warned.append(text)

    def use(dialog):
        assert isinstance(dialog, FaceDialog) and dialog.face.count() == 3
        dialog.show()
        dialog.choose_face(dialog.face.itemData(1))
        dialog.keep_button.click()
        assert "Nothing is changed" in dialog.note.text()
        dialog.look.setCurrentIndex(0)
        dialog._look_chosen()
        qtbot.waitUntil(lambda: "Preview" in dialog.after_title.text(), timeout=20000)
        assert not store.references(w.project, image_id), "a preview keeps nothing"
        dialog.parts["jaw"].setValue(80)
        assert dialog.look.currentData() == "custom"
        dialog.keep_button.click()
        dialog.chance.click()
        dialog.keep_button.click()
        assert dialog.versions.count() == 3
        dialog.versions.setCurrentRow(1)
        dialog.use_button.click()
        return True

    # Without a version nothing may be made, and above all not from the original.
    w.run_dialog = lambda dialog: dialog.reject() or False
    choose_mode(w, store.MORPH)
    assert w.controls.identity_section.toggle.isChecked()
    assert w.process_selected() == 0 and "No changed face is chosen" in warned[-1]
    w.run_dialog = use
    w.controls.face_button.click()
    assert w.controls.version.currentText() == "Morph 1" and w.controls.version.count() == 2
    w.process_selected()
    idle(qtbot, w)
    run = next(iter(w.project.runs.values()))
    assert run.status == COMPLETED and run.data["reference"]["name"] == "Morph 1", run.data["error"]
    titles = [t for t, _, _ in w.compare._items]
    if not w._preview:
        assert titles[0] == "Original" and titles[1] == "Changed photo: Morph 1" and len(titles) == 3
    assert "morph 1" in w.results.table.item(0, 2).text() + w.results.table.item(0, 3).text() + w.results.table.item(0, 4).text()
    # The other photo has its own choice.
    w.gallery.setCurrentRow(1)
    assert w.controls.identity.currentData() == "preserve"
    w.reuse_settings(run)
    assert w.controls.version.currentData() == run.data["reference"]["reference_id"]


def test_made_up_faces_in_the_window(qtbot, window):
    w, image_id = window, window.gallery.current_id()

    def use(dialog):
        dialog.show()
        dialog.count.setValue(2)
        dialog.side.setCurrentIndex(1)
        dialog.make_button.click()
        assert dialog._busy and not dialog.make_button.isEnabled()
        qtbot.waitUntil(lambda: not dialog._busy, timeout=30000)
        made_ = store.references(w.project, image_id)
        assert [r.mode for r in made_] == [store.REPLACE] * 2 and made_[0].data["changes"][0]["seed"] != made_[1].data["changes"][0]["seed"]
        dialog.ask_name = lambda: ("Forest Muse 01", True)
        dialog.keep_person.click()
        assert dialog.person.currentText() == "Forest Muse 01" and not dialog.replace_form.isRowVisible(dialog.who)
        # The same person on another face of the same photo.
        dialog.on_top.setCurrentIndex(2)
        dialog.choose_face(dialog.face.itemData(1))
        dialog.count.setValue(1)
        dialog.make_button.click()
        qtbot.waitUntil(lambda: not dialog._busy, timeout=30000)
        last = store.references(w.project, image_id)[-1]
        assert len(last.data["changes"]) == 2 and last.data["changes"][1]["identity"]["name"] == "Forest Muse 01"
        dialog.confirm = lambda *a: True
        dialog.versions.setCurrentRow(1)
        dialog.delete_button.click()
        assert dialog.versions.count() == 3
        dialog.versions.setCurrentRow(2)
        dialog.use_button.click()
        return True

    w.run_dialog = use
    choose_mode(w, store.REPLACE)
    assert store.chosen(w.project, image_id).mode == store.REPLACE and w.controls.version.count() == 2


def test_the_window_says_why_no_face_can_be_made(qtbot, window, engine):
    engine.models["diffusion_models"] = []
    dialog = FaceDialog(window, window.project, window.gallery.current_id(), window.runtime, store.REPLACE)
    dialog.make_button.click()
    qtbot.waitUntil(lambda: not dialog._busy, timeout=20000)
    assert "Setup_Art_Lab.bat" in dialog.note.text() and dialog.versions.count() == 1
    dialog.close()


def test_a_photo_without_faces(qtbot, window):
    window.gallery.setCurrentRow(1)
    dialog = FaceDialog(window, window.project, window.gallery.current_id(), window.runtime)
    assert "No face was found" in dialog.face_note.text() and not dialog.keep_button.isEnabled() and not dialog.make_button.isEnabled()
    dialog.close()


def test_a_click_chooses_a_face(qtbot, window):
    dialog = FaceDialog(window, window.project, window.gallery.current_id(), window.runtime)
    dialog.show()
    dialog.view.reset()
    wanted = dialog.face.itemData(2)
    target, (x, y) = dialog.before._target(), dialog.before.outlines[wanted].mean(0)
    from PySide6.QtCore import QPoint
    qtbot.mouseClick(dialog.before, Qt.MouseButton.LeftButton,
                     pos=QPoint(round(target.x() + x * target.width()), round(target.y() + y * target.height())))
    assert dialog.face_id == wanted
    dialog.close()
    time.sleep(0.01)
