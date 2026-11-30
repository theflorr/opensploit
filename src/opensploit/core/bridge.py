from __future__ import annotations

import csv
import io
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .profiler import ROBLOX_IMAGES

DEFAULT_ROUTES = {
    "state": "/state",
    "execute_script": "/execute_script",
    "request": "/request",
    "client_manager": "/client_manager",
}


class Bridge:
    def __init__(self, host: str, port: int, guid: str = "",
                 candidates: list[dict] | None = None, routes: list[str] | None = None,
                 timeout: float = 15.0):
        self.host = host
        self.port = int(port)
        self.guid = guid or ""
        self.timeout = timeout
        self.auth: dict | None = None
        self.routes = self._resolve_routes(routes or [])
        self.candidates = candidates or [{"type": "none"}]

    def _resolve_routes(self, routes: list[str]) -> dict:
        out = dict(DEFAULT_ROUTES)
        for name, default in DEFAULT_ROUTES.items():
            for r in routes:
                tail = r.strip("/").split("/")[-1]
                if tail == name.strip("/"):
                    out[name] = r
                    break
        return out

    def route(self, name: str) -> str:
        return self.routes.get(name, DEFAULT_ROUTES.get(name, "/" + name))

    @property
    def base(self) -> str:
        return f"http://{self.host}:{self.port}"

    def call(self, method: str, route: str, payload=None,
             timeout: float | None = None) -> tuple[int, str]:
        url = self.base + (route if route.startswith("/") else "/" + route)
        headers = {"Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        if self.auth:
            a = self.auth
            value = str(a.get("value", "")).replace("{guid}", self.guid)
            if a.get("type") == "header" and a.get("name"):
                headers[a["name"]] = value
            elif a.get("type") == "query" and a.get("name"):
                sep = "&" if "?" in url else "?"
                url += f"{sep}{a['name']}={urllib.parse.quote(value)}"

        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            return exc.code, body
        except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
            return 0, f"transport error: {exc}"

    def wait_ready(self, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with socket.create_connection((self.host, self.port), timeout=0.5):
                    return True
            except OSError:
                time.sleep(0.12)
        return False

    def negotiate(self, probe: str | None = None) -> dict | None:
        probe_route = probe or self.route("state")
        for cand in self.candidates:
            self.auth = None if cand.get("type") == "none" else cand
            status, _ = self.call("POST", probe_route, {}, timeout=4)
            if status == 405:
                status, _ = self.call("GET", probe_route, timeout=4)
            if status == 0:
                continue
            if status != 401:
                return self.auth
        self.auth = None
        return None

    def state(self) -> tuple[int, str]:
        return self.call("POST", self.route("state"), {})

    def request(self, payload=None) -> tuple[int, str]:
        return self.call("POST", self.route("request"), payload or {})

    def clients(self) -> list[dict]:
        status, body = self.call("POST", self.route("client_manager"), {})
        if status != 200:
            status, body = self.call("GET", self.route("client_manager"))
        if status != 200:
            return []
        try:
            data = json.loads(body)
        except Exception:
            return []
        return _normalize_clients(data)

    def execute(self, client_id, script: str) -> tuple[int, str]:
        return self.call("POST", self.route("execute_script"),
                         {"client_id": client_id, "script": script})

    def __repr__(self):
        return f"<Bridge {self.base} auth={self.auth}>"


def local_clients() -> list[dict]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=0x08000000,
        ).stdout
    except Exception:
        return []

    found: list[dict] = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) < 2:
            continue
        name, raw_pid = row[0], row[1]
        low = name.lower()
        if not (any(low == img.lower() for img in ROBLOX_IMAGES) or
                low.startswith("robloxplayer")):
            continue
        try:
            pid = int(raw_pid)
        except ValueError:
            continue
        found.append({
            "client_id": pid,
            "pid": pid,
            "state": "in_game",
            "name": name,
        })
    found.sort(key=lambda c: c["pid"])
    return found


def established_pids(port: int) -> set[int]:
    if sys.platform != "win32":
        return set()
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                             timeout=10, creationflags=0x08000000).stdout
    except Exception:
        return set()
    pids: set[int] = set()
    suffix = f":{port}"
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[0].upper().startswith("TCP"):
            continue
        if parts[3].upper() != "ESTABLISHED" or not parts[1].endswith(suffix):
            continue
        try:
            pids.add(int(parts[4]))
        except ValueError:
            continue
    return pids


def _normalize_clients(data) -> list[dict]:
    if isinstance(data, list):
        return [c for c in data if isinstance(c, dict)]
    if isinstance(data, dict):
        for key in ("clients", "result", "data", "value"):
            value = data.get(key)
            if isinstance(value, list):
                return [c for c in value if isinstance(c, dict)]
            if isinstance(value, str):
                try:
                    parsed = json.loads(value)
                except Exception:
                    continue
                if isinstance(parsed, list):
                    return [c for c in parsed if isinstance(c, dict)]
    return []
