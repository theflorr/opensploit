from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config

CATALOG_URL = "https://openrouter.ai/api/v1/models"
CATALOG_TTL = 24 * 3600
CATALOG_FILE = "model_catalog.json"
META_FILE = "model_meta.json"
UA = "OpenSploit/0.3 (+terminal)"

_CONTEXT_KEYS = (
    "context_length", "context_window", "max_context_length", "max_model_len",
    "input_token_limit", "inputTokenLimit", "max_input_tokens", "max_context_tokens",
    "context",
)
_OUTPUT_KEYS = (
    "max_completion_tokens", "max_output_tokens", "output_token_limit",
    "outputTokenLimit", "max_tokens",
)
_CONTAINERS = ("top_provider", "limit", "limits", "meta", "metadata", "model_info")


def _data_dir() -> Path:
    return config.data_dir()


def _meta_path() -> Path:
    return _data_dir() / META_FILE


def _catalog_path() -> Path:
    return _data_dir() / CATALOG_FILE


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save(path: Path, data: dict) -> None:
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def normalize(model: str) -> str:
    text = str(model or "").strip().lower().lstrip("~")
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    for separator in (":", "#", "@"):
        if separator in text:
            text = text.split(separator, 1)[0]
    return text


def _extract(item: dict, keys) -> int | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
        if isinstance(value, str) and value.isdigit() and int(value) > 0:
            return int(value)
    for name in _CONTAINERS:
        container = item.get(name)
        if isinstance(container, dict):
            found = _extract(container, keys)
            if found:
                return found
    return None


def reported_context(item: dict) -> tuple[int | None, int | None]:
    return _extract(item, _CONTEXT_KEYS), _extract(item, _OUTPUT_KEYS)


def remember(pid: str, model: str, context: int, output: int | None = None,
             source: str = "provider") -> None:
    if not pid or not model or not context:
        return
    data = _load(_meta_path())
    data[f"{pid}|{model}"] = {
        "context": int(context),
        "output": int(output) if output else None,
        "source": source,
        "at": time.time(),
    }
    _save(_meta_path(), data)


def cached(pid: str, model: str) -> dict | None:
    entry = _load(_meta_path()).get(f"{pid}|{model}")
    if isinstance(entry, dict) and entry.get("context"):
        return entry
    return None


def ensure_catalog(force: bool = False, timeout: float = 20.0) -> dict:
    data = _load(_catalog_path())
    fetched = float(data.get("fetched") or 0)
    if not force and data.get("models") and (time.time() - fetched) < CATALOG_TTL:
        return data
    try:
        request = urllib.request.Request(CATALOG_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return data or {"models": {}}

    models: dict[str, dict] = {}
    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id") or "").strip().lower()
        if not model_id:
            continue
        context, output = reported_context(item)
        if not context:
            continue
        models[model_id] = {"context": context, "output": output}
    if models:
        data = {"fetched": time.time(), "models": models}
        _save(_catalog_path(), data)
    return data


def _catalog_hit(models: dict, model: str) -> dict | None:
    needle = normalize(model)
    if not needle:
        return None
    full = str(model or "").strip().lower().lstrip("~")
    if full in models:
        return dict(models[full], id=full)
    exact = [(key, value) for key, value in models.items() if normalize(key) == needle]
    if exact:
        key, value = sorted(exact, key=lambda kv: (":" in kv[0], len(kv[0])))[0]
        return dict(value, id=key)
    prefixed = [(key, value) for key, value in models.items()
                if normalize(key).startswith(needle) or needle.startswith(normalize(key))]
    if prefixed:
        key, value = sorted(prefixed, key=lambda kv: (":" in kv[0], len(kv[0])))[0]
        return dict(value, id=key)
    return None


def lookup(model: str) -> dict | None:
    data = _load(_catalog_path())
    return _catalog_hit(data.get("models") or {}, model)


def lookup_online(model: str) -> dict | None:
    data = ensure_catalog()
    return _catalog_hit(data.get("models") or {}, model)


def catalog_age() -> float | None:
    fetched = _load(_catalog_path()).get("fetched")
    return (time.time() - float(fetched)) if fetched else None
