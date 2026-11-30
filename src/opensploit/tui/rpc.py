from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path


def find_root() -> Path:
    override = os.environ.get("OPENSPLOIT_ROOT")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    for parent in list(here.parents)[:8]:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd()


class Sidecar:
    def __init__(self, root: Path | None = None, debug: bool = False):
        self.root = root or find_root()
        self.debug = debug
        self.events: queue.Queue = queue.Queue()
        self._child: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._pending: dict[int, dict] = {}
        self._next_id = 1
        self._closed = False
        self._threads: list[threading.Thread] = []

    def _command(self) -> list[str]:
        return [sys.executable, "-m", "opensploit", "--sidecar"]

    def start(self) -> None:
        if self.running:
            return
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.root / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("PYTHONUTF8", "1")
        flags = 0x08000000 if os.name == "nt" else 0
        self._closed = False
        self._child = subprocess.Popen(
            self._command(), cwd=str(self.root), env=env, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1,
            creationflags=flags)
        for target, name in ((self._read_stdout, "stdout"), (self._read_stderr, "stderr")):
            thread = threading.Thread(target=target, name=f"sidecar-{name}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        if self._closed:
            return
        self._closed = True
        child = self._child
        if not child:
            return
        try:
            child.stdin.write(json.dumps({"event": "bye"}) + "\n")
            child.stdin.flush()
        except Exception:
            pass
        try:
            child.wait(timeout=1.5)
        except Exception:
            try:
                child.kill()
            except Exception:
                pass
        self._fail_pending("the engine stopped")

    def restart(self) -> None:
        self.stop()
        self._closed = False
        self.start()

    @property
    def running(self) -> bool:
        return bool(self._child and self._child.poll() is None)

    def _fail_pending(self, message: str) -> None:
        with self._lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for waiter in pending:
            waiter["ok"] = False
            waiter["error"] = message
            waiter["done"].set()

    def _read_stdout(self) -> None:
        assert self._child and self._child.stdout
        for line in self._child.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "event" in message:
                self.events.put(("event", message.get("event"),
                                 message.get("payload") or {}))
                continue
            request_id = message.get("id")
            with self._lock:
                waiter = self._pending.pop(request_id, None)
            if waiter is None:
                continue
            waiter["ok"] = bool(message.get("ok"))
            waiter["result"] = message.get("result")
            waiter["error"] = message.get("error")
            waiter["done"].set()
        self._fail_pending("the engine process exited")
        self.events.put(("event", "sidecar.exit", {}))

    def _read_stderr(self) -> None:
        assert self._child and self._child.stderr
        for line in self._child.stderr:
            text = line.rstrip()
            if text:
                self.events.put(("event", "stderr", {"text": text}))

    def call(self, method: str, params: dict | None = None, timeout: float = 900.0):
        if self._closed or not self._child or self._child.poll() is not None:
            raise RuntimeError("the engine process is not running")
        with self._lock:
            request_id = self._next_id
            self._next_id += 1
            waiter = {"done": threading.Event(), "ok": False, "result": None,
                      "error": None}
            self._pending[request_id] = waiter
            frame = json.dumps({"id": request_id, "method": method,
                                "params": params or {}}) + "\n"
            try:
                self._child.stdin.write(frame)
                self._child.stdin.flush()
            except Exception as exc:
                self._pending.pop(request_id, None)
                raise RuntimeError(str(exc)) from exc
        if not waiter["done"].wait(timeout):
            with self._lock:
                self._pending.pop(request_id, None)
            raise RuntimeError("the engine did not answer in time")
        if not waiter["ok"]:
            raise RuntimeError(waiter["error"] or "request failed")
        return waiter["result"]

    def notify(self, event: str, payload: dict) -> None:
        self.events.put(("event", event, payload))
