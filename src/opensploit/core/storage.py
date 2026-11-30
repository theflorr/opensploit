from __future__ import annotations

import shutil
from pathlib import Path

from . import agent_store, config, providers, workspace
from .updater import Updater

ORDER = ("cache", "chats", "logs", "workspace", "scripts", "settings", "providers")

LABELS = {
    "cache": "cached engine cores",
    "chats": "chat transcripts",
    "logs": "log files",
    "workspace": "workspace files & results",
    "scripts": "saved scripts",
    "settings": "settings",
    "providers": "provider config & API keys",
}


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def _dir_stats(path: Path) -> tuple[int, int]:
    count = 0
    size = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                count += 1
                size += _file_size(item)
    except OSError:
        pass
    return count, size


def _scripts() -> list[Path]:
    folder = config.scripts_dir()
    found: list[Path] = []
    for pattern in ("*.lua", "*.luau"):
        found.extend(folder.glob(pattern))
    return sorted(found)


def _logs() -> list[Path]:
    folder = config.data_dir() / "logs"
    return sorted(folder.glob("*.log*"))


def _chat_count() -> int:
    try:
        return len(agent_store.list_sessions().get("sessions") or [])
    except Exception:
        return 0


def report() -> dict:
    internals = config.internals_dir()
    cache_files, cache_bytes = _dir_stats(internals)
    work_files, work_bytes = _dir_stats(workspace.root())
    script_files = _scripts()
    log_files = _logs()

    items = [
        {"id": "cache", "label": LABELS["cache"],
         "detail": f"{cache_files} files", "bytes": cache_bytes},
        {"id": "chats", "label": LABELS["chats"],
         "detail": f"{_chat_count()} chats",
         "bytes": _file_size(config.data_dir() / agent_store.NAME)},
        {"id": "logs", "label": LABELS["logs"],
         "detail": f"{len(log_files)} files",
         "bytes": sum(_file_size(p) for p in log_files)},
        {"id": "workspace", "label": LABELS["workspace"],
         "detail": f"{work_files} files", "bytes": work_bytes},
        {"id": "scripts", "label": LABELS["scripts"],
         "detail": f"{len(script_files)} scripts",
         "bytes": sum(_file_size(p) for p in script_files)},
        {"id": "settings", "label": LABELS["settings"],
         "detail": "toggles + last script",
         "bytes": _file_size(config.settings_path())},
        {"id": "providers", "label": LABELS["providers"],
         "detail": "keys are removed",
         "bytes": _file_size(config.data_dir() / "providers.json")},
    ]
    total = sum(int(item["bytes"]) for item in items)
    return {"root": str(config.data_dir()), "items": items, "total": total}


def _clear_scope(scope: str) -> int:
    data_dir = config.data_dir()
    if scope == "cache":
        _, size = _dir_stats(config.internals_dir())
        Updater().reset()
        return size
    if scope == "chats":
        size = _file_size(data_dir / agent_store.NAME)
        agent_store.reset()
        return size
    if scope == "logs":
        size = 0
        for path in _logs():
            size += _file_size(path)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        return size
    if scope == "workspace":
        _, size = _dir_stats(workspace.root())
        shutil.rmtree(workspace.root(), ignore_errors=True)
        workspace.ensure()
        return size
    if scope == "scripts":
        size = 0
        for path in _scripts():
            size += _file_size(path)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        return size
    if scope == "settings":
        size = _file_size(config.settings_path())
        try:
            config.settings_path().unlink(missing_ok=True)
        except OSError:
            pass
        config.load_settings()
        return size
    if scope == "providers":
        size = _file_size(data_dir / "providers.json")
        providers.reset()
        return size
    raise KeyError(f"unknown storage scope: {scope}")


def clear(scopes) -> dict:
    wanted = {str(scope).strip().lower() for scope in (scopes or []) if str(scope).strip()}
    if "all" in wanted:
        wanted = set(ORDER)
    unknown = sorted(wanted - set(ORDER))
    if unknown:
        raise ValueError(f"unknown storage scope: {', '.join(unknown)}")
    cleared: list[str] = []
    removed = 0
    for scope in ORDER:
        if scope not in wanted:
            continue
        removed += _clear_scope(scope)
        cleared.append(scope)
    return {"cleared": cleared, "removed_bytes": removed, "report": report()}
