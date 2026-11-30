from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import config

FOLDERS = ("scripts", "results", "captures", "notes")
NAME = "store.json"
MAX_READ = 2_000_000

_SAFE = re.compile(r"^[A-Za-z0-9._/-]+$")


class WorkspaceError(RuntimeError):
    pass


def root() -> Path:
    return config.data_dir() / "workspace"


def ensure() -> Path:
    base = root()
    for folder in FOLDERS:
        (base / folder).mkdir(parents=True, exist_ok=True)
    return base


def resolve(relative: str) -> Path:
    text = str(relative or "").strip().replace("\\", "/")
    if text.startswith("/") or ":" in text:
        raise WorkspaceError("That path is not allowed.")
    if not text or not _SAFE.match(text) or ".." in text.split("/"):
        raise WorkspaceError("That path is not allowed.")
    target = (root() / text).resolve()
    base = root().resolve()
    if base != target and base not in target.parents:
        raise WorkspaceError("That path is not allowed.")
    return target


def list_files(folder: str = "") -> dict:
    ensure()
    base = resolve(folder) if folder else root()
    if not base.is_dir():
        raise WorkspaceError("No such folder.")
    rows = []
    for entry in sorted(base.iterdir(), key=lambda item: item.name.lower()):
        stat = entry.stat()
        rows.append({
            "name": entry.name,
            "path": str(entry.relative_to(root())).replace("\\", "/"),
            "dir": entry.is_dir(),
            "size": 0 if entry.is_dir() else stat.st_size,
            "at": stat.st_mtime,
        })
    return {"folder": folder, "entries": rows}


def read(relative: str) -> dict:
    path = resolve(relative)
    if not path.is_file():
        raise WorkspaceError("No such file.")
    if path.stat().st_size > MAX_READ:
        raise WorkspaceError("That file is too large to open here.")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise WorkspaceError(str(exc)) from exc
    return {"path": relative, "text": text}


def write(relative: str, text: str) -> dict:
    ensure()
    path = resolve(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return {"path": relative, "bytes": path.stat().st_size}


def delete(relative: str) -> dict:
    path = resolve(relative)
    if path.is_dir():
        raise WorkspaceError("Only files can be removed here.")
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise WorkspaceError(str(exc)) from exc
    return {"path": relative, "removed": True}


def info() -> dict:
    base = ensure()
    counts = {}
    for folder in FOLDERS:
        try:
            counts[folder] = sum(1 for item in (base / folder).iterdir())
        except OSError:
            counts[folder] = 0
    return {"root": str(base), "counts": counts}


def store_result(payload: dict, label: str = "last") -> Path:
    ensure()
    folder = root() / "results"
    text = json.dumps(payload, ensure_ascii=False)[:400_000]
    latest = folder / f"{label}.json"
    latest.write_text(text, encoding="utf-8")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    try:
        (folder / f"{stamp}-{label}.json").write_text(text, encoding="utf-8")
        archive = sorted(folder.glob("*-*.json"))
        for old in archive[:-40]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return latest


def _store_path() -> Path:
    return root() / NAME


def _load() -> dict:
    try:
        data = json.loads(_store_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save(data: dict) -> None:
    ensure()
    path = _store_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def state_get(key: str | None = None):
    data = _load()
    return data if key is None else data.get(key)


def state_set(key: str, value) -> dict:
    if not key:
        raise WorkspaceError("A key is required.")
    data = _load()
    data[str(key)] = value
    _save(data)
    return {"key": str(key), "value": value}
