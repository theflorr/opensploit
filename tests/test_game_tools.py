from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import game_tools

TEMP = Path(tempfile.mkdtemp(prefix="osp-tools-"))
game_tools.workspace_dirs = lambda: [TEMP]


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


class FakeSession:

    ready = True

    def __init__(self) -> None:
        self.script = ""

    def execute(self, script: str):
        self.script = script
        found = re.search(r'__osp_token = "([0-9a-f]+)"', script)
        token = found.group(1) if found else "missing"
        (TEMP / game_tools._result_name(token)).write_text(json.dumps(
            {"token": token, "ok": True, "data": {"value": 42}}), encoding="utf-8")
        return True, f"sent {len(script)} bytes"


def main() -> int:
    failures = 0

    failures += check("long bracket picks a safe delimiter",
                      game_tools._lua_long_string("a]]b").startswith("[=["),
                      game_tools._lua_long_string("a]]b")[:12])
    failures += check("long bracket keeps the code",
                      "print(1)" in game_tools._lua_long_string("print(1)"))
    failures += check("markdown fence stripped",
                      game_tools.clean_code("```lua\nprint(1)\n```") == "print(1)")
    failures += check("plain code untouched",
                      game_tools.clean_code("print(1)") == "print(1)")
    failures += check("script alias accepted",
                      game_tools.build_run_lua({"script": "print(1)"}) == "print(1)")
    failures += check("command alias accepted",
                      game_tools.build_run_lua({"command": "print(2)"}) == "print(2)")
    quoted = game_tools.build_run_lua({"command": '"print(3)\\nprint(4)"'})
    failures += check("quoted gateway code is decoded",
                      quoted == "print(3)\nprint(4)", repr(quoted))
    backtick = game_tools.build_run_lua({"command": "`local x = 1 return x`"})
    failures += check("inline backticks stripped",
                      backtick == "local x = 1 return x", repr(backtick))
    fenced = game_tools.build_run_lua({"code": "```lua\nprint(5)\n```"})
    failures += check("fenced code still stripped", fenced == "print(5)", repr(fenced))
    escaped = game_tools.build_run_lua({"command": "local x=1\\nprint(x)"})
    failures += check("escaped newlines decoded",
                      escaped == "local x=1\nprint(x)", repr(escaped))
    repaired = game_tools.repair_lua('local s = "a\nb" print(s)')
    failures += check("raw newline inside a string repaired",
                      repaired == 'local s = "a\\nb" print(s)', repr(repaired))
    failures += check("execute tool is registered for every agent",
                      all("execute" in game_tools.catalogue(mode)
                          for mode in ("scripter", "exploit")))
    failures += check("read tool is registered for every agent",
                      all("read" in game_tools.catalogue(mode)
                          for mode in ("scripter", "exploit")))
    wrapped = game_tools.decode_gateway_calls(
        "const r = await tools.run_lua({code: \"print('hi')\"}); return r")
    failures += check("gateway JS wrapper decoded",
                      wrapped == [{"tool": "run_lua",
                                   "args": {"code": "print('hi')"}}], str(wrapped))
    bracket = game_tools.decode_gateway_calls(
        "const a = await tools[\"get_properties\"]({path: 'X', properties: ['A', 'B']})\n"
        "const b = await tools.set_property({path: 'X', property: 'A', value: 2})\n"
        "return b")
    failures += check("bracket tool name and multiple calls decoded",
                      bracket is not None and len(bracket) == 2
                      and bracket[0]["tool"] == "get_properties"
                      and bracket[0]["args"]["properties"] == ["A", "B"]
                      and bracket[1]["args"]["value"] == 2, str(bracket))
    failures += check("raw Luau is not mistaken for a wrapper",
                      game_tools.decode_gateway_calls(
                          "local tools = game:GetService('Players') return tools") is None)
    failures += check("template literal argument decoded",
                      game_tools.decode_gateway_calls(
                          "return await tools.run_lua({code: `print('x')`})")
                      == [{"tool": "run_lua", "args": {"code": "print('x')"}}])
    remote = game_tools.build_remote_info({"path": "ReplicatedStorage.X"})
    failures += check("remote_info handles RemoteFunction",
                      "set-only" in remote and "OnClientEvent" in remote
                      and "OnClientInvoke" not in remote,
                      remote[:120])

    (TEMP / game_tools._result_name("stale")).write_text(json.dumps(
        {"token": "stale", "ok": True, "data": {"wrong": True}}), encoding="utf-8")
    stale = game_tools._read_result("fresh")
    failures += check("other call's result is ignored", stale is None, str(stale))
    failures += check("other call's file is left alone",
                      (TEMP / game_tools._result_name("stale")).exists())
    failures += check("result file is named per call",
                      game_tools._result_name("abc123") == "osp_result_abc123.json",
                      game_tools._result_name("abc123"))
    game_tools._clear_results()
    failures += check("cleanup removes old result files",
                      not (TEMP / game_tools._result_name("stale")).exists())

    session = FakeSession()
    result = game_tools.run(session, "return 42")
    failures += check("result is returned", result.get("ok") is True
                      and (result.get("data") or {}).get("value") == 42,
                      str(result)[:120])
    failures += check("script compiles through loadstring",
                      "loadstring or load" in session.script
                      and "local __osp_src" in session.script)
    failures += check("clipboard is only a writefile fallback",
                      "if not wrote or result == false then" in session.script
                      and "setclipboard(payload)" in session.script)
    failures += check("payload is cached for a late clipboard fallback",
                      "__osp_last" in session.script
                      and "__osp_last" in game_tools.CLIPBOARD_FALLBACK)
    failures += check("compile errors are reported",
                      "compile error:" in session.script)
    failures += check("result carries the token",
                      bool(re.search(r'"token":\s*"[0-9a-f]+"', json.dumps(result))))

    class DyingSession(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.ready = True
            self.refreshes = 0

        def execute(self, script: str):
            self.script = script
            self.ready = False
            return True, "sent"

        def refresh(self):
            self.refreshes += 1
            return []

    dying = DyingSession()
    started = time.time()
    detached = game_tools.run(dying, "return 1", timeout=12.0)
    elapsed = time.time() - started
    failures += check("detached client fails fast",
                      detached.get("ok") is False and elapsed < 6,
                      f"{elapsed:.1f}s")
    failures += check("detach error tells the user what to do",
                      "detached" in str(detached.get("error")), str(detached)[:90])

    payload = json.dumps({"token": "abc123", "ok": True, "data": 1})
    game_tools._clipboard_get = lambda: payload
    failures += check("clipboard token accepted",
                      (game_tools._read_clipboard_result("before", "abc123") or {})
                      .get("data") == 1)
    failures += check("clipboard token rejected",
                      game_tools._read_clipboard_result("before", "other") is None)
    game_tools._clipboard_get = lambda: ""

    ran: list[str] = []
    real_run = game_tools.run
    game_tools.run = lambda session, code, timeout=game_tools.POLL_SECONDS: (
        ran.append(code) or {"ok": True, "data": "ran"})
    dispatched = game_tools.call(None, "execute", {
        "code": "const r = await tools.run_lua({code: \"print('hi')\"}); return r"},
        "scripter")
    game_tools.run = real_run
    failures += check("execute dispatches a gateway wrapper to the inner tool",
                      dispatched.get("ok") is True and ran == ["print('hi')"],
                      f"{dispatched} {ran}")

    print()
    print("all checks passed" if failures == 0 else f"{failures} failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
