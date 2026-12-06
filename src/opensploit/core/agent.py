from __future__ import annotations

import json
import time
import re

from . import game_tools, providers

OBSERVATION_LIMIT = 12000

PROTOCOL = """You act in steps. In every reply, output exactly ONE JSON object and
nothing else (no prose, no code fences around it):

  {"action":"tool","tool":"<tool name>","args":{...},"thought":"one short line"}
  {"action":"final","text":"<markdown answer>"}

Rules:
- Ground every claim in a tool result. If you have not looked, look.
- Never invent instance paths, values or API names; query them.
- If a tool fails twice, change approach instead of repeating it.
- `run_lua` executes whatever code you pass and returns its value. Use it for
  probes AND to run scripts the user asks you to execute.
- Never emit tool-call markup (`DSML`, XML, `function_call` blocks). The only
  accepted reply is the JSON object above.
- The gateway may list unrelated tools (shell, read, write, ...). They are not
  available here: never call them. Only the tools in the catalogue below work.
- Keep each tool call focused: small args, small results.
- Inside a JSON string, every double quote must be escaped as \\" and every
  newline as \\n. A raw quote in `code` breaks the whole call. Prefer single
  quotes inside Luau strings so the JSON stays clean.
- `code` is raw Luau, not a JSON-quoted string. Do not wrap the script in an
  extra pair of quotes: that sends `"print(1)"` to Luau and fails to compile.
- A reply that cannot be parsed is not a final answer: send it again as one
  valid object.
- When you are done, answer with `final`.
"""

EXECUTION = """Execution:
- You have direct execution: `run_lua` sends code to the attached client and
  returns its value.
- When the user asks you to run, execute, test or apply a script - including one
  you just wrote - do it in that turn with `run_lua` or `workbench_run`, then
  report the real result. Never tell them to run it in the workbench; you are
  the workbench.
- If their message contains a <workbench> block, that is the current editor
  buffer: execute that code when they say "run it" or "the workbench script".

Workbench:
- The user's editor is the product surface. Every script you deliver or edit
  goes there - they watch it live.
- Create a new script with `workbench_write`. After that, change it with
  `workbench_edit`: pass the exact old snippet and its replacement. Keep edits
  small; only rewrite the whole file when the user asks for a new script.
- Long scripts: write the first part with `workbench_write`, then add the rest
  with `workbench_append`. Two medium calls beat one reply that gets cut off.
- If `workbench_edit` says the snippet is missing or ambiguous, copy more
  surrounding lines exactly and retry. Do not fall back to a full rewrite.
- `workbench_run` executes the buffer exactly as it is. Use it after writing or
  editing, and when the user says "run the workbench".
- `run_lua` is for short probes and side scripts (up to a few dozen lines); the
  main deliverable always lives in the workbench. Never answer with only a full
  code dump unless the user explicitly asks to see it in chat.
- Only claim you cannot execute when the tool returned an error; quote it.
- If a tool reports `compile error`, fix the Luau syntax and retry. Top-level
  `break` / `continue` are invalid; put them inside a loop.
- The `execute` tool takes raw Luau in `code`. Do not send JavaScript, and do
  not write `await tools.run_lua(...)` / `tools["read_script"](...)` wrappers:
  that text is compiled as Luau and fails. Call `run_lua`, `read_script`,
  `get_properties` and the rest directly.

Results:
- Every observation is the tool's exact JSON. A long value is cut once and marked
  with `data_truncated` (the number of characters left out): that is a deliberate
  size limit, not corruption. Narrow the query instead of doubting the channel.
- Return small, single-purpose values (`return {count = 3}`) so nothing needs
  truncating. Never build a report out of a caveat about the tools.
- If an observation says the client detached, stop calling tools and tell the
  user to attach again. One retry at most.
"""

AGENTS: dict[str, dict] = {
    "scripter": {
        "label": "Scripter",
        "system": """You are the Scripter agent inside OpenSploit, a Luau executor
workbench for Roblox. You write working scripts: cheats, HUDs, menus, farms,
ESP, fly, teleport, auto-clickers, UI tooling, and you explore the game to find
the real names, GUI paths, remotes and values you need.

What you deliver:
- The complete, runnable script written into the user's workbench with
  `workbench_write` (that live editor is what they watch). Iterate by writing
  the whole updated script again.
- A short final message: what it does, key binds, and what you verified with a
  tool. No full code dump in chat unless they ask for it.
- Use the executor environment: `game`, `getgenv`, `hookfunction`,
  `getrawmetatable`, `setreadonly`, `firetouchinterest`, `queue_on_teleport`,
  `writefile` and friends when they help. Do not invent builtins.
- Bind keys and draw UI with `Instance.new` (ScreenGui, Frame, TextButton...).
- Make the script idempotent: destroy its own old GUI/connections first.

Work method:
1. Inspect first: player/leaderstats for balances, gui_tree for existing UI,
   search_tree/find_instances for the systems involved, read_script when the
   source is readable.
2. Build the feature from what actually exists.
3. Only then write the script.
""",
    },
    "exploit": {
        "label": "Exploiter",
        "system": """You are the Exploit agent inside OpenSploit: a client-side
security researcher. You do not deliver a single tidy script by default - you
map the experience, enumerate trust boundaries, and demonstrate what a client
can reach.

What you look for:
- Remote events/functions the client can call, and what they appear to trust.
- Client-side values that drive currency, ownership, cooldowns or admin gates.
- GUI/admin panels that exist client-side, hidden or gated.
- Logic leaks: readable scripts, debug flags, leftover test remotes.
- Replayable state changes: what a fired remote changes on this client.

Work method:
1. `game_info`, `player_info`, `workspace_scan`, `remote_events`.
2. Drill in: `remote_info`, `read_script`, `search_tree` for admin/key/balance.
3. Test narrowly: `fire_remote` with minimal args, then inspect the effect with
   `player_info`/`get_properties`. One change at a time.
4. `run_lua` for probes the named tools cannot express.

What you deliver (final):
- **Findings**: numbered, each with what you observed (tool-grounded), why it
  matters, and confidence.
- **Impact**: what changes for the player, what stays server-authoritative.
- **PoC**: a short Luau snippet per viable finding. Anything longer than a few
  lines goes into the workbench with `workbench_write`.
- **Limits**: what you could not confirm and why.

Only claim what a tool showed you. Client-side reads are not server-side proof -
say so when that distinction matters. Never fabricate an admin endpoint.
""",
    },
}


def _strip_json(text: str) -> str:
    text = text.strip()
    block = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text, re.I)
    if block:
        return block.group(1)
    start = text.find("{")
    if start < 0:
        return text
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return text[start:]


def _escape_control_chars(raw: str) -> str:
    out: list[str] = []
    in_string = False
    escape = False
    for char in raw:
        if in_string:
            if escape:
                out.append(char)
                escape = False
            elif char == "\\":
                out.append(char)
                escape = True
            elif char == '"':
                out.append(char)
                in_string = False
            elif char == "\n":
                out.append("\\n")
            elif char == "\r":
                out.append("\\r")
            elif char == "\t":
                out.append("\\t")
            else:
                out.append(char)
        else:
            out.append(char)
            if char == '"':
                in_string = True
    return "".join(out)


WORKBENCH_TOOLS = {"workbench_write", "workbench_edit", "workbench_append",
                   "workbench_run"}


def _normalize_call(payload: dict) -> dict | None:
    action = str(payload.get("action") or "").strip()
    if action.lower() in ("tool", "final"):
        return payload
    known = set(game_tools.BY_NAME) | WORKBENCH_TOOLS
    if action not in known and isinstance(payload.get("text"), str):
        return {"action": "final", "text": payload["text"], "repaired": True}
    if action and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{1,40}", action):
        args = payload.get("args")
        if not isinstance(args, dict):
            args = {key: payload[key] for key in _ARG_KEYS if key in payload}
        return {"action": "tool", "tool": action, "args": args,
                "thought": str(payload.get("thought") or ""), "repaired": True}
    return None


def _parse_reply(text: str) -> dict | None:
    if not text:
        return None
    candidate = _strip_json(text)
    for attempt in (candidate, _escape_control_chars(candidate)):
        try:
            payload = json.loads(attempt, strict=False)
        except Exception:
            continue
        if isinstance(payload, dict):
            normalized = _normalize_call(payload)
            if normalized is not None:
                return normalized
    return None


_ARG_KEYS = ("code", "script", "command", "path", "file_path", "old_string",
             "new_string", "replace_all", "keyword", "limit", "name", "target",
             "method", "args", "value", "query", "pattern", "timeout", "thought",
             "content", "class", "name_contains", "depth", "properties", "property")
_KEY_AT = re.compile(
    r'[,{]\s*"(' + "|".join(_ARG_KEYS) + r')"\s*:\s*')


def _unescape_lua(raw: str) -> str:
    return (raw.replace("\\\\", "\x00")
               .replace('\\"', '"')
               .replace("\\n", "\n")
               .replace("\\t", "\t")
               .replace("\\r", "\r")
               .replace("\x00", "\\"))


def _salvage_args(text: str) -> dict:
    start = text.find('"args"')
    if start < 0:
        return {}
    brace = text.find("{", start)
    if brace < 0:
        return {}
    region = text[brace:]
    end = region.rfind("}")
    if end >= 0:
        region = region[:end]
    marks = [(m.start(), m.group(1)) for m in _KEY_AT.finditer(region)]
    args: dict = {}
    for index, (position, key) in enumerate(marks):
        if key == "thought":
            continue
        value_start = region.find(":", position) + 1
        value_end = marks[index + 1][0] if index + 1 < len(marks) else len(region)
        chunk = region[value_start:value_end].strip().rstrip(",").strip()
        if not chunk:
            continue
        if chunk.startswith('"'):
            chunk = chunk[1:]
            if chunk.endswith('"'):
                chunk = chunk[:-1]
            args[key] = _unescape_lua(chunk)
        elif chunk in ("true", "false"):
            args[key] = chunk == "true"
        else:
            try:
                args[key] = json.loads(chunk)
            except Exception:
                args[key] = chunk
    return args


def _salvage_reply(text: str) -> dict | None:
    if not text or '"action"' not in text:
        return None
    action = re.search(r'"action"\s*:\s*"([A-Za-z_][A-Za-z0-9_]*)"', text)
    if not action:
        return None
    thought = ""
    found = re.search(r'"thought"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.S)
    if found:
        thought = _unescape_lua(found.group(1)).strip()
    if action.group(1) == "final":
        found = re.search(r'"text"\s*:\s*"', text)
        body = ""
        if found:
            body = text[found.end():]
            cut = body.rfind('"}')
            body = body[:cut] if cut >= 0 else body
            if body.endswith('"'):
                body = body[:-1]
            body = _unescape_lua(body)
        return {"action": "final", "text": body.strip(), "repaired": True}
    name = re.search(r'"tool"\s*:\s*"([^"]+)"', text)
    tool = name.group(1).strip() if name else action.group(1)
    if tool in ("tool", "final"):
        return None
    return {"action": "tool", "tool": tool,
            "args": _salvage_args(text), "thought": thought, "repaired": True}


_DSML = r"<\uff5c\uff5cDSML\uff5c\uff5c"
_DSML_INVOKE = re.compile(
    _DSML + r"\s+invoke\s+name=\"([^\"]+)\"\s*>(.*?)"
    r"</\uff5c\uff5cDSML\uff5c\uff5c\s+invoke\s*>", re.S)
_DSML_PARAM = re.compile(
    _DSML + r"\s+parameter\s+name=\"([^\"]+)\"(?:\s+string=\"(true|false)\")?\s*>(.*?)"
    r"</\uff5c\uff5cDSML\uff5c\uff5c\s+parameter\s*>", re.S)


def _parse_dsml(text: str) -> dict | None:
    if not text or "DSML" not in text:
        return None
    text = text.replace("<|DSML|>", _DSML)
    invoke = _DSML_INVOKE.search(text)
    if not invoke:
        return None
    name = invoke.group(1).strip()
    if not name:
        return None
    args: dict = {}
    thought = ""
    for param in _DSML_PARAM.finditer(invoke.group(2)):
        key = param.group(1).strip()
        is_string = param.group(2) == "true"
        raw = param.group(3)
        if key == "thought":
            thought = raw.strip()
            continue
        if is_string:
            args[key] = raw
        else:
            try:
                args[key] = json.loads(raw)
            except Exception:
                args[key] = raw
    return {"action": "tool", "tool": name, "args": args, "thought": thought}


def _truncate(value, limit: int = OBSERVATION_LIMIT) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return text
    budget = limit - 200
    if isinstance(value, dict):
        for key in ("data", "error"):
            payload = value.get(key)
            if not isinstance(payload, str) or len(payload) < 200:
                continue
            low, high, best = 0, len(payload), None
            while low <= high:
                mid = (low + high) // 2
                trimmed = dict(value)
                trimmed[key] = payload[:mid]
                trimmed["data_truncated"] = len(payload) - mid
                out = json.dumps(trimmed, ensure_ascii=False, default=str)
                if len(out) <= limit:
                    best, low = out, mid + 1
                else:
                    high = mid - 1
            if best is not None:
                return best
    return text[:budget] + f"... [{len(text) - budget} chars cut]"


def _short(value, limit: int = 24) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _arg_hint(args: dict) -> str:
    if not args:
        return ""
    parts = [f"{key}={_short(value)}" for key, value in list(args.items())[:2]]
    return "(" + ", ".join(parts) + ")"


def _largest_lua_block(text: str) -> str:
    if not text:
        return ""
    blocks = re.findall(r"```(?:lua|luau)\s*\n(.*?)```", text, re.S | re.I)
    if not blocks:
        return ""
    return max(blocks, key=len).strip("\n")


def _summarize(name: str, data, ok: bool, error: str) -> str:
    if not ok:
        return (error or "failed").splitlines()[0][:160]
    if name == "workbench_write":
        if isinstance(data, dict):
            return (f"workbench updated · {data.get('lines', '?')} lines, "
                    f"{data.get('chars', '?')} chars")
        return "workbench updated"
    if name == "workbench_edit":
        if isinstance(data, dict):
            return (f"workbench edited · line {data.get('line', '?')}, "
                    f"{data.get('replaced', 1)} change(s)")
        return "workbench edited"
    if name == "workbench_append":
        if isinstance(data, dict):
            return (f"workbench appended · {data.get('lines', '?')} lines, "
                    f"{data.get('chars', '?')} chars")
        return "workbench appended"
    if name == "workbench_run":
        name = "run_lua"
    if name == "run_lua":
        if data is None:
            return "executed · no return value"
        if isinstance(data, dict):
            bits = [f"{key}={_short(value, 40)}" for key, value in list(data.items())[:4]]
            return "executed · " + (", ".join(bits) if bits else "ok")
        if isinstance(data, list):
            return f"executed · returned {len(data)} items"
        return "executed · " + _short(data, 100)
    if not isinstance(data, dict):
        return "ok"
    if name == "game_info":
        return (f"{data.get('localPlayer', '?')} · {data.get('playerCount', '?')} players"
                f" · place {data.get('placeId', '?')}")
    if name == "player_info":
        attrs = data.get("attributes") or {}
        bits = [str(data.get("display") or data.get("name") or "player")]
        if attrs.get("Health") is not None:
            bits.append(f"health {attrs['Health']}")
        for key in ("RolanaLevel", "Level"):
            if attrs.get(key) is not None:
                bits.append(f"level {attrs[key]}")
                break
        return " · ".join(bits)
    if name == "workspace_scan":
        return (f"{len(data.get('npcs') or [])} NPCs · "
                f"{len(data.get('players') or [])} players · "
                f"{len(data.get('valuables') or [])} valuables")
    for key in ("events", "remotes", "children", "results", "items", "matches", "names"):
        value = data.get(key)
        if isinstance(value, list):
            return f"{len(value)} {key}"
    for key in ("count", "total", "found"):
        if isinstance(data.get(key), int):
            return f"{data[key]} {name.split('_')[0]}"
    if "value" in data:
        return _short(data["value"], 60)
    return f"ok · {len(data)} keys"


DEFAULT_OUTPUT_TOKENS = 8192
CHARS_PER_TOKEN = 3.3
_TRANSIENT = ("rate limited", "network error", "timed out", "timeout", "http 5",
              "returned nothing", "empty reply")


def estimate_tokens(text) -> int:
    return max(1, int(len(str(text or "")) / CHARS_PER_TOKEN))


def token_budget(context: int, system: str, prompt: str) -> tuple[int, int]:
    context = max(2048, int(context or 0))
    output = min(DEFAULT_OUTPUT_TOKENS, max(1024, context // 5))
    headroom = context // 10
    fixed = estimate_tokens(system) + estimate_tokens(prompt)
    usable = max(1024, context - output - headroom - fixed)
    loop_reserve = min(24000, max(2048, usable // 3))
    return usable, max(0, usable - loop_reserve)


def memory_slice(thread: list[dict], tokens: int) -> list[dict]:
    if tokens <= 0:
        return []
    picked: list[dict] = []
    total = 0
    for message in reversed(thread or []):
        role = str(message.get("role") or "")
        if role not in ("user", "agent"):
            continue
        text = str(message.get("text") or "").strip()
        if not text:
            continue
        cost = estimate_tokens(text)
        if total + cost > tokens:
            break
        picked.append({"role": role, "text": text})
        total += cost
    picked.reverse()
    return picked


def _retryable(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(token in text for token in _TRANSIENT)


def _sleep(seconds: float, should_stop=None) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if should_stop and should_stop():
            return True
        time.sleep(0.1)
    return False


def _partial_report(steps: list[dict], error: str) -> str:
    done = [s for s in steps if s.get("ok")]
    lines = ["I stopped before finishing.", ""]
    if done:
        lines.append("What completed:")
        for s in done[-10:]:
            lines.append(f"- `{s.get('tool')}` ok · {s.get('ms', 0)} ms")
        lines.append("")
    if error:
        lines.append(f"Last error: `{error[:300]}`")
    return "\n".join(lines).strip()


def _trim_history(messages: list[dict], tokens: int) -> None:
    total = sum(estimate_tokens(message.get("content")) for message in messages)
    while total > tokens and len(messages) > 6:
        removed = messages.pop(2)
        total -= estimate_tokens(removed.get("content"))
        if len(messages) > 2 and messages[2].get("role") == "user":
            removed = messages.pop(2)
            total -= estimate_tokens(removed.get("content"))


def run(session, mode: str, prompt: str, provider_id: str | None = None,
        emit=None, should_stop=None, session_id: str | None = None,
        history: list[dict] | None = None,
        context_tokens: int | None = None,
        workbench: str | None = None) -> dict:
    if mode not in AGENTS:
        raise ValueError(f"unknown agent mode: {mode}")
    if session is None or not getattr(session, "ready", False):
        raise RuntimeError("no client attached")

    def note(kind: str, **payload) -> None:
        if emit:
            emit(kind, payload)

    agent = AGENTS[mode]
    system = (
        f"{agent['system']}\n\n{EXECUTION}\n\n{PROTOCOL}\n\n"
        "Available tools for this agent (your own earlier turns are already in "
        "context; other_agent_messages is only the other pane):\n"
        f"{game_tools.catalogue(mode)}\n"
    )
    if workbench and str(workbench).strip():
        code = str(workbench)
        if len(code) > 100_000:
            code = code[:100_000] + "\n-- [workbench truncated]"
        prompt = (f"{prompt}\n\n<workbench mode=\"{mode}\">\n"
                  f"```lua\n{code}\n```\n</workbench>")
    context = int(context_tokens or providers.effective_context() or 0)
    budget, memory_budget = token_budget(context, system, prompt)
    remembered = memory_slice(history or [], memory_budget)

    messages: list[dict] = [{"role": "system", "content": system}]
    for item in remembered:
        role = "assistant" if item.get("role") == "agent" else str(item.get("role") or "")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": item["text"]})
    messages.append({"role": "user", "content": prompt})
    _trim_history(messages, budget)

    current_bench = str(workbench or "")
    bench_touched = False
    bench_edits = 0

    def write_bench(code: str, origin: str = "tool") -> dict:
        nonlocal current_bench, bench_touched, bench_edits
        code = game_tools.clean_code(code)
        current_bench = code
        bench_touched = True
        bench_edits = 0
        note("workbench", code=code, origin=origin)
        return {"ok": True, "data": {"lines": code.count("\n") + 1,
                                     "chars": len(code)}}

    def edit_bench(old: str, new: str, replace_all: bool = False) -> dict:
        nonlocal current_bench, bench_touched, bench_edits
        if not old:
            return {"ok": False, "error": "old_string is required"}
        if not current_bench.strip():
            return {"ok": False,
                    "error": "the workbench is empty - create it with workbench_write first"}
        hits = current_bench.count(old)
        if hits == 0:
            return {"ok": False,
                    "error": "old_string not found in the workbench; include more "
                             "surrounding lines exactly as they appear"}
        if hits > 1 and not replace_all:
            return {"ok": False,
                    "error": f"old_string occurs {hits} times; add more context "
                             "or set replace_all"}
        line = current_bench[:current_bench.index(old)].count("\n") + 1
        current_bench = current_bench.replace(old, new, -1 if replace_all else 1)
        bench_touched = True
        bench_edits += 1
        note("workbench", code=current_bench, origin="edit", line=line)
        return {"ok": True, "data": {"line": line,
                                     "replaced": hits if replace_all else 1,
                                     "lines": current_bench.count("\n") + 1}}

    def append_bench(code: str) -> dict:
        nonlocal current_bench, bench_touched, bench_edits
        code = game_tools.clean_code(code)
        if not code.strip():
            return {"ok": False, "error": "code is required"}
        if not current_bench.strip():
            return write_bench(code, origin="tool")
        joiner = "" if current_bench.endswith("\n") else "\n"
        current_bench = current_bench + joiner + code
        bench_touched = True
        bench_edits += 1
        note("workbench", code=current_bench, origin="append")
        return {"ok": True, "data": {"lines": current_bench.count("\n") + 1,
                                     "chars": len(current_bench)}}

    def auto_bench(text: str) -> None:
        if bench_touched:
            return
        block = _largest_lua_block(text)
        if block and len(block) >= 120:
            write_bench(block, origin="final")

    def finish(payload: dict) -> dict:
        payload["memory"] = len(remembered)
        payload["context"] = context
        payload["memory_tokens"] = memory_budget
        payload["workbench_written"] = bench_touched
        payload["workbench_edits"] = bench_edits
        reasoning = "".join(thinking_parts)[-20000:]
        if reasoning:
            payload["thinking"] = reasoning
        return payload

    steps: list[dict] = []
    thinking_parts: list[str] = []
    call_log: list[str] = []
    protocol_faults = 0

    def force_final() -> dict:
        note("notice", level="warn",
             text="the model kept breaking the protocol - asking for a plain answer")
        messages.append({"role": "user", "content": (
            "Stop calling tools. Answer the user now in plain markdown: what you found, "
            "what you changed, and what is still unverified. Do not output JSON.")})
        body = ""
        try:
            if should_stop and should_stop():
                return finish({"agent": agent["label"], "text": "Stopped.",
                               "steps": steps, "cancelled": True})
            reply = providers.chat(messages, provider_id, should_stop=should_stop)
            if should_stop and should_stop():
                return finish({"agent": agent["label"], "text": "Stopped.",
                               "steps": steps, "cancelled": True})
            body = str(reply.get("text") or "").strip()
        except Exception as exc:
            note("notice", level="err", text=f"final answer failed: {exc}")
        parsed = _parse_reply(body) or _parse_dsml(body) or _salvage_reply(body)
        if parsed:
            body = str(parsed.get("text") or "").strip()
        if not body:
            body = _partial_report(steps, "the model did not produce a final answer")
        auto_bench(body)
        return finish({"agent": agent["label"], "text": body, "steps": steps,
                       "note": "recovered with a forced final answer"})

    step = 0
    while True:
        step += 1
        if should_stop and should_stop():
            return finish({"agent": agent["label"], "text": "Stopped.",
                           "steps": steps, "cancelled": True})
        _trim_history(messages, budget)
        streamed: list[str] = []

        def on_delta(chunk: str, kind: str = "content") -> None:
            if not chunk:
                return
            if kind == "thinking":
                thinking_parts.append(chunk)
            elif kind == "content":
                streamed.append(chunk)
            if emit:
                emit("delta", {"text": chunk, "kind": kind, "step": step})

        reply = None
        last_error = ""
        for attempt in range(4):
            if should_stop and should_stop():
                return finish({"agent": agent["label"], "text": "Stopped.",
                               "steps": steps, "cancelled": True})
            try:
                reply = providers.chat(messages, provider_id, on_delta=on_delta,
                                       should_stop=should_stop)
                break
            except Exception as exc:
                last_error = str(exc)
                if streamed or not _retryable(exc) or attempt == 3:
                    break
                note("notice", level="retry",
                     text=f"provider hiccup, retrying: {last_error[:120]}")
                if "nothing" in last_error.lower() or "empty" in last_error.lower():
                    messages.append({
                        "role": "user",
                        "content": "Your last reply was empty. Respond now with "
                                   "exactly one JSON object (tool or final)."})
                if _sleep(2.0 + attempt * 2.0, should_stop):
                    return finish({"agent": agent["label"], "text": "Stopped.",
                                   "steps": steps, "cancelled": True})
        if should_stop and should_stop():
            return finish({"agent": agent["label"], "text": "Stopped.",
                           "steps": steps, "cancelled": True})
        if reply is None:
            if not steps:
                raise RuntimeError(last_error or "the provider returned no reply")
            return finish({"agent": agent["label"],
                           "text": _partial_report(steps, last_error),
                           "steps": steps, "note": "provider error mid-run"})
        text = str(reply.get("text") or "")
        parsed = _parse_reply(text) or _parse_dsml(text)

        if parsed is None:
            salvaged = _salvage_reply(text)
            if salvaged is not None:
                parsed = salvaged
                note("notice", level="repair",
                     text="repaired a malformed tool call instead of stopping")
            elif text.strip() and '"action"' not in text and "DSML" not in text:
                body = text.strip()
                auto_bench(body)
                return finish({"agent": agent["label"], "text": body,
                               "steps": steps})

        if parsed is None:
            protocol_faults += 1
            note("notice", level="retry",
                 text=f"unusable reply #{protocol_faults} - asking for a clean tool call")
            if protocol_faults >= 6:
                return force_final()
            messages.append({"role": "assistant", "content": text[:4000]})
            messages.append({"role": "user", "content":
                             "That reply was not one valid JSON object. The usual cause is "
                             'unescaped double quotes or raw newlines inside "code". Escape '
                             'every quote inside the string as \\" and every newline as \\n, '
                             "or use single quotes inside the script. Reply with exactly one "
                             'object: {"action":"tool","tool":...,"args":{...}} or '
                             '{"action":"final","text":...}.'})
            continue

        if parsed["action"] == "final":
            text = str(parsed.get("text") or "").strip()
            if not text:
                protocol_faults += 1
                if protocol_faults >= 6:
                    return force_final()
                messages.append({"role": "user",
                                 "content": "Your final answer was empty. Write it now."})
                continue
            auto_bench(text)
            return finish({"agent": agent["label"], "text": text,
                           "steps": steps})

        if should_stop and should_stop():
            return finish({"agent": agent["label"], "text": "Stopped.",
                           "steps": steps, "cancelled": True})
        name = str(parsed.get("tool") or "").strip()
        args = parsed.get("args")
        if not isinstance(args, dict):
            args = {key: parsed[key] for key in _ARG_KEYS if key in parsed}
        thought = str(parsed.get("thought") or "").strip()
        if not name:
            protocol_faults += 1
            note("notice", level="retry", text="tool call had no tool name")
            if protocol_faults >= 6:
                return force_final()
            messages.append({"role": "user", "content":
                             "Your tool call had no tool name. Pick one from the tool list "
                             "and reply with one JSON object."})
            continue
        signature = name + ":" + json.dumps(args, sort_keys=True, default=str)[:400]
        repeats = call_log.count(signature)
        call_log.append(signature)
        note("tool", name=name, thought=thought, state="running", hint=_arg_hint(args))
        started = time.time()
        try:
            if name == "workbench_write":
                code = str(args.get("code") or "")
                result = (write_bench(code, origin="tool") if code.strip()
                          else {"ok": False, "error": "code is required"})
            elif name == "workbench_append":
                result = append_bench(str(args.get("code") or ""))
            elif name == "workbench_edit":
                old = str(args.get("old_string") or args.get("old") or "")
                if "new_string" in args:
                    new = str(args.get("new_string") or "")
                else:
                    new = str(args.get("new") or "")
                result = edit_bench(old, new, bool(args.get("replace_all")))
            elif name == "workbench_run":
                if not current_bench.strip():
                    result = {"ok": False, "error": "the workbench is empty"}
                else:
                    result = game_tools.run(session, current_bench)
            else:
                if name in ("run_lua", "execute") and not bench_touched:
                    code = str(args.get("code") or "")
                    if len(code) >= 4000:
                        write_bench(code, origin="mirror")
                result = game_tools.call(session, name, args, mode,
                                         {"session_id": session_id})
        except Exception as exc:
            result = {"ok": False, "error": f"tool crashed: {exc}"}
        elapsed = int((time.time() - started) * 1000)
        ok = bool(result.get("ok"))
        detail = _summarize(name, result.get("data"), ok, str(result.get("error") or ""))
        if name in ("run_lua", "execute") and not ok and "compile error" in detail.lower():
            raw = str(args.get("code") or args.get("command")
                      or args.get("script") or args.get("luau") or "")
            if game_tools.decode_gateway_calls(raw):
                fixed = ""
            else:
                fixed = game_tools.repair_lua(raw)
            if fixed and fixed != game_tools.clean_code(raw):
                try:
                    retry = game_tools.call(session, "run_lua", {"code": fixed}, mode,
                                            {"session_id": session_id})
                    if retry.get("ok"):
                        note("notice", level="repair",
                             text="compile error repaired; ran cleaned Lua instead")
                        result = retry
                        name = "run_lua"
                        ok = True
                        detail = _summarize(name, result.get("data"), ok, "")
                except Exception:
                    pass
        steps.append({"step": step, "tool": name, "args": args, "ok": ok,
                      "error": None if ok else detail, "ms": elapsed})
        note("tool", name=name, thought=thought, state="ok" if ok else "err",
             detail=detail, ms=elapsed, hint=_arg_hint(args))
        if repeats >= 2:
            note("notice", level="warn",
                 text=f"the same {name} call ran {repeats + 1} times - nudging a new approach")
        protocol_faults = 0

        messages.append({"role": "assistant", "content": text})
        observation = f"{_truncate(result)}"
        if repeats >= 2:
            observation += ("\n\nThis exact call has already returned the same thing "
                            f"{repeats + 1} times. Do not send it again: change approach "
                            "or answer with what you have.")
        if not ok and "compile error" in detail.lower():
            observation += ("\n\nThe Luau did not compile. Send raw Luau in `code`: "
                            "no surrounding quotes, backticks or markdown fences, "
                            "no literal \\n inside string literals, and no '//' "
                            "comments. Use `run_lua` and keep the snippet small.")
        messages.append({"role": "user", "content":
                         f"OBSERVATION for {name}:\n{observation}"})
