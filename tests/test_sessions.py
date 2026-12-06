from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import agent_store

TEMP = Path(tempfile.mkdtemp(prefix="osp-sessions-"))
agent_store._path = lambda: TEMP / "agent_sessions.json"


def check(name, fn):
    try:
        fn()
        print(f"  ok   {name}")
        return True
    except AssertionError as exc:
        print(f"  FAIL {name}: {exc}")
        return False


def sequential_names():
    first = agent_store.new_session("scripter")
    second = agent_store.new_session("exploit")
    third = agent_store.new_session("scripter")
    assert first["title"] == "Session 1", first["title"]
    assert second["title"] == "Session 2", second["title"]
    assert third["title"] == "Session 3", third["title"]


def counter_survives_delete():
    sessions = agent_store.list_sessions()["sessions"]
    victim = next(s for s in sessions if s["title"] == "Session 2")
    agent_store.delete(victim["id"])
    fresh = agent_store.new_session("scripter")
    assert fresh["title"] == "Session 4", fresh["title"]


def title_not_taken_from_prompt():
    session = agent_store.new_session("scripter")
    agent_store.append(session["id"], {"role": "user", "text": "make me a fly script"})
    again = agent_store.get_session(session["id"])
    assert again["title"].startswith("Session "), again["title"]
    assert "fly" not in again["title"], again["title"]


def ensure_reuses_active():
    active = agent_store.get_session()["id"]
    assert agent_store.ensure("scripter") == active


def prune_removes_empty():
    kept = agent_store.new_session("exploit")
    agent_store.append(kept["id"], {"role": "user", "text": "keep me"})
    blank = agent_store.new_session("scripter")["id"]
    pruned = agent_store.prune_empty()
    remaining = [s["id"] for s in agent_store.list_sessions()["sessions"]]
    assert blank not in remaining, "empty session survived"
    assert kept["id"] in remaining, "session with a message was removed"
    assert pruned["removed"] >= 1, pruned


def two_threads():
    session = agent_store.new_session("scripter")
    agent_store.append(session["id"], {"role": "user", "text": "hud please"}, "scripter")
    agent_store.append(session["id"], {"role": "user", "text": "find a dupe"}, "exploit")
    agent_store.append(session["id"], {"role": "agent", "text": "done"}, "exploit")
    got = agent_store.get_session(session["id"])
    assert got["counts"]["scripter"] == 1, got["counts"]
    assert got["counts"]["exploit"] == 2, got["counts"]
    texts = [m["text"] for m in got["messages"]["exploit"]]
    assert "hud please" not in texts, texts


def other_agent_tool():
    from opensploit.core import game_tools

    session = agent_store.new_session("scripter")
    for index in range(35):
        agent_store.append(session["id"], {"role": "user", "text": f"m{index}"}, "exploit")
    out = game_tools.call(None, "other_agent_messages", {}, "scripter",
                          {"session_id": session["id"]})
    assert out["ok"], out
    rows = out["data"]["messages"]
    assert out["data"]["agent"] == "exploit", out["data"]
    assert len(rows) == 30, len(rows)
    assert rows[-1]["text"] == "m34", rows[-1]


def memory_from_store():
    from opensploit.core import agent

    session = agent_store.new_session("scripter")
    sid = session["id"]
    agent_store.append(sid, {"role": "user", "text": "build a fly script"}, "scripter")
    agent_store.append(sid, {"role": "tool", "name": "game_info",
                             "detail": "3 players"}, "scripter")
    agent_store.append(sid, {"role": "agent", "text": "here is the script"}, "scripter")
    thread = agent_store.get_session(sid)["messages"]["scripter"]
    history = agent.memory_slice(thread, tokens=100_000)
    texts = [item["text"] for item in history]
    assert texts == ["build a fly script", "here is the script"], texts
    assert [item["role"] for item in history] == ["user", "agent"], history


def thinking_persisted():
    session = agent_store.new_session("scripter")
    agent_store.append(session["id"], {"role": "agent", "text": "answer",
                                       "thinking": "because reasons"}, "scripter")
    last = agent_store.get_session(session["id"])["messages"]["scripter"][-1]
    assert last.get("thinking") == "because reasons", last


def undo_last_generation():
    sid = agent_store.new_session("scripter")["id"]
    for row in ({"role": "user", "text": "u1"},
                {"role": "tool", "name": "game_info", "detail": "ok"},
                {"role": "agent", "text": "a1"},
                {"role": "user", "text": "u2"},
                {"role": "tool", "name": "run_lua", "detail": "ok"},
                {"role": "agent", "text": "a2"}):
        agent_store.append(sid, row, "scripter")
    out = agent_store.undo(sid, "scripter", steps=1)
    texts = [m.get("text") for m in out["messages"]["scripter"]
             if m.get("role") in ("user", "agent")]
    assert texts == ["u1", "a1", "u2"], texts
    assert out["removed"] == 2, out


def undo_last_user_message():
    sid = agent_store.new_session("scripter")["id"]
    agent_store.append(sid, {"role": "user", "text": "u1"}, "scripter")
    agent_store.append(sid, {"role": "agent", "text": "a1"}, "scripter")
    agent_store.append(sid, {"role": "user", "text": "u2"}, "scripter")
    out = agent_store.undo(sid, "scripter", steps=1)
    texts = [m.get("text") for m in out["messages"]["scripter"]]
    assert texts == ["u1", "a1"], texts


def undo_to_message():
    sid = agent_store.new_session("scripter")["id"]
    for row in ({"role": "user", "text": "u1"},
                {"role": "tool", "name": "game_info", "detail": "ok"},
                {"role": "agent", "text": "a1"},
                {"role": "user", "text": "u2"}):
        agent_store.append(sid, row, "scripter")
    out = agent_store.undo(sid, "scripter", keep=0)
    texts = [m.get("text") for m in out["messages"]["scripter"]]
    assert texts == ["u1"], texts
    assert out["removed"] == 3, out


def workbench_persisted():
    sid = agent_store.new_session("scripter")["id"]
    agent_store.save_workbench(sid, "scripter", "print('hi')", "hud.lua")
    stored = agent_store.get_session(sid)["workbench"]["scripter"]
    assert stored["code"] == "print('hi')", stored
    assert stored["name"] == "hud.lua", stored
    other = agent_store.get_session(sid)["workbench"]["exploit"]
    assert other == {"code": "", "name": None}, other
    agent_store.save_workbench(sid, "exploit", "game:GetService('Players')")
    both = agent_store.get_session(sid)["workbench"]
    assert both["scripter"]["code"] == "print('hi')", both
    assert both["exploit"]["code"].startswith("game:"), both


def main() -> int:
    print("session naming")
    results = [
        check("sequential names", sequential_names),
        check("counter survives delete", counter_survives_delete),
        check("prompt does not rename", title_not_taken_from_prompt),
        check("ensure reuses active", ensure_reuses_active),
        check("empty sessions pruned", prune_removes_empty),
        check("two transcripts per session", two_threads),
        check("other agent tool", other_agent_tool),
        check("memory comes from the stored transcript", memory_from_store),
        check("thinking is stored with the answer", thinking_persisted),
        check("undo removes the last generation", undo_last_generation),
        check("undo removes the last user message", undo_last_user_message),
        check("undo can revert to a picked message", undo_to_message),
        check("workbench is stored per chat", workbench_persisted),
    ]
    print("all checks passed" if all(results) else f"{results.count(False)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
