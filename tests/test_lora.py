"""The Model Library and LoRAs in Art Studio (M01 to M03, M06). The AI engine here is a stand-in."""

import json

import pytest
from conftest import CAT
from lora_files import lora, safetensors
from test_scheduler import finish, job

from app import styles
from app.backends.comfy_client import BINDINGS, add_lora, build_workflow
from app.backends.comfy_runtime import ComfyRuntime
from app.core.gpu_lock import training_is_running, training_lock
from app.core.jobs import AIParams
from app.core.projects import COMPLETED, FAILED, Project
from app.core.scheduler import RunScheduler
from app.widgets.controls import ControlsPanel
from hub.project_registry import Registry
from shared import lora_registry as registry
from shared.catalog import Catalog, CatalogError


@pytest.fixture
def lab(settings, project, fake_comfy, monkeypatch):
    monkeypatch.setattr(ComfyRuntime, "owned", property(lambda self: True))
    runtime = ComfyRuntime(settings)
    fake_comfy.lora_dir = runtime.lora_dir
    scheduler = RunScheduler(runtime, lambda j: None)
    image_id = project.import_paths([CAT]).added[0]

    def draw(chosen):
        one = job(project, image_id, styles.OIL, styles.AI)
        one.run.data["parameters"]["ai"]["lora"] = chosen
        scheduler.submit([one])
        finish(scheduler)
        return one.run

    yield fake_comfy, project, draw
    scheduler.shutdown()


def add(project, file, name="Faerie", trigger="faer1_subject"):
    catalog = Catalog(project.folder)
    model_id = registry.register(catalog, file, name, trigger)
    catalog.close()
    return {"model_id": model_id, "name": name, "strength": 0.8}


@pytest.mark.parametrize(("name", "tensors", "metadata", "family"), [
    ("kohya sdxl", {"lora_unet_a_attn2_to_k.lora_down.weight": (8, 2048)}, None, registry.SDXL),
    ("kohya sd15", {"lora_unet_a_attn1_to_k.lora_down.weight": (8, 320),
                    "lora_unet_a_attn2_to_k.lora_down.weight": (8, 768)}, None, registry.SD15),
    ("sd2", {"lora_unet_a_attn2_to_v.lora_down.weight": (8, 1024)}, None, registry.SD2),
    ("diffusers sdxl", {"unet.down.attn2.to_k.lora_A.weight": (8, 2048)}, None, registry.SDXL),
    ("diffusers old", {"unet.down.attn2.processor.to_k_lora.down.weight": (8, 768)}, None, registry.SD15),
    ("text only sdxl", {"lora_te2_text_model_q.lora_down.weight": (8, 1280)}, None, registry.SDXL),
    ("flux", {"lora_unet_double_blocks_0_img_attn_qkv.lora_down.weight": (8, 3072)}, None, registry.OTHER),
])
def test_family_is_read_from_the_file(tmp_path, name, tensors, metadata, family):
    assert registry.inspect_lora(safetensors(tmp_path / "x.safetensors", tensors, metadata)).family == family


def test_files_that_are_not_loras_are_refused(tmp_path):
    full = safetensors(tmp_path / "full.safetensors", {"conditioner.embedders.1.model.x": (4, 4)})
    with pytest.raises(CatalogError, match="isn't a LoRA"):
        registry.inspect_lora(full)
    assert registry.checkpoint_family(full) == registry.SDXL
    cut = lora(tmp_path / "cut.safetensors")
    cut.write_bytes(cut.read_bytes()[:-10])
    (tmp_path / "text.safetensors").write_text("not a model at all")
    for file in (cut, tmp_path / "text.safetensors"):
        with pytest.raises(CatalogError, match="complete"):
            registry.inspect_lora(file)


def test_m01_without_a_lora_nothing_changes(lab):
    fake, _project, draw = lab
    run = draw(None)
    assert run.status == COMPLETED, run.data["error"]
    sent = fake.prompts[run.data["prompt_id"]][1]
    template = build_workflow(styles.AI_PRESETS[styles.OIL]["workflow"])
    assert sent.keys() == template.keys()
    for node_id, node in template.items():
        bound = {field for n, _c, field in BINDINGS.values() if n == node_id}
        assert {k: v for k, v in sent[node_id]["inputs"].items() if k not in bound} == \
               {k: v for k, v in node["inputs"].items() if k not in bound}
    before = {k: v for k, v in run.data["parameters"]["ai"].items() if k != "lora"}
    assert AIParams(**before) == AIParams(**before, lora=None)          # runs saved before LoRAs existed


def test_m02_a_lora_is_used_and_recorded(lab, tmp_path):
    fake, project, draw = lab
    chosen = add(project, lora(tmp_path / "mine.safetensors"))
    run = draw(chosen)
    assert run.status == COMPLETED, run.data["error"]
    sent = fake.prompts[run.data["prompt_id"]][1]
    assert sent["lora"]["inputs"] == {"model": ["1", 0], "clip": ["1", 1], "strength_model": 0.8, "strength_clip": 0.8,
                                      "lora_name": f"{chosen['model_id']}.safetensors"}
    assert (sent["6"]["inputs"]["model"], sent["4"]["inputs"]["clip"], sent["5"]["inputs"]["clip"]) == (
        ["lora", 0], ["lora", 1], ["lora", 1])
    assert sent["3"]["inputs"]["vae"] == sent["7"]["inputs"]["vae"] == ["1", 2]
    assert run.data["effective_prompt"].startswith("faer1_subject, ")
    saved = json.loads((run.folder / "run.json").read_text("utf-8"))["parameters"]["ai"]["lora"]
    assert saved["family"] == "sdxl" and len(saved["sha256"]) == 64 and saved["strength"] == 0.8
    assert not list(fake.lora_dir.glob("*.safetensors"))                # only there while it was used
    catalog = Catalog(project.folder)
    catalog.scan_art_studio()
    made = catalog.assets(kinds=("artwork",))[0]
    assert json.loads(made["metadata"])["model_id"] == chosen["model_id"]
    catalog.close()


def test_m03_problems_are_found_before_the_engine_is_used(lab, tmp_path):
    fake, project, draw = lab
    wrong = add(project, lora(tmp_path / "old.safetensors", 768), "Old one")
    run = draw(wrong)
    assert run.status == FAILED and "made for Stable Diffusion 1.5" in run.data["error"]
    good = add(project, lora(tmp_path / "mine.safetensors"))
    catalog = Catalog(project.folder)
    file = project.folder / next(m["path"] for m in registry.models(catalog) if m["name"] == "Faerie")
    lora(file, rank=5)
    assert "was changed" in draw(good).data["error"]
    file.unlink()
    assert "can't be found" in draw(good).data["error"]
    registry.remove(catalog, good["model_id"], delete_file=True)
    assert "isn't in the Model Library" in draw(good).data["error"]
    catalog.close()
    lock = training_lock()
    assert lock.tryLock(0) and training_is_running()
    assert "being trained" in draw(None).data["error"]
    lock.unlock()
    assert not training_is_running()
    assert not fake.prompts and not fake.uploads


def test_an_engine_that_isnt_ours_is_refused_with_a_reason(lab, tmp_path, monkeypatch):
    fake, project, draw = lab
    chosen = add(project, lora(tmp_path / "mine.safetensors"))
    monkeypatch.setattr(ComfyRuntime, "owned", property(lambda self: False))
    run = draw(chosen)
    assert run.status == FAILED and "started outside Faerie Art Lab" in run.data["error"] and not fake.prompts


def test_sharing_removing_and_deleting(project, tmp_path):
    source = lora(tmp_path / "mine.safetensors")
    add(project, source)
    other = Project.create("Ironwood", tmp_path / "projects")
    hub = Registry()
    hub.register(project.folder)
    hub.register(other.folder)
    assert registry.available(other.folder) == []
    catalog = Catalog(project.folder)
    model_id = registry.models(catalog)[0]["model_id"]
    registry.share(catalog, model_id, True)
    shared = registry.available(other.folder)
    assert [x.label for x in shared] == ["Faerie (from Test project)"]
    assert registry.find(other.folder, model_id, "Faerie").file.parent == project.folder / "models" / "loras"
    with pytest.raises(CatalogError, match="already in this project"):
        registry.register(catalog, source, "Again")
    kept = registry.remove(catalog, model_id, delete_file=False)
    assert kept.is_file() and registry.available(other.folder) == []
    registry.register(catalog, source, "Again")
    gone = registry.remove(catalog, registry.models(catalog)[0]["model_id"], delete_file=True)
    assert not gone.exists() and kept.is_file() and source.is_file()
    catalog.close()


def test_m06_choices_in_the_panel(qtbot, project, tmp_path):
    chosen = add(project, lora(tmp_path / "mine.safetensors"))
    add(project, lora(tmp_path / "old.safetensors", 768), "Old one")
    panel = ControlsPanel()
    qtbot.addWidget(panel)
    panel.set_loras(registry.available(project.folder))
    assert [panel.lora.itemText(i) for i in range(3)] == ["None", "Faerie", "Old one: for Stable Diffusion 1.5"]
    assert panel.lora.currentText() == "None" and not panel.lora_strength.isEnabled()
    assert not panel.lora.model().item(2).isEnabled()
    assert panel.parameters(styles.AI)["ai"]["lora"] is None
    panel.lora.setCurrentIndex(1)
    panel.lora_strength.setValue(0.65)
    assert panel.parameters(styles.AI)["ai"]["lora"] == {**chosen, "strength": 0.65}
    state = panel.state()
    panel.set_loras([])                         # removed in Training Studio meanwhile
    assert panel.lora.currentText() == "Faerie (not found)"
    fresh = ControlsPanel()
    qtbot.addWidget(fresh)
    fresh.set_loras(registry.available(project.folder))
    fresh.restore(state)
    assert fresh.parameters(styles.AI)["ai"]["lora"] == {**chosen, "strength": 0.65}
    del state["ai"][styles.STENCIL]["lora"]     # settings saved before LoRAs existed
    fresh.restore(state)
    assert fresh.parameters(styles.AI)["ai"]["lora"] is None


def test_add_lora_keeps_every_other_connection():
    workflow = build_workflow(styles.AI_PRESETS[styles.STENCIL]["workflow"])
    assert add_lora(workflow, "x", 1.0) is workflow
    assert [n for n, node in workflow.items() if ["1", 0] in node["inputs"].values()] == ["lora"]
