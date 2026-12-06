from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opensploit.core import agent, game_tools, providers


class FakeSession:
    ready = True
    pid = 4242


def fake_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
    last = messages[-1]["content"] if messages else ""
    reply = _fake_reply(last)
    if on_delta is not None:
        text = str(reply.get("text") or "")
        for index in range(0, len(text), 17):
            on_delta(text[index:index + 17], "content")
        on_delta("considering the place id", "thinking")
    return reply


def _fake_reply(last):
    if "OBSERVATION" in last:
        return {"provider": "fake", "text": json.dumps({
            "action": "final",
            "text": "## Findings\n1. place 123 (verified)\n\n```lua\nprint('ok')\n```",
        })}
    return {"provider": "fake", "text": json.dumps({
        "action": "tool", "tool": "game_info", "args": {},
        "thought": "look at the place first",
    })}


real_call = game_tools.call
calls: list[str] = []


def fake_tool_call(session, name, args, mode, context=None):
    calls.append(name)
    return {"ok": True, "data": {"placeId": 123, "playerCount": 3,
                                 "localPlayer": "Tester"}}


def check(label: str, ok: bool, detail: str = "") -> int:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    return 0 if ok else 1


def main() -> int:
    failures = 0
    providers.chat = fake_chat
    game_tools.call = fake_tool_call

    events: list[tuple[str, dict]] = []
    result = agent.run(FakeSession(), "scripter", "make me a balance HUD",
                       emit=lambda kind, payload: events.append((kind, payload)))

    failures += check("agent label", result["agent"] == "Scripter", result["agent"])
    failures += check("tool was used", calls == ["game_info"], str(calls))
    failures += check("final text returned", "Findings" in result["text"])
    failures += check("one step recorded", len(result["steps"]) == 1,
                      str(result["steps"]))
    failures += check("thinking is captured with the answer",
                      "considering the place id" in str(result.get("thinking") or ""),
                      str(result.get("thinking"))[:60])
    ok_events = [p for k, p in events if p.get("state") == "ok"]
    failures += check("tool event emitted", len(ok_events) == 1,
                      json.dumps(ok_events)[:160])

    delta_events = [p for k, p in events if "kind" in p]
    answers = [p for p in delta_events if p.get("kind") == "content"]
    thoughts = [p for p in delta_events if p.get("kind") == "thinking"]
    failures += check("streamed content deltas", len(answers) > 3, f"{len(answers)} chunks")
    failures += check("streamed thinking deltas", len(thoughts) >= 1, f"{len(thoughts)} chunks")
    joined = "".join(str(p.get("text") or "") for p in answers)
    failures += check("stream equals final", "Findings" in joined, joined[:48])

    long_text = "\n".join(f"line {index} of the dump" for index in range(4000))
    cut = agent._truncate({"ok": True, "data": long_text}, limit=4000)
    try:
        decoded = json.loads(cut)
        parsed_ok = decoded.get("data_truncated", 0) > 0
    except Exception:
        decoded, parsed_ok = {}, False
    failures += check("long observation stays valid JSON", parsed_ok,
                      str(decoded)[:80])
    failures += check("truncation is labelled, not mangled",
                      "data_truncated" in cut and "chars cut" not in cut,
                      str(len(cut)))

    providers.chat = lambda *a, **k: {"provider": "x", "text": "just prose, no json"}
    result = agent.run(FakeSession(), "exploit", "anything",
                       emit=lambda *a, **k: None)
    failures += check("bad protocol tolerated", "just prose" in result["text"],
                      result["text"][:60])

    captured: dict = {}

    def capture_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        captured["messages"] = [dict(message) for message in messages]
        return {"provider": "fake", "text": json.dumps(
            {"action": "final", "text": "ok"})}

    providers.chat = capture_chat
    result = agent.run(FakeSession(), "scripter", "and make it faster", history=[
        {"role": "user", "text": "build a fly script"},
        {"role": "agent", "text": "here is the script"},
        {"role": "tool", "text": "ignored observation"},
    ], context_tokens=128_000)
    msgs = captured.get("messages") or []
    roles = [message["role"] for message in msgs]
    failures += check("memory replays user/assistant turns",
                      roles[:4] == ["system", "user", "assistant", "user"], str(roles))
    failures += check("memory keeps the earlier answer",
                      len(msgs) > 2 and "here is the script" in msgs[2]["content"])
    failures += check("tool rows are not replayed",
                      all("ignored observation" not in message["content"]
                          for message in msgs))
    failures += check("new prompt stays last",
                      bool(msgs) and msgs[-1]["content"] == "and make it faster")
    failures += check("run reports memory and context",
                      result.get("memory") == 2 and result.get("context") == 128_000,
                      str({k: result.get(k) for k in ("memory", "context")}))

    captured.clear()
    agent.run(FakeSession(), "scripter", "run it", workbench="print('hi')",
              history=[], context_tokens=128_000)
    msgs = captured.get("messages") or []
    last = msgs[-1]["content"] if msgs else ""
    failures += check("workbench buffer is attached to the prompt",
                      "<workbench" in last and "print('hi')" in last, last[-80:])
    failures += check("system prompt mandates execution",
                      bool(msgs) and "Execution:" in msgs[0]["content"]
                      and "workbench_edit" in msgs[0]["content"])
    failures += check("run_lua summary surfaces the value",
                      agent._summarize("run_lua", {"executor": "Rosemary"},
                                       True, "") == "executed · executor=Rosemary",
                      agent._summarize("run_lua", {"executor": "Rosemary"}, True, ""))
    failures += check("run_lua summary handles no return",
                      agent._summarize("run_lua", None, True, "")
                      == "executed · no return value")
    failures += check("workbench summary",
                      agent._summarize("workbench_write",
                                       {"lines": 2, "chars": 20}, True, "")
                      == "workbench updated · 2 lines, 20 chars")
    failures += check("workbench tools are in the catalogue",
                      "workbench_write" in game_tools.catalogue("scripter")
                      and "workbench_run" in game_tools.catalogue("scripter"))

    bench_events: list = []
    stage = {"n": 0}
    seen_run: dict = {}
    real_run = game_tools.run

    def fake_run(session, code, timeout=6.0):
        seen_run["code"] = code
        return {"ok": True, "data": {"bench": True}}

    def bench_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        stage["n"] += 1
        if stage["n"] == 1:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_write",
                                        "args": {"code": "print('bench')"}})}
        if stage["n"] == 2:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_edit",
                                        "args": {"old_string": "print('bench')",
                                                 "new_string": "print('edited')"}})}
        if stage["n"] == 3:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_run",
                                        "args": {}})}
        return {"text": json.dumps({"action": "final", "text": "written"})}

    game_tools.run = fake_run
    providers.chat = bench_chat
    bench_result = agent.run(FakeSession(), "scripter", "make a script",
                             emit=lambda kind, payload: bench_events.append((kind, payload)))
    game_tools.run = real_run
    writes = [payload for kind, payload in bench_events if kind == "workbench"]
    failures += check("workbench_write reaches the editor",
                      bool(writes) and writes[0].get("code") == "print('bench')",
                      str(writes[:1])[:100])
    failures += check("workbench_edit updates only the snippet",
                      len(writes) > 1 and writes[1].get("origin") == "edit"
                      and writes[1].get("code") == "print('edited')",
                      str(writes[1:2])[:100])
    failures += check("workbench_run executes the edited buffer",
                      seen_run.get("code") == "print('edited')", str(seen_run)[:80])
    failures += check("run reports the workbench was touched",
                      bench_result.get("workbench_written") is True
                      and bench_result.get("workbench_edits") == 1,
                      str({k: bench_result.get(k) for k in
                           ("workbench_written", "workbench_edits")}))

    edit_events: list = []
    stage["n"] = 0

    def edit_error_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        stage["n"] += 1
        if stage["n"] == 1:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_edit",
                                        "args": {"old_string": "nope",
                                                 "new_string": "x"}})}
        return {"text": json.dumps({"action": "final", "text": "could not edit"})}

    providers.chat = edit_error_chat
    agent.run(FakeSession(), "scripter", "tweak it", workbench="print('x')",
              emit=lambda kind, payload: edit_events.append((kind, payload)))
    errs = [payload for kind, payload in edit_events
            if kind == "tool" and payload.get("state") == "err"]
    failures += check("missing edit snippet reports an error",
                      bool(errs) and "not found" in str(errs[0].get("detail")),
                      str(errs[:1])[:100])

    auto_events: list = []
    code = "print('auto')" + "\n-- pad\n" * 40
    providers.chat = lambda *a, **k: {"text": json.dumps(
        {"action": "final", "text": f"Here:\n```lua\n{code}\n```"})}
    agent.run(FakeSession(), "scripter", "make it",
              emit=lambda kind, payload: auto_events.append((kind, payload)))
    auto = [payload for kind, payload in auto_events if kind == "workbench"]
    failures += check("chat-only script is mirrored to the workbench",
                      bool(auto) and "print('auto')" in auto[0].get("code", ""),
                      str(auto[:1])[:80])

    thread = [{"role": "user", "text": "u1"}, {"role": "agent", "text": "a1"},
              {"role": "tool", "text": "t"}, {"role": "user", "text": "u2"}]
    sliced = agent.memory_slice(thread, tokens=100_000)
    failures += check("memory slice keeps order and drops tools",
                      [item["text"] for item in sliced] == ["u1", "a1", "u2"],
                      str(sliced))
    failures += check("memory slice is bounded by tokens",
                      len(agent.memory_slice([{"role": "user", "text": "x" * 100}],
                                             tokens=5)) == 0)

    long_convo = "x" * 30_000
    meta = {"argv": ["run", "--model", "{model}", "{prompt}"],
            "model_flag": "--model", "prompt_file_flag": "--file"}
    short_argv, short_tmp = providers._cli_argv(meta, "m", "hello")
    failures += check("short CLI prompt stays inline",
                      short_tmp is None and "hello" in short_argv,
                      str(short_argv))
    file_argv, file_tmp = providers._cli_argv(meta, "m", long_convo)
    failures += check("long CLI prompt moves to a file",
                      bool(file_tmp) and "--file" in file_argv
                      and len(file_argv[-1]) < 300, str(file_argv)[:120])
    if file_tmp:
        from pathlib import Path

        Path(file_tmp).unlink(missing_ok=True)
    plain_argv, plain_tmp = providers._cli_argv({"argv": ["-p", "{prompt}"]},
                                                "", long_convo)
    failures += check("CLI without attachments clips the prompt",
                      plain_tmp is None and len(plain_argv[-1]) <= providers.CLI_ARG_LIMIT,
                      str(len(plain_argv[-1]) if plain_argv else 0))

    failures += check("gpt-4.1 window is 1M",
                      providers.model_context("gpt-4.1-mini") == 1_000_000)
    failures += check("claude window is 200k",
                      providers.model_context("claude-sonnet-4") == 200_000)
    failures += check("unknown model falls back to 128k",
                      providers.model_context("mystery-model") == 128_000)
    failures += check("deepseek v4 family is 1M",
                      providers.model_context("deepseek-v4.1-flash") == 1_048_576,
                      str(providers.model_context("deepseek-v4.1-flash")))
    small = agent.token_budget(8_192, "system", "prompt")[1]
    large = agent.token_budget(1_000_000, "system", "prompt")[1]
    failures += check("memory budget scales with the model", large > small * 50,
                      f"{small} -> {large}")

    scripter_tools = game_tools.catalogue("scripter")
    exploit_tools = game_tools.catalogue("exploit")
    for name in ("gui_tree", "gui_properties", "fire_remote", "remote_events",
                 "remote_info", "workbench_write", "run_lua", "execute", "set_property"):
        failures += check(f"scripter has {name}", name in scripter_tools)
        failures += check(f"exploit has {name}", name in exploit_tools)
    failures += check("both agents see the whole catalogue",
                      scripter_tools == exploit_tools)

    dsml = (
        "<\uff5c\uff5cDSML\uff5c\uff5c calls>\n"
        "<\uff5c\uff5cDSML\uff5c\uff5c invoke name=\"run_lua\">\n"
        "<\uff5c\uff5cDSML\uff5c\uff5c parameter name=\"code\" string=\"true\">"
        "print(1)</\uff5c\uff5cDSML\uff5c\uff5c parameter>\n"
        "<\uff5c\uff5cDSML\uff5c\uff5c parameter name=\"thought\" string=\"true\">"
        "probe it</\uff5c\uff5cDSML\uff5c\uff5c parameter>\n"
        "</\uff5c\uff5cDSML\uff5c\uff5c invoke>\n"
        "</\uff5c\uff5cDSML\uff5c\uff5c calls>"
    )
    parsed_dsml = agent._parse_dsml(dsml)
    failures += check("DSML tool call parsed",
                      bool(parsed_dsml) and parsed_dsml.get("tool") == "run_lua"
                      and parsed_dsml.get("args", {}).get("code") == "print(1)"
                      and parsed_dsml.get("thought") == "probe it",
                      str(parsed_dsml)[:120])

    dsml_stage = {"n": 0}
    dsml_events: list = []

    def dsml_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        dsml_stage["n"] += 1
        if dsml_stage["n"] == 1:
            return {"text": dsml}
        return {"text": json.dumps({"action": "final", "text": "after dsml"})}

    providers.chat = dsml_chat
    dsml_result = agent.run(FakeSession(), "scripter", "use a tool",
                            emit=lambda kind, payload: dsml_events.append((kind, payload)))
    tools = [payload for kind, payload in dsml_events
             if kind == "tool" and payload.get("state") == "ok"]
    failures += check("DSML tool runs and the turn continues",
                      "after dsml" in dsml_result.get("text", "")
                      and bool(tools), str(tools[:1])[:100])

    flaky = {"n": 0, "messages": []}

    def flaky_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        flaky["n"] += 1
        if flaky["n"] == 1:
            raise RuntimeError("the model returned nothing (finish=length, reasoning=120 chars)")
        flaky["messages"] = [dict(message) for message in messages]
        return {"text": json.dumps({"action": "final", "text": "recovered"})}

    providers.chat = flaky_chat
    recovered = agent.run(FakeSession(), "scripter", "answer me",
                          emit=lambda *a, **k: None)
    failures += check("empty reply is retried", "recovered" in recovered.get("text", ""),
                      str(recovered.get("text"))[:60])
    failures += check("retry nudges the model",
                      any(message.get("role") == "user"
                          and "last reply was empty" in str(message.get("content"))
                          for message in flaky["messages"]))

    long_calls = {"n": 0}

    def long_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        long_calls["n"] += 1
        if long_calls["n"] <= 30:
            return {"text": json.dumps({"action": "tool", "tool": "game_info",
                                        "args": {}})}
        return {"text": json.dumps({"action": "final",
                                    "text": "done after many steps"})}

    providers.chat = long_chat
    calls.clear()
    long_result = agent.run(FakeSession(), "scripter", "go long",
                            emit=lambda *a, **k: None)
    failures += check("no step cap",
                      len(long_result.get("steps") or []) == 30
                      and "done after many steps" in long_result.get("text", ""),
                      f"{len(long_result.get('steps') or [])} steps")

    broken = (
        '{"action":"tool","tool":"run_lua","args":{"code":"local x = game.Workspace'
        '.FindFirstChild("Baseplate")\nreturn x and x.Name"},"thought":"probe"}'
    )
    salvaged = agent._salvage_reply(broken)
    failures += check("unescaped quotes are salvaged",
                      bool(salvaged) and salvaged.get("tool") == "run_lua"
                      and '"Baseplate"' in str(salvaged.get("args", {}).get("code")),
                      str(salvaged)[:100])
    failures += check("salvaged code keeps its line break",
                      "\nreturn" in str((salvaged or {}).get("args", {}).get("code")),
                      str((salvaged or {}).get("args", {}).get("code"))[-40:])

    named = agent._normalize_call({"action": "workbench_write",
                                   "args": {"code": "print(1)"}})
    failures += check("action can name the tool",
                      bool(named) and named.get("tool") == "workbench_write",
                      str(named)[:90])

    repair_calls = {"n": 0}

    def repair_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        repair_calls["n"] += 1
        if repair_calls["n"] == 1:
            return {"text": broken}
        return {"text": json.dumps({"action": "final", "text": "repaired and ran"})}

    providers.chat = repair_chat
    calls.clear()
    repaired = agent.run(FakeSession(), "scripter", "probe the baseplate",
                         emit=lambda *a, **k: None)
    failures += check("a malformed call still executes",
                      "run_lua" in calls and "repaired and ran" in repaired.get("text", ""),
                      str(calls)[:60])

    garbage = {"n": 0}

    def garbage_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        garbage["n"] += 1
        last = str(messages[-1].get("content") or "")
        if "plain markdown" in last or "Stop calling tools" in last:
            return {"text": "here is the honest summary"}
        return {"text": '{"action":"tool","run_lua":{"}},"thought":"noop"}'}

    providers.chat = garbage_chat
    forced = agent.run(FakeSession(), "scripter", "do something",
                       emit=lambda *a, **k: None)
    failures += check("garbage never becomes the answer",
                      '{"action"' not in forced.get("text", ""),
                      str(forced.get("text"))[:80])
    failures += check("forced final uses the plain reply",
                      "honest summary" in forced.get("text", ""),
                      str(forced.get("text"))[:80])

    boom = {"n": 0}

    def boom_tool(session, name, args, mode, context=None):
        raise RuntimeError("engine exploded")

    def boom_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        boom["n"] += 1
        if boom["n"] == 1:
            return {"text": json.dumps({"action": "tool", "tool": "game_info",
                                        "args": {}})}
        return {"text": json.dumps({"action": "final", "text": "survived the crash"})}

    providers.chat = boom_chat
    game_tools.call = boom_tool
    crashed = agent.run(FakeSession(), "scripter", "try it", emit=lambda *a, **k: None)
    failures += check("a crashing tool does not end the run",
                      "survived the crash" in crashed.get("text", "")
                      and crashed.get("steps")
                      and crashed["steps"][0]["ok"] is False,
                      str(crashed.get("steps"))[:90])

    appends = {"n": 0}

    def append_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        appends["n"] += 1
        if appends["n"] == 1:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_write",
                                        "args": {"code": "print('one')"}})}
        if appends["n"] == 2:
            return {"text": json.dumps({"action": "tool", "tool": "workbench_append",
                                        "args": {"code": "print('two')"}})}
        return {"text": json.dumps({"action": "final", "text": "appended"})}

    bench_events: list = []
    providers.chat = append_chat
    game_tools.call = fake_tool_call
    appended = agent.run(FakeSession(), "scripter", "build it",
                         emit=lambda kind, payload: bench_events.append((kind, payload)))
    final_bench = [payload.get("code") for kind, payload in bench_events
                   if kind == "workbench"]
    failures += check("workbench_append keeps the earlier code",
                      bool(final_bench) and "print('one')" in final_bench[-1]
                      and "print('two')" in final_bench[-1],
                      str(final_bench[-1:])[:80])
    failures += check("append run reports the script",
                      appended.get("text") == "appended",
                      str(appended.get("text"))[:40])

    cancel = threading.Event()

    def cancel_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        if on_delta is not None:
            on_delta('{"action":"tool"', "content")
        cancel.set()  # esc esc lands while the reply is still streaming
        return {"text": json.dumps({"action": "tool", "tool": "game_info", "args": {}})}

    calls.clear()
    providers.chat = cancel_chat
    stopped = agent.run(FakeSession(), "scripter", "go",
                        should_stop=lambda: cancel.is_set(),
                        emit=lambda kind, payload: None)
    failures += check("cancel mid-stream stops before the next tool",
                      bool(stopped.get("cancelled")) and not calls,
                      f"{stopped.get('cancelled')} · {calls}")
    failures += check("cancelled reply is short", stopped.get("text") == "Stopped.",
                      str(stopped.get("text")))

    attempts: list[str] = []

    def compile_then_ok(session, name, args, mode, context=None):
        code = str(args.get("code") or "")
        attempts.append(code)
        if "\\n" in code and "\n" not in code:
            return {"ok": True, "data": "fixed"}
        return {"ok": False, "error": "compile error: malformed string"}

    turns = {"n": 0}

    def compile_chat(messages, pid=None, system=None, on_delta=None, should_stop=None):
        turns["n"] += 1
        if turns["n"] > 1:
            return {"text": json.dumps({"action": "final", "text": "fixed"})}
        return {"text": json.dumps({"action": "tool", "tool": "execute",
                                    "args": {"command": 'local s = "a\nb"'}})}

    providers.chat = compile_chat
    game_tools.call = compile_then_ok
    repaired = agent.run(FakeSession(), "scripter", "fix it",
                         emit=lambda kind, payload: None)
    failures += check("compile error retried with repaired Lua",
                      len(attempts) == 2 and repaired["steps"][0]["ok"] is True,
                      str(attempts))
    failures += check("repaired code has escaped newline",
                      len(attempts) == 2 and "\\n" in attempts[1], str(attempts))

    game_tools.call = real_call
    guard = game_tools.call(FakeSession(), "no_such_tool", {}, "scripter")
    failures += check("unknown tool is still rejected", guard["ok"] is False,
                      str(guard.get("error")))

    print()
    print("all checks passed" if failures == 0 else f"{failures} check(s) failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
