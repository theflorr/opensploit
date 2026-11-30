from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request

from .pe import PE, read_strings

DOMAINS = ("getsolara.dev", "getsolara.gg", "solara.gg")
MANIFEST_PATH = "download/v3/manifest.json"
FILE_BASE = "download/v3/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

DEFAULT_ROUTES = ["/state", "/execute_script", "/request", "/client_manager"]

KNOWN_KEYS = {
    "state", "client_id", "userId", "script", "data", "value",
    "clients", "port", "version", "status", "result", "error",
    "request", "name", "pid", "guid", "session",
}

AUTH_CANDIDATES = [
    {"type": "header", "name": "Guid", "value": "{guid}"},
    {"type": "none"},
    {"type": "header", "name": "Authorization", "value": "Bearer {guid}"},
    {"type": "header", "name": "Authorization", "value": "{guid}"},
    {"type": "header", "name": "X-Solara-Session", "value": "{guid}"},
    {"type": "header", "name": "X-Session-Id", "value": "{guid}"},
    {"type": "header", "name": "X-Guid", "value": "{guid}"},
    {"type": "query", "name": "guid", "value": "{guid}"},
    {"type": "query", "name": "session", "value": "{guid}"},
]

ROBLOX_IMAGES = ("RobloxPlayerBeta.exe", "Windows10Universal.exe", "RobloxStudioBeta.exe")

EXEC_API = [
    "getgenv", "getreg", "getgc", "getinstances", "getnilinstances",
    "getloadedmodules", "getconnections", "getscriptbytecode", "getscriptclosure",
    "getcallingscript", "getrawmetatable", "getnamecallmethod", "getcustomasset",
    "setreadonly", "setclipboard", "setfpscap", "setnamecallmethod",
    "hookfunction", "hookmetamethod", "newcclosure", "checkcaller",
    "islclosure", "iscclosure", "clonefunction", "fireclickdetector",
    "firetouchinterest", "fireproximityprompt", "decompile", "saveinstance",
    "queue_on_teleport", "request", "http_request", "identifyexecutor",
    "loadstring", "protectgui", "getscripthash", "firesignal",
]


class FeedError(RuntimeError):
    pass


def http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_manifest() -> tuple[str, dict, bytes]:
    errors = []
    for domain in DOMAINS:
        url = f"https://{domain}/{MANIFEST_PATH}"
        try:
            raw = http_get(url, timeout=20)
            manifest = json.loads(raw)
            if "files" not in manifest or "version" not in manifest:
                raise ValueError("manifest missing keys")
            return domain, manifest, raw
        except Exception as exc:
            errors.append(f"{domain}: {exc}")
    raise FeedError("no reachable Solara manifest\n  " + "\n  ".join(errors))


def download(domain: str, entry: dict, dest, on_bytes=None) -> None:
    name = entry["name"]
    url = f"https://{domain}/{FILE_BASE}{name}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    digest = hashlib.sha256()
    total = 0
    tmp = os.fspath(dest) + ".part"
    with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
            digest.update(chunk)
            total += len(chunk)
            if on_bytes:
                on_bytes(len(chunk))
    if total != entry["size"]:
        os.remove(tmp)
        raise FeedError(f"{name}: size {total} != {entry['size']}")
    if digest.hexdigest() != entry["hash"]:
        os.remove(tmp)
        raise FeedError(f"{name}: sha256 mismatch")
    os.replace(tmp, dest)


def _bridge_pool(pe: PE):
    data = pe.data
    probe = data.find(b"/execute_script")
    if probe < 0:
        return [], [], [], None
    chunk = data[max(0, probe - 2048):probe + 2048]
    toks = [t.decode("latin-1") for t in chunk.split(b"\x00")
            if 1 <= len(t) <= 80 and all(32 <= c < 127 for c in t)]

    routes = sorted({t for t in toks if re.fullmatch(r"/[A-Za-z0-9_]+", t)})
    ip = next((t for t in toks if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", t)), None)

    keys, pool = [], []
    for t in toks:
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{1,31}", t):
            pool.append(t)
            if t in KNOWN_KEYS and t not in keys:
                keys.append(t)
    for r in DEFAULT_ROUTES:
        if r not in routes:
            routes.append(r)
    routes.sort()
    return routes, keys, pool, ip


def _exports(pe: PE):
    out = {}
    for ordinal, name, rva in pe.exports()["functions"]:
        off = pe.rva_to_off(rva)
        out[name] = {
            "ordinal": ordinal,
            "rva": rva,
            "file_offset": off,
            "va": pe.image_base + rva,
        }
    return out


def _fingerprint(core_path):
    blob = "\n".join(read_strings(core_path, 4))
    flags = sorted(set(re.findall(r"\bLuau[A-Za-z0-9]{2,}\b", blob)))
    api = scan_api(core_path)

    with open(core_path, "rb") as f:
        raw = f.read()
    builtins = []
    i = raw.find(b"getgenv\x00")
    if i >= 0:
        window = raw[max(0, i - 256):i + 8192]
        for part in window.split(b"\x00"):
            if 2 <= len(part) <= 48 and all(32 <= c < 127 for c in part):
                tok = part.decode("latin-1")
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
                    builtins.append(tok)
        if "getgenv" in builtins:
            builtins = builtins[builtins.index("getgenv"):]
    return flags, builtins, api


def scan_api(core_path) -> list[str]:
    blob = "\n".join(read_strings(core_path, 4))
    return sorted({a for a in EXEC_API
                   if re.search(rf"(?<![A-Za-z0-9_]){re.escape(a)}(?![A-Za-z0-9_])",
                                blob)})


def extract(core_path, version: str, domain: str, lock: dict) -> dict:
    pe = PE(core_path)
    routes, keys, pool, ip = _bridge_pool(pe)
    exports = _exports(pe)
    flags, builtins, api = _fingerprint(core_path)

    return {
        "schema": 1,
        "version": version,
        "supported_client": lock.get("supportedClient"),
        "source_domain": domain,
        "core": {
            "file": os.path.basename(core_path),
            "sha256": lock["files"].get(os.path.basename(core_path), {}).get("sha256")
            or sha256_file(core_path),
            "image_base": pe.image_base,
            "arch": "x64" if pe.machine == 0x8664 else hex(pe.machine),
            "exports": exports,
            "bridge": {
                "framework": "crow",
                "bind_ip": ip or "127.0.0.1",
                "port_source": "Start(guid) return value",
                "start_export": "Start",
                "start_signature": "int Start(const char* guid)",
                "start_returns": {"2": "banned", "-1": "startup_failed", ">0": "http_port"},
                "set_event_sink_export": "SetEventSink",
                "routes": routes,
                "json_keys": keys,
                "pool_strings": pool,
                "auth": {"mode": "auto-probe", "candidates": AUTH_CANDIDATES},
            },
        },
        "luau": {"flags": flags, "builtins": builtins},
        "api_strings": api,
    }
