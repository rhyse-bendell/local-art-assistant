"""Train, Evaluate and Model Library in the real window (M04 to M06, T06), with a stand-in for the trainer itself."""

import json
import sys
from pathlib import Path

import pytest
from hub_helpers import legacy_copy
from lora_files import lora, safetensors
from test_training_datasets import ready_dataset, settle
from test_library import pictures

from app.backends import comfy_runtime
from app.core.gpu_lock import training_is_running
from app.core.metadata import atomic_write_json
from app.core.settings import Settings
from app.widgets.controls import ControlsPanel
from shared import lora_registry
from shared.catalog import Catalog
from training_studio import datasets, runs
from training_studio.main_window import EVALUATE, MODELS, TRAIN, TrainingWindow
from training_studio.sd_scripts import SdScripts, process_exists, trainer_dir
from training_studio.trainer import FAILED, FINISHED, STOPPED, Environment

FAKE = Path(__file__).with_name("fake_trainer")
CARD = Environment(True, "Ready.", "sd-scripts test", "Test card", 12, 11, True)


@pytest.fixture
def folder(tmp_path):
    folder = legacy_copy(tmp_path / "faerie")
    catalog = Catalog(folder)
    dataset, _rows = ready_dataset(catalog, pictures(tmp_path / "photos", 6, (200, 160)))
    datasets.make_version(catalog, dataset)
    catalog.close()
    return folder


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """The stand-in trainer, and a file shaped like an SDXL model where the AI engine keeps its own."""
    engine = tmp_path / "engine"
    (engine / "comfy").mkdir(parents=True)
    (engine / "main.py").write_text("")
    safetensors(engine / "models" / "checkpoints" / "sd_xl_base_1.0.safetensors",
                {"conditioner.embedders.1.model.x": (4, 4)})
    settings = Settings.load()
    settings.comfy_dir, settings.comfy_python, settings.comfy_port = str(engine), sys.executable, 1
    settings.save()
    trainer_dir().mkdir(parents=True, exist_ok=True)
    (trainer_dir() / "tokenizers").mkdir()
    atomic_write_json(trainer_dir() / "installed.json", {
        "python": sys.executable, "scripts": str(FAKE), "tokenizers": "tokenizers", "version": "test", "commit": "test"})
    monkeypatch.setattr(SdScripts, "inspect_environment", lambda self: CARD)
    return engine


@pytest.fixture
def open_window(qtbot, folder):
    opened = []

    def make():
        w = TrainingWindow(folder)
        w.warnings, w.asked, w.answer, w.stops = [], [], True, []
        w.warn = lambda title, text: w.warnings.append(text)
        w.confirm = lambda title, text: w.asked.append(text) or w.answer
        w.train._ask_to_stop = lambda: w.stops.pop(0)
        opened.append(w)
        qtbot.addWidget(w)
        w.show()
        settle(qtbot, w)
        w.steps.setCurrentIndex(TRAIN)
        return w

    yield make
    for w in opened:
        w.train.adapter.cancel(True)
        w.close()


def begin(qtbot, w, steps=6, versions=2, name="Faerie portrait"):
    w.train.name.setText(name)
    w.train.steps.setValue(steps)
    w.train.versions.setValue(versions)
    w.train.start_button.click()
    qtbot.waitUntil(lambda: w.train.adapter.active or bool(w.warnings), timeout=20000)


def ended(qtbot, w):
    qtbot.waitUntil(lambda: not w.train._poll.isActive(), timeout=40000)
    return runs.all_runs(w.folder)[0]


def test_t06_without_a_trainer_the_tab_explains_and_the_rest_works(open_window):
    w = open_window()
    assert "isn't installed" in w.train.about.text() and "Setup_Training_Studio" in w.train.about.text()
    assert not w.train.start_button.isEnabled() and w.train.version.count() == 1
    for step in (EVALUATE, MODELS):
        w.steps.setCurrentIndex(step)
    assert "Nothing to compare yet" in w.evaluate.about.text()


def test_m04_m06_train_compare_and_choose(qtbot, open_window, installed, folder):
    w = open_window()
    assert w.train.steps.value() == 800 and "faer1_subject, forest" in w.train.prompts.toPlainText()
    begin(qtbot, w, 20)
    assert not w.warnings and training_is_running() and not w.train.start_button.isEnabled()
    qtbot.waitUntil(lambda: "of 20" in w.train.state.text(), timeout=20000)
    run = ended(qtbot, w)
    assert run["status"] == FINISHED and not training_is_running()
    assert run["dataset"]["version"] == 1 and run["dataset"]["photos"] == 4 and run["trigger_word"] == "faer1_subject"
    assert len(run["base_model"]["sha256"]) == len(run["dataset"]["manifest_sha256"]) == 64
    args = json.loads((run["folder"] / "trainer_arguments.json").read_text("utf-8"))
    assert "--no_metadata" in args and "--network_train_unet_only" in args
    assert "forest" not in (run["folder"] / "train.log").read_text("utf-8")          # no caption text in logs
    assert "forest" not in " ".join(args)

    w.train.compare_button.click()
    assert w.steps.currentIndex() == EVALUATE and sorted(w.evaluate.add_buttons) == [10, 20]
    checkpoint = w.train.adapter.list_checkpoints(run["folder"])[0]
    assert len(checkpoint.samples) == len(run["settings"]["prompts"]) == 2
    assert runs.holdout_picture(folder, run, "faer1_subject, forest").parent.name == "holdout"
    w.evaluate.add(checkpoint, "Faerie at step 10")
    settle(qtbot, w)
    w.steps.setCurrentIndex(MODELS)
    assert w.models.chosen()["name"] == "Faerie at step 10" and not w.warnings
    w.close()

    panel = ControlsPanel()               # the project's Art Studio
    qtbot.addWidget(panel)
    panel.set_loras(lora_registry.available(folder))
    assert panel.lora.itemText(1) == "Faerie at step 10"
    assert lora_registry.available(folder)[0].trigger_word == "faer1_subject"


def test_m05_stop_continue_and_closing_ask_first(qtbot, open_window, installed):
    w = open_window()
    begin(qtbot, w, 40, 1)
    qtbot.waitUntil(lambda: "step 3" in w.train.state.text() or "step 4" in w.train.state.text(), timeout=20000)
    w.stops = [False]
    assert not w.close() and w.train.adapter.active and not w.is_closed               # Keep Open
    w.train.stop_button.click()
    run = ended(qtbot, w)
    assert run["status"] == STOPPED and w.train.resume_button.isEnabled()
    first = w.train.adapter.list_checkpoints(run["folder"])[-1].step
    w.train.resume_button.click()
    qtbot.waitUntil(lambda: w.train.adapter.active, timeout=20000)
    qtbot.waitUntil(lambda: w.train.adapter.progress().step > first, timeout=20000)     # goes on, doesn't start over
    w.stops = [True]
    w.close()                                                                          # saves, then closes by itself
    qtbot.waitUntil(lambda: w.is_closed, timeout=20000)
    assert not training_is_running() and runs.all_runs(w.folder)[0]["status"] == STOPPED
    assert w.train.adapter.list_checkpoints(run["folder"])[-1].step > first


@pytest.mark.parametrize(("mode", "text"), [
    ("out of memory", "ran out of memory"), ("bad start", "ValueError: the photos could not be read")])
def test_failures_are_explained(qtbot, open_window, installed, monkeypatch, mode, text):
    monkeypatch.setenv("FAKE_TRAINER", mode)
    w = open_window()
    begin(qtbot, w)
    run = ended(qtbot, w)
    assert run["status"] == FAILED and text in run["problem"] and text in w.train.state.text()
    assert not training_is_running()


def test_m05_the_graphics_card_is_never_taken_without_asking(qtbot, open_window, installed, monkeypatch):
    stopped = []

    class Busy:
        owned = True

        def stop(self):
            stopped.append(self.owned)

    monkeypatch.setattr(runs, "comfy_in_the_way", lambda settings: (Busy(), True))
    w = open_window()
    w.answer = False
    w.train.start_button.click()
    qtbot.waitUntil(lambda: bool(w.asked) and not w.tasks, timeout=20000)
    assert "own AI engine is running" in w.asked[0] and not stopped and not w.train.adapter.active
    assert w.train.start_button.isEnabled() and not runs.all_runs(w.folder)
    Busy.owned = False                          # someone else's: never closed, only mentioned
    w.answer = True
    begin(qtbot, w, 2, 1)
    ended(qtbot, w)
    assert "that you started yourself" in w.asked[1] and not stopped
    monkeypatch.setattr(runs, "comfy_in_the_way", lambda settings: (None, False))
    monkeypatch.setattr(SdScripts, "inspect_environment",
                        lambda self: Environment(True, "Ready.", "v", "Small card", 6, 5, True))
    w.answer = False
    w.train.start_button.click()
    qtbot.waitUntil(lambda: len(w.asked) == 3 and not w.tasks, timeout=20000)
    assert "This card has 6 GB" in w.asked[2]


def test_a_changed_dataset_or_wrong_model_stops_it_before_training(qtbot, open_window, installed, folder):
    w = open_window()
    picture = next(folder.glob("training/datasets/*/v001/train/*.txt"))
    picture.write_text("changed", "utf-8")
    begin(qtbot, w)
    settle(qtbot, w)
    assert "was changed after this version" in w.warnings[0] and not w.train.adapter.active
    safetensors(installed / "models" / "checkpoints" / "sd_xl_base_1.0.safetensors",
                {"cond_stage_model.transformer.x": (4, 4)})
    w.train.start_button.click()
    assert "is a model for Stable Diffusion 1.5" in w.warnings[1]


def test_a_run_left_over_from_a_crash_is_picked_up(qtbot, open_window, installed, folder):
    w = open_window()
    begin(qtbot, w, 60, 1)
    qtbot.waitUntil(lambda: "step" in w.train.state.text(), timeout=20000)
    process = w.train.adapter.process
    assert process_exists(process.pid)
    w.train._poll.stop()                        # as if this window had been killed: nothing is told to stop
    w.train._lock.unlock()
    w.train.adapter.process = None
    w.close()
    again = open_window()
    assert again.train.adapter.active and training_is_running()
    again.train.stop_button.click()
    process.wait(20)
    run = ended(qtbot, again)
    assert run["status"] == STOPPED and not process_exists(process.pid)
    runs.update(run["folder"], status="running")
    again.close()
    last = open_window()
    assert runs.all_runs(folder)[0]["status"] == FAILED and "closed unexpectedly" in last.train.chosen.text()


def test_models_can_be_added_shared_and_removed(qtbot, open_window, tmp_path):
    w = open_window()
    w.steps.setCurrentIndex(MODELS)
    w.answer = False
    w.models.add_file(lora(tmp_path / "old.safetensors", 768))
    assert "Stable Diffusion 1.5" in w.asked[0] and not w.models.list.count()
    w.models.add_file(lora(tmp_path / "Watercolor.safetensors"))
    settle(qtbot, w)
    assert w.models.chosen()["name"] == "Watercolor"
    w.models.trigger.setText("wtrclr")
    w.models.save_trigger()
    w.models.share_button.click()
    assert (w.models.chosen()["trigger_word"], w.models.chosen()["visibility"]) == ("wtrclr", "shared")
    file = w.folder / w.models.chosen()["path"]
    w.models.remove(delete_file=False)
    assert file.is_file() and not w.models.list.count()


def test_the_engine_check_never_starts_anything(settings):
    assert runs.comfy_in_the_way(settings) == (None, False)
    assert comfy_runtime.port_in_use(settings.comfy_port) is False


def test_setup_puts_the_trainer_in_place(installed, tmp_path, monkeypatch):
    import zipfile

    from app.core.metadata import read_json, sha256_file
    from training_studio import install_trainer

    words = installed / "comfy" / "sd1_tokenizer"
    words.mkdir()
    for name in install_trainer.WORD_LISTS:
        (words / name).write_text("{}")
    (words / "tokenizer_config.json").write_text('{"model_max_length": 8192, "name_or_path": "x/y"}')
    archive = tmp_path / "source.zip"
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("sd-scripts-abc/sdxl_train_network.py", "")
    manifest = tmp_path / "manifest.json"
    atomic_write_json(manifest, {"trainer": {"version": "1", "commit": "abc", "sha256": sha256_file(archive)}})
    monkeypatch.setattr(install_trainer.paths, "MODEL_MANIFEST", manifest)
    assert install_trainer.main(str(archive), sys.executable) == 0
    assert install_trainer.main(str(archive), sys.executable) == 0                   # and again, to repair it
    assert (trainer_dir() / "sd-scripts" / "sdxl_train_network.py").is_file()
    assert SdScripts()._installed()["version"] == "1"
    for name in install_trainer.TOKENIZERS:
        assert read_json(trainer_dir() / "tokenizers" / name / "tokenizer_config.json") == {"model_max_length": 77}
    archive.write_bytes(b"something else")
    assert install_trainer.main(str(archive), sys.executable) == 1 and SdScripts()._installed() is None
