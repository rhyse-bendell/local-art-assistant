"""Runs the real Project Library or Training Studio in its own process, presses its buttons, and reports.

    python drive_workspace.py library|training|training-crash REPORT.json PHOTO_FOLDER PROJECT_FOLDER
"""

import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer  # noqa: E402

from shared import workspace  # noqa: E402
from shared.catalog import REFERENCE  # noqa: E402

scenario, report_file, photos, folder = sys.argv[1:]
report = {"asked": [], "warned": []}


def save():
    Path(report_file).write_text(json.dumps(report), "utf-8")


workspace.WorkspaceWindow.confirm = lambda window, title, text: report["asked"].append(text) or True
workspace.WorkspaceWindow.warn = lambda window, title, text: report["warned"].append(f"{title}: {text}")


def idle(w):
    return lambda: not w.tasks


def library(w):
    yield idle(w)
    w.add_photos([photos])
    yield idle(w)
    references = [a["asset_id"] for a in w.grid.assets.assets if a["storage_mode"] == REFERENCE]
    w.grid.select(references[:2])
    w.buttons["send"].click()
    yield idle(w)
    report["listed"] = len(references)


def training(w):
    yield idle(w)
    w.add_photos([photos])
    yield idle(w)
    report["found"] = [w.dataset_box.currentText(), sum(bool(a["caption_reviewed"]) for a in w.catalog.assets())]
    if not w.dataset_id:
        w.new_dataset("Faerie", "faer1_subject")
    w.steps.setCurrentIndex(1)
    w.curate.grid.selectAll()
    w.curate.set_tag(w.catalog.tag_id("Environment", "forest"), True)
    w.curate.draft_button.click()
    w.curate.approve_button.click()
    if scenario == "training-crash":
        os._exit(1)
    w.steps.setCurrentIndex(2)
    w.curate.state_buttons["train"].click()
    w.curate.make_button.click()
    yield idle(w)
    report["versions"] = w.curate.version_list.count()
    for step in range(w.steps.count()):
        w.steps.setCurrentIndex(step)


if scenario == "library":
    from project_library.main_window import LibraryWindow as Window
    steps = library
else:
    from training_studio.main_window import TrainingWindow as Window
    steps = training
original = Window.__init__


def start(self, *args, **kwargs):
    original(self, *args, **kwargs)
    todo = steps(self)
    waiting = [next(todo)]
    timer = QTimer(self, interval=30)

    def tick():
        if waiting[0]():
            timer.stop()
            try:
                waiting[0] = next(todo)
                timer.start()
            except StopIteration:
                report.update(title=self.windowTitle(), leave=self.leave.text())
                save()
                self.leave.trigger()
            except Exception:
                traceback.print_exc()
                os._exit(70)

    timer.timeout.connect(tick)
    timer.start()


Window.__init__ = start
sys.argv = [sys.argv[0], "--from-hub", folder]
sys.exit(workspace.run(Window, scenario, scenario))
