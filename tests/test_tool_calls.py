from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import providers

STREAM_CHUNKS = [
    {"choices": [{"delta": {"reasoning_content": "check the game"},
                  "finish_reason": None}]},
    {"choices": [{"delta": {"tool_calls": [
        {"index": 0, "id": "call_1", "type": "function",
         "function": {"name": "game_info", "arguments": ""}}]},
                  "finish_reason": None}]},
    {"choices": [{"delta": {"tool_calls": [
        {"index": 0, "function": {"arguments": '{"limit":'}}]},
                  "finish_reason": None}]},
    {"choices": [{"delta": {"tool_calls": [
        {"index": 0, "function": {"arguments": "3}"}}]},
                  "finish_reason": None}]},
    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if any("cancel" in str(m.get("content") or "")
                   for m in body.get("messages") or []):
                chunk = {"choices": [{"delta": {"content": "x" * 80},
                                      "finish_reason": None}]}
                for _ in range(40):
                    try:
                        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                        self.wfile.flush()
                    except OSError:
                        return  # the client cancelled and closed the stream
                return
            for chunk in STREAM_CHUNKS:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        payload = {"choices": [{"message": {
            "role": "assistant", "content": "",
            "tool_calls": [{"index": 0, "id": "call_2", "type": "function",
                            "function": {"name": "workbench_write",
                                         "arguments": '{"code":"print(1)"}'}}]},
            "finish_reason": "tool_calls"}]}
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args) -> None:
        pass


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


def main() -> int:
    failures = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/v1"
    meta = {"id": "probe", "kind": "openai"}
    try:
        deltas: list[tuple[str, str]] = []
        text = providers._stream_openai(
            meta, "k", base, "probe-model", [{"role": "user", "content": "go"}],
            lambda chunk, kind="content": deltas.append((kind, chunk)))
        parsed = json.loads(text)
        failures += check("native tool call becomes protocol json",
                          parsed.get("action") == "tool"
                          and parsed.get("tool") == "game_info",
                          text[:160])
        failures += check("streamed arguments assembled",
                          parsed.get("args") == {"limit": 3}, str(parsed.get("args")))
        failures += check("reasoning still streamed",
                          any(kind == "thinking" for kind, _ in deltas), str(deltas[:2]))

        reply = providers._chat_openai(
            meta, "k", base, "probe-model", [{"role": "user", "content": "go"}])
        parsed = json.loads(reply)
        failures += check("non-stream tool call becomes protocol json",
                          parsed.get("action") == "tool"
                          and parsed.get("tool") == "workbench_write"
                          and parsed.get("args", {}).get("code") == "print(1)",
                          reply[:160])

        cancel = threading.Event()
        seen: list[str] = []

        def stop_mid_stream(chunk, kind="content"):
            seen.append(chunk)
            cancel.set()

        partial = providers._stream_openai(
            meta, "k", base, "probe-model", [{"role": "user", "content": "cancel"}],
            stop_mid_stream, should_stop=lambda: cancel.is_set())
        failures += check("stream breaks as soon as cancel is set",
                          len(seen) <= 2, f"{len(seen)} chunks")
        failures += check("cancelled stream keeps partial text",
                          partial == "x" * 80, repr(partial[:40]))
    finally:
        server.shutdown()
        server.server_close()

    print()
    print("all checks passed" if failures == 0 else f"{failures} failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
