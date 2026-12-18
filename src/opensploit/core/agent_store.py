from __future__ import annotations

import functools
import json
import os
import threading
import time
from pathlib import Path

from . import config

NAME = "agent_sessions.json"
MAX_MESSAGES = 400
MODES = ("scripter", "exploit")
MAX_SESSIONS = 60

_LOCK = threading.RLock()
_LAST: dict = {"active": None, "sessions": {}}


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _LOCK:
            return fn(*args, **kwargs)
    return wrapper


def _path() -> Path:
    return config.data_dir() / NAME


def _empty() -> dict:
    return {"active": None, "sessions": {}}


@_locked
def _load() -> dict:
    global _LAST
    path = _path()
    if not path.exists():
        _LAST = _empty()
        return {"active": None, "sessions": {}}
    for attempt in range(6):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
                _LAST = data
                return data
        except Exception:
            pass
        time.sleep(0.03 * (attempt + 1))
    # A concurrent replace or a transient lock must never wipe the transcript.
    return _LAST


@_locked
def _save(data: dict) -> None:
    global _LAST
    path = _path()
    tmp = path.with_name(f"{NAME}.{os.getpid()}.{threading.get_ident()}.tmp")
    payload = json.dumps(data, indent=2)
    for attempt in range(6):
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            break
        except OSError:
            time.sleep(0.05 * (attempt + 1))
    else:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    _LAST = data
    config.restrict(path)


SESSION_PREFIX = "Session "


def _next_label(data: dict) -> str:
    highest = int(data.get("session_counter") or 0)
    for session in data["sessions"].values():
        title = str(session.get("title") or "")
        if title.startswith(SESSION_PREFIX):
            try:
                highest = max(highest, int(title[len(SESSION_PREFIX):].strip()))
            except ValueError:
                pass
    highest += 1
    data["session_counter"] = highest
    return f"{SESSION_PREFIX}{highest}"


def _threads(session: dict) -> dict:
    stored = session.get("messages")
    if isinstance(stored, dict):
        return {mode: list(stored.get(mode) or []) for mode in MODES}
    legacy = list(stored or [])
    mode = str(session.get("mode") or "scripter")
    if mode not in MODES:
        mode = "scripter"
    threads = {name: [] for name in MODES}
    threads[mode] = legacy
    return threads


def _count(messages: list, roles=("user", "agent")) -> int:
    return sum(1 for message in messages if message.get("role") in roles)


def _workbenches(session: dict) -> dict:
    stored = session.get("workbench")
    out = {}
    for mode in MODES:
        entry = stored.get(mode) if isinstance(stored, dict) else None
        if isinstance(entry, dict):
            out[mode] = {"code": str(entry.get("code") or ""),
                         "name": entry.get("name") or None}
        else:
            out[mode] = {"code": "", "name": None}
    return out


@_locked
def save_workbench(sid: str, mode: str, code: str,
                   name: str | None = None) -> dict:
    data = _load()
    session = data["sessions"].get(sid)
    if not session:
        raise KeyError("unknown session")
    mode = mode if mode in MODES else "scripter"
    benches = _workbenches(session)
    benches[mode] = {"code": str(code or ""), "name": name or None}
    session["workbench"] = benches
    _save(data)
    return {"id": sid, "mode": mode, "code": benches[mode]["code"],
            "name": benches[mode]["name"]}


@_locked
def list_sessions() -> dict:
    data = _load()
    rows = []
    for sid, session in data["sessions"].items():
        threads = _threads(session)
        rows.append({
            "id": sid,
            "title": session.get("title") or "chat",
            "mode": session.get("mode") or "scripter",
            "count": _count(threads["scripter"]) + _count(threads["exploit"]),
            "scripter": _count(threads["scripter"]),
            "exploit": _count(threads["exploit"]),
            "updated": session.get("updated") or 0,
            "active": sid == data.get("active"),
        })
    rows.sort(key=lambda row: row["updated"], reverse=True)
    return {"active": data.get("active"), "sessions": rows[:MAX_SESSIONS]}


@_locked
def new_session(mode: str = "scripter", title: str | None = None) -> dict:
    data = _load()
    sid = f"chat-{int(time.time() * 1000):x}-{os.urandom(2).hex()}"
    now = time.time()
    data["sessions"][sid] = {
        "title": title or _next_label(data),
        "mode": mode,
        "created": now,
        "updated": now,
        "messages": {mode: [] for mode in MODES},
    }
    data["active"] = sid
    _trim(data)
    _save(data)
    return get_session(sid)


@_locked
def get_session(sid: str | None = None) -> dict:
    data = _load()
    sid = sid or data.get("active")
    session = data["sessions"].get(sid or "")
    if not session:
        return new_session()
    threads = _threads(session)
    return {"id": sid, "title": session.get("title") or "chat",
            "mode": session.get("mode") or "scripter",
            "messages": threads,
            "workbench": _workbenches(session),
            "counts": {mode: _count(threads[mode]) for mode in MODES}}


@_locked
def activate(sid: str) -> dict:
    data = _load()
    if sid not in data["sessions"]:
        raise KeyError("unknown session")
    data["active"] = sid
    _save(data)
    return get_session(sid)


@_locked
def ensure(mode: str = "scripter") -> str:
    data = _load()
    active = data.get("active")
    if active and active in data["sessions"]:
        return active
    return new_session(mode)["id"]


@_locked
def append(sid: str, entry: dict, mode: str = "scripter") -> None:
    data = _load()
    session = data["sessions"].get(sid)
    if not session:
        return
    mode = mode if mode in MODES else "scripter"
    threads = _threads(session)
    message = dict(entry)
    message.setdefault("at", time.time())
    threads[mode].append(message)
    threads[mode] = threads[mode][-MAX_MESSAGES:]
    session["messages"] = threads
    session["updated"] = time.time()
    if message.get("role") == "user":
        session["mode"] = mode
    _save(data)


@_locked
def clear(sid: str) -> dict:
    data = _load()
    session = data["sessions"].get(sid)
    if not session:
        raise KeyError("unknown session")
    session["messages"] = {mode: [] for mode in MODES}
    session["updated"] = time.time()
    _save(data)
    return get_session(sid)


@_locked
def undo(sid: str, mode: str = "scripter", steps: int = 1,
         keep: int | None = None) -> dict:
    """Drop trailing messages from one transcript.

    With `keep`, everything after that message index is removed (the chosen
    message stays). Without it, `steps` user/agent messages are removed along
    with the tool rows that belong to them.
    """
    data = _load()
    session = data["sessions"].get(sid)
    if not session:
        raise KeyError("unknown session")
    threads = _threads(session)
    mode = mode if mode in MODES else "scripter"
    thread = threads[mode]
    before = len(thread)
    if keep is not None:
        try:
            cutoff = max(-1, min(len(thread) - 1, int(keep)))
        except (TypeError, ValueError):
            cutoff = len(thread) - 1
        del thread[cutoff + 1:]
    else:
        try:
            remaining = max(1, int(steps))
        except (TypeError, ValueError):
            remaining = 1
        cutoff = len(thread)
        while cutoff > 0 and remaining > 0:
            cutoff -= 1
            if thread[cutoff].get("role") in ("user", "agent"):
                remaining -= 1
        while cutoff > 0 and thread[cutoff - 1].get("role") == "tool":
            cutoff -= 1
        del thread[cutoff:]
    threads[mode] = thread[-MAX_MESSAGES:]
    session["messages"] = threads
    session["updated"] = time.time()
    _save(data)
    result = get_session(sid)
    result["removed"] = before - len(thread)
    result["mode"] = mode
    return result


@_locked
def delete(sid: str) -> dict:
    data = _load()
    data["sessions"].pop(sid, None)
    if data.get("active") == sid:
        data["active"] = None
    _save(data)
    if not data["sessions"]:
        return new_session()
    return list_sessions()


@_locked
def reset() -> dict:
    _save({"active": None, "sessions": {}})
    return {"sessions": 0}


@_locked
def prune_empty() -> dict:
    data = _load()
    removed = 0
    for sid in list(data["sessions"]):
        session = data["sessions"][sid]
        threads = _threads(session)
        if any(threads[mode] for mode in MODES):
            continue
        data["sessions"].pop(sid, None)
        removed += 1
        if data.get("active") == sid:
            data["active"] = None
    if removed:
        _save(data)
    return {"removed": removed, "sessions": list_sessions()}


def _trim(data: dict) -> None:
    sessions = data["sessions"]
    if len(sessions) <= MAX_SESSIONS:
        return
    ordered = sorted(sessions.items(), key=lambda item: item[1].get("updated") or 0)
    for sid, _session in ordered[: len(sessions) - MAX_SESSIONS]:
        sessions.pop(sid, None)
