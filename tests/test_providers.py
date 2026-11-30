from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import model_meta, providers

SEEN: dict = {}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        SEEN["body"] = self.rfile.read(length).decode("utf-8")
        SEEN["content_type"] = self.headers.get("Content-Type")
        SEEN["user_agent"] = self.headers.get("User-Agent")
        SEEN["accept"] = self.headers.get("Accept")
        payload = {"choices": [{"delta": {"content": "ok"}}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *_args) -> None:
        pass


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


def main() -> int:
    failures = 0

    temp = Path(tempfile.mkdtemp(prefix="osp-meta-"))
    model_meta._meta_path = lambda: temp / "meta.json"
    model_meta._catalog_path = lambda: temp / "catalog.json"
    (temp / "catalog.json").write_text(json.dumps({
        "fetched": time.time(),
        "models": {
            "deepseek/deepseek-v4.1-flash": {"context": 1048576, "output": 384000},
            "deepseek/deepseek-v4.1-flash:batch": {"context": 1048576,
                                                   "output": 384000},
        },
    }), encoding="utf-8")
    hit = model_meta.lookup("deepseek-v4.1-flash")
    failures += check("catalog matches a vendor-prefixed model",
                      bool(hit) and hit["context"] == 1048576, str(hit))
    failures += check("normalize strips vendor and suffix",
                      model_meta.normalize("openai/gpt-4.1:free") == "gpt-4.1",
                      model_meta.normalize("openai/gpt-4.1:free"))
    ctx, out = model_meta.reported_context({
        "context_length": 131072,
        "top_provider": {"max_completion_tokens": 8192}})
    failures += check("provider object parsed",
                      (ctx, out) == (131072, 8192), f"{ctx}, {out}")
    gem, _ = model_meta.reported_context({"inputTokenLimit": 1048576})
    failures += check("gemini limit parsed", gem == 1048576, str(gem))
    model_meta.remember("probe", "m", 999, 111, source="provider")
    cached = model_meta.cached("probe", "m") or {}
    failures += check("per-provider cache round trip",
                      cached.get("context") == 999 and cached.get("source") == "provider",
                      str(cached))
    failures += check("deepseek v4 table fallback is 1M",
                      providers.model_context("deepseek-v4.1-flash") == 1_048_576,
                      str(providers.model_context("deepseek-v4.1-flash")))

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1"
    try:
        chunks: list[tuple[str, str]] = []
        text = providers._stream_openai(
            {"id": "probe", "kind": "openai"}, "k", base, "m",
            [{"role": "user", "content": "hi"}],
            lambda chunk, kind="content": chunks.append((kind, chunk)))
        failures += check("stream text parsed", text == "ok", text)
        failures += check("content deltas emitted",
                          chunks == [("content", "ok")], str(chunks))
        failures += check("stream POST sends json content-type",
                          SEEN.get("content_type") == "application/json",
                          str(SEEN.get("content_type")))
        failures += check("stream POST sends a user agent",
                          bool(SEEN.get("user_agent")), str(SEEN.get("user_agent")))
        failures += check("stream POST asks for SSE",
                          SEEN.get("accept") == "text/event-stream",
                          str(SEEN.get("accept")))
        failures += check("stream body carries the model",
                          SEEN.get("body", "").find('"model": "m"') >= 0
                          or SEEN.get("body", "").find('"model":"m"') >= 0,
                          SEEN.get("body", "")[:80])
        failures += check("stream body sets an output cap",
                          '"max_tokens": 8192' in SEEN.get("body", ""),
                          SEEN.get("body", "")[:120])
        failures += check("reasoning models get a larger cap",
                          providers._output_cap("deepseek-v4.1-flash") == 16384,
                          str(providers._output_cap("deepseek-v4.1-flash")))
    finally:
        server.shutdown()
        server.server_close()
    print()
    print("all checks passed" if failures == 0 else f"{failures} failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
