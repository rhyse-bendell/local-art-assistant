"""Where an asset came from, in words. Unknown facts are called unknown."""

import json

from shared.catalog import MANAGED, MISSING, OK, PHOTO, REFERENCE, Catalog

ROLES_FROM = {"derived_from": "Made from", "copy_of": "Copy of"}
ROLES_TO = {"derived_from": "Used to make", "copy_of": "Copied into Art Studio as"}


def when(text) -> str:
    return text[:16].replace("T", " ") if text else "unknown"


def describe(catalog: Catalog, asset: dict) -> list[tuple[str, str]]:
    """(label, value) pairs."""
    meta = json.loads(asset["metadata"])
    size = f"{asset['width']} × {asset['height']}" if asset["width"] else "unknown"
    place = {MANAGED: "Inside the project", REFERENCE: "Left where it is, not copied"}[asset["storage_mode"]]
    lines = [("Name", asset["name"]), ("Pixels", size), ("Stored", place), ("File", str(catalog.full_path(asset)))]
    if asset["availability"] != OK:
        lines.append(("Problem", "The file can't be found" if asset["availability"] == MISSING
                      else "The file can't be read as a picture"))
    if meta.get("removed_from_project"):
        lines.append(("Note", "No longer in Art Studio's photo list"))
    if asset["kind"] != PHOTO:
        lines += _run_lines(catalog, asset)
    elif asset["native_id"]:
        lines.append(("Added to Art Studio", when(asset["created_at"])))
    made_from, used_for = catalog.related(asset["asset_id"])
    for role, title in ROLES_FROM.items():
        names = [a["name"] for a in made_from if a["role"] == role]
        if names:
            lines.append((title, ", ".join(names)))
        elif role == "derived_from" and asset["kind"] != PHOTO:
            lines.append((title, "unknown: the photo isn't in this project's records"))
    for role, title in ROLES_TO.items():
        found = [a for a in used_for if a["role"] == role]
        if found:
            lines.append((title, f"{len(found)} result{'s' if len(found) > 1 else ''}" if role == "derived_from"
                          else found[0]["name"]))
    if asset["kind"] == PHOTO:
        names = catalog.rows("SELECT d.name, p.state FROM dataset_photos p JOIN datasets d USING (dataset_id) "
                             "WHERE asset_id = ? AND state != 'exclude' ORDER BY d.name", (asset["asset_id"],))
        if names:
            lines.append(("In datasets", ", ".join(f"{n['name']} ({n['state']})" for n in names)))
        tags = catalog.rows("SELECT label FROM asset_tags JOIN tags USING (tag_id) WHERE asset_id = ? "
                            "ORDER BY position", (asset["asset_id"],))
        if tags:
            lines.append(("Tags", ", ".join(t["label"] for t in tags)))
        if asset["caption"]:
            lines.append(("Caption", asset["caption"]))
    return lines


def _run_lines(catalog, asset):
    run = catalog.run(asset["workspace"], asset["run_id"])
    about = json.loads(run["metadata"])
    lines = [("Made", when(run["created_at"])), ("Method", "AI" if about["method"] == "ai" else "Classical")]
    if about["method"] == "ai":
        lora = about.get("lora")
        lines += [("Prompt", about.get("prompt") or "unknown"), ("Avoid", about.get("negative_prompt") or "unknown"),
                  ("Seed", str(about["seed"]) if about.get("seed") is not None else "unknown"),
                  ("AI model", about.get("checkpoint") or "unknown"),
                  ("LoRA", f"{lora['name']} at {lora['strength']:.2f}" if lora else "none")]
    elif about.get("guidance"):
        lines.append(("Note", about["guidance"]))
    settings = {k: v for k, v in about["parameters"].items() if k != "ai"}
    lines.append(("Settings", ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in settings.items())))
    return lines
