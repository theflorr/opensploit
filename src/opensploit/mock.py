from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLIENT = {
    "client_id": "mock-1",
    "state": "in_game",
    "userId": 1,
    "pid": 4242,
    "name": "MockPlayer",
    "place": "Baseplate",
}


class MockState:
    def __init__(self):
        self.scripts: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.lock = threading.Lock()


class _Handler(BaseHTTPRequestHandler):
    state: MockState
    server_version = "crow-mock/1"

    def log_message(self, *_args):
        pass

    def _authed(self) -> bool:
        if self.headers.get("Guid"):
            return True
        header = self.headers.get("Authorization", "")
        return header.startswith("Bearer ") and len(header) > 10

    def _json(self, code: int, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return {}

    def _gate(self) -> bool:
        with self.state.lock:
            self.state.calls.append((self.command, self.path))
        if not self._authed():
            self._json(401, {"error": "unauthorized"})
            return False
        return True

    def do_GET(self):
        if not self._gate():
            return
        if self.path.startswith("/state"):
            return self._json(200, {"state": "ready", "version": "mock"})
        if self.path.startswith("/client_manager"):
            return self._json(200, {"clients": [dict(CLIENT)]})
        if self.path.startswith("/request"):
            return self._json(200, {"status": "ok", "result": "mock-request"})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._gate():
            return
        body = self._read()
        if self.path.startswith("/state"):
            return self._json(200, {"state": "ready", "version": "mock"})
        if self.path.startswith("/client_manager"):
            return self._json(200, {"clients": [dict(CLIENT)]})
        if self.path.startswith("/execute_script"):
            script = body.get("script", "")
            with self.state.lock:
                self.state.scripts.append({"client_id": body.get("client_id"),
                                           "script": script})
            print(f"[mock] execute {len(script)}b on {body.get('client_id')}")
            return self._json(200, {"status": "ok", "result": "executed"})
        if self.path.startswith("/request"):
            return self._json(200, {"status": "ok", "result": body})
        return self._json(404, {"error": "not found"})


class MockBridge:
    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.state = MockState()
        handler = type("Handler", (_Handler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.port = self.httpd.server_address[1]
        self.host = host
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> str:
        self._thread = threading.Thread(target=self.httpd.serve_forever,
                                        kwargs={"poll_interval": 0.1},
                                        daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    @property
    def last_script(self) -> str | None:
        with self.state.lock:
            return self.state.scripts[-1]["script"] if self.state.scripts else None
