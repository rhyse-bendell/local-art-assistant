import time

import pytest
from conftest import CAT, COFFEE, make_photos
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent

from app import styles
from app.core.export import ExportOptions
from app.core.projects import CANCELED, COMPLETED
from app.main_window import MainWindow
from app.widgets.dialogs import ExportDialog


@pytest.fixture
def window(qtbot, settings):
    w = make_window(qtbot, settings)
    yield w
    w.close()


def make_window(qtbot, settings):
    w = MainWindow(settings)
    w.warnings = []
    w.warn = lambda title, text: w.warnings.append(f"{title}: {text}")
    w.confirm = lambda title, text: True
    qtbot.addWidget(w)
    w.show()
    return w


def idle(qtbot, w):
    qtbot.waitUntil(lambda: not (w._importing or w.scheduler.active() or w.compare._loading), timeout=60000)
    qtbot.wait(50)


def drop(gallery, files):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(f)) for f in files])
    gallery.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier))


def start(qtbot, w, tmp_path, files):
    assert w.create_project("Winter Napkin", tmp_path / "projects")
    drop(w.gallery, files)
    idle(qtbot, w)


def test_full_session_and_reopen(qtbot, settings, tmp_path):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, make_photos(tmp_path / "in", 20) + [CAT])
    assert w.gallery.count() == 21 and w.count_label.text() == "21 of 100 photos, 21 ticked"
    w.gallery.check_all(False)
    w.gallery.setCurrentRow(20)
    w.gallery.item(20).setCheckState(Qt.CheckState.Checked)
    w.controls.guidance.setPlainText("keep the whiskers")
    w.controls.detail.setCurrentIndex(2)
    assert w.process_selected() == 1
    idle(qtbot, w)
    run = w.shown_runs[0]
    assert run.status == COMPLETED and run.data["parameters"]["detail"] == "detailed"
    assert w.jobs.item(0, 2).text() == "Complete"
    assert w.compare.panes[1].pixmap is not None
    w.export(w.runs_in_scope(ExportDialog.CHECKED), tmp_path / "out", ExportOptions())
    qtbot.waitUntil(lambda: len(list((tmp_path / "out").glob("*"))) == 3, timeout=10000)
    folder = w.project.folder
    w.close()

    again = make_window(qtbot, settings)
    assert again.open_project(folder)
    again.gallery.setCurrentRow(20)
    idle(qtbot, again)
    assert again.gallery.count() == 21
    assert again.shown_runs[0].id == run.id
    assert "keep the whiskers" in again.details.toPlainText()
    assert again.controls.guidance.toPlainText() == "keep the whiskers"
    assert again.controls.detail.currentData() == "detailed"
    assert again.compare.panes[1].pixmap is not None
    again.close()


def test_a10_window_stays_responsive_while_working(qtbot, window, tmp_path):
    start(qtbot, window, tmp_path, [CAT, COFFEE] + make_photos(tmp_path / "in", 6, (1200, 900)))
    assert window.process_selected() == 8
    gaps, last, seen = [], time.monotonic(), set()
    row = 0
    while window.scheduler.active():
        row = (row + 1) % window.gallery.count()
        window.gallery.setCurrentRow(row)
        qtbot.wait(5)
        now = time.monotonic()
        gaps.append(now - last)
        last = now
        seen |= {window.jobs.item(i, 2).text() for i in range(8)}
    assert max(gaps) < 0.5, f"the window froze for {max(gaps):.2f} s"
    assert {"Queued", "Classical processing", "Complete"} <= seen


def test_cancel_button(qtbot, window, tmp_path):
    start(qtbot, window, tmp_path, make_photos(tmp_path / "in", 12, (400, 300)))
    window.process_selected()
    assert window.controls.cancel_button.isEnabled()
    qtbot.waitUntil(lambda: any(r.status == COMPLETED for r in window.project.runs.values()), timeout=20000)
    window.controls.cancel_button.click()
    idle(qtbot, window)
    statuses = {r.status for r in window.project.runs.values()}
    assert statuses == {COMPLETED, CANCELED}
    assert not window.controls.cancel_button.isEnabled()


def test_ai_is_off_with_a_reason_when_not_set_up(qtbot, window):
    qtbot.waitUntil(lambda: not window._checking_ai)
    assert not window.controls.method_buttons.button(1).isEnabled()
    assert "Classical transforms remain available" in window.controls.ai_note.text()


def test_a19_compare_both_layout(qtbot, settings, fake_comfy, tmp_path):
    """Layout only: the 'AI' picture comes from the fake server."""
    w = make_window(qtbot, settings)
    qtbot.waitUntil(lambda: w.ai.ready, timeout=10000)
    start(qtbot, w, tmp_path, [CAT])
    fake_comfy.delay = 3
    w.controls.method_buttons.button(2).setChecked(True)
    assert w.process_selected() == 2
    qtbot.waitUntil(lambda: len(w.shown_runs) == 1 and w.shown_runs[0].data["method"] == styles.CLASSICAL, timeout=20000)
    assert w.scheduler.active(), "the classical result should appear before the AI one"
    idle(qtbot, w)
    w.view_buttons["both"].click()
    idle(qtbot, w)
    assert [r.data["method"] for r in w.shown_runs] == [styles.CLASSICAL, styles.AI]
    assert all(p.pixmap is not None for p in w.compare.panes)
    w.close()


def test_panes_zoom_together_and_reset(qtbot, window, tmp_path):
    start(qtbot, window, tmp_path, [CAT])
    window.process_selected()
    idle(qtbot, window)
    window.compare.actual_pixels()
    assert window.compare.view.zoom > 1
    assert window.compare.panes[0].view is window.compare.panes[1].view
    window.compare.fit()
    assert window.compare.view.zoom == 1


def test_reuse_settings(qtbot, window, tmp_path):
    start(qtbot, window, tmp_path, [CAT])
    window.controls.width.setValue(5)
    window.controls.islands.setCurrentIndex(1)
    window.process_selected()
    idle(qtbot, window)
    window.controls.restore({})
    assert window.controls.width_mm == pytest.approx(76.2)
    window.reuse_settings()
    assert window.controls.width_mm == pytest.approx(127) and window.controls.islands.currentData() == "fill"


def test_units_convert_without_changing_the_size(window):
    window.controls.units.setCurrentIndex(1)
    assert window.controls.width.value() == pytest.approx(76.2)
    window.controls.units.setCurrentIndex(0)
    assert window.controls.width.value() == pytest.approx(3) and window.controls.width_mm == pytest.approx(76.2)


def test_project_cant_be_opened_twice(qtbot, window, settings, tmp_path):
    start(qtbot, window, tmp_path, [CAT])
    other = make_window(qtbot, settings)
    assert not other.open_project(window.project.folder)
    assert "already open" in other.warnings[0]
    other.close()


def test_rejected_files_are_explained(qtbot, window, tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"nope")
    start(qtbot, window, tmp_path, [bad, CAT])
    assert window.gallery.count() == 1 and "bad.jpg" in window.warnings[0]


def test_with_nothing_ticked_the_photo_on_screen_is_processed(qtbot, window, tmp_path):
    button = window.controls.process_button
    assert not button.isEnabled()
    start(qtbot, window, tmp_path, [CAT, COFFEE])
    assert button.text() == "Process 2 Ticked Photos"
    window.gallery.check_all(False)
    window.gallery.setCurrentRow(1)
    assert button.isEnabled() and button.text() == "Process This Photo"
    button.click()
    idle(qtbot, window)
    runs = list(window.project.runs.values())
    assert [r.data["source_image_id"] for r in runs] == [window.gallery.current_id()]
    assert runs[0].status == COMPLETED


def test_reopened_project_is_ready_to_process(qtbot, settings, tmp_path):
    w = make_window(qtbot, settings)
    start(qtbot, w, tmp_path, [CAT])
    folder = w.project.folder
    w.close()
    again = make_window(qtbot, settings)
    assert again.open_project(folder)
    assert again.gallery.checked_ids() == [] and again.controls.process_button.isEnabled()
    idle(qtbot, again)
    again.close()
