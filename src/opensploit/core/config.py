from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

APP = "OpenSploit"


def _base_dir() -> Path:
    if os.name == "nt":
        root = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        root = str(Path.home() / "Library" / "Application Support")
    else:
        root = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(root) / APP


def data_dir() -> Path:
    p = _base_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p


def internals_dir() -> Path:
    p = data_dir() / "internals"
    p.mkdir(parents=True, exist_ok=True)
    return p


def scripts_dir() -> Path:
    p = data_dir() / "scripts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def settings_path() -> Path:
    return data_dir() / "settings.json"


DEFAULTS = {
    "auto_update": True,
    "auto_attach": True,
    "agent_memory": True,
    "active_agent": "scripter",
    "font_size": 13,
    "last_script": "",
}


def load_settings() -> dict:
    path = settings_path()
    data = dict(DEFAULTS)
    try:
        data.update(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data


def restrict(path) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass


def save_settings(data: dict) -> None:
    path = settings_path()
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        restrict(path)
    except Exception:
        pass


def project_root() -> Path | None:
    try:
        here = Path(__file__).resolve()
        for parent in here.parents:
            if (parent / "pyproject.toml").exists():
                return parent
    except Exception:
        pass
    return None


def seed_dirs() -> list[Path]:
    cands: list[Path] = []
    env = os.environ.get("OPENSPLOIT_SEED")
    if env:
        cands.append(Path(env))
    root = project_root()
    if root:
        cands += [
            root / "solara_executor" / "dist",
            root / "solara_extract" / "out",
        ]
    seen: list[Path] = []
    for c in cands:
        if c.is_dir() and c not in seen:
            seen.append(c)
    return seen


def copy_tree_files(src: Path, dst: Path, names) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in names:
        s = src / name
        if s.exists():
            shutil.copy2(s, dst / name)
