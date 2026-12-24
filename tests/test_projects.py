import json

import numpy as np
import pytest
from conftest import CAT, make_photos
from PIL import Image

from app.core import imaging
from app.core.metadata import atomic_write_bytes, sha256_file
from app.core.projects import INTERRUPTED, Project, ProjectError


def test_a02_import_keeps_originals_untouched(project, tmp_path):
    photos = make_photos(tmp_path / "in", 20)
    before = {p: (sha256_file(p), p.stat().st_mtime_ns) for p in photos}
    report = project.import_paths(photos)
    assert len(report.added) == 20 and not report.rejected
    assert before == {p: (sha256_file(p), p.stat().st_mtime_ns) for p in photos}
    for photo, image in zip(photos, project.images, strict=True):
        copy = project.folder / image["relative_path"]
        assert image["original_name"] == photo.name
        assert sha256_file(copy) == image["sha256"] == before[photo][0]
        assert (image["width"], image["height"]) == (60, 40)
        assert project.thumbnail_path(image["image_id"]).is_file()


def test_a03_photo_101_is_refused(project, tmp_path):
    report = project.import_paths(make_photos(tmp_path / "in", 101, (8, 8)))
    assert len(report.added) == 100 == len(project.images)
    assert len(report.rejected) == 1 and "maximum of 100" in report.rejected[0][1]
    assert len(list((project.folder / "sources").iterdir())) == 100


def test_folder_import_ignores_other_files(project, tmp_path):
    folder = tmp_path / "in"
    make_photos(folder, 3)
    (folder / "notes.txt").write_text("hello")
    report = project.import_paths([folder])
    assert len(report.added) == 3 and report.ignored == 1 and not report.rejected


def test_bad_files_are_reported_and_leave_nothing_behind(project, tmp_path):
    (tmp_path / "broken.jpg").write_bytes(b"not a picture")
    cut = tmp_path / "cut.png"
    cut.write_bytes(CAT.read_bytes()[:50_000])
    (tmp_path / "phone.heic").write_bytes(b"x")
    report = project.import_paths([tmp_path / "broken.jpg", cut, tmp_path / "phone.heic", CAT, CAT])
    assert len(report.added) == 1
    assert [n for n, _ in report.rejected] == ["broken.jpg", "cut.png", "phone.heic", "cat.png"]
    assert "already in the project" in report.rejected[3][1]
    assert len(list((project.folder / "sources").iterdir())) == 1
    assert len(Project.open(project.folder).data["import_errors"]) == 4


def test_sideways_phone_photo_is_turned_upright(project, tmp_path):
    pixels = np.zeros((40, 60, 3), np.uint8)
    pixels[:, :30] = (255, 0, 0)
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to view
    path = tmp_path / "phone.jpg"
    Image.fromarray(pixels).save(path, exif=exif, quality=95)
    project.import_paths([path])
    image = project.images[0]
    assert (image["width"], image["height"]) == (40, 60)
    assert image["original_exif_orientation"] == 6
    upright = imaging.load_rgb(project.source_path(image["image_id"]))
    assert upright[5, 20, 0] > 200 and upright[55, 20, 0] < 60


def test_phone_jpg_with_a_second_picture_opens(project, tmp_path):
    from PIL import Image
    first, second = (Image.new("RGB", (80, 60), color) for color in ("red", "blue"))
    first.save(tmp_path / "phone.jpg", format="MPO", save_all=True, append_images=[second])
    added = project.import_paths([tmp_path / "phone.jpg"]).added
    assert len(added) == 1
    from app.core.imaging import load_rgb
    red, _, blue = load_rgb(project.source_path(added[0]))[30, 40]
    assert red > 200 and blue < 50, "the main picture is used"


def test_exports_drop_exif(tmp_path):
    exif = Image.Exif()
    exif[0x010E] = "private caption"
    path = tmp_path / "a.jpg"
    Image.new("RGB", (20, 20), "red").save(path, exif=exif)
    image, _ = imaging.open_upright(path)
    for fmt in ("PNG", "JPEG"):
        assert b"private caption" not in imaging.encode(image, fmt)


def test_unfinished_runs_become_interrupted(project):
    project.import_paths([CAT])
    run = project.create_run(project.images[0]["image_id"], "stencil", "classical", {"a": 1})
    run.update(status="running")
    project.save()
    again = Project.open(project.folder).runs[run.id]
    assert again.status == INTERRUPTED and "run it again" in again.data["error"]
    assert json.loads((run.folder / "run.json").read_text())["status"] == INTERRUPTED


def test_one_damaged_run_record_doesnt_block_the_project(project):
    project.import_paths([CAT])
    good = project.create_run(project.images[0]["image_id"], "stencil", "classical", {})
    bad = project.create_run(project.images[0]["image_id"], "stencil", "classical", {})
    (bad.folder / "run.json").write_text("{")
    assert list(Project.open(project.folder).runs) == [good.id]


def test_opening_something_else_explains_why(tmp_path):
    with pytest.raises(ProjectError, match="isn't a Faerie Art Lab project"):
        Project.open(tmp_path)
    (tmp_path / "project.json").write_text("nonsense")
    with pytest.raises(ProjectError, match="damaged"):
        Project.open(tmp_path)


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "a.json"
    atomic_write_bytes(path, b"old")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(OSError):
        atomic_write_bytes(path, b"new")
    assert path.read_bytes() == b"old" and len(list(tmp_path.iterdir())) == 1
