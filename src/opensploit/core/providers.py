from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config, model_meta

CONFIG_NAME = "providers.json"
HTTP_TIMEOUT = 60
CLI_TIMEOUT = 120
CLI_ARG_LIMIT = 20_000

UA = "OpenSploit/0.3 (+terminal)"


PROVIDERS: list[dict] = [
    {"id": "nexorin", "label": "Nexorin", "kind": "openai",
     "base": "https://ai.nexorin.xyz/v1", "env": ["NEXORIN_API_KEY"],
     "docs": "https://ai.nexorin.xyz", "model": "",
     "note": "one key, routed to many vendors"},
    {"id": "openrouter", "label": "OpenRouter", "kind": "openai",
     "base": "https://openrouter.ai/api/v1", "env": ["OPENROUTER_API_KEY"],
     "docs": "https://openrouter.ai/docs", "model": "openrouter/auto"},
    {"id": "requesty", "label": "Requesty", "kind": "openai",
     "base": "https://router.requesty.ai/v1", "env": ["REQUESTY_API_KEY"],
     "docs": "https://requesty.ai", "model": ""},
    {"id": "portkey", "label": "Portkey", "kind": "openai",
     "base": "https://api.portkey.ai/v1", "env": ["PORTKEY_API_KEY"],
     "docs": "https://portkey.ai/docs", "model": ""},

    {"id": "openai", "label": "OpenAI", "kind": "openai",
     "base": "https://api.openai.com/v1", "env": ["OPENAI_API_KEY"],
     "docs": "https://platform.openai.com/docs", "model": "gpt-4.1-mini"},
    {"id": "anthropic", "label": "Anthropic (Claude API)", "kind": "anthropic",
     "base": "https://api.anthropic.com/v1", "env": ["ANTHROPIC_API_KEY"],
     "docs": "https://docs.anthropic.com", "model": "claude-sonnet-4-5"},
    {"id": "gemini", "label": "Google Gemini", "kind": "gemini",
     "base": "https://generativelanguage.googleapis.com/v1beta",
     "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
     "docs": "https://ai.google.dev/gemini-api/docs", "model": "gemini-2.5-flash"},
    {"id": "xai", "label": "xAI Grok", "kind": "openai",
     "base": "https://api.x.ai/v1", "env": ["XAI_API_KEY"],
     "docs": "https://docs.x.ai", "model": "grok-4-fast"},
    {"id": "mistral", "label": "Mistral", "kind": "openai",
     "base": "https://api.mistral.ai/v1", "env": ["MISTRAL_API_KEY"],
     "docs": "https://docs.mistral.ai", "model": "mistral-medium-latest"},
    {"id": "deepseek", "label": "DeepSeek", "kind": "openai",
     "base": "https://api.deepseek.com/v1", "env": ["DEEPSEEK_API_KEY"],
     "docs": "https://api-docs.deepseek.com", "model": "deepseek-chat"},
    {"id": "moonshot", "label": "Moonshot / Kimi", "kind": "openai",
     "base": "https://api.moonshot.ai/v1", "env": ["MOONSHOT_API_KEY"],
     "docs": "https://platform.moonshot.ai/docs", "model": "kimi-latest"},
    {"id": "zhipu", "label": "Zhipu GLM", "kind": "openai",
     "base": "https://open.bigmodel.cn/api/paas/v4", "env": ["ZHIPU_API_KEY"],
     "docs": "https://docs.bigmodel.cn", "model": "glm-4.6"},
    {"id": "dashscope", "label": "Alibaba Qwen", "kind": "openai",
     "base": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
     "env": ["DASHSCOPE_API_KEY"],
     "docs": "https://help.aliyun.com/zh/model-studio/", "model": "qwen3-max"},
    {"id": "minimax", "label": "MiniMax", "kind": "openai",
     "base": "https://api.minimax.io/v1", "env": ["MINIMAX_API_KEY"],
     "docs": "https://platform.minimaxi.com", "model": "MiniMax-M2"},
    {"id": "lingyi", "label": "01.AI Yi", "kind": "openai",
     "base": "https://api.lingyiwanwu.com/v1", "env": ["LINGYI_API_KEY"],
     "docs": "https://platform.lingyiwanwu.com", "model": "yi-lightning"},
    {"id": "siliconflow", "label": "SiliconFlow", "kind": "openai",
     "base": "https://api.siliconflow.cn/v1", "env": ["SILICONFLOW_API_KEY"],
     "docs": "https://docs.siliconflow.cn", "model": ""},

    {"id": "groq", "label": "Groq", "kind": "openai",
     "base": "https://api.groq.com/openai/v1", "env": ["GROQ_API_KEY"],
     "docs": "https://console.groq.com/docs", "model": "llama-3.3-70b-versatile"},
    {"id": "cerebras", "label": "Cerebras", "kind": "openai",
     "base": "https://api.cerebras.ai/v1", "env": ["CEREBRAS_API_KEY"],
     "docs": "https://inference-docs.cerebras.ai", "model": "llama3.1-8b"},
    {"id": "sambanova", "label": "SambaNova", "kind": "openai",
     "base": "https://api.sambanova.ai/v1", "env": ["SAMBANOVA_API_KEY"],
     "docs": "https://docs.sambanova.ai", "model": ""},
    {"id": "together", "label": "Together", "kind": "openai",
     "base": "https://api.together.xyz/v1", "env": ["TOGETHER_API_KEY"],
     "docs": "https://docs.together.ai", "model": ""},
    {"id": "fireworks", "label": "Fireworks", "kind": "openai",
     "base": "https://api.fireworks.ai/inference/v1", "env": ["FIREWORKS_API_KEY"],
     "docs": "https://docs.fireworks.ai", "model": ""},
    {"id": "nebius", "label": "Nebius", "kind": "openai",
     "base": "https://api.studio.nebius.ai/v1", "env": ["NEBIUS_API_KEY"],
     "docs": "https://docs.nebius.com", "model": ""},
    {"id": "novita", "label": "Novita", "kind": "openai",
     "base": "https://api.novita.ai/v3/openai", "env": ["NOVITA_API_KEY"],
     "docs": "https://novita.ai/docs", "model": ""},
    {"id": "hyperbolic", "label": "Hyperbolic", "kind": "openai",
     "base": "https://api.hyperbolic.xyz/v1", "env": ["HYPERBOLIC_API_KEY"],
     "docs": "https://docs.hyperbolic.xyz", "model": ""},
    {"id": "chutes", "label": "Chutes", "kind": "openai",
     "base": "https://llm.chutes.ai/v1", "env": ["CHUTES_API_KEY"],
     "docs": "https://chutes.ai/docs", "model": ""},
    {"id": "perplexity", "label": "Perplexity", "kind": "openai",
     "base": "https://api.perplexity.ai", "env": ["PERPLEXITY_API_KEY"],
     "docs": "https://docs.perplexity.ai", "model": "sonar"},
    {"id": "opencode-zen", "label": "OpenCode Zen", "kind": "openai",
     "base": "https://opencode.ai/zen/v1", "env": ["OPENCODE_ZEN_API_KEY"],
     "docs": "https://opencode.ai/docs/zen", "model": ""},

    {"id": "ollama", "label": "Ollama (local)", "kind": "openai",
     "base": "http://127.0.0.1:11434/v1", "env": [], "docs": "https://ollama.com",
     "model": "llama3.2", "local": True},
    {"id": "lmstudio", "label": "LM Studio (local)", "kind": "openai",
     "base": "http://127.0.0.1:1234/v1", "env": [], "docs": "https://lmstudio.ai",
     "model": "", "local": True},
    {"id": "llamacpp", "label": "llama.cpp server", "kind": "openai",
     "base": "http://127.0.0.1:8080/v1", "env": [], "docs": "https://github.com/ggml-org/llama.cpp",
     "model": "", "local": True},
    {"id": "vllm", "label": "vLLM", "kind": "openai",
     "base": "http://127.0.0.1:8000/v1", "env": [], "docs": "https://docs.vllm.ai",
     "model": "", "local": True},
    {"id": "pollinations", "label": "Pollinations (free)", "kind": "openai",
     "base": "https://text.pollinations.ai/openai", "env": [], "docs": "https://pollinations.ai",
     "model": "openai", "local": False},

    {"id": "claude-cli", "label": "Claude Code", "kind": "cli",
     "bin": ["claude"], "argv": ["-p", "{prompt}", "--output-format", "text"],
     "model_flag": "--model",
     "known_models": ["claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"],
     "docs": "https://docs.anthropic.com/en/docs/claude-code", "note": "Anthropic CLI"},
    {"id": "opencode-cli", "label": "OpenCode", "kind": "cli",
     "bin": ["opencode"], "argv": ["run", "--model", "{model}", "{prompt}"],
     "models_command": ["models"], "model_flag": "--model",
     "prompt_file_flag": "--file",
     "docs": "https://opencode.ai/docs", "note": "OpenCode CLI"},
    {"id": "codex-cli", "label": "Codex CLI", "kind": "cli",
     "bin": ["codex"], "argv": ["exec", "{prompt}"],
     "docs": "https://github.com/openai/codex", "note": "OpenAI CLI"},
    {"id": "gemini-cli", "label": "Gemini CLI", "kind": "cli",
     "bin": ["gemini"], "argv": ["-p", "{prompt}", "--model", "{model}"],
     "model_flag": "-m",
     "known_models": ["gemini-3-pro-preview", "gemini-2.5-pro", "gemini-2.5-flash"],
     "docs": "https://github.com/google-gemini/gemini-cli", "note": "Google CLI"},
    {"id": "antigravity-cli", "label": "AntiGravity", "kind": "cli",
     "bin": ["antigravity", "antigravity-cli", "ag"], "argv": ["-p", "{prompt}"],
     "docs": "https://antigravity.google", "note": "Google AntiGravity",
     "ide_dirs": [r"%LOCALAPPDATA%\Programs\Antigravity",
                  r"%LOCALAPPDATA%\antigravity"]},
    {"id": "cursor-cli", "label": "Cursor Agent", "kind": "cli",
     "bin": ["cursor-agent"], "argv": ["-p", "{prompt}"],
     "docs": "https://cursor.com/cli", "note": "Cursor CLI"},
    {"id": "qwen-cli", "label": "Qwen Code", "kind": "cli",
     "bin": ["qwen"], "argv": ["-p", "{prompt}"],
     "docs": "https://github.com/QwenLM/qwen-code", "note": "Qwen CLI"},
    {"id": "aider-cli", "label": "Aider", "kind": "cli",
     "bin": ["aider"], "argv": ["--message", "{prompt}", "--yes", "--no-auto-commits"],
     "docs": "https://aider.chat", "note": "edits files in the current folder"},
    {"id": "llm-cli", "label": "llm", "kind": "cli",
     "bin": ["llm"], "argv": ["{prompt}"],
     "docs": "https://llm.datasette.io", "note": "Simon Willison's llm"},
]

BY_ID = {p["id"]: p for p in PROVIDERS}


def _path() -> Path:
    return config.data_dir() / CONFIG_NAME


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("entries", {})
            return data
    except Exception:
        pass
    return {"active": PROVIDERS[0]["id"], "entries": {}}


def _save(data: dict) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    config.restrict(path)


def _entry(data: dict, pid: str) -> dict:
    return data["entries"].setdefault(pid, {})


def _key_for(meta: dict, entry: dict) -> str:
    key = entry.get("api_key") or ""
    if key:
        return key
    for name in meta.get("env", []):
        value = os.environ.get(name)
        if value:
            return value
    return ""


def _base_for(meta: dict, entry: dict) -> str:
    return (entry.get("base_url") or meta.get("base") or "").rstrip("/")


def _model_for(meta: dict, entry: dict) -> str:
    return entry.get("model") or meta.get("model") or ""


def cli_path(meta: dict) -> str | None:
    for name in meta.get("bin", []):
        found = shutil.which(name)
        if found:
            return found
    override = os.environ.get(f"{meta['id'].split('-')[0].upper()}_CLI")
    if override and Path(override).exists():
        return override
    return None


def ide_only(meta: dict) -> bool:
    for pattern in meta.get("ide_dirs", []):
        if Path(os.path.expandvars(pattern)).exists():
            return True
    return False


GROUPS = ("subscription", "api", "local")


def group_of(meta: dict) -> str:
    if meta["kind"] == "cli":
        return "subscription"
    if meta.get("local"):
        return "local"
    return "api"


def list_providers() -> dict:
    data = _load()
    out = []
    for meta in PROVIDERS:
        entry = data["entries"].get(meta["id"], {})
        detected = bool(cli_path(meta)) if meta["kind"] == "cli" else None
        out.append({
            "id": meta["id"],
            "label": meta["label"],
            "kind": meta["kind"],
            "docs": meta.get("docs", ""),
            "note": meta.get("note", ""),
            "local": bool(meta.get("local")),
            "base_url": _base_for(meta, entry),
            "model": _model_for(meta, entry),
            "has_key": bool(_key_for(meta, entry)),
            "enabled": bool(entry.get("enabled", meta["kind"] == "cli" and detected)),
            "detected": detected,
            "ide_only": ide_only(meta),
            "group": group_of(meta),
            "active": data.get("active") == meta["id"],
        })
    return {"active": data.get("active"), "providers": out}


def set_provider(pid: str, fields: dict) -> dict:
    if pid not in BY_ID:
        raise KeyError("unknown provider")
    data = _load()
    entry = _entry(data, pid)
    for key in ("api_key", "base_url", "model"):
        if key in fields:
            value = fields[key]
            if value is None:
                entry.pop(key, None)
            else:
                entry[key] = str(value)
    if "enabled" in fields:
        entry["enabled"] = bool(fields["enabled"])
    if fields.get("activate"):
        data["active"] = pid
        entry["enabled"] = True
    _save(data)
    if any(key in fields for key in ("api_key", "base_url", "model", "activate")):
        _warm_context(pid)
    return list_providers()


def clear_key(pid: str) -> dict:
    data = _load()
    entry = _entry(data, pid)
    entry.pop("api_key", None)
    _save(data)
    return list_providers()


def activate(pid: str) -> dict:
    return set_provider(pid, {"activate": True})


def reset() -> dict:
    try:
        _path().unlink(missing_ok=True)
    except OSError:
        pass
    return list_providers()


DEFAULT_CONTEXT = 128_000
LOCAL_CONTEXT = 8_192
CLI_CONTEXT = 200_000

_CONTEXT_RULES = (
    (r"gpt-4\.1|gpt-5|chatgpt-4o", 1_000_000),
    (r"gpt-4o|gpt-4-turbo|gpt-4\.5", 128_000),
    (r"gpt-4", 32_768),
    (r"gpt-3\.5", 16_384),
    (r"\bo1|\bo3|\bo4", 200_000),
    (r"claude", 200_000),
    (r"gemini-2\.5|gemini-2\.0|gemini-1\.5", 1_000_000),
    (r"gemini", 128_000),
    (r"deepseek.*v4(?:[.\-]|$)", 1_048_576),
    (r"deepseek.*v3\.[12]", 163_840),
    (r"deepseek", 128_000),
    (r"grok-4", 256_000),
    (r"grok", 131_072),
    (r"mistral|codestral|devstral", 128_000),
    (r"qwen", 131_072),
    (r"kimi|moonshot", 256_000),
    (r"glm", 128_000),
    (r"minimax", 1_000_000),
    (r"llama|gemma|phi", 128_000),
)


def model_context(model: str) -> int:
    text = (model or "").lower()
    for pattern, tokens in _CONTEXT_RULES:
        if re.search(pattern, text):
            return tokens
    return DEFAULT_CONTEXT


def current_model(pid: str | None = None) -> str:
    data = _load()
    active = pid or data.get("active")
    meta = BY_ID.get(active or "")
    if not meta:
        return ""
    return _model_for(meta, data["entries"].get(active or "", {}))


def _resolved_meta(pid: str, meta: dict, entry: dict) -> dict | None:
    model = _model_for(meta, entry)
    if not model:
        return None
    hit = model_meta.cached(pid, model)
    if hit:
        return hit
    catalog = model_meta.lookup(model)
    if catalog and catalog.get("context"):
        model_meta.remember(pid, model, int(catalog["context"]),
                            catalog.get("output"), source="catalog")
        return {"context": int(catalog["context"]),
                "output": catalog.get("output"), "source": "catalog"}
    return None


def context_window(pid: str | None = None) -> int:
    data = _load()
    active = pid or data.get("active")
    meta = BY_ID.get(active or "")
    if not meta:
        return DEFAULT_CONTEXT
    entry = data["entries"].get(active or "", {})
    model = _model_for(meta, entry)
    hit = _resolved_meta(active or meta["id"], meta, entry)
    base = int(hit["context"]) if hit else model_context(model)
    if meta["kind"] == "cli":
        return min(CLI_CONTEXT, base)
    if meta.get("local"):
        return base if hit else LOCAL_CONTEXT
    return base


def context_source(pid: str | None = None) -> str:
    try:
        override = int(config.load_settings().get("context_window") or 0)
    except (TypeError, ValueError):
        override = 0
    if override > 0:
        return "override"
    data = _load()
    active = pid or data.get("active")
    meta = BY_ID.get(active or "")
    if not meta:
        return "table"
    entry = data["entries"].get(active or "", {})
    hit = _resolved_meta(active or meta["id"], meta, entry)
    return str(hit.get("source") or "table") if hit else "table"


def output_limit(pid: str | None = None) -> int | None:
    data = _load()
    active = pid or data.get("active")
    meta = BY_ID.get(active or "")
    if not meta:
        return None
    hit = _resolved_meta(active or meta["id"], meta,
                         data["entries"].get(active or "", {}))
    value = hit.get("output") if hit else None
    return int(value) if value else None


def effective_context() -> int:
    try:
        override = int(config.load_settings().get("context_window") or 0)
    except (TypeError, ValueError):
        override = 0
    return override if override > 0 else context_window()


def _request(url: str, *, method: str = "GET", body: dict | None = None,
             headers: dict | None = None, timeout: int = HTTP_TIMEOUT) -> tuple[int, bytes]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", UA)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:
        return 0, str(exc).encode()


def _openai_headers(key: str, meta: dict) -> dict:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if meta["id"] == "openrouter":
        headers.update({"HTTP-Referer": "https://opensploit.app",
                        "X-Title": "OpenSploit"})
    return headers


def _models_openai(meta: dict, key: str, base: str) -> list[str]:
    status, body = _request(f"{base}/models", headers=_openai_headers(key, meta))
    if status != 200:
        raise RuntimeError(_http_error(status, body))
    try:
        payload = json.loads(body)
    except Exception as exc:
        raise RuntimeError("unreadable model list") from exc
    items = payload.get("data") if isinstance(payload, dict) else payload
    models = []
    for item in items or []:
        if isinstance(item, dict):
            name = item.get("id") or item.get("name")
            if name:
                models.append(str(name))
                context, output = model_meta.reported_context(item)
                if context:
                    model_meta.remember(meta["id"], str(name), context, output,
                                        source="provider")
    return sorted(set(models))


def _models_anthropic(meta: dict, key: str, base: str) -> list[str]:
    status, body = _request(f"{base}/models", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01"})
    if status != 200:
        raise RuntimeError(_http_error(status, body))
    payload = json.loads(body)
    out = []
    for item in payload.get("data", []):
        name = item.get("id")
        if not name:
            continue
        out.append(str(name))
        context, output = model_meta.reported_context(item)
        if context:
            model_meta.remember(meta["id"], str(name), context, output,
                                source="provider")
    return sorted(set(out))


def _models_gemini(meta: dict, key: str, base: str) -> list[str]:
    status, body = _request(f"{base}/models?key={key}")
    if status != 200:
        raise RuntimeError(_http_error(status, body))
    payload = json.loads(body)
    out = []
    for item in payload.get("models", []):
        name = str(item.get("name") or "").removeprefix("models/")
        if name:
            out.append(name)
            context, output = model_meta.reported_context(item)
            if context:
                model_meta.remember(meta["id"], name, context, output,
                                    source="provider")
    return sorted(set(out))


def _http_error(status: int, body: bytes) -> str:
    text = body.decode("utf-8", "replace")
    try:
        payload = json.loads(text)
        err = payload.get("error")
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or text)
        elif isinstance(err, str):
            text = err
    except Exception:
        pass
    text = " ".join(text.split())[:200]
    if status == 0:
        return f"network error: {text}"
    if status in (401, 403):
        return "the key was rejected"
    if status == 404:
        return "endpoint not found (check the base url)"
    if status == 429:
        return "rate limited"
    return f"http {status}: {text}" if text else f"http {status}"


def _models_cli(meta: dict) -> list[str]:
    command = meta.get("models_command")
    path = cli_path(meta)
    if command and path:
        try:
            proc = subprocess.run([path] + list(command), capture_output=True, text=True,
                                  timeout=25, stdin=subprocess.DEVNULL,
                                  creationflags=0x08000000)
            lines = [line.strip() for line in (proc.stdout or "").splitlines()]
            found = [line for line in lines if line and " " not in line and "/" in line or
                     (line and " " not in line and "." in line)]
            if found:
                return found
        except Exception:
            pass
    return list(meta.get("known_models") or [])


def models(pid: str) -> dict:
    meta = BY_ID.get(pid)
    if not meta:
        raise KeyError("unknown provider")
    data = _load()
    entry = data["entries"].get(pid, {})
    key = _key_for(meta, entry)
    base = _base_for(meta, entry)
    if meta["kind"] == "cli":
        found = sorted_models(_models_cli(meta))
        return {"models": found, "detail": f"{len(found)} models",
                "current": _model_for(meta, entry)}
    try:
        if meta["kind"] == "anthropic":
            found = _models_anthropic(meta, key, base)
        elif meta["kind"] == "gemini":
            found = _models_gemini(meta, key, base)
        else:
            found = _models_openai(meta, key, base)
    except Exception as exc:
        raise RuntimeError(str(exc)) from exc
    ordered = sorted_models(found)
    return {"models": ordered, "detail": f"{len(ordered)} models",
            "current": _model_for(meta, entry),
            "context": context_window(pid),
            "source": context_source(pid)}


def _warm_context(pid: str) -> None:
    meta = BY_ID.get(pid)
    if not meta:
        return
    entry = _load()["entries"].get(pid, {})
    model = _model_for(meta, entry)
    if not model:
        return
    if meta["kind"] != "cli":
        try:
            models(pid)
        except Exception:
            pass
    if model_meta.cached(pid, model):
        return
    try:
        hit = model_meta.lookup_online(model)
        if hit and hit.get("context"):
            model_meta.remember(pid, model, int(hit["context"]),
                                hit.get("output"), source="catalog")
    except Exception:
        pass


def test(pid: str) -> dict:
    meta = BY_ID.get(pid)
    if not meta:
        raise KeyError("unknown provider")
    started = time.time()
    if meta["kind"] == "cli":
        path = cli_path(meta)
        if not path:
            if ide_only(meta):
                return {"ok": True,
                        "detail": "app installed · no headless CLI (use the IDE)"}
            return {"ok": False, "detail": "not installed"}
        try:
            proc = subprocess.run([path, "--version"], capture_output=True, text=True,
                                  timeout=20, stdin=subprocess.DEVNULL,
                                  creationflags=0x08000000)
            text = (proc.stdout or proc.stderr).strip().splitlines()
            return {"ok": True, "detail": text[0][:80] if text else "installed"}
        except Exception as exc:
            return {"ok": False, "detail": str(exc)[:120]}
    data = _load()
    entry = data["entries"].get(pid, {})
    key = _key_for(meta, entry)
    if not key and not meta.get("local"):
        return {"ok": False, "detail": "no api key"}
    try:
        found = models(pid)["models"]
        return {"ok": True, "detail": f"{len(found)} models · {int((time.time()-started)*1000)} ms",
                "models": found[:8]}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)[:160]}


def _open_stream(url: str, body: dict, headers: dict, timeout: float = 300.0):
    data = json.dumps(body).encode("utf-8")
    merged = {"Content-Type": "application/json", "User-Agent": UA, **headers}
    request = urllib.request.Request(url, data=data, method="POST", headers=merged)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_http_error(exc.code, exc.read())) from exc


def _sse_lines(response):
    for raw in response:
        line = raw.decode("utf-8", "replace").strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            yield line[5:].strip()


def _output_cap(model: str) -> int:
    text = (model or "").lower()
    if any(token in text for token in ("deepseek-v4", "deepseek-reasoner", "o1", "o3",
                                        "o4", "gpt-5", "grok-4")):
        return 16384
    if "gpt-3.5" in text:
        return 4096
    return 8192


def _apply_output_cap(body: dict, model: str) -> None:
    field = "max_tokens"
    if re.match(r"^(o1|o3|o4|gpt-5)", (model or "").lower()):
        field = "max_completion_tokens"
    body[field] = _output_cap(model)


def _empty_reply(choice: dict, reasoning: str = "") -> RuntimeError:
    finish = str(choice.get("finish_reason") or "?")
    return RuntimeError(
        f"the model returned nothing (finish={finish}, reasoning={len(reasoning)} chars)")


def _native_tool_text(calls: list[dict]) -> str:
    """Turn provider tool calls into the JSON protocol the agent loop expects.

    Some gateways inject their own tools (shell, read, ...). The model then
    answers with native tool_calls and no content at all. Without this the
    reply looks empty even though the model did produce a full instruction.
    """
    if not calls:
        return ""
    call = calls[0]
    name = str(call.get("name") or "").strip()
    raw = str(call.get("arguments") or "").strip()
    try:
        args = json.loads(raw) if raw else {}
    except Exception:
        args = {"raw": raw}
    if not isinstance(args, dict):
        args = {"value": args}
    if name in ("final", "answer"):
        return json.dumps({"action": "final",
                           "text": str(args.get("text") or "")}, ensure_ascii=False)
    if not name:
        return ""
    return json.dumps({"action": "tool", "tool": name, "args": args,
                       "thought": str(args.get("thought") or "native tool call")},
                      ensure_ascii=False)


def _stream_openai(meta: dict, key: str, base: str, model: str, messages: list[dict],
                   on_delta, should_stop=None) -> str:
    body = {"model": model, "messages": messages, "stream": True}
    _apply_output_cap(body, model)
    headers = {**_openai_headers(key, meta), "Accept": "text/event-stream"}
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    slots: dict[int, dict] = {}
    finish = "?"
    with _open_stream(f"{base}/chat/completions", body, headers) as response:
        for data in _sse_lines(response):
            if data == "[DONE]":
                break
            if should_stop and should_stop():
                break
            try:
                payload = json.loads(data)
            except Exception:
                continue
            choice = (payload.get("choices") or [{}])[0]
            finish = str(choice.get("finish_reason") or finish)
            delta = choice.get("delta") or {}
            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                reasoning_parts.append(reasoning)
                on_delta(reasoning, "thinking")
            content = delta.get("content")
            if isinstance(content, list):
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            if isinstance(content, str) and content:
                text_parts.append(content)
                on_delta(content, "content")
            for piece in delta.get("tool_calls") or []:
                slot = slots.setdefault(int(piece.get("index") or 0),
                                        {"name": "", "arguments": ""})
                func = piece.get("function") or {}
                if piece.get("id"):
                    slot["id"] = str(piece["id"])
                if func.get("name"):
                    slot["name"] += str(func["name"])
                if func.get("arguments"):
                    slot["arguments"] += str(func["arguments"])
            legacy = delta.get("function_call") or {}
            if legacy:
                slot = slots.setdefault(0, {"name": "", "arguments": ""})
                if legacy.get("name"):
                    slot["name"] += str(legacy["name"])
                if legacy.get("arguments"):
                    slot["arguments"] += str(legacy["arguments"])
    text = "".join(text_parts)
    calls = [slots[key] for key in sorted(slots)]
    if calls:
        native = _native_tool_text(calls)
        if native and (not text or (finish == "tool_calls" and '"action"' not in text)):
            text = native
    if not text:
        if should_stop and should_stop():
            return ""
        raise _empty_reply({"finish_reason": finish}, "".join(reasoning_parts))
    return text


def _stream_anthropic(meta: dict, key: str, base: str, model: str, messages: list[dict],
                      on_delta, should_stop=None) -> str:
    system = ""
    convo = []
    for item in messages:
        if item["role"] == "system":
            system += item["content"] + "\n"
        else:
            convo.append({"role": item["role"], "content": item["content"]})
    body: dict = {"model": model, "max_tokens": 8192, "messages": convo, "stream": True}
    if system.strip():
        body["system"] = system.strip()
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01",
               "content-type": "application/json", "Accept": "text/event-stream"}
    parts: list[str] = []
    with _open_stream(f"{base}/messages", body, headers) as response:
        for data in _sse_lines(response):
            if should_stop and should_stop():
                break
            try:
                payload = json.loads(data)
            except Exception:
                continue
            if payload.get("type") != "content_block_delta":
                continue
            delta = payload.get("delta") or {}
            kind = delta.get("type")
            if kind == "thinking_delta":
                on_delta(delta.get("thinking", ""), "thinking")
            elif kind == "text_delta":
                chunk = delta.get("text", "")
                parts.append(chunk)
                on_delta(chunk, "content")
    text = "".join(parts)
    if not text:
        if should_stop and should_stop():
            return ""
        raise RuntimeError("the model returned nothing")
    return text


def _stream_gemini(meta: dict, key: str, base: str, model: str, messages: list[dict],
                   on_delta, should_stop=None) -> str:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "user" if m["role"] == "user" else "model",
                 "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    body: dict = {"contents": contents}
    if system.strip():
        body["systemInstruction"] = {"parts": [{"text": system}]}
    url = f"{base}/models/{model}:streamGenerateContent?alt=sse&key={key}"
    headers = {"content-type": "application/json"}
    parts: list[str] = []
    with _open_stream(url, body, headers) as response:
        for data in _sse_lines(response):
            if should_stop and should_stop():
                break
            try:
                payload = json.loads(data)
            except Exception:
                continue
            candidates = payload.get("candidates") or []
            if not candidates:
                continue
            pieces = (candidates[0].get("content") or {}).get("parts") or []
            for piece in pieces:
                if piece.get("thought"):
                    on_delta(piece.get("text", ""), "thinking")
                else:
                    chunk = piece.get("text", "")
                    if chunk:
                        parts.append(chunk)
                        on_delta(chunk, "content")
    text = "".join(parts)
    if not text:
        if should_stop and should_stop():
            return ""
        raise RuntimeError("the model returned nothing")
    return text


_DATE = re.compile(r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})")
_DATE_YYMM = re.compile(r"(?:^|[-_/ .])(2[0-9])(0[1-9]|1[0-2])(?:$|[-_/ .])")
_DATE8 = re.compile(r"(20\d{2})(\d{2})(\d{2})")
_FAMILY_BONUS = {
    "opus": 6, "sonnet": 5, "haiku": 3,
    "gpt-5": 6, "gpt-4.1": 4, "o4": 5, "o3": 4,
    "gemini-3": 6, "gemini-2.5": 4,
    "deepseek": 3, "grok-4": 5, "qwen3": 4, "kimi-k2": 4,
    "latest": 1,
}
_SMALL = ("mini", "flash", "nano", "lite", "instant", "preview")


_SIZE = re.compile(r"\d+b(?![a-z0-9])")


def rank_model(name: str) -> tuple:
    lowered = str(name).lower()
    dates: list[tuple[int, int, int]] = []
    for pattern in (_DATE, _DATE8):
        for match in pattern.finditer(lowered):
            dates.append(tuple(int(part) for part in match.groups()))
    for match in _DATE_YYMM.finditer(lowered):
        year, month = match.groups()
        dates.append((2000 + int(year), int(month), 1))
    stripped = _DATE8.sub(" ", _DATE.sub(" ", lowered))
    stripped = _DATE_YYMM.sub(" ", stripped)
    stripped = _SIZE.sub(" ", stripped)
    versions = tuple(int(number) for number in re.findall(r"\d+", stripped)
                     if int(number) < 1000)
    bonus = sum(value for token, value in _FAMILY_BONUS.items() if token in lowered)
    flagship = 1 if bonus > 0 else 0
    penalty = -sum(1 for token in _SMALL if token in lowered)
    return (flagship, bonus + penalty, versions, max(dates, default=(0, 0, 0)),
            len(lowered))


def sorted_models(names: list[str]) -> list[str]:
    return sorted({str(name) for name in names if name}, key=rank_model, reverse=True)


def suggest(pid: str | None = None) -> dict:
    data = _load()
    active = data.get("active")
    picks: list[dict] = []
    for meta in BY_ID.values():
        entry = data["entries"].get(meta["id"], {})
        installed = bool(cli_path(meta))
        keyed = bool(_key_for(meta, entry))
        if meta["kind"] == "cli" and not installed:
            continue
        if meta["kind"] != "cli" and not (keyed or meta.get("local")):
            continue
        model = _model_for(meta, entry)
        reason = "installed locally" if meta["kind"] == "cli" else "api key configured"
        picks.append({
            "provider": meta["id"],
            "label": meta["label"],
            "kind": meta["kind"],
            "model": model,
            "reason": reason,
            "active": meta["id"] == active,
            "score": (3 if meta["kind"] == "cli" else 2) + (1 if meta["id"] == active else 0),
        })
    picks.sort(key=lambda row: row["score"], reverse=True)
    return {"active": active, "picks": picks,
            "configured": bool(active),
            "needs_model": not bool(picks and picks[0]["model"])}

def _chat_openai(meta: dict, key: str, base: str, model: str, messages: list[dict]) -> str:
    body: dict = {"model": model, "messages": messages, "stream": False}
    _apply_output_cap(body, model)
    status, reply = _request(f"{base}/chat/completions", method="POST",
                             headers=_openai_headers(key, meta), body=body)
    if status != 200:
        raise RuntimeError(_http_error(status, reply))
    payload = json.loads(reply)
    choice = (payload.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    text = msg.get("content")
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    calls = []
    for index, tool in enumerate(msg.get("tool_calls") or []):
        func = tool.get("function") or {}
        calls.append({"index": int(tool.get("index") or index),
                      "name": str(func.get("name") or ""),
                      "arguments": str(func.get("arguments") or "")})
    legacy = msg.get("function_call") or {}
    if legacy:
        calls.append({"index": 0, "name": str(legacy.get("name") or ""),
                      "arguments": str(legacy.get("arguments") or "")})
    if calls:
        native = _native_tool_text(calls)
        finish = str(choice.get("finish_reason") or "")
        if native and (not text or (finish == "tool_calls" and '"action"' not in text)):
            text = native
    if not text:
        raise _empty_reply(choice, str(msg.get("reasoning_content") or ""))
    return str(text)


def _chat_anthropic(meta: dict, key: str, base: str, model: str, messages: list[dict]) -> str:
    system = ""
    convo = []
    for item in messages:
        if item["role"] == "system":
            system += item["content"] + "\n"
        else:
            convo.append({"role": item["role"], "content": item["content"]})
    body: dict = {"model": model, "max_tokens": 8192, "messages": convo}
    if system.strip():
        body["system"] = system.strip()
    status, raw = _request(f"{base}/messages", method="POST", body=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01"})
    if status != 200:
        raise RuntimeError(_http_error(status, raw))
    payload = json.loads(raw)
    parts = payload.get("content") or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not text:
        raise RuntimeError("the model returned nothing")
    return text


def _chat_gemini(meta: dict, key: str, base: str, model: str, messages: list[dict]) -> str:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "user" if m["role"] == "user" else "model",
                 "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    body: dict = {"contents": contents}
    if system.strip():
        body["systemInstruction"] = {"parts": [{"text": system}]}
    status, raw = _request(f"{base}/models/{model}:generateContent?key={key}",
                           method="POST", body=body)
    if status != 200:
        raise RuntimeError(_http_error(status, raw))
    payload = json.loads(raw)
    cands = payload.get("candidates") or []
    if not cands:
        raise RuntimeError("the model returned nothing")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not text:
        raise RuntimeError("the model returned nothing")
    return text


def _cli_argv(meta: dict, model: str, convo: str) -> tuple[list[str], str | None]:
    tokens = list(meta["argv"])
    if not model:
        cleaned: list[str] = []
        for piece in tokens:
            if "{model}" in piece:
                if cleaned and meta.get("model_flag") and cleaned[-1] == meta["model_flag"]:
                    cleaned.pop()
                continue
            cleaned.append(piece)
        tokens = cleaned

    if not any("{prompt}" in piece for piece in tokens):
        return [piece.replace("{model}", model or "") for piece in tokens], None

    estimated = sum(len(piece.replace("{prompt}", convo).replace("{model}", model or ""))
                    for piece in tokens)
    if estimated <= CLI_ARG_LIMIT:
        return [piece.replace("{prompt}", convo).replace("{model}", model or "")
                for piece in tokens], None

    flag = meta.get("prompt_file_flag")
    if flag and not any(piece.strip() == "{prompt}" for piece in tokens):
        flag = None
    if flag:
        import tempfile

        handle = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                             encoding="utf-8", prefix="opensploit-")
        try:
            handle.write(convo)
            path = handle.name
        finally:
            handle.close()
        note = ("Read the attached conversation file. Follow the SYSTEM "
                "instructions and answer the final USER message with exactly one "
                "JSON object.")
        argv: list[str] = []
        for piece in tokens:
            if "{prompt}" in piece:
                argv.extend([flag, path, piece.replace("{prompt}", note)])
            else:
                argv.append(piece.replace("{model}", model or ""))
        return argv, path

    head = int(CLI_ARG_LIMIT * 0.3)
    tail = CLI_ARG_LIMIT - head - 90
    clipped = (convo[:head]
               + "\n\n[... conversation clipped to fit the command line ...]\n\n"
               + convo[-tail:])
    return [piece.replace("{prompt}", clipped).replace("{model}", model or "")
            for piece in tokens], None


def _chat_cli(meta: dict, model: str, messages: list[dict], on_delta=None,
              should_stop=None) -> str:
    path = cli_path(meta)
    if not path:
        if ide_only(meta):
            raise RuntimeError("AntiGravity has no headless CLI - chat inside its IDE")
        raise RuntimeError("not installed")
    labels = {"system": "SYSTEM INSTRUCTIONS", "user": "USER", "assistant": "ASSISTANT"}
    convo = "\n\n".join(
        f"===== {labels.get(m.get('role'), m.get('role'))} =====\n{m.get('content') or ''}"
        for m in messages)
    built, temp = _cli_argv(meta, model, convo)
    argv = [path] + built
    try:
        if on_delta is not None:
            return _chat_cli_stream(argv, on_delta, should_stop)
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=CLI_TIMEOUT,
                                  stdin=subprocess.DEVNULL, cwd=str(Path.home()),
                                  creationflags=0x08000000)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("the agent timed out") from exc
        text = (proc.stdout or "").strip()
        if not text:
            text = (proc.stderr or "").strip()
        if proc.returncode != 0 and not text:
            raise RuntimeError(f"the agent exited with {proc.returncode}")
        if not text:
            raise RuntimeError("the agent returned nothing")
        return text[:20000]
    finally:
        if temp:
            try:
                Path(temp).unlink(missing_ok=True)
            except OSError:
                pass


def _chat_cli_stream(argv: list[str], on_delta, should_stop=None) -> str:
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, text=True, bufsize=1,
                                cwd=str(Path.home()), creationflags=0x08000000)
    except Exception as exc:
        raise RuntimeError(str(exc)) from exc
    collected: list[str] = []
    started = time.time()
    assert proc.stdout is not None
    for line in proc.stdout:
        if should_stop and should_stop():
            proc.kill()
            break
        collected.append(line)
        on_delta(line, "content")
        if time.time() - started > CLI_TIMEOUT:
            proc.kill()
            raise RuntimeError("the agent timed out")
    proc.wait(timeout=30)
    text = "".join(collected).strip()
    if not text:
        text = (proc.stderr.read() if proc.stderr else "").strip()
    if proc.returncode != 0 and not text:
        if should_stop and should_stop():
            return ""
        raise RuntimeError(f"the agent exited with {proc.returncode}")
    if not text:
        if should_stop and should_stop():
            return ""
        raise RuntimeError("the agent returned nothing")
    return text[:20000]


def chat(messages: list[dict], pid: str | None = None,
         system: str | None = None, on_delta=None, should_stop=None) -> dict:
    data = _load()
    key = pid or data.get("active")
    meta = BY_ID.get(key or "")
    if not meta:
        raise RuntimeError("no provider selected")
    if system:
        messages = [{"role": "system", "content": system}] + list(messages)
    entry = data["entries"].get(meta["id"], {})
    if not entry.get("enabled", meta["kind"] == "cli" and bool(cli_path(meta))):
        raise RuntimeError(f"{meta['label']} is disabled")

    if meta["kind"] == "cli":
        return {"provider": meta["label"],
                "text": _chat_cli(meta, _model_for(meta, entry), messages, on_delta,
                                  should_stop)}

    api_key = _key_for(meta, entry)
    base = _base_for(meta, entry)
    model = _model_for(meta, entry)
    if not model:
        raise RuntimeError("set a model first")
    if not api_key and not meta.get("local"):
        raise RuntimeError("no api key")
    if on_delta is not None:
        if meta["kind"] == "anthropic":
            text = _stream_anthropic(meta, api_key, base, model, messages, on_delta,
                                     should_stop)
        elif meta["kind"] == "gemini":
            text = _stream_gemini(meta, api_key, base, model, messages, on_delta,
                                  should_stop)
        else:
            text = _stream_openai(meta, api_key, base, model, messages, on_delta,
                                  should_stop)
    elif meta["kind"] == "anthropic":
        text = _chat_anthropic(meta, api_key, base, model, messages)
    elif meta["kind"] == "gemini":
        text = _chat_gemini(meta, api_key, base, model, messages)
    else:
        text = _chat_openai(meta, api_key, base, model, messages)
    return {"provider": meta["label"], "text": text}


def detected_clis() -> list[dict]:
    out = []
    for meta in PROVIDERS:
        if meta["kind"] != "cli":
            continue
        path = cli_path(meta)
        if path:
            out.append({"id": meta["id"], "label": meta["label"], "path": path})
    return out
