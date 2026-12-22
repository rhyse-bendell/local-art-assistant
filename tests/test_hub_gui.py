"""The Hub window on its own. Opening the real Art Studio is tested in test_hub_processes.py."""

import shutil
from pathlib import Path

import pytest
from hub_helpers import legacy_copy, snapshot

from app.core.projects import Project
from hub.dialogs import GUIDE, ManageDialog
from hub.main_window import HubWindow
from hub.project_registry import Registry


@pytest.fixture
def open_hub(qtbot, settings):
    settings.save()

    def make(registry=None):
        w = HubWindow(registry or Registry())
        w.warnings, w.questions, w.answer = [], [], True
        w.warn = lambda title, text: w.warnings.append(text)
        w.confirm = lambda title, text: w.questions.append(text) or w.answer
        qtbot.addWidget(w)
        w.show()
        settle(qtbot, w)
        return w
    return make


def settle(qtbot, w):
    qtbot.waitUntil(lambda: bool(w.ai_label.text()) and w.pool.activeThreadCount() == 0, timeout=10000)
    qtbot.wait(50)


def test_h02_first_run_guides_without_inventing_a_project(qtbot, open_hub, settings):
    w = open_hub()
    assert "Create a new one" in w.details.text()
    assert not w.art_button.isEnabled() and "Choose a project first" in w.art_note.text()
    assert w.new_button.isEnabled() and w.open_button.isEnabled()
    assert not w.add_found_button.isVisible()
    assert not w.registry.entries and not Path(settings.projects_root).exists()
    w.close()


def test_first_run_offers_projects_made_before_the_hub(qtbot, open_hub, settings):
    root = Path(settings.projects_root)
    folders = [legacy_copy(root / n, project_id=n, display_name=n.title()) for n in ("faerie", "ironwood")]
    before = [snapshot(f) for f in folders]
    w = open_hub()
    assert not w.registry.entries and "2 existing Art Studio projects" in w.details.text()
    w.add_found_button.click()
    settle(qtbot, w)
    assert {e.name for e in w.registry.entries} == {"Faerie", "Ironwood"} and w.registry.active
    assert [snapshot(f) for f in folders] == before
    assert w.art_button.isEnabled() and "Photos in Art Studio: 2 of 100     Finished results: 2" in w.details.text()
    w.close()


def test_switching_and_restarting(qtbot, open_hub, tmp_path):
    w = open_hub()
    faerie, ironwood = w.create_project("Faerie", tmp_path), w.create_project("Ironwood", tmp_path)
    settle(qtbot, w)
    assert w.chooser.currentText() == "Ironwood" and ironwood.folder in w.details.text()
    assert [b.text() for b in w.recent_buttons] == ["Faerie"]
    w.recent_buttons[0].click()
    settle(qtbot, w)
    assert w.chooser.currentText() == "Faerie" and faerie.folder in w.details.text()
    w.close()
    again = open_hub()
    assert again.chooser.currentText() == "Faerie" and again.art_button.isEnabled()
    again.close()


def test_h08_missing_folder_is_explained_not_replaced(qtbot, open_hub, tmp_path):
    w = open_hub()
    w.create_project("Ironwood", tmp_path)
    faerie = w.create_project("Faerie", tmp_path)
    settle(qtbot, w)
    w.close()
    away = tmp_path / "unplugged"
    shutil.move(faerie.folder, away)
    w = open_hub()
    assert w.registry.active.name == "Faerie" and "can't be found" in w.details.text()
    assert w.chooser.currentText() == "Faerie  (folder missing)"
    assert not w.art_button.isEnabled() and w.locate_button.isVisible() and w.forget_button.isVisible()
    shutil.move(away, faerie.folder)
    w.refresh()
    settle(qtbot, w)
    assert w.art_button.isEnabled() and not w.locate_button.isVisible()
    w.close()


def test_damaged_project_can_be_seen_but_not_opened(qtbot, open_hub, tmp_path):
    w = open_hub()
    entry = w.create_project("Faerie", tmp_path)
    (Path(entry.folder) / "project.json").write_text("half a fi", "utf-8")
    w.refresh()
    settle(qtbot, w)
    assert "damaged" in w.details.text() and not w.art_button.isEnabled() and not w.locate_button.isVisible()
    w.close()


def test_problems_and_questions_reach_the_user(qtbot, open_hub, tmp_path):
    w = open_hub()
    assert w.add_project(tmp_path) is None and "no project.json" in w.warnings[-1]
    entry = w.create_project("Faerie", tmp_path / "a")
    shutil.copytree(entry.folder, tmp_path / "copy")
    w.answer = False
    assert w.add_project(tmp_path / "copy") is None and "separate project" in w.questions[-1]
    assert len(w.registry.entries) == 1
    w.answer = True
    assert w.add_project(tmp_path / "copy")
    settle(qtbot, w)
    # Two projects with one name also show their folders.
    assert w.chooser.currentText() == "Faerie  (copy)"
    w.close()


def test_manage_dialog(qtbot, open_hub, tmp_path):
    w = open_hub()
    entry = w.create_project("Faerie", tmp_path)
    settle(qtbot, w)
    dialog = ManageDialog(w)
    qtbot.addWidget(dialog)
    dialog.table.selectRow(0)
    assert dialog.buttons["rename"].isEnabled() and not dialog.buttons["locate"].isEnabled()
    w.rename_project(entry.hub_project_id, "Fae")
    settle(qtbot, w)
    assert dialog.table.item(0, 0).text() == "Fae" == Project.open(entry.folder).name == w.chooser.currentText()
    dialog.buttons["forget"].click()
    settle(qtbot, w)
    assert "stay" in w.questions[-1] and dialog.table.rowCount() == 0
    assert (Path(entry.folder) / "project.json").is_file() and not w.art_button.isEnabled()
    w.close()


def test_future_workspaces_are_labelled_and_disabled(open_hub):
    w = open_hub()
    assert [(b.text(), b.isEnabled()) for b in w.planned_buttons] == [
        ("Coming later", False), ("Coming next", False), ("Planned", False)]
    assert GUIDE.is_file()
    w.close()
