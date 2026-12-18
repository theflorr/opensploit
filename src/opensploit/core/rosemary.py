from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

try:
    from .rosemary_profile import PROFILE as _PROFILE
except Exception:
    _PROFILE = {}

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = wintypes.HANDLE
else:
    k32 = None

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
INVALID_HANDLE = wintypes.HANDLE(-1).value

ERROR_PIPE_BUSY = 231

MAGIC = str(_PROFILE.get("magic") or "YMSR").encode()
MAX_PAYLOAD = int(_PROFILE.get("max_payload") or 0x800000)
PIPE_PREFIX = str(_PROFILE.get("pipe_prefix") or "rosemary-")
ROSEMARY_VERSION = str(_PROFILE.get("rosemary_version") or "")
ROBLOX_VERSION = str(_PROFILE.get("roblox_version") or "")


class RosemaryError(RuntimeError):
    pass


def _detail(msg: str) -> None:
    try:
        from . import config

        logdir = config.data_dir() / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        with (logdir / "rosemary.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}  {msg}\n")
    except Exception:
        pass


def roblox_pids() -> list[int]:
    if not IS_WINDOWS:
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=0x08000000).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower().startswith("robloxplayerbeta"):
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def pipe_exists(pid: int) -> bool:
    if not IS_WINDOWS or k32 is None:
        return False
    name = rf"\\.\pipe\{PIPE_PREFIX}{pid}"
    h = k32.CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
    if not h or h == INVALID_HANDLE:
        return k32.GetLastError() == ERROR_PIPE_BUSY
    k32.CloseHandle(h)
    return True


def live_pids() -> list[int]:
    return [p for p in roblox_pids() if pipe_exists(p)]


class RosemaryClient:

    def __init__(self, pid: int, timeout: float = 6.0):
        self.pid = int(pid)
        self.name = rf"\\.\pipe\{PIPE_PREFIX}{self.pid}"
        self.timeout = timeout
        self._handle = None

    def connect(self) -> "RosemaryClient":
        if not IS_WINDOWS or k32 is None:
            raise RosemaryError("OpenSploit needs Windows with a running Roblox client.")
        try:
            from . import inject

            inject.unlock_pipe(self.pid)
        except Exception as exc:
            _detail(f"pipe unlock skipped: {exc}")
        deadline = time.time() + self.timeout
        last = 0
        while True:
            h = k32.CreateFileW(self.name, GENERIC_READ | GENERIC_WRITE, 0, None,
                                OPEN_EXISTING, 0, None)
            if h and h != INVALID_HANDLE:
                self._handle = h
                return self
            last = k32.GetLastError()
            if last != ERROR_PIPE_BUSY or time.time() > deadline:
                break
            k32.WaitNamedPipeW(self.name, 250)
        if last == ERROR_PIPE_BUSY:
            _detail(f"connect busy: {self.name}")
            raise RosemaryError("The Roblox client is busy. Close the other "
                                "attach window, then try again.")
        _detail(f"connect failed: {self.name} error={last}")
        raise RosemaryError("The Roblox client is not connected. Attach again.")

    def close(self) -> None:
        if self._handle:
            k32.CloseHandle(self._handle)
            self._handle = None

    @property
    def connected(self) -> bool:
        return bool(self._handle)

    def _write_all(self, data: bytes) -> None:
        written = wintypes.DWORD()
        if not k32.WriteFile(self._handle, data, len(data), ctypes.byref(written), None):
            _detail(f"write failed: {k32.GetLastError()}")
            raise RosemaryError("Could not send the script. Attach again and retry.")

    def _read_exact(self, n: int, timeout: float | None = None) -> bytes:
        deadline = time.time() + (timeout if timeout is not None else self.timeout)
        buf = b""
        while len(buf) < n:
            avail = wintypes.DWORD()
            k32.PeekNamedPipe(self._handle, None, 0, None, ctypes.byref(avail), None)
            if avail.value:
                chunk = ctypes.create_string_buffer(min(avail.value, n - len(buf)))
                got = wintypes.DWORD()
                if not k32.ReadFile(self._handle, chunk, len(chunk), ctypes.byref(got), None):
                    _detail(f"read failed: {k32.GetLastError()}")
                    raise RosemaryError("The Roblox client stopped answering. Attach again.")
                if not got.value:
                    raise RosemaryError("The Roblox client stopped answering. Attach again.")
                buf += chunk.raw[:got.value]
                continue
            if time.time() > deadline:
                raise RosemaryError("The Roblox client did not answer. Attach again and retry.")
            time.sleep(0.01)
        return buf

    def send(self, payload: bytes, wait: float = 4.0) -> bytes:
        if not self._handle:
            raise RosemaryError("The Roblox client is not connected. Attach again.")
        if not 0 < len(payload) < MAX_PAYLOAD:
            _detail(f"payload rejected: {len(payload)} bytes")
            raise RosemaryError("This script is too large to send.")
        frame = MAGIC + len(payload).to_bytes(4, "little") + payload
        self._write_all(frame)
        return self._read_exact(2, timeout=wait)

    def execute(self, script: str) -> tuple[bool, str]:
        payload = script.encode("utf-8", "replace")
        try:
            answer = self.send(payload)
        except RosemaryError as exc:
            return False, str(exc)
        if answer == b"OK":
            return True, f"sent {len(payload)} bytes"
        _detail(f"unexpected answer: {answer!r}")
        return False, "The Roblox client did not accept the script. Attach again."


class RosemarySession:

    def __init__(self, internals=None, bridge_url=None, guid=None, log=None, pid=None):
        self.internals = internals
        self.log = log or (lambda *_a, **_k: None)
        self.pid = pid
        self.client: RosemaryClient | None = None
        self.clients: list[dict] = []
        self.ready = False
        self.strategy: str | None = None
        self.error: str | None = None
        self.bridge = _FakeBridge(pid)

    def boot(self) -> "RosemarySession":
        pid = self.pid
        if pid is None:
            live = [p for p in roblox_pids() if pipe_exists(p)]
            if not live:
                running = roblox_pids()
                if not running:
                    raise RosemaryError("No Roblox client is running. Open the game, then attach.")
                outcome = None
                self.log("Roblox client found, connecting", "dim")
                try:
                    from . import official

                    outcome = official.attach(running[-1])
                except Exception as exc:
                    _detail(f"front-end attach failed: {exc}")
                if not outcome:
                    from . import inject

                    try:
                        outcome = inject.attach(None)
                    except inject.InjectError as exc:
                        _detail(f"auto attach failed: {exc}")
                        raise RosemaryError(str(exc)) from None
                pid = int(outcome["pid"])
                self.strategy = str(outcome["strategy"])
            else:
                pid = live[0]
                self.strategy = "already attached"
        self.pid = pid
        self.client = RosemaryClient(pid).connect()
        self.bridge = _FakeBridge(pid)
        self.log(f"connected to the Roblox client · pid {pid}", "ok")
        self.ready = True
        self.refresh()
        return self

    def refresh(self) -> list[dict]:
        pids = roblox_pids()
        if self.client and self.client.pid not in pids:
            self.client.close()
            self.ready = False
        self.clients = [
            {
                "client_id": p,
                "pid": p,
                "state": "in_game",
                "name": "Roblox",
                "attached": (self.client is not None and self.client.pid == p
                             and self.client.connected) or pipe_exists(p),
            }
            for p in pids
        ]
        if self.client and not self.client.connected:
            self.ready = False
        return self.clients

    def pick_client(self, want=None):
        clients = self.clients or self.refresh()
        if want is not None:
            for c in clients:
                if str(c.get("client_id")) == str(want):
                    return c
            return None
        for c in clients:
            if c.get("attached"):
                return c
        return clients[0] if clients else None

    def execute(self, script: str, client_id=None):
        target = self.pick_client(client_id)
        if not target:
            return False, "no attached Roblox client"
        pid = target.get("client_id")
        if not self.client or self.client.pid != pid or not self.client.connected:
            try:
                self.client = RosemaryClient(int(pid)).connect()
            except RosemaryError:
                from . import inject

                try:
                    inject.attach(int(pid))
                except inject.InjectError as exc:
                    return False, str(exc)
                try:
                    self.client = RosemaryClient(int(pid)).connect()
                except RosemaryError as exc:
                    return False, str(exc)
        ok, msg = self.client.execute(script)
        if ok:
            self.log(f"sent to the Roblox client · {msg}", "ok")
        return ok, msg

    def close(self) -> None:
        if self.client:
            self.client.close()
        self.ready = False


class _FakeBridge:

    def __init__(self, pid):
        self.base = f"client {pid}" if pid else "not connected"
        self.auth = None

    def __repr__(self):
        return self.base
