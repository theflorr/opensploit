from __future__ import annotations

import ctypes
import os
import time
import uuid

from .bridge import Bridge, established_pids, local_clients
from .updater import Internals


class SessionError(RuntimeError):
    pass


class Session:
    def __init__(self, internals: Internals, guid: str | None = None,
                 bridge_url: str | None = None, log=None):
        self.internals = internals
        self.guid = guid or uuid.uuid4().hex
        self.bridge_url = bridge_url
        self.log = log or (lambda *_a, **_k: None)
        self.bridge: Bridge | None = None
        self.clients: list[dict] = []
        self._lib = None
        self.ready = False
        self.error: str | None = None

    def boot(self) -> "Session":
        if self.ready:
            return self
        try:
            if self.bridge_url:
                self._boot_remote(self.bridge_url)
            else:
                self._boot_local()
        except SessionError as exc:
            self.error = str(exc)
            raise
        self.ready = True
        return self

    def _boot_remote(self, url: str) -> None:
        raw = url.replace("http://", "").replace("https://", "").rstrip("/")
        host, _, port = raw.partition(":")
        if not port:
            raise SessionError(f"bad bridge url: {url}")
        self.log(f"bridge: {host}:{port}")
        bridge = Bridge(host, int(port), self.guid,
                        self.internals.auth_candidates, self.internals.routes)
        if not bridge.wait_ready(3.0):
            raise SessionError(f"no bridge listening on {host}:{port}")
        bridge.negotiate()
        self._require_bridge(bridge)
        self.bridge = bridge
        self.clients = bridge.clients()
        self.log(f"connected · auth={bridge.auth or 'none'} · {len(self.clients)} client(s)")

    def _require_bridge(self, bridge: Bridge) -> None:
        status, body = bridge.state()
        if status == 0:
            raise SessionError(f"bridge did not answer: {body[:160]}")
        if status == 401:
            raise SessionError("bridge rejected every known auth scheme")

    def _boot_local(self) -> None:
        if os.name != "nt":
            raise SessionError(
                "booting the core requires Windows (PE DLL). "
                "Use --mock or --bridge-url for a remote bridge.")
        core = self.internals.core
        if not core.exists():
            raise SessionError(f"core missing: {core}")

        try:
            os.add_dll_directory(str(core.parent))
        except (AttributeError, OSError):
            pass

        self.log(f"LoadLibrary {core.name}")
        try:
            lib = ctypes.WinDLL(str(core))
        except OSError as exc:
            raise SessionError(
                f"LoadLibrary failed: {exc}\n"
                "Needs the VC++ 2015-2022 x64 runtime; AV may also block it.") from exc

        try:
            start = lib.Start
        except AttributeError as exc:
            raise SessionError("export Start not found in core") from exc

        start.argtypes = [ctypes.c_char_p]
        start.restype = ctypes.c_int
        self.log(f"Start(guid={self.guid[:8]}…)")
        port = int(start(self.guid.encode()))
        if port == 2:
            raise SessionError("banned (Start returned 2)")
        if port == -1:
            raise SessionError("startup failed (Start returned -1)")
        if not 0 < port < 65536:
            raise SessionError(f"invalid bridge port from Start: {port}")

        self._lib = lib
        self.log(f"bridge port {port}")

        bridge = Bridge(self.internals.bind_ip, port, self.guid,
                        self.internals.auth_candidates, self.internals.routes)
        if not bridge.wait_ready(5.0):
            raise SessionError("bridge never came up on the returned port")
        chosen = bridge.negotiate()
        self._require_bridge(bridge)
        self.bridge = bridge
        self.clients = bridge.clients()
        self.log(f"connected · auth={chosen or 'none'} · {len(self.clients)} client(s)")

    def refresh(self) -> list[dict]:
        if not self.bridge:
            return []
        listed: list[dict] = []
        try:
            listed = self.bridge.clients()
        except Exception:
            listed = []
        clients = listed or local_clients()
        live = established_pids(self.bridge.port)
        for c in clients:
            try:
                pid = int(c.get("client_id") or c.get("pid") or 0)
            except (TypeError, ValueError):
                pid = 0
            c["attached"] = pid in live
        self.clients = clients
        return self.clients

    def wait_for_channel(self, pid, timeout: float = 12.0) -> bool:
        if not self.bridge:
            return False
        try:
            pid_i = int(pid)
        except (TypeError, ValueError):
            return True
        deadline = time.time() + timeout
        while time.time() < deadline:
            if pid_i in established_pids(self.bridge.port):
                return True
            time.sleep(0.5)
        return False

    def pick_client(self, want=None) -> dict | None:
        if not self.bridge:
            return None
        clients = self.clients or self.refresh()
        if want is not None:
            for c in clients:
                cid = c.get("client_id") or c.get("id")
                if str(cid) == str(want):
                    return c
            return None
        for c in clients:
            state = str(c.get("state") or c.get("status") or "").lower()
            if state in ("in_game", "ingame"):
                return c
        return clients[0] if clients else None

    def execute(self, script: str, client_id=None) -> tuple[bool, str]:
        if not self.bridge:
            return False, "not connected to a bridge"
        target = self.pick_client(client_id)
        if not target:
            return False, ("no Roblox client found - open Roblox, then retry"
                           if not self.clients else f"client {client_id} not found")
        cid = target.get("client_id") or target.get("id")
        status, body = self.bridge.execute(cid, script)
        ok = 200 <= status < 300
        snippet = body.strip().replace("\n", " ")[:400]
        if ok:
            if not target.get("attached") and not self.wait_for_channel(cid, 6.0):
                return False, (f"core accepted the script, but client {cid} has no "
                               f"channel to the core - not injected, nothing ran")
            return True, f"executed on client {cid}"
        return ok, f"HTTP {status} · client {cid} · {snippet or '(empty)'}"

    def close(self) -> None:
        self.ready = False
        self.bridge = None
