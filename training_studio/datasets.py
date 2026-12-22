"""Datasets: which photos are in, their captions, and numbered versions that never change once made."""

import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.core import imaging
from app.core.metadata import ascii_slug, atomic_write_json, now_iso, read_json, sha256_file
from shared.analysis import similar_groups
from shared.catalog import EXCLUDE, HOLDOUT, OK, PHOTO, TRAIN, Catalog, CatalogError

TEMPLATE = "{trigger}, {caption}"
MAX_SIDE = 2048            # SDXL trains at about one megapixel; larger files only slow things down
BLURRY = 40.0
SMALL = 700 * 700
STARTER_TAGS = {
    "Framing": ("close-up", "head and shoulders", "half body", "full body", "wide shot"),
    "Head angle": ("front view", "three-quarter view", "side view", "from behind", "looking up", "looking down"),
    "Pose": ("standing", "sitting", "walking", "lying down"),
    "Expression": ("smiling", "laughing", "serious", "eyes closed"),
    "Clothing": ("casual clothes", "dress", "coat", "costume", "hat", "glasses"),
    "Hairstyle": ("long hair", "short hair", "hair tied back", "curly hair", "straight hair"),
    "Lighting": ("daylight", "golden hour", "overcast light", "indoor light", "backlit", "night"),
    "Environment": ("forest", "garden", "beach", "city", "indoors", "plain background"),
    "Style": ("photo", "film photo", "black and white"),
    "Quality": ("sharp", "best shot", "motion blur", "low light"),
}
NOT_IN_CAPTIONS = ("Quality",)   # notes for sorting, not descriptions of the picture


@dataclass
class Check:
    problems: list[str] = field(default_factory=list)     # must be fixed first
    warnings: list[str] = field(default_factory=list)     # worth knowing


def add_starter_tags(catalog: Catalog):
    if not catalog.tags():
        with catalog.change():
            for category, labels in STARTER_TAGS.items():
                for label in labels:
                    catalog.tag_id(category, label)


# ---- datasets --------------------------------------------------------------------------

def all_datasets(catalog: Catalog) -> list[dict]:
    return catalog.rows("SELECT * FROM datasets ORDER BY created_at, name")


def create(catalog: Catalog, name: str, trigger: str = "") -> str:
    name = " ".join(name.split())
    if not name:
        raise CatalogError("Please give the dataset a name.")
    if catalog.rows("SELECT 1 FROM datasets WHERE name = ?", (name,)):
        raise CatalogError("There is already a dataset with that name.")
    dataset_id = str(uuid.uuid4())
    catalog.db.execute("INSERT INTO datasets VALUES (?, ?, ?, ?, ?, ?)",
                       (dataset_id, catalog.project_id, name, check_trigger(trigger), TEMPLATE, now_iso()))
    return dataset_id


def get(catalog: Catalog, dataset_id: str) -> dict:
    return catalog.rows("SELECT * FROM datasets WHERE dataset_id = ?", (dataset_id,))[0]


def check_trigger(trigger: str) -> str:
    trigger = trigger.strip()
    if trigger and not re.fullmatch(r"[A-Za-z0-9_]+", trigger):
        raise CatalogError("The trigger word can only have letters, numbers and underscores, such as faer1_subject.")
    return trigger


def update(catalog: Catalog, dataset_id: str, trigger: str, template: str):
    catalog.db.execute("UPDATE datasets SET trigger_word = ?, caption_template = ? WHERE dataset_id = ?",
                       (check_trigger(trigger), template.strip() or TEMPLATE, dataset_id))


def set_state(catalog: Catalog, dataset_id: str, asset_ids, state: str) -> dict:
    """'' takes photos out of the dataset. Returns the earlier states, for undo."""
    before = states(catalog, dataset_id)
    with catalog.change():
        for asset_id in asset_ids:
            if state:
                catalog.db.execute("INSERT INTO dataset_photos VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET "
                                   "state = excluded.state", (dataset_id, asset_id, state))
            else:
                catalog.db.execute("DELETE FROM dataset_photos WHERE dataset_id = ? AND asset_id = ?",
                                   (dataset_id, asset_id))
    return {i: before.get(i, "") for i in asset_ids}


def states(catalog: Catalog, dataset_id: str) -> dict[str, str]:
    return dict(catalog.db.execute("SELECT asset_id, state FROM dataset_photos WHERE dataset_id = ?",
                                   (dataset_id,)).fetchall())


# ---- captions --------------------------------------------------------------------------

def caption_from_tags(catalog: Catalog, asset_ids) -> dict[str, str]:
    """A draft caption for each photo, made only from its tags."""
    labels = {i: [] for i in asset_ids}
    for row in catalog.rows("SELECT asset_id, category, label FROM asset_tags JOIN tags USING (tag_id) "
                            "ORDER BY position"):
        if row["asset_id"] in labels and row["category"] not in NOT_IN_CAPTIONS:
            labels[row["asset_id"]].append(row["label"])
    return {asset_id: tidy(", ".join(words)) for asset_id, words in labels.items()}


def tidy(caption: str) -> str:
    return ", ".join(p for p in (" ".join(part.split()) for part in caption.split(",")) if p)


def final_caption(caption: str, trigger: str, template: str = TEMPLATE) -> str:
    """What is written next to the picture. The trigger word is added here, not kept in the caption, so changing it
    or using a photo in two datasets can't leave an old one behind."""
    def has_trigger(text):
        return re.search(rf"(?<!\w){re.escape(trigger)}(?!\w)", text)

    template = template if "{caption}" in template else TEMPLATE
    if trigger and has_trigger(caption):
        template = template.replace("{trigger}", "")
    elif trigger and "{trigger}" not in template:
        template = "{trigger}, " + template
    return tidy(template.replace("{trigger}", trigger).replace("{caption}", caption))


# ---- versions --------------------------------------------------------------------------

def members(catalog: Catalog, dataset_id: str) -> list[dict]:
    return catalog.rows("SELECT a.*, p.state FROM dataset_photos p JOIN assets a USING (asset_id) "
                        "WHERE dataset_id = ? AND kind = ? ORDER BY a.name, a.asset_id", (dataset_id, PHOTO))


def check(catalog: Catalog, dataset_id: str) -> Check:
    dataset, photos = get(catalog, dataset_id), members(catalog, dataset_id)
    used = [p for p in photos if p["state"] != EXCLUDE]
    train = [p for p in used if p["state"] == TRAIN]
    found = Check()
    if not train:
        found.problems.append("No photos are marked Train.")
    gone = [p["name"] for p in used if p["availability"] != OK]
    if gone:
        found.problems.append(f"{len(gone)} photos can't be read or found: {_some(gone)}.")
    unchecked = [p["name"] for p in used if not p["caption_reviewed"]]
    if unchecked:
        found.problems.append(f"{len(unchecked)} captions haven't been approved yet: {_some(unchecked)}.")
    if not dataset["trigger_word"]:
        found.warnings.append("There's no trigger word. Without one, it's harder to call up the subject later.")
    if train and len(train) < 10:
        found.warnings.append(f"Only {len(train)} training photos. 15 to 40 varied ones usually work better.")
    if used and not any(p["state"] == HOLDOUT for p in used):
        found.warnings.append("No photos are marked Holdout, so there's nothing unseen to compare results with.")
    by_id = {p["asset_id"]: p for p in used}
    for group in similar_groups(used):
        kinds = {by_id[i]["state"] for i in group}
        names = _some([by_id[i]["name"] for i in group])
        if kinds == {TRAIN, HOLDOUT}:
            found.warnings.append(f"Nearly the same picture is in both Train and Holdout: {names}.")
        elif kinds == {TRAIN}:
            found.warnings.append(f"Nearly the same picture is in Train more than once: {names}.")
    for test, text in ((lambda p: p["sharpness"] is not None and p["sharpness"] < BLURRY, "may be blurry"),
                       (lambda p: p["width"] and p["width"] * p["height"] < SMALL, "are small for SDXL")):
        names = [p["name"] for p in train if test(p)]
        if names:
            found.warnings.append(f"{len(names)} training photos {text}: {_some(names)}.")
    return found


def _some(names: list[str]) -> str:
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def folder_of(catalog: Catalog, dataset: dict) -> Path:
    return catalog.folder / "training" / "datasets" / f"{ascii_slug(dataset['name'])}_{dataset['dataset_id'][:8]}"


def make_version(catalog: Catalog, dataset_id: str, progress=lambda done, total: None) -> dict:
    """Write the current choices as a new, separate folder. Earlier versions and the photos aren't touched."""
    problems = check(catalog, dataset_id).problems
    if problems:
        raise CatalogError("\n".join(problems))
    dataset = get(catalog, dataset_id)
    used = [p for p in members(catalog, dataset_id) if p["state"] != EXCLUDE]
    base = folder_of(catalog, dataset)
    number = 1 + max([v["version"] for v in versions(catalog, dataset_id)]
                     + [int(m[1]) for f in (base.iterdir() if base.is_dir() else ())
                        if (m := re.fullmatch(r"v(\d+)", f.name))], default=0)
    working, final = base / f".making_v{number:03}_{uuid.uuid4().hex[:6]}", base / f"v{number:03}"
    entries = []
    try:
        for state in (TRAIN, HOLDOUT):
            (working / state).mkdir(parents=True)
        for index, photo in enumerate(used):
            progress(index, len(used))
            source = catalog.full_path(photo)
            digest = sha256_file(source)
            if digest != photo["sha256"]:
                raise CatalogError(f"{photo['name']} has changed since it was looked at. "
                                   "Choose Check for Changes, then try again.")
            image, _ = imaging.open_upright(source)
            small = imaging.fit(imaging.flatten(image), MAX_SIDE)
            stem = f"{index + 1:04}"           # no original names: they can hold people's names
            file = working / photo["state"] / f"{stem}.png"
            imaging.save(file, small)          # pixels only: no location or camera details
            caption = final_caption(photo["caption"], dataset["trigger_word"], dataset["caption_template"])
            file.with_suffix(".txt").write_text(caption, encoding="utf-8", newline="\n")
            entries.append({
                "file": f"{photo['state']}/{stem}.png", "state": photo["state"], "caption": caption,
                "asset_id": photo["asset_id"], "source_sha256": digest, "sha256": sha256_file(file),
                "width": small.width, "height": small.height, "crop": None, "mask": None,
                "tags": [t["label"] for t in catalog.rows(
                    "SELECT label FROM asset_tags JOIN tags USING (tag_id) WHERE asset_id = ? ORDER BY position",
                    (photo["asset_id"],))]})
        manifest = {
            "schema_version": 1, "dataset_id": dataset_id, "name": dataset["name"], "version": number,
            "project_id": catalog.project_id, "created_at": now_iso(), "trigger_word": dataset["trigger_word"],
            "caption_template": dataset["caption_template"], "longest_side_limit": MAX_SIDE, "photos": entries}
        atomic_write_json(working / "manifest.json", manifest)
        os.rename(working, final)
    except BaseException:
        shutil.rmtree(working, ignore_errors=True)      # only ever the half-made folder from this call
        raise
    counts = {s: sum(e["state"] == s for e in entries) for s in (TRAIN, HOLDOUT)}
    catalog.db.execute("INSERT INTO dataset_versions VALUES (?, ?, ?, ?, ?, ?)",
                       (dataset_id, number, (final / "manifest.json").relative_to(catalog.folder).as_posix(),
                        counts[TRAIN], counts[HOLDOUT], manifest["created_at"]))
    return manifest


def versions(catalog: Catalog, dataset_id: str) -> list[dict]:
    return catalog.rows("SELECT * FROM dataset_versions WHERE dataset_id = ? ORDER BY version DESC", (dataset_id,))


def verify_version(folder: Path) -> dict:
    """The manifest, after checking that every picture and caption is still what was written."""
    manifest = read_json(folder / "manifest.json")
    for entry in manifest["photos"]:
        file = folder / entry["file"]
        if not file.is_file() or sha256_file(file) != entry["sha256"]:
            raise CatalogError(f"{file} was changed or removed after this dataset version was made. Make a new version.")
        if file.with_suffix(".txt").read_text("utf-8") != entry["caption"]:
            raise CatalogError(f"The caption of {file} was changed after this version was made. Make a new version.")
    return manifest
