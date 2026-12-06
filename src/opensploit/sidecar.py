from __future__ import annotations

import json
import os
import platform
import queue
import re
import sys
import threading
import time
import traceback
from pathlib import Path

from . import __version__
from .core import agent, agent_store, config, providers, storage, workspace
from .core.updater import Internals, Updater


_PUBLIC_MESSAGES = {
    "Rosemary is not attached. Attach once in Rosemary, then close its window.":
        "No Roblox client is attached yet.",
    "Rosemary is busy. Close the Rosemary window, then try again.":
        "The Roblox client is busy. Close the other attach window, then try again.",
    "Rosemary is not connected.": "The Roblox client is not connected.",
}


def public_message(text) -> str:
    value = str(text or "")
    for original, neutral in _PUBLIC_MESSAGES.items():
        if original in value:
            return neutral
    value = re.sub(r"\bRosemary\b", "the Roblox client", value)
    value = re.sub(r"\brosemary\b", "Roblox client", value)
    return value


LOG_LIMIT = 2 * 1024 * 1024


def _log_file():
    folder = config.data_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"opensploit-{time.strftime('%Y%m%d')}.log"


def _append_log(kind: str, text: str) -> None:
    try:
        path = _log_file()
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            path.replace(path.with_suffix(".1.log"))
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%H:%M:%S')} [{kind}] {text}\n")
    except Exception:
        pass


class Channel:

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
        try:
            os.dup2(2, 1)
        except OSError:
            pass
        sys.stdout = sys.stderr

    def write(self, obj: dict) -> None:
        line = json.dumps(obj, separators=(",", ":"), default=str)
        with self._lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
            except (BrokenPipeError, ValueError):
                pass

    def reply(self, rid, result=None) -> None:
        self.write({"id": rid, "ok": True, "result": result})

    def fail(self, rid, message: str) -> None:
        self.write({"id": rid, "ok": False, "error": message})

    def event(self, name: str, payload: dict | None = None) -> None:
        self.write({"event": name, "payload": payload or {}})


class _MockInternals:

    version = "mock"
    root = Path(".")
    core = Path("mock.dll")

    def __init__(self) -> None:
        from .core.profiler import AUTH_CANDIDATES, DEFAULT_ROUTES

        self._auth = list(AUTH_CANDIDATES)
        self._routes = list(DEFAULT_ROUTES)

    @property
    def auth_candidates(self) -> list[dict]:
        return self._auth

    @property
    def routes(self) -> list[str]:
        return self._routes

    @property
    def keys(self) -> list[str]:
        return []

    @property
    def builtins(self) -> list[str]:
        return []

    @property
    def api_strings(self) -> list[str]:
        return []

    @property
    def bind_ip(self) -> str:
        return "127.0.0.1"

    @property
    def profile(self) -> dict:
        return {}

    def valid(self) -> bool:
        return True


class Controller:

    def __init__(self, chan: Channel, mock: bool = False) -> None:
        self.chan = chan
        self.engine = "rosemary"
        self._mock_requested = bool(mock)
        self.mock = None
        self.bridge_url = None
        self.settings = config.load_settings()
        self.updater = Updater()
        self.internals: Internals | None = None
        self.session = None
        self._session_lock = threading.Lock()
        self._busy = False
        self._cancels = {"scripter": threading.Event(), "exploit": threading.Event()}

    def cancel_agent(self, mode: str | None = None) -> None:
        if mode in self._cancels:
            self._cancels[mode].set()
            return
        for event in self._cancels.values():
            event.set()

    def log(self, text: str, kind: str = "info") -> None:
        message = public_message(text)
        self.chan.event("log", {"kind": kind, "text": message})
        _append_log(kind, message)

    def emit(self, kind: str, **payload) -> None:
        payload = {k: v for k, v in payload.items() if k != "internals"}
        payload["phase"] = kind
        self.chan.event("update", payload)

        if kind == "checking":
            self.log("checking feed", "dim")
        elif kind == "manifest":
            self.log(f"update package: {payload.get('files')} files", "dim")
        elif kind == "profiling":
            self.log("preparing engine", "dim")
        elif kind == "up_to_date":
            self.log("engine up to date", "ok")
        elif kind == "ready":
            self.log("engine updated", "ok")
        elif kind == "error":
            self.log(f"update failed: {payload.get('message')}", "err")

    def summary(self) -> dict | None:
        item = self.internals
        if not item:
            return None
        core = item.profile.get("core", {})
        return {
            "version": item.version,
            "root": str(item.root),
            "core": str(item.core),
            "arch": core.get("arch"),
            "sha256": core.get("sha256"),
            "image_base": core.get("image_base"),
            "routes": item.routes,
            "keys": item.keys,
            "builtins": item.builtins,
            "api_strings": item.api_strings,
            "source_domain": item.profile.get("source_domain"),
            "roblox_version": item.profile.get("roblox_version"),
        }

    def diagnostics(self) -> dict:
        item = self.internals
        lines: list[str] = []
        if item:
            core = item.profile.get("core", {})
            exports = core.get("exports", {})
            exp = ", ".join(f"{n}@0x{e.get('rva', 0):X}" for n, e in exports.items())
            base = core.get("image_base") or 0
            lines += [
                "engine     ready",
                f"image      {core.get('arch', '?')} · base 0x{base:X}",
                f"sha256     {str(core.get('sha256'))[:32]}",
                f"exports    {exp or '-'}",
                f"routes     {' '.join(item.routes)}",
                f"keys       {' '.join(item.keys)}",
                f"builtins   {len(item.builtins)} names, "
                f"{len(item.api_strings)} api strings",
            ]
        else:
            lines = ["engine     not installed"]
        return {"lines": lines, "text": "\n".join(lines)}

    def _internals_from_cached(self) -> Internals | None:
        return self.updater.cached()

    def boot(self) -> None:
        self.log("session started", "dim")
        self.log(f"data {config.data_dir()}", "dim")
        try:
            pruned = agent_store.prune_empty()
            if pruned["removed"]:
                self.log(f"removed {pruned['removed']} empty chat(s)", "dim")
        except Exception as exc:
            self.log(f"session prune failed: {exc}", "warn")
        try:
            workspace.ensure()
            self.log(f"workspace {workspace.root()}", "dim")
        except Exception as exc:
            self.log(f"workspace unavailable: {exc}", "warn")

        if self._mock_requested:
            from .mock import MockBridge
            self.mock = MockBridge()
            self.bridge_url = self.mock.start()
            self.log("mock client ready", "ok")
            try:
                self._ensure_session(quiet=True)
            except Exception as exc:
                self.log(f"attach: {exc}", "warn")
            return

        try:
            self._ensure_session(quiet=True)
        except Exception as exc:
            self.log(f"attach: {exc}", "warn")
            self.log("waiting for a client. open the game, then attach.", "dim")

    def set_internals(self, item: Internals, quiet: bool = False) -> None:
        previous = self.internals.version if self.internals else None
        self.internals = item
        if previous and previous != item.version:
            self.log("engine updated; the new build loads on next run", "warn")
            self.close_session()
        if not quiet:
            self.log("engine ready", "dim")
        self.chan.event("core", self.summary())

    def check_updates(self, force: bool = False) -> dict | None:
        if self.updater is None:
            return None
        item = self.updater.check_and_update(self.emit, force=force)
        if item:
            self.set_internals(item)
        return self.summary()

    def clear_cache(self) -> None:
        self.close_session()
        self.updater.reset()
        self.internals = None
        self.chan.event("core", None)
        self.log("cached engine cleared", "warn")

    def _ensure_session(self, quiet: bool = False):
        with self._session_lock:
            current = self.session
        if current is not None and getattr(current, "ready", False):
            return current
        if self.mock:
            from .core.session import Session
            internals = _MockInternals()
            session = Session(internals, bridge_url=self.bridge_url, log=self._slog)
            session.boot()
            with self._session_lock:
                self.session = session
            if not quiet:
                self.log(f"mock engine ready | {self.bridge_url}", "ok")
            self.chan.event("session", self._session_state(session))
            self.chan.event("clients", {"clients": self._clients(session)})
            return session
        from .core.rosemary import RosemarySession
        session = RosemarySession(self.internals, log=self._slog)
        session.boot()
        with self._session_lock:
            self.session = session
        if not quiet:
            self.log(f"attached to the Roblox client · pid {session.pid}", "ok")
        self.chan.event("session", self._session_state(session))
        self.chan.event("clients", {"clients": self._clients(session)})
        return session

    def _slog(self, message: str, kind: str = "info") -> None:
        text = public_message(message)
        self.log(text, kind)

    def _session_state(self, session) -> dict:
        return {
            "engine": "mock" if self.mock else "injected",
            "ready": bool(getattr(session, "ready", False)),
            "pid": getattr(session, "pid", None),
            "base": getattr(getattr(session, "bridge", None), "base", None),
        }

    def _clients(self, session) -> list[dict]:
        clients = getattr(session, "clients", []) or []
        out = []
        for c in clients:
            cid = c.get("client_id") if c.get("client_id") is not None else c.get("id")
            attached = bool(c.get("attached"))
            if self.mock and cid is not None:
                attached = True
            out.append({
                "client_id": cid,
                "pid": c.get("pid"),
                "state": c.get("state") or c.get("status"),
                "name": c.get("name"),
                "place": c.get("place"),
                "attached": attached,
            })
        return out

    def attach(self) -> dict:
        session = self._ensure_session()
        strategy = getattr(session, "strategy", None)
        if strategy:
            self.log(f"attached · {strategy}", "ok")
        clients = self._clients(session)
        if hasattr(session, "refresh"):
            try:
                session.refresh()
                clients = self._clients(session)
            except Exception as exc:
                self.log(f"refresh failed: {exc}", "warn")
        if clients:
            names = ", ".join(
                (f"{c.get('name') or 'Roblox client'} (pid {c.get('pid')})"
                 if c.get("pid") else str(c.get("name") or "Roblox client"))
                for c in clients[:4])
            self.log(f"attached to Roblox · {len(clients)} client(s): {names}", "ok")
        else:
            self.log("no Roblox client found | open the game, then retry", "warn")
        self.chan.event("clients", {"clients": clients})
        return {"clients": clients, "state": self._session_state(session)}

    def refresh_clients(self) -> dict:
        session = self.session
        if session is None and self.engine == "rosemary":
            try:
                from .core.rosemary import live_pids

                if live_pids():
                    session = self._ensure_session()
            except Exception:
                session = None
        if session is None or not getattr(session, "ready", False):
            return {"clients": [], "state": None}
        try:
            session.refresh()
        except Exception as exc:
            self.log(f"refresh failed: {exc}", "warn")
        clients = self._clients(session)
        self.chan.event("clients", {"clients": clients})
        return {"clients": clients, "state": self._session_state(session)}

    def execute(self, script: str, client_id=None) -> dict:
        if not script.strip():
            return {"ok": False, "message": "nothing to execute"}
        if self._busy:
            return {"ok": False, "message": "already executing"}
        self._busy = True
        try:
            if not self.internals and self.engine != "rosemary" and not self.mock:
                return {"ok": False, "message": "engine not ready, check the connection"}
            session = self._ensure_session()
            if self.settings.get("auto_attach", True):
                try:
                    session.refresh()
                except Exception:
                    pass
            self.log(f"execute | {len(script):,} bytes", "exec")
            ok, message = session.execute(script, client_id)
            message = public_message(message)
            self.log(message, "ok" if ok else "err")
            try:
                session.refresh()
                self.chan.event("clients", {"clients": self._clients(session)})
            except Exception:
                pass
            return {"ok": bool(ok), "message": message}
        finally:
            self._busy = False

    def close_session(self) -> None:
        with self._session_lock:
            session, self.session = self.session, None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass

    @staticmethod
    def _safe_name(name: str) -> str:
        base = os.path.basename(str(name)).strip()
        if not base:
            raise ValueError("empty name")
        if not base.lower().endswith(".lua"):
            base += ".lua"
        return base

    def scripts_list(self) -> dict:
        folder = config.scripts_dir()
        items = []
        for path in sorted(folder.glob("*.lua"), key=lambda p: p.name.lower()):
            try:
                stat = path.stat()
            except OSError:
                continue
            items.append({"name": path.name, "size": stat.st_size,
                          "mtime": stat.st_mtime})
        return {"dir": str(folder), "scripts": items}

    def script_read(self, name: str) -> dict:
        raw = str(name)
        if os.sep in raw or (os.altsep and os.altsep in raw) or ":" in raw:
            path = Path(raw).expanduser().resolve()
        else:
            path = config.scripts_dir() / self._safe_name(raw)
        body = path.read_text(encoding="utf-8")
        return {"name": path.name, "content": body, "path": str(path)}

    def script_write(self, name: str, content: str) -> dict:
        raw = str(name)
        if os.sep in raw or (os.altsep and os.altsep in raw) or ":" in raw:
            path = Path(raw).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path = config.scripts_dir() / self._safe_name(raw)
        path.write_text(content, encoding="utf-8")
        self.settings["last_script"] = str(path)
        config.save_settings(self.settings)
        self.log(f"saved {path.name}", "ok")
        return {"name": path.name, "size": len(content.encode("utf-8")),
                "dir": str(path.parent)}

    def script_delete(self, name: str) -> dict:
        path = config.scripts_dir() / self._safe_name(name)
        path.unlink()
        self.log(f"deleted {path.name}", "dim")
        return {"name": path.name}

    def settings_set(self, key: str, value) -> dict:
        self.settings[key] = value
        config.save_settings(self.settings)
        return dict(self.settings)

    def handle(self, method: str, params: dict):
        if method == "hello":
            return {
                "version": __version__,
                "engine": "mock" if self.mock else "injected",
                "mock": bool(self.mock),
                "platform": platform.system(),
                "python": platform.python_version(),
                "data_dir": str(config.data_dir()),
                "scripts_dir": str(config.scripts_dir()),
                "logs_dir": str(config.data_dir() / "logs"),
                "settings": dict(self.settings),
                "core": self.summary(),
                "session": self._session_state(self.session) if self.session else None,
                "providers": providers.list_providers(),
                "context_window": providers.effective_context(),
            }
        if method == "ping":
            return {"pong": True, "time": time.time()}
        if method == "update.check":
            return self.check_updates(bool(params.get("force")))
        if method == "core.summary":
            return self.summary()
        if method == "core.clear":
            self.clear_cache()
            return None
        if method == "diagnostics":
            return self.diagnostics()
        if method == "attach":
            return self.attach()
        if method == "clients":
            return self.refresh_clients()
        if method == "execute":
            return self.execute(str(params.get("script") or ""),
                                params.get("client_id"))
        if method == "scripts.list":
            return self.scripts_list()
        if method == "scripts.read":
            return self.script_read(params["name"])
        if method == "scripts.write":
            return self.script_write(params["name"], params.get("content") or "")
        if method == "scripts.delete":
            return self.script_delete(params["name"])
        if method == "scripts.dir":
            return {"dir": str(config.scripts_dir())}
        if method == "settings.get":
            return dict(self.settings)
        if method == "settings.set":
            return self.settings_set(params["key"], params.get("value"))
        if method == "context.get":
            try:
                override = int(self.settings.get("context_window") or 0)
            except (TypeError, ValueError):
                override = 0
            return {"tokens": providers.effective_context(),
                    "auto": providers.context_window(),
                    "model": providers.current_model(),
                    "override": override,
                    "source": providers.context_source(),
                    "output": providers.output_limit()}
        if method == "storage.report":
            return storage.report()
        if method == "storage.clear":
            scopes = params.get("scopes") or []
            result = storage.clear(scopes)
            cleared = set(result.get("cleared") or [])
            if "cache" in cleared:
                self.close_session()
                self.internals = None
                self.chan.event("core", None)
            if "settings" in cleared:
                self.settings = config.load_settings()
                self.chan.event("settings", {"settings": dict(self.settings)})
            if "providers" in cleared:
                self.chan.event("providers", providers.list_providers())
            if cleared:
                self.log("cleared local data: " + ", ".join(sorted(cleared)), "warn")
            return result
        if method == "agent.modes":
            return {"modes": [{"id": key, "label": value["label"]}
                              for key, value in agent.AGENTS.items()]}
        if method == "agent.run":
            mode = str(params.get("mode") or "scripter")
            prompt = str(params.get("prompt") or "").strip()
            if not prompt:
                raise ValueError("prompt required")
            sid = params.get("session_id") or agent_store.ensure(mode)
            session = self._ensure_session(quiet=True)
            cancel = self._cancels.get(mode) or self._cancels["scripter"]
            cancel.clear()
            history: list[dict] = []
            if self.settings.get("agent_memory", True):
                try:
                    history = (agent_store.get_session(sid).get("messages")
                               or {}).get(mode) or []
                except Exception:
                    history = []
            agent_store.append(sid, {"role": "user", "text": prompt, "mode": mode}, mode)

            def emit(name: str, payload: dict) -> None:
                out = dict(payload)
                out["mode"] = mode
                self.chan.event(f"agent.{name}", out)
                if name == "tool" and payload.get("state") != "running":
                    agent_store.append(sid, {
                        "role": "tool",
                        "name": payload.get("name"),
                        "detail": payload.get("detail") or "",
                        "state": payload.get("state"),
                        "ms": payload.get("ms"),
                        "hint": payload.get("hint") or "",
                    }, mode)

            try:
                result = agent.run(
                    session, mode, prompt, params.get("provider"),
                    emit=emit,
                    should_stop=lambda: cancel.is_set(),
                    session_id=sid,
                    history=history,
                    workbench=params.get("workbench"),
                )
            except Exception as exc:
                agent_store.append(sid, {"role": "agent",
                                         "text": f"(run failed: {exc})"}, mode)
                raise
            if cancel.is_set():
                result["cancelled"] = True
            else:
                agent_store.append(sid, {"role": "agent", "text": result.get("text", ""),
                                         "thinking": result.get("thinking") or ""}, mode)
            result["session_id"] = sid
            context = int(result.get("context") or 0)
            memory = int(result.get("memory") or 0)
            if memory:
                self.log(f"memory: {memory} earlier messages · "
                         f"{max(1, context // 1000)}k window", "dim")
            return result
        if method == "clipboard.get":
            from .core.game_tools import _clipboard_get

            return {"text": _clipboard_get()}
        if method == "clipboard.set":
            from .core.game_tools import _clipboard_set

            text = str(params.get("text") or "")
            if not text:
                return {"ok": False}
            _clipboard_set(text)
            return {"ok": True, "chars": len(text)}
        if method == "workspace.info":
            return workspace.info()
        if method == "workspace.list":
            return workspace.list_files(str(params.get("folder") or ""))
        if method == "workspace.read":
            return workspace.read(str(params.get("path") or ""))
        if method == "workspace.write":
            return workspace.write(str(params.get("path") or ""),
                                   str(params.get("text") or ""))
        if method == "workspace.delete":
            return workspace.delete(str(params.get("path") or ""))
        if method == "workspace.state":
            return {"state": workspace.state_get(params.get("key"))}
        if method == "workspace.state.set":
            return workspace.state_set(str(params.get("key") or ""), params.get("value"))
        if method == "agent.sessions":
            return agent_store.list_sessions()
        if method == "agent.session.new":
            return agent_store.new_session(str(params.get("mode") or "scripter"))
        if method == "agent.session.get":
            return agent_store.get_session(params.get("id"))
        if method == "agent.session.activate":
            return agent_store.activate(str(params.get("id") or ""))
        if method == "agent.session.clear":
            return agent_store.clear(str(params.get("id") or ""))
        if method == "agent.session.undo":
            sid = str(params.get("id") or "")
            mode = str(params.get("mode") or "scripter")
            keep = params.get("keep")
            if keep is not None:
                try:
                    keep = int(keep)
                except (TypeError, ValueError):
                    keep = None
            try:
                steps = int(params.get("steps") or 1)
            except (TypeError, ValueError):
                steps = 1
            return agent_store.undo(sid, mode, steps=steps, keep=keep)
        if method == "agent.session.delete":
            return agent_store.delete(str(params.get("id") or ""))
        if method == "agent.session.workbench":
            return agent_store.save_workbench(
                str(params.get("id") or ""), str(params.get("mode") or "scripter"),
                str(params.get("code") or ""), params.get("name"))
        if method == "providers.list":
            return providers.list_providers()
        if method == "providers.set":
            pid = str(params.get("id") or "")
            fields = {k: params[k] for k in
                      ("api_key", "base_url", "model", "enabled", "activate")
                      if k in params}
            return providers.set_provider(pid, fields)
        if method == "providers.activate":
            return providers.activate(str(params.get("id") or ""))
        if method == "providers.clear":
            return providers.clear_key(str(params.get("id") or ""))
        if method == "providers.test":
            return providers.test(str(params.get("id") or ""))
        if method == "providers.suggest":
            return providers.suggest()
        if method == "providers.models":
            return providers.models(str(params.get("id") or ""))
        if method == "providers.detect":
            return {"clis": providers.detected_clis()}
        if method == "providers.chat":
            messages = params.get("messages") or []
            if not isinstance(messages, list) or not messages:
                raise ValueError("messages required")
            clean = [{"role": str(m.get("role") or "user"),
                      "content": str(m.get("content") or "")}
                     for m in messages if isinstance(m, dict)]
            return providers.chat(clean, params.get("provider"),
                                  params.get("system"))
        if method == "close":
            self.close_session()
            return {"closed": True}
        raise KeyError(f"unknown method: {method}")

    def shutdown(self) -> None:
        self.close_session()
        if self.mock is not None:
            self.mock.stop()


def serve(mock: bool = False) -> int:
    chan = Channel()
    ctrl = Controller(chan, mock=mock)
    work: queue.Queue = queue.Queue()

    def worker() -> None:
        while True:
            job = work.get()
            if job is None:
                break
            rid, method, params = job
            if method == "__shutdown__":
                break
            if method == "__boot__":
                try:
                    ctrl.boot()
                except Exception as exc:
                    chan.event("log", {"kind": "err",
                                       "text": f"boot failed: {exc}"})
                    chan.event("fatal", {"message": public_message(exc)})
                    if os.environ.get("OPENSPLOIT_SIDECAR_DEBUG"):
                        traceback.print_exc(file=sys.stderr)
                continue
            def run_job(job_rid, job_method, job_params) -> None:
                try:
                    result = ctrl.handle(job_method, job_params)
                    chan.reply(job_rid, result)
                except Exception as exc:
                    message = public_message(exc) or exc.__class__.__name__
                    chan.fail(job_rid, message)
                    ctrl.log(f"{job_method} failed: {message}", "err")
                    if os.environ.get("OPENSPLOIT_SIDECAR_DEBUG"):
                        traceback.print_exc(file=sys.stderr)

            if method in ("agent.run",):
                threading.Thread(target=run_job, args=(rid, method, params or {}),
                                 name=f"agent-{method}", daemon=True).start()
                continue
            run_job(rid, method, params or {})

    work.put((None, "__boot__", {}))
    thread = threading.Thread(target=worker, name="sidecar-worker", daemon=True)
    thread.start()

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                chan.write({"event": "log",
                            "payload": {"kind": "err", "text": "bad json frame"}})
                continue
            if msg.get("event") == "bye":
                break
            rid = msg.get("id")
            method = msg.get("method")
            if not method:
                chan.fail(rid, "missing method")
                continue
            if method == "agent.cancel":
                ctrl.cancel_agent(msg.get("params", {}).get("mode"))
                chan.reply(rid, {"cancelled": True})
                continue
            work.put((rid, method, msg.get("params") or {}))
    except KeyboardInterrupt:
        pass
    finally:
        work.put((None, "__shutdown__", {}))
        thread.join(timeout=30)
        ctrl.shutdown()
    return 0
