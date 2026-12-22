"""Fills in what the catalog can't know without opening a file: checksum, size, thumbnail, blur, look-alikes."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from app.core import imaging
from app.core.metadata import sha256_file

from .catalog import MISSING, OK, SVG, UNREADABLE, Catalog

log = logging.getLogger(__name__)
THUMBNAIL = 256
MAX_CACHE_BYTES = 400_000_000


def thumbnail_file(folder: Path, asset_id: str) -> Path:
    return Path(folder) / "library" / "thumbnails" / f"{asset_id}.jpg"


def difference_hash(gray: np.ndarray) -> str:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA).astype(int)
    return f"{int(''.join('1' if b else '0' for b in (small[:, 1:] > small[:, :-1]).ravel()), 2):016x}"


def distance(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def inspect(path: Path, thumbnail: Path) -> dict:
    """Everything about one picture. Raises ImageError or OSError."""
    image, _ = imaging.open_upright(path)
    small = imaging.fit(imaging.flatten(image), 1024)
    imaging.save(thumbnail, imaging.fit(small, THUMBNAIL))
    gray = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    # Measured at one size, so photos of any resolution can be compared.
    return {"width": image.width, "height": image.height, "dhash": difference_hash(gray),
            "sharpness": round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)}


def analyze_new(catalog: Catalog, progress=lambda done, total: None, check=lambda: None) -> int:
    """Look at every file not looked at yet. Can stop at any point and carry on next time."""
    todo = catalog.rows("SELECT asset_id, kind, storage_mode, path, sha256 FROM assets "
                        "WHERE analyzed = 0 AND availability != 'missing' ORDER BY added_at DESC")

    def look(asset):
        path = catalog.folder / asset["path"] if asset["storage_mode"] == "managed" else Path(asset["path"])
        picture = path.with_suffix(".png") if asset["kind"] == SVG else path
        try:
            found = {"availability": OK, "sha256": sha256_file(path)}
            found |= inspect(picture, thumbnail_file(catalog.folder, asset["asset_id"]))
        except imaging.ImageError:
            found = {"availability": UNREADABLE}
        except OSError as exc:
            log.warning("Could not read a file: %s", exc)
            found = {"availability": UNREADABLE if path.exists() else MISSING}
        return asset["asset_id"], found

    workers = max(1, min(4, (os.cpu_count() or 2) - 1))
    with ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(todo), 24):
            check()
            results = list(pool.map(look, todo[start:start + 24]))
            with catalog.change():
                for asset_id, found in results:
                    names = ", ".join(f"{k} = ?" for k in found)
                    catalog.db.execute(f"UPDATE assets SET {names}, analyzed = 1 WHERE asset_id = ?",
                                       (*found.values(), asset_id))
            progress(min(start + 24, len(todo)), len(todo))
    return len(todo)


def refresh(catalog: Catalog, progress=lambda done, total: None, check=lambda: None) -> None:
    """Everything needed to bring a project's catalog up to date."""
    catalog.scan_art_studio(check)
    catalog.check_references(check)
    analyze_new(catalog, progress, check)
    catalog.scan_art_studio(check)     # now that checksums are known, find copies
    prune_thumbnails(catalog)


def prune_thumbnails(catalog: Catalog, limit: int = MAX_CACHE_BYTES) -> None:
    """Drop the oldest thumbnails over the size limit. They're made again when needed."""
    files = [(f.stat().st_mtime, f.stat().st_size, f) for f in thumbnail_file(catalog.folder, "x").parent.glob("*.jpg")]
    known = {row[0] for row in catalog.db.execute("SELECT asset_id FROM assets")}
    total = sum(size for _, size, _ in files)
    for _, size, file in sorted(files):
        if total <= limit and file.stem in known:
            continue
        file.unlink(missing_ok=True)
        total -= size


def similar_groups(photos: list[dict], limit: int = 5) -> list[list[str]]:
    """Groups of photos that are the same picture or nearly so (burst shots, resized copies)."""
    known = [p for p in photos if p["dhash"]]
    if not known:
        return []
    bits = np.array([[int(c) for c in f"{int(p['dhash'], 16):064b}"] for p in known], np.int16)
    parent = list(range(len(known)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(known) - 1):
        for j in np.flatnonzero(np.abs(bits[i + 1:] - bits[i]).sum(axis=1) <= limit) + i + 1:
            a, b = known[i], known[j]
            # Plain pictures (sky, snow) share a hash without being alike, so shape must match too.
            if a["sha256"] == b["sha256"] or abs(a["width"] / a["height"] - b["width"] / b["height"]) < 0.05:
                parent[root(j)] = root(i)
    groups: dict[int, list[str]] = {}
    for i, photo in enumerate(known):
        groups.setdefault(root(i), []).append(photo["asset_id"])
    return [g for g in groups.values() if len(g) > 1]

