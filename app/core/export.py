"""Export copies of results. Nothing in the project is changed and no file is overwritten."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from .. import styles
from . import imaging
from .metadata import atomic_write_bytes, ascii_slug
from .projects import COMPLETED, Project, Run


@dataclass
class ExportOptions:
    svg: bool = True               # cut-safe stencils
    png_transparent: bool = True   # stencils: black on transparent (best raster for Design Space)
    png: bool = True               # stencils: black on white; paintings: full colour
    jpg: bool = False              # paintings
    suffix: str = ""
    photo_name: bool = True        # False: file names don't tell what the photo was called


def unique_path(path: Path) -> Path:
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    return candidate


def export_run(project: Project, run: Run, target: Path, options: ExportOptions) -> list[Path]:
    if run.status != COMPLETED or not run.primary_output():
        raise ValueError("Only completed results can be exported.")
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    data = run.data
    original = Path(project.image(data["source_image_id"])["original_name"]).stem
    suffix = f"_{ascii_slug(options.suffix)}" if options.suffix.strip() else ""
    base = f"{ascii_slug(original, 60) if options.photo_name else 'artwork'}_{data['style']}_{data['method']}{suffix}"
    primary = run.primary_output()
    written = []

    def copy(source: Path, extra: str = "") -> None:
        destination = unique_path(target / f"{base}{extra}{source.suffix}")
        shutil.copyfile(source, destination)
        written.append(destination)

    if data["style"] == styles.STENCIL:
        vector = primary.with_suffix(".svg")
        clear = primary.with_name(f"{primary.stem}_transparent.png")
        if options.svg and vector.is_file():
            copy(vector)
        if options.png_transparent and clear.is_file():
            copy(clear, "_transparent")
        if options.png:
            copy(primary)
    else:
        if options.png:
            copy(primary)
        if options.jpg:
            image, _ = imaging.open_upright(primary)
            destination = unique_path(target / f"{base}.jpg")
            atomic_write_bytes(destination, imaging.encode(image, "JPEG"))
            written.append(destination)
    return written
