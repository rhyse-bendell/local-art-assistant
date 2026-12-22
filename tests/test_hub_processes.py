"""The Hub with the real Art Studio in its own process. drive_art_studio.py only presses the buttons."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hub_helpers import DRIVER, legacy_copy, snapshot
from test_library import pictures
from PySide6.QtCore import QLockFile

from app import paths
from app.core.metadata import read_json
from app.core.projects import CANCELED, COMPLETED, INTERRUPTED, Project
from hub.main_window import HubWindow
from hub.project_registry import Registry
from hub.workspace_launcher import LIBRARY, TRAINING


@pytest.fixture
def hub(qtbot, settings):
    settings.save()
    w = make_hub(qtbot)
    yield w
    w.launcher.stop()
    w.close()


def make_hub(qtbot):
    w = HubWindow(Registry())
    w.warnings, w.hidden = [], 0
    w.warn = lambda title, text: w.warnings.append(text)
    w.confirm = lambda title, text: True
    qtbot.addWidget(w)
    w.show()
    return w


def visit(qtbot, w, tmp_path, scenario):
    """Open Art Studio with the Hub's button and wait until the Hub is back. Returns what Art Studio saw."""
    report = tmp_path / "report.json"
    report.unlink(missing_ok=True)
    w.launcher.command = (str(DRIVER), scenario, str(report))
    qtbot.waitUntil(w.art_button.isEnabled, timeout=10000)
    seen_hidden = []
    w.launcher.ready.connect(lambda: seen_hidden.append(not w.isVisible()))
    w.art_button.click()
    assert w.launcher.running and not w.art_button.isEnabled() and not w.chooser.isEnabled()
    assert not w.launcher.start(w.registry.active.folder), "a second Art Studio must not start"
    qtbot.waitUntil(lambda: not w.launcher.running, timeout=90000)
    assert w.isVisible()
    log = w.launcher.log_file.read_text("utf-8", "replace")
    assert "Traceback" not in log, log
    data = json.loads(report.read_text("utf-8"))
    data["hub_was_hidden"] = seen_hidden[-1:] == [True]
    return data


def free(folder) -> bool:
    return not (Path(folder) / ".in_use.lock").exists()


def test_h05_h06_h07_faerie_then_ironwood(qtbot, hub, tmp_path):
    root = tmp_path / "Projekte mit Ümläuten & more"
    faerie = legacy_copy(root / "faerie", project_id="aaaaaa", display_name="Faerie")
    ironwood = legacy_copy(root / "ironwood", project_id="bbbbbb", display_name="Ironwood")
    old_files = {k: v for k, v in snapshot(faerie).items() if k.startswith(("sources", "runs", "exports"))}
    hub.add_project(ironwood)
    hub.add_project(faerie)

    seen = visit(qtbot, hub, tmp_path, "process")
    assert Path(seen["folder"]) == faerie and seen["photos"] == ["cat.jpg", "coffee.jpg"]
    assert seen["title"].startswith("Faerie - Art Studio") and seen["context"] == "Faerie  /  Art Studio"
    assert seen["leave"].endswith("Return to Hub") and seen["locked"] and seen["hub_was_hidden"]
    assert seen["started"] == 1 and seen["statuses"] == [COMPLETED] * 3
    assert free(faerie) and hub.registry.active.name == "Faerie" and not hub.message.isVisible()
    qtbot.waitUntil(lambda: "Finished results: 3" in hub.details.text(), timeout=10000)
    now = snapshot(faerie)
    assert {k: now[k] for k in old_files} == old_files, "earlier photos and results must stay as they were"
    new_run = set(seen["runs"]) - {Path(k).parts[1] for k in old_files if k.startswith("runs")}
    assert len(new_run) == 1

    hub.recent_buttons[0].click()
    seen = visit(qtbot, hub, tmp_path, "look")
    assert Path(seen["folder"]) == ironwood and seen["title"].startswith("Ironwood")
    assert len(seen["runs"]) == 2 and not new_run & set(seen["runs"])
    assert free(ironwood) and Registry().active.name == "Ironwood"


def test_h09_leaving_while_work_is_running(qtbot, hub, tmp_path):
    folder = legacy_copy(tmp_path / "faerie")
    hub.add_project(folder)
    seen = visit(qtbot, hub, tmp_path, "busy")
    assert len(seen["asked"]) == 2 and "Cancel them and close?" in seen["asked"][0]
    assert seen["still_open"], "answering No must keep Art Studio and its work going"
    statuses = sorted(read_json(p)["status"] for p in folder.glob("runs/*/run.json"))
    assert statuses.count(COMPLETED) >= 2 and set(statuses) <= {COMPLETED, CANCELED} and CANCELED in statuses
    assert free(folder) and not hub.message.isVisible()


def test_h10_crash_is_reported_and_the_project_still_opens(qtbot, hub, tmp_path):
    folder = legacy_copy(tmp_path / "faerie")
    hub.add_project(folder)
    visit(qtbot, hub, tmp_path, "crash")
    assert "stopped unexpectedly" in hub.message_text.text() and hub.message_log.isVisible()
    left = [read_json(p)["status"] for p in folder.glob("runs/*/run.json")]
    assert len(left) == 4 and left.count(COMPLETED) == 2, "the Hub must not touch unfinished runs"
    qtbot.waitUntil(lambda: "2 unfinished" in hub.details.text(), timeout=10000)

    seen = visit(qtbot, hub, tmp_path, "look")
    assert not seen["warned"] and seen["statuses"] == [COMPLETED] * 2 + [INTERRUPTED] * 2
    assert not hub.message.isVisible()


def test_project_open_elsewhere_leads_back_to_the_hub(qtbot, hub, tmp_path):
    folder = legacy_copy(tmp_path / "faerie")
    hub.add_project(folder)
    lock = QLockFile(str(folder / ".in_use.lock"))
    assert lock.tryLock(0)
    before = snapshot(folder)
    seen = visit(qtbot, hub, tmp_path, "look")
    assert "already open in another" in seen["warned"][0] and not seen["hub_was_hidden"]
    assert snapshot(folder) == before and not hub.message.isVisible()
    lock.unlock()


def test_library_training_studio_and_a_crash_in_it(qtbot, hub, tmp_path):
    """L06, T03: the shared catalog is the same from each window, and photos reach Art Studio through the Library."""
    legacy_copy(tmp_path / "faerie")
    entry = hub.registry.register(tmp_path / "faerie")
    hub.registry.activate(entry.hub_project_id)
    hub.refresh()
    photos = pictures(tmp_path / "my photos", 5)
    def visit_place(place, scenario):
        file = tmp_path / f"{scenario}.json"
        hub.launcher.command = (str(Path(__file__).with_name("drive_workspace.py")), scenario, str(file), str(photos[0].parent))
        qtbot.waitUntil(hub.workspace_buttons[place].isEnabled, timeout=10000)
        hub.workspace_buttons[place].click()
        qtbot.waitUntil(lambda: hub.launcher.running, timeout=5000)
        qtbot.waitUntil(lambda: not hub.launcher.running and hub.isVisible(), timeout=60000)
        qtbot.waitUntil(hub.workspace_buttons[place].isEnabled, timeout=10000)
        return json.loads(file.read_text("utf-8")) if file.exists() else None

    seen = visit_place(LIBRARY, "library")
    assert seen["listed"] == 5 and not seen["warned"] and seen["leave"] == "← Return to Hub"
    assert "Copy 2 photos" in seen["asked"][0]
    assert len(Project.open(entry.folder).images) == 4
    assert visit_place(TRAINING, "training-crash") is None
    assert "Training Studio stopped unexpectedly" in hub.message_text.text()
    seen = visit_place(TRAINING, "training")
    assert seen["found"] == ["Faerie", 9]          # work done before the crash is still there (4 + 5 photos)
    assert seen["versions"] == 1 and not seen["warned"], seen
    assert "Datasets: 1" in hub.details.text()
    hub.close()


def test_hub_follows_a_project_change_made_inside_art_studio(qtbot, hub, tmp_path):
    hub.add_project(legacy_copy(tmp_path / "faerie", project_id="aaaaaa"))
    other = legacy_copy(tmp_path / "Irönwood", project_id="bbbbbb", display_name="Ironwood")
    visit(qtbot, hub, tmp_path, f"switch:{other}")
    assert hub.registry.active.name == "Ironwood" and Path(hub.registry.active.folder) == other
    assert "now the current project" in hub.message_text.text() and not hub.message_log.isVisible()


def test_art_studio_that_cannot_start_is_reported(qtbot, hub, tmp_path):
    hub.add_project(legacy_copy(tmp_path / "faerie"))
    hub.launcher.command = ("-m", "no_such_module")
    qtbot.waitUntil(hub.art_button.isEnabled, timeout=10000)
    hub.art_button.click()
    qtbot.waitUntil(lambda: not hub.launcher.running, timeout=20000)
    assert "stopped unexpectedly" in hub.message_text.text()
    assert "no_such_module" in hub.launcher.log_file.read_text("utf-8")


HUB_PROBE = """
import json, sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
import hub.__main__ as entry
from hub.main_window import HubWindow
QMessageBox.information = staticmethod(lambda *a: print(json.dumps({"told": a[2]})))
show = HubWindow.showEvent
def shown(self, event):
    show(self, event)
    QTimer.singleShot(700, look)
    self.probe = True
def look():
    w = next(w for w in QApplication.topLevelWidgets() if isinstance(w, HubWindow))
    print(json.dumps({"title": w.windowTitle(), "active": w.registry.active and w.registry.active.name,
                      "editor_loaded": "app.main_window" in sys.modules}), flush=True)
    if sys.argv[1] == "wait": sys.stdin.readline()
    w.close()
HubWindow.showEvent = shown
sys.exit(entry.main(sys.argv[2:]))
"""


def start_hub(*args):
    return subprocess.Popen([sys.executable, "-c", HUB_PROBE, *map(str, args)], cwd=paths.REPO_ROOT,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=os.environ.copy())


def test_h01_normal_start_shows_the_hub_and_only_once(settings, tmp_path):
    settings.save()
    folder = legacy_copy(tmp_path / "faerie", display_name="Faerie")
    first = start_hub("wait", folder)
    seen = json.loads(first.stdout.readline())
    assert seen == {"title": "Faerie Art Lab", "active": "Faerie", "editor_loaded": False}
    second = start_hub("go")
    assert "already open" in json.loads(second.communicate(timeout=30)[0])["told"] and second.returncode == 0
    first.communicate("\n", timeout=30)
    assert first.returncode == 0
    again = start_hub("go")
    assert json.loads(again.communicate(timeout=30)[0])["active"] == "Faerie"


def test_h12_art_studio_still_starts_directly(settings, tmp_path):
    settings.save()
    folder = legacy_copy(tmp_path / "Old projects" / "faerie")
    report = tmp_path / "report.json"
    done = subprocess.run([sys.executable, str(DRIVER), "look", str(report), "--direct", str(folder)],
                          capture_output=True, text=True, timeout=60)
    seen = json.loads(report.read_text("utf-8"))
    assert done.returncode == 0 and seen["leave"] == "Close Art Studio" and len(seen["runs"]) == 2
    assert "@hub" not in done.stdout and not (folder / "hub.json").exists() and free(folder)
    assert len(Project.open(folder).runs) == 2
