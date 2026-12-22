"""Runs the real Art Studio in its own process and presses its buttons, then writes down what it saw.

    python drive_art_studio.py SCENARIO REPORT.json [--direct] PROJECT_FOLDER

Only message boxes are answered automatically. Everything else is the shipped program.
"""

import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer  # noqa: E402

from app.__main__ import main  # noqa: E402
from app.main_window import MainWindow  # noqa: E402

scenario, report_file, *flags, folder = sys.argv[1:]
report = {"asked": [], "warned": []}
answers = {"busy": [False, True]}.get(scenario, [])


def confirm(window, title, text):
    report["asked"].append(text)
    return answers.pop(0)


MainWindow.confirm = confirm
MainWindow.warn = lambda window, title, text: report["warned"].append(f"{title}: {text}")


def save():
    Path(report_file).write_text(json.dumps(report), "utf-8")


def leave(w):
    w.actions_by_name["leave"].trigger()


def look(w):
    report.update(title=w.windowTitle(), context=w.context_label.text(), leave=w.actions_by_name["leave"].text(),
                  folder=str(w.project.folder), photos=[i["original_name"] for i in w.project.images],
                  runs=sorted(w.project.runs), locked=(w.project.folder / ".in_use.lock").exists(),
                  statuses=sorted(r.status for r in w.project.runs.values()),
                  shown=[r.id for r in w.shown_runs], visible=w.isVisible())
    save()


def steps(w):
    """Each yield waits until the given condition is true."""
    yield lambda: w.project and not w.compare._loading
    look(w)
    if scenario in ("process", "busy", "crash"):
        w.gallery.check_all(scenario != "process")
        if scenario != "process":
            w.controls.style_buttons.button(1).setChecked(True)   # paintings take long enough to interrupt
        report["started"] = w.process_selected()
        save()
    if scenario == "process":
        yield lambda: not w.scheduler.active()
        look(w)
    elif scenario == "busy":
        yield lambda: any(r.status == "running" for r in w.project.runs.values())
        leave(w)                                                  # answered No
        report["still_open"] = w.isVisible() and bool(w.scheduler.active())
        save()
    elif scenario == "crash":
        yield lambda: any(r.status == "running" for r in w.project.runs.values())
        os._exit(1)
    elif scenario.startswith("switch:"):
        w.open_project(scenario.split(":", 1)[1])
        look(w)
    leave(w)
    save()


original = MainWindow.__init__


def start(self, *args, **kwargs):
    original(self, *args, **kwargs)
    todo = steps(self)
    waiting = [next(todo)]
    timer = QTimer(self, interval=30)

    def tick():
        if waiting[0]():
            timer.stop()   # closing handles events, which must not start the next step early
            try:
                waiting[0] = next(todo)
                timer.start()
            except StopIteration:
                pass
            except Exception:
                traceback.print_exc()
                os._exit(70)   # fail now, rather than wait behind an error box

    timer.timeout.connect(tick)
    timer.start()


MainWindow.__init__ = start
code = main([folder] if "--direct" in flags else ["--from-hub", folder])
save()
sys.exit(code)
