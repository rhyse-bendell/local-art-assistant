"""Small helpers for JSON records, hashes, IDs and timestamps."""

import hashlib
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .. import paths


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def new_id(length: int = 6) -> str:
    return secrets.token_hex(length)[:length]


def ascii_slug(text: str, limit: int = 32) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text[:limit].strip("-") or "untitled"


def sha256_file(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def atomic_write_bytes(path: Path, data: bytes, durable: bool = True) -> None:
    """Write next to `path`, then swap it in, so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{new_id(8)}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            if durable:
                os.fsync(handle.fileno())
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # Windows: antivirus or a preview pane may hold the file for a moment.
                if attempt == 5:
                    raise
                time.sleep(0.05 * 2**attempt)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_json(path: Path, value, durable: bool = True) -> None:
    text = json.dumps(value, indent=2, ensure_ascii=False)
    atomic_write_bytes(path, text.encode("utf-8"), durable)


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


_cache_lock = threading.Lock()


def cached_sha256(path: Path) -> str:
    """SHA-256 of a large model file, worked out again only if the file changes."""
    info = path.stat()
    key = f"{path}|{info.st_size}|{int(info.st_mtime)}"
    cache_path = paths.runtime_dir() / "models" / "checksums.json"
    with _cache_lock:
        try:
            cache = read_json(cache_path)
        except (OSError, ValueError):
            cache = {}
        if key not in cache:
            cache[key] = sha256_file(path)
            atomic_write_json(cache_path, cache)
        return cache[key]
