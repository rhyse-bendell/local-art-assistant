"""The project's catalog: an index of its photos, results, tags, captions, datasets and models.

It lives in <project>/library/assets.sqlite. For photos and results, project.json and run.json stay the authority and
are only read. Those entries can be rebuilt at any time. Tags, captions and dataset choices exist only here.

Use one Catalog object per thread.
"""

import json
import logging
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from app import styles
from app.core import imaging
from app.core.metadata import now_iso, read_json, sha256_file, utc_stamp
from hub.project_summary import read_manifest

log = logging.getLogger(__name__)
PHOTO, ARTWORK, STENCIL, SVG = "photo", "artwork", "stencil", "svg"
MANAGED, REFERENCE = "managed", "reference"     # a copy inside the project, or a file left where it is
OK, MISSING, UNREADABLE = "ok", "missing", "unreadable"
TRAIN, HOLDOUT, EXCLUDE = "train", "holdout", "exclude"

SCHEMA_1 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE assets (
    asset_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    storage_mode TEXT NOT NULL CHECK (storage_mode IN ('managed', 'reference')),
    path TEXT NOT NULL,                       -- relative to the project if managed, else absolute
    native_id TEXT,                           -- Art Studio's image id
    workspace TEXT, run_id TEXT,              -- the run that made it
    sha256 TEXT, bytes INTEGER, mtime_ns INTEGER,
    width INTEGER, height INTEGER,
    dhash TEXT, sharpness REAL,               -- for finding near-duplicates and blur
    created_at TEXT, added_at TEXT NOT NULL,
    availability TEXT NOT NULL DEFAULT 'ok',
    analyzed INTEGER NOT NULL DEFAULT 0,
    caption TEXT NOT NULL DEFAULT '', caption_reviewed INTEGER NOT NULL DEFAULT 0,   -- used for training
    note TEXT NOT NULL DEFAULT '',                                                   -- private, never exported
    metadata TEXT NOT NULL DEFAULT '{}',
    UNIQUE (storage_mode, path)
);
CREATE INDEX assets_kind ON assets (kind, added_at);
CREATE INDEX assets_hash ON assets (sha256);
CREATE INDEX assets_run ON assets (workspace, run_id);
CREATE TABLE tags (
    tag_id INTEGER PRIMARY KEY, category TEXT NOT NULL, label TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
    UNIQUE (category, label)
);
CREATE TABLE asset_tags (
    asset_id TEXT NOT NULL REFERENCES assets ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'person', confidence REAL, reviewed INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (asset_id, tag_id)
) WITHOUT ROWID;
CREATE TABLE asset_links (                    -- "from" <role> "to", such as: stencil derived_from photo
    from_asset_id TEXT NOT NULL REFERENCES assets ON DELETE CASCADE,
    to_asset_id TEXT NOT NULL REFERENCES assets ON DELETE CASCADE,
    role TEXT NOT NULL,
    PRIMARY KEY (from_asset_id, to_asset_id, role)
) WITHOUT ROWID;
CREATE INDEX links_to ON asset_links (to_asset_id);
CREATE TABLE workspace_runs (
    workspace TEXT NOT NULL, native_run_id TEXT NOT NULL, project_id TEXT NOT NULL,
    native_manifest_path TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT, completed_at TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (workspace, native_run_id)
);
CREATE TABLE datasets (
    dataset_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL UNIQUE,
    trigger_word TEXT NOT NULL DEFAULT '', caption_template TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE dataset_photos (
    dataset_id TEXT NOT NULL REFERENCES datasets ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets ON DELETE CASCADE,
    state TEXT NOT NULL CHECK (state IN ('train', 'holdout', 'exclude')),
    PRIMARY KEY (dataset_id, asset_id)
) WITHOUT ROWID;
CREATE TABLE dataset_versions (
    dataset_id TEXT NOT NULL REFERENCES datasets ON DELETE CASCADE, version INTEGER NOT NULL,
    manifest_path TEXT NOT NULL, train INTEGER NOT NULL, holdout INTEGER NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (dataset_id, version)
);
CREATE TABLE models (
    model_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, family TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL,
    trigger_word TEXT NOT NULL DEFAULT '', training_run TEXT, visibility TEXT NOT NULL DEFAULT 'project',
    created_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}'
);
"""
# One entry per schema version. Never edit a released one: add another.
MIGRATIONS = [SCHEMA_1]


class CatalogError(Exception):
    """A problem with a message fit for the user."""


def path_key(path) -> str:
    return os.path.normpath(os.path.abspath(path))


class Catalog:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.manifest = read_manifest(self.folder)
        self.dir = self.folder / "library"
        self.file = self.dir / "assets.sqlite"
        self.problem = ""
        try:
            self.dir.mkdir(exist_ok=True)
            self._open()
        except sqlite3.DatabaseError as exc:
            if isinstance(exc, sqlite3.OperationalError):
                raise CatalogError(f"The project's library can't be opened: {exc}") from exc
            self._set_aside(exc)
            self._open()
        except OSError as exc:
            raise CatalogError(f"The project's library can't be created: {exc}") from exc
        self.project_id = self.get_meta("project_id") or self._claim()

    def _open(self):
        self.db = sqlite3.connect(self.file, timeout=20, isolation_level=None)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys = ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise CatalogError("This project's library was made by a newer version of Faerie Art Lab, "
                                   "so it was left alone.")
            self.db.execute("PRAGMA journal_mode = WAL")
            if version < len(MIGRATIONS):
                self._migrate()
        except BaseException:
            self.db.close()
            raise

    def _migrate(self):
        with self.change():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]  # another window may have done it
            if 0 < version < len(MIGRATIONS):
                with sqlite3.connect(self.dir / f"assets.before-v{len(MIGRATIONS)}-{utc_stamp()}.sqlite") as backup:
                    source = sqlite3.connect(self.file)
                    source.backup(backup)
                    source.close()
                backup.close()
            for number in range(version, len(MIGRATIONS)):
                for statement in filter(str.strip, _statements(MIGRATIONS[number])):
                    self.db.execute(statement)
                self.db.execute(f"PRAGMA user_version = {number + 1}")

    def _set_aside(self, exc):
        backup = self.dir / f"assets.damaged-{utc_stamp()}.sqlite"
        log.error("The library is damaged (%s); kept as %s", exc, backup)
        for suffix in ("", "-wal", "-shm"):
            part = Path(f"{self.file}{suffix}")
            if part.exists():
                os.replace(part, f"{backup}{suffix}")
        self.problem = ("The library file was damaged, so a new one was made from your photos and results. "
                        f"Tags, captions and dataset choices may be missing. The damaged file is kept as {backup.name}.")

    def _claim(self) -> str:
        try:
            project_id = read_json(self.folder / "hub.json")["hub_project_id"]
        except (OSError, ValueError, KeyError, TypeError):
            project_id = f"art-studio:{self.manifest['project_id']}"
        self.db.execute("INSERT OR IGNORE INTO meta VALUES ('project_id', ?)", (project_id,))
        return self.get_meta("project_id")

    def set_meta(self, key: str, value: str):
        self.db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT DO UPDATE SET value = excluded.value", (key, value))

    def get_meta(self, key: str):
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def close(self):
        self.db.close()

    @contextmanager
    def change(self):
        """All or nothing."""
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # ---- reading -------------------------------------------------------------------

    def rows(self, sql: str, args=()) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, args)]

    def assets(self, kinds=(), text="", tags=(), storage="", availability="", run_style="", method="",
               newest_first=True) -> list[dict]:
        """Matching assets. `text` looks in names, captions, notes, tags and the prompts of the run that made them."""
        where, args = [], []
        if kinds:
            where.append(f"a.kind IN ({','.join('?' * len(kinds))})")
            args += kinds
        for column, value in (("a.storage_mode", storage), ("a.availability", availability)):
            if value:
                where.append(f"{column} = ?")
                args.append(value)
        for key, value in (("style", run_style), ("method", method)):
            if value:
                where.append(f"json_extract(r.metadata, '$.{key}') = ?")
                args.append(value)
        for tag in tags:
            where.append("EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = a.asset_id AND t.tag_id = ?)")
            args.append(tag)
        for word in text.split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(a.name LIKE ? ESCAPE '\\' OR a.caption LIKE ? ESCAPE '\\' OR a.note LIKE ? ESCAPE '\\' "
                         "OR r.metadata LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM asset_tags JOIN tags USING (tag_id) "
                         "WHERE asset_id = a.asset_id AND label LIKE ? ESCAPE '\\'))")
            args += [like] * 5
        return self.rows(
            "SELECT a.*, r.metadata AS run_metadata FROM assets a LEFT JOIN workspace_runs r "
            "ON r.workspace = a.workspace AND r.native_run_id = a.run_id"
            + (" WHERE " + " AND ".join(where) if where else "")
            + f" ORDER BY COALESCE(a.created_at, a.added_at) {'DESC' if newest_first else 'ASC'}, a.name", args)

    def asset(self, asset_id: str) -> dict | None:
        found = self.rows("SELECT * FROM assets WHERE asset_id = ?", (asset_id,))
        return found[0] if found else None

    def full_path(self, asset: dict) -> Path:
        return self.folder / asset["path"] if asset["storage_mode"] == MANAGED else Path(asset["path"])

    def related(self, asset_id: str) -> tuple[list[dict], list[dict]]:
        """(what it was made from, what was made from it), each with the link's role."""
        sql = ("SELECT a.*, l.role FROM asset_links l JOIN assets a ON a.asset_id = l.{} WHERE l.{} = ? "
               "ORDER BY a.created_at")
        return (self.rows(sql.format("to_asset_id", "from_asset_id"), (asset_id,)),
                self.rows(sql.format("from_asset_id", "to_asset_id"), (asset_id,)))

    def run(self, workspace: str, run_id: str) -> dict | None:
        found = self.rows("SELECT * FROM workspace_runs WHERE workspace = ? AND native_run_id = ?", (workspace, run_id))
        return found[0] if found else None

    def counts(self) -> dict[str, int]:
        return dict(self.db.execute("SELECT kind, COUNT(*) FROM assets GROUP BY kind").fetchall())

    # ---- indexing Art Studio's records ---------------------------------------------

    def scan_art_studio(self, check=lambda: None) -> None:
        """Bring the index up to date with project.json and runs/. Reads them only."""
        self.manifest = read_manifest(self.folder)
        photos = {}
        with self.change():
            for image in self.manifest["images"]:
                photos[image["image_id"]] = self._upsert(
                    PHOTO, image["original_name"], image["relative_path"], native_id=image["image_id"],
                    sha256=image.get("sha256"), width=image.get("width"), height=image.get("height"),
                    created_at=image.get("imported_at"), caption=image.get("description") or "")
            # A photo taken out of project.json keeps its entry, because results may refer to it.
            for row in self.rows("SELECT asset_id, native_id FROM assets WHERE kind = 'photo' AND native_id IS NOT NULL"):
                self.db.execute("UPDATE assets SET metadata = json_set(metadata, '$.removed_from_project', ?) "
                                "WHERE asset_id = ?", (int(row["native_id"] not in photos), row["asset_id"]))
        for record in sorted((self.folder / "runs").glob("*/run.json")):
            check()
            try:
                self._index_run(read_json(record), record.parent, photos)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                log.warning("Skipping unreadable run record %s: %s", record, exc)
        self._drop_deleted_runs()
        with self.change():
            # The same picture as a referenced photo: Art Studio has a copy of it.
            self.db.execute("INSERT OR IGNORE INTO asset_links SELECT m.asset_id, r.asset_id, 'copy_of' FROM assets m "
                            "JOIN assets r ON r.sha256 = m.sha256 AND r.storage_mode = 'reference' "
                            "WHERE m.storage_mode = 'managed' AND m.kind = 'photo'")

    def _drop_deleted_runs(self):
        """A result deleted in Art Studio leaves the library. One whose folder just isn't there is only marked missing."""
        listed = set(self.manifest.get("runs", []))
        with self.change():
            for row in self.rows("SELECT native_run_id AS run, native_manifest_path AS path FROM workspace_runs WHERE workspace = 'art'"):
                if (self.folder / row["path"]).exists():
                    continue
                if row["path"] in listed:
                    self.db.execute("UPDATE assets SET availability = 'missing' WHERE workspace = 'art' AND run_id = ?", (row["run"],))
                else:
                    self.db.execute("DELETE FROM assets WHERE workspace = 'art' AND run_id = ?", (row["run"],))
                    self.db.execute("DELETE FROM workspace_runs WHERE workspace = 'art' AND native_run_id = ?", (row["run"],))

    def _index_run(self, data: dict, folder: Path, photos: dict):
        relative = folder.relative_to(self.folder).as_posix()
        ai = data["parameters"].get("ai") or {}
        about = {"style": data["style"], "method": data["method"], "parameters": data["parameters"],
                 "prompt": data.get("effective_prompt"), "negative_prompt": data.get("negative_prompt"),
                 "guidance": data.get("user_guidance"), "subject": data.get("subject"),
                 "seed": data.get("seed"), "checkpoint": data.get("checkpoint_name"), "lora": ai.get("lora"),
                 "error": data.get("error"), "source_image_id": data["source_image_id"]}
        with self.change():
            self.db.execute(
                "INSERT INTO workspace_runs VALUES ('art', ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
                "status = excluded.status, completed_at = excluded.completed_at, metadata = excluded.metadata",
                (data["run_id"], self.project_id, f"{relative}/run.json", data["status"], data["created_at"],
                 data.get("completed_at"), json.dumps(about, ensure_ascii=False)))
            primary = data.get("primary_artifact")
            if data["status"] != "completed" or not primary:
                return
            source = photos.get(data["source_image_id"])
            files = [(STENCIL if data["style"] == styles.STENCIL else ARTWORK, primary)]
            files += [(SVG, a) for a in data.get("artifacts", []) if a.endswith(".svg")]
            name = styles.RESULT_LABELS.get((data["style"], data["method"]), "Result")
            for kind, artifact in files:
                asset = self._upsert(kind, f"{name}{' (SVG)' if kind == SVG else ''}", f"{relative}/{artifact}",
                                     run_id=data["run_id"], workspace="art", created_at=data["created_at"])
                if source:
                    self.link(asset, source, "derived_from")
                model = (ai.get("lora") or {}).get("model_id")
                if model:
                    self.db.execute("UPDATE assets SET metadata = json_set(metadata, '$.model_id', ?) "
                                    "WHERE asset_id = ?", (model, asset))

    def _upsert(self, kind, name, path, storage=MANAGED, **values) -> str:
        try:
            info = (self.folder / path if storage == MANAGED else Path(path)).stat()
            seen = (info.st_size, info.st_mtime_ns)
        except OSError:
            seen = None
        old = self.db.execute("SELECT * FROM assets WHERE storage_mode = ? AND path = ?", (storage, path)).fetchone()
        if old is None:
            asset_id = str(uuid.uuid4())
            row = {"asset_id": asset_id, "project_id": self.project_id, "kind": kind, "name": name,
                   "storage_mode": storage, "path": path, "added_at": now_iso(),
                   "bytes": seen and seen[0], "mtime_ns": seen and seen[1], **values}
            self.db.execute(f"INSERT INTO assets ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                            tuple(row.values()))
        else:
            asset_id = old["asset_id"]
            if seen and seen != (old["bytes"], old["mtime_ns"]):
                self.db.execute("UPDATE assets SET bytes = ?, mtime_ns = ?, analyzed = 0 WHERE asset_id = ?",
                                (*seen, asset_id))
            if old["name"] != name and storage == MANAGED:
                self.db.execute("UPDATE assets SET name = ? WHERE asset_id = ?", (name, asset_id))
        if seen is None:
            self.db.execute("UPDATE assets SET availability = 'missing' WHERE asset_id = ?", (asset_id,))
        elif old is not None and old["availability"] == MISSING:
            self.db.execute("UPDATE assets SET availability = 'ok', analyzed = 0 WHERE asset_id = ?", (asset_id,))
        return asset_id

    def link(self, from_id: str, to_id: str, role: str):
        self.db.execute("INSERT OR IGNORE INTO asset_links VALUES (?, ?, ?)", (from_id, to_id, role))

    # ---- photos left where they are ------------------------------------------------

    def add_references(self, inputs, recursive=False, progress=lambda done, name: None, check=lambda: None) -> dict:
        """Index photos without copying them. Folders are only searched deeper if `recursive`."""
        report = {"added": 0, "known": 0, "ignored": 0}
        batch = []

        def flush():
            with self.change():
                for path in batch:
                    known = self.db.execute("SELECT 1 FROM assets WHERE storage_mode = 'reference' AND path = ?",
                                            (path,)).fetchone()
                    self._upsert(PHOTO, os.path.basename(path), path, REFERENCE)
                    report["known" if known else "added"] += 1
            batch.clear()

        inside = os.path.normcase(path_key(self.folder)) + os.sep
        for item in map(path_key, inputs):
            if os.path.isdir(item):
                walk = os.walk(item) if recursive else [(item, [], [e.name for e in os.scandir(item) if e.is_file()])]
            else:
                walk = [(os.path.dirname(item), [], [os.path.basename(item)])]
            for parent, _folders, names in walk:
                check()
                for name in sorted(names):
                    path = os.path.join(parent, name)
                    if (os.path.splitext(name)[1].lower() not in imaging.SUPPORTED
                            or os.path.normcase(path).startswith(inside)):
                        report["ignored"] += 1
                        continue
                    batch.append(path)
                    if len(batch) >= 200:
                        flush()
                        progress(report["added"] + report["known"], name)
        flush()
        return report

    def check_references(self, check=lambda: None):
        for row in self.rows("SELECT name, path FROM assets WHERE storage_mode = 'reference'"):
            check()
            self._upsert(PHOTO, row["name"], row["path"], REFERENCE)

    def relocate(self, asset_id: str, new_path) -> None:
        """Point a missing referenced photo at its new place. Only the same picture is accepted."""
        asset, new_path = self.asset(asset_id), path_key(new_path)
        if asset["sha256"] and sha256_file(new_path) != asset["sha256"]:
            raise CatalogError("That file isn't the same picture, so nothing was changed.")
        if self.db.execute("SELECT 1 FROM assets WHERE storage_mode = 'reference' AND path = ? AND asset_id != ?",
                           (new_path, asset_id)).fetchone():
            raise CatalogError("That file is already in the library.")
        with self.change():
            self.db.execute("UPDATE assets SET path = ?, name = ?, availability = 'ok' WHERE asset_id = ?",
                            (new_path, os.path.basename(new_path), asset_id))

    def relocate_folder(self, old: str, new: str) -> int:
        """Try the same change of folder on every missing photo."""
        moved = 0
        old = path_key(old)
        for asset in self.assets(availability=MISSING, storage=REFERENCE):
            if asset["path"].startswith(old + os.sep):
                candidate = path_key(new) + asset["path"][len(old):]
                if os.path.isfile(candidate):
                    try:
                        self.relocate(asset["asset_id"], candidate)
                        moved += 1
                    except (CatalogError, OSError):
                        continue
        return moved

    def forget(self, asset_ids) -> int:
        """Take referenced photos out of the library. The files themselves are never touched."""
        with self.change():
            return sum(self.db.execute("DELETE FROM assets WHERE asset_id = ? AND storage_mode = 'reference'",
                                       (i,)).rowcount for i in asset_ids)

    # ---- text and tags -------------------------------------------------------------

    def set_text(self, asset_id: str, **values):
        """caption, caption_reviewed or note"""
        assert values.keys() <= {"caption", "caption_reviewed", "note"}
        self.db.execute(f"UPDATE assets SET {', '.join(f'{k} = ?' for k in values)} WHERE asset_id = ?",
                        (*values.values(), asset_id))

    def tag_id(self, category: str, label: str) -> int:
        category, label = " ".join(category.split()), " ".join(label.replace(",", " ").split())
        if not category or not label:
            raise CatalogError("A tag needs a group and a name.")
        self.db.execute("INSERT OR IGNORE INTO tags (category, label, position) VALUES (?, ?, "
                        "(SELECT COALESCE(MAX(position), 0) + 1 FROM tags))", (category, label))
        return self.db.execute("SELECT tag_id FROM tags WHERE category = ? AND label = ?", (category, label)).fetchone()[0]

    def tags(self) -> list[dict]:
        return self.rows("SELECT t.*, COUNT(a.asset_id) AS uses FROM tags t LEFT JOIN asset_tags a USING (tag_id) "
                         "GROUP BY t.tag_id ORDER BY t.position")

    def tags_of(self, asset_ids) -> dict[str, set[int]]:
        wanted = {i: set() for i in asset_ids}
        for asset_id, tag_id in self.db.execute("SELECT asset_id, tag_id FROM asset_tags"):
            if asset_id in wanted:
                wanted[asset_id].add(tag_id)
        return wanted

    def set_tag(self, tag_id: int, asset_ids, on: bool) -> list[str]:
        """Returns the photos that changed, so the change can be undone exactly."""
        have = self.tags_of(asset_ids)
        changed = [i for i in asset_ids if (tag_id in have[i]) != on]
        with self.change():
            if on:
                self.db.executemany("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                                    [(i, tag_id) for i in changed])
            else:
                self.db.executemany("DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?",
                                    [(i, tag_id) for i in changed])
        return changed


def _statements(script: str):
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    yield part
