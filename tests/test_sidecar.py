from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


class Sidecar:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "opensploit", "--sidecar", "--mock", "--no-update"],
            cwd=str(ROOT), env=ENV, text=True, bufsize=1,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.events: list[dict] = []
        self.replies: dict[int, dict] = {}
        self.next_id = 1
        self.frame = threading.Condition()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            with self.frame:
                if "event" in message:
                    self.events.append(message)
                elif "id" in message:
                    self.replies[message["id"]] = message
                self.frame.notify_all()

    def call(self, method: str, timeout: float = 15.0, **params):
        rid = self.next_id
        self.next_id += 1
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({"id": rid, "method": method,
                                          "params": params}) + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + timeout
        with self.frame:
            while rid not in self.replies:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise TimeoutError(f"{method} did not answer in {timeout}s")
                self.frame.wait(remaining)
            return self.replies[rid]

    def close(self) -> None:
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(json.dumps({"event": "bye"}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def main() -> int:
    client = Sidecar()
    failures: list[str] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        if condition:
            print(f"[+] {name}")
        else:
            print(f"[x] {name} {detail}")
            failures.append(name)

    try:
        hello = client.call("hello")
        check("hello replies", hello.get("ok") is True, str(hello))
        result = hello.get("result", {})
        check("hello reports the mock transport", result.get("engine") == "mock")
        check("hello reports data dir", bool(result.get("data_dir")))
        check("hello reports version", bool(result.get("version")))

        attach = client.call("attach")
        clients = attach.get("result", {}).get("clients", [])
        check("attach lists one mock client", len(clients) == 1, str(clients))
        check("mock client is attached", bool(clients and clients[0].get("attached")))

        run = client.call("execute", script="print('sidecar test')")
        body = run.get("result", {})
        check("execute accepted", body.get("ok") is True, str(body))
        check("execute reached the bridge", "executed" in str(body.get("message")))

        empty = client.call("execute", script="   ")
        check("empty script rejected",
              empty.get("result", {}).get("ok") is False)

        written = client.call("scripts.write", name="sidecar_test",
                              content="print('written')\n")
        written_name = written.get("result", {}).get("name")
        check("script written with .lua suffix", written_name == "sidecar_test.lua",
              str(written_name))

        listed = client.call("scripts.list").get("result", {}).get("scripts", [])
        check("script appears in list",
              any(item.get("name") == "sidecar_test.lua" for item in listed))

        read = client.call("scripts.read", name="sidecar_test.lua")
        check("script reads back",
              read.get("result", {}).get("content") == "print('written')\n")

        deleted = client.call("scripts.delete", name="sidecar_test.lua")
        check("script deleted", deleted.get("ok") is True)

        settings = client.call("settings.set", key="auto_attach", value=True)
        check("settings round trip", settings.get("result", {}).get("auto_attach") is True)

        diag = client.call("diagnostics")
        check("diagnostics return lines",
              isinstance(diag.get("result", {}).get("lines"), list))

        check("log events streamed", any(e["event"] == "log" for e in client.events))
        check("execute log present", any(
            e["event"] == "log" and e["payload"].get("kind") == "exec"
            for e in client.events))
    finally:
        client.close()

    print()
    if failures:
        print(f"FAILED: {', '.join(failures)}")
        return 1
    print("all sidecar checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
