from __future__ import annotations

import asyncio
import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.tui.app import OpenSploitApp
from textual.widgets import Static, TabbedContent
from opensploit.tui.widgets import AgentView, Workbench


class FakeSidecar:

    def __init__(self, settings: dict | None = None) -> None:
        self.events: queue.Queue = queue.Queue()
        self.calls: list[tuple[str, dict]] = []
        self.running = True
        self.settings = {"auto_update": True, "auto_attach": True,
                         "active_agent": "scripter"}
        if settings:
            self.settings.update(settings)

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.running = False

    def call(self, method: str, params: dict | None = None, timeout: float = 30):
        params = params or {}
        self.calls.append((method, params))
        if method == "hello":
            return {"ok": True, "active_session": None,
                    "settings": dict(self.settings),
                    "providers": {"active": "fake", "providers": []}}
        if method == "attach":
            return {"clients": [{"client_id": 1, "pid": 1, "name": "Roblox",
                                 "state": "in_game", "attached": True}]}
        if method in ("agent.session.get", "agent.session.activate", "agent.session.new"):
            return {"id": "chat-1", "title": "Session 1", "mode": "scripter",
                    "messages": {"scripter": [], "exploit": []}, "counts": {}}
        if method == "agent.sessions":
            return {"active": "chat-1", "sessions": [
                {"id": "chat-1", "title": "Session 1", "mode": "scripter",
                 "count": 2, "updated": 0, "active": True}]}
        if method == "agent.run":
            mode = params.get("mode", "scripter")
            for index, chunk in enumerate(["## done\n", "- one\n", "- two\n"]):
                self.events.put(("event", "agent.delta",
                                 {"text": chunk, "kind": "content", "mode": mode,
                                  "step": 1}))
            self.events.put(("event", "agent.tool",
                             {"name": "game_info", "state": "ok", "mode": mode,
                              "detail": "snabi · 3 players · place 189707",
                              "hint": "()", "ms": 31}))
            return {"text": "## done\n- one\n- two\n", "steps": [], "agent": mode,
                    "thinking": "weighed the options"}
        if method == "providers.list":
            return {"providers": [
                {"id": "fake", "label": "Fake API", "kind": "openai", "enabled": True,
                 "active": True, "group": "api", "model": "gpt-5.2", "has_key": True},
                {"id": "opencode-cli", "label": "OpenCode", "kind": "cli", "enabled": True,
                 "active": False, "group": "subscription", "model": "", "detected": True},
                {"id": "ollama", "label": "Ollama", "kind": "openai", "enabled": False,
                 "active": False, "group": "local", "model": "", "local": True},
            ]}
        if method == "providers.suggest":
            return {"active": "fake", "configured": True, "needs_model": False,
                    "picks": [{"provider": "fake", "label": "Fake", "kind": "openai",
                               "model": "gpt-5.2", "reason": "api key configured",
                               "active": True, "score": 3}]}
        if method == "providers.models":
            return {"models": ["gpt-5.2", "gpt-5.1", "gpt-4o-2024-08-06"],
                    "detail": "3 models", "current": "gpt-5.1"}
        if method == "providers.set":
            return {"providers": [
                {"id": "fake", "label": "Fake API", "kind": "openai", "enabled": True,
                 "active": True, "group": "api", "model": params.get("model", "gpt-5.2"),
                 "has_key": bool(params.get("api_key"))},
            ]}
        if method == "settings.get":
            return dict(self.settings)
        if method == "settings.set":
            self.settings[params.get("key")] = params.get("value")
            return {"ok": True}
        if method == "context.get":
            return {"tokens": 128_000, "auto": 128_000, "model": "gpt-4o",
                    "override": 0}
        if method == "clients":
            return {"clients": [
                {"client_id": "c1", "name": "Alice", "pid": 10,
                 "state": "in_game", "attached": True},
                {"client_id": "c2", "name": "Bob", "pid": 11,
                 "state": "in_game", "attached": True},
            ]}
        if method == "diagnostics":
            return {"lines": ["engine     ready"], "text": "engine     ready"}
        if method == "storage.report":
            return {"root": "/data/OpenSploit", "total": 2548, "items": [
                {"id": "cache", "label": "cached engine cores",
                 "detail": "2 files", "bytes": 2048},
                {"id": "chats", "label": "chat transcripts",
                 "detail": "1 chats", "bytes": 500},
                {"id": "providers", "label": "provider config & API keys",
                 "detail": "keys are removed", "bytes": 0},
            ]}
        if method == "storage.clear":
            return {"cleared": params.get("scopes") or [],
                    "removed_bytes": 2048, "report": {"root": "/data/OpenSploit",
                                                      "items": [], "total": 500}}
        if method == "core.summary":
            return {"version": "9.9.9"}
        if method == "agent.cancel":
            return {"cancelled": True}
        if method == "scripts.list":
            return {"scripts": [{"name": "hud.lua", "size": 120, "mtime": 0},
                                {"name": "fly.lua", "size": 64, "mtime": 0}]}
        if method == "scripts.read":
            return {"name": params.get("name") or "hud.lua",
                    "content": "-- hud\nprint('loaded')\n", "path": "hud.lua"}
        if method == "scripts.write":
            return {"name": params.get("name") or "saved.lua",
                    "size": len(str(params.get("content") or "")), "dir": "/tmp"}
        return {}

    def notify(self, event: str, payload: dict) -> None:
        self.events.put(("event", event, payload))


async def main() -> int:
    sidecar = FakeSidecar()
    app = OpenSploitApp(sidecar=sidecar)
    failures = 0

    def check(label: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
        if not ok:
            failures += 1

    async with app.run_test(size=(160, 45)) as pilot:
        await pilot.pause(0.6)

        bar = app.query_one("#toolbar")
        check("toolbar has a visible row", bar.content_region.height >= 1,
              str(bar.content_region))
        buttons = [b.label.plain for b in app.query("#toolbar Button")]
        check("toolbar buttons present",
              buttons == ["attach", "run", "stop", "new", "chats", "model",
                          "swap", "logs", "quit"], str(buttons))
        status = app.query_one("#status")
        check("status line has room", status.region.width >= 12,
              str(status.region))
        check("no blank row above buttons",
              bar.content_region.y == bar.region.y, str(bar.region))
        for mode in ("scripter", "exploit"):
            bench_text = app.query_one(f"#code-{mode}").text
            check(f"{mode} workbench starts with hello",
                  "Hello, World!" in bench_text, bench_text[:40])
        from textual.widgets import Button

        created_before = len([c for c in sidecar.calls if c[0] == "agent.session.new"])
        app.query_one("#btn-new", Button).press()
        await pilot.pause(0.6)
        created_after = len([c for c in sidecar.calls if c[0] == "agent.session.new"])
        check("new chat button creates a session", created_after > created_before,
              f"{created_before} -> {created_after}")

        attached_before = len([c for c in sidecar.calls if c[0] == "attach"])
        app.query_one("#btn-attach", Button).press()
        await pilot.pause(0.6)
        check("attach button runs attach",
              len([c for c in sidecar.calls if c[0] == "attach"]) > attached_before)
        status = app.query_one("#status", Static).render()
        shown = status.plain if hasattr(status, "plain") else str(status)
        check("after attach the status names the Roblox client",
              "Roblox" in shown, shown)

        app.query_one("#btn-swap", Button).press()
        await pilot.pause(0.3)
        check("swap button reorders workbenches", app.order[0] == "exploit", str(app.order))

        before_order = list(app.order)
        await pilot.press("ctrl+b")
        await pilot.pause(0.25)
        check("ctrl+b swaps the workbenches", app.order != before_order, str(app.order))
        await pilot.press("ctrl+b")
        await pilot.pause(0.25)
        await pilot.press("ctrl+l")
        await pilot.pause(0.25)
        check("ctrl+l toggles the log pane",
              app.query_one("#logs").has_class("visible"))
        await pilot.press("ctrl+l")
        await pilot.pause(0.25)
        await pilot.press("ctrl+p")
        await pilot.pause(0.9)
        check("ctrl+p opens the provider picker",
              type(app.screen).__name__ == "ProviderPicker",
              type(app.screen).__name__)
        await pilot.press("escape")
        await pilot.pause(0.3)

        tabs = app.query_one(TabbedContent)
        tabs.active = "exploit"
        await pilot.pause(0.6)
        saved_agent = [c for c in sidecar.calls
                       if c[0] == "settings.set"
                       and c[1].get("key") == "active_agent"]
        check("agent choice is saved locally",
              bool(saved_agent) and saved_agent[-1][1].get("value") == "exploit",
              str(saved_agent[-1] if saved_agent else None))
        tabs.active = "scripter"
        await pilot.pause(0.4)

        from opensploit.tui.app import ModelPicker, ProviderPicker

        app.action_model()
        await pilot.pause(1.0)
        picker = app.screen
        check("provider picker opens", isinstance(picker, ProviderPicker),
              type(picker).__name__)
        if isinstance(picker, ProviderPicker):
            labels = [row["label"] for row in picker._rows]
            check("sections present",
                  "SUBSCRIPTION & CLI" in labels and "API KEY PROVIDERS" in labels
                  and "LOCAL ENDPOINTS" in labels, str(labels[:5]))
            index = next(i for i, row in enumerate(picker._rows)
                         if row["kind"] == "provider" and row["id"] == "fake")
            picker._select_provider(picker._rows[index]["provider"])
            picker._open_model_picker()
            await pilot.pause(1.2)
            model_picker = app.screen
            check("model list follows the provider", isinstance(model_picker, ModelPicker),
                  type(model_picker).__name__)
            if isinstance(model_picker, ModelPicker):
                check("models listed newest first", model_picker.models[:3] ==
                      ["gpt-5.2", "gpt-5.1", "gpt-4o-2024-08-06"],
                      str(model_picker.models[:3]))
                check("suggestions appear above the full list",
                      any(row["kind"] == "suggest" for row in model_picker._rows),
                      str([r["kind"] for r in model_picker._rows[:3]]))
                model_picker.dismiss({"action": "model", "model": "gpt-5.2"})
                await pilot.pause(0.8)
                sets = [c for c in sidecar.calls if c[0] == "providers.set"]
                check("choosing a model persists it",
                      bool(sets) and sets[-1][1].get("model") == "gpt-5.2",
                      str(sets[-1] if sets else None))
                if isinstance(app.screen, ProviderPicker):
                    app.screen.dismiss(None)
                    await pilot.pause(0.6)

        labels = [tab.label.plain for tab in app.query("Tab")]
        check("agent tabs read exploiter", "exploiter" in labels and "exploit" not in labels,
              str(labels))

        busy_view = app.query_one("#agent-exploit", AgentView)
        busy_view.set_busy(True)
        busy_view.tick_busy()
        await pilot.pause(0.15)
        line = busy_view.query_one("#promptstate-exploit", Static)
        text = line.render()
        shown = text.plain if hasattr(text, "plain") else str(text)
        check("busy line has a spinner and a label",
              any(ch in shown for ch in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏") and "exploiter working" in shown,
              shown)
        busy_view.set_busy(False)

        check("two workbenches", len(app.query(Workbench)) == 2)
        check("two agent panes", len(app.query(AgentView)) == 2)
        editors = app.query("TextArea")
        check("two editors", len(editors) == 2, str(len(editors)))

        prompt = app.query_one("#prompt-scripter")
        prompt.focus()
        prompt.value = "hello agent"
        await pilot.press("enter")
        await pilot.pause(1.2)

        view = app.query_one("#agent-scripter", AgentView)
        texts = [str(entry.get("text") or "") for entry in view.entries]
        check("user message shown", "hello agent" in texts, str(texts)[:80])
        tool_rows = [e for e in view.entries if e.get("role") == "tool"]
        check("tool card recorded", len(tool_rows) == 1,
              str(tool_rows)[:80])
        detail = str(tool_rows[0].get("detail")) if tool_rows else ""
        check("tool summary is text, not json", "place 189707" in detail, detail)
        answers = [e for e in view.entries if e.get("role") == "agent"]
        check("answer appended", any("done" in (e.get("text") or "") for e in answers),
              str(answers)[:80])

        from opensploit.tui.widgets import ThoughtBlock

        blocks = list(view.transcript.query(ThoughtBlock))
        check("thought block is stored collapsed",
              bool(blocks) and blocks[0].collapsed,
              f"{len(blocks)} blocks")
        if blocks:
            blocks[0].collapsed = False
            check("thought block expands on toggle", blocks[0].collapsed is False)
        view.buffer("", "live reasoning while streaming")
        view.render_stream(force=True)
        await pilot.pause(0.2)
        check("live thinking is collapsed",
              view._thought is not None and view._thought.collapsed,
              type(view._thought).__name__)
        before_tool = len(list(view.transcript.query(ThoughtBlock)))
        view.reset_stream(keep_thought=True)
        view.add_tool({"name": "game_info", "state": "ok", "detail": "3 players"})
        view.reset_stream(keep_thought=True)
        await pilot.pause(0.2)
        after_tool = len(list(view.transcript.query(ThoughtBlock)))
        check("reasoning survives tool calls", after_tool == before_tool,
              f"{before_tool} -> {after_tool}")
        view.buffer("Checking the player list first.\n"
                    '{"action": "tool", "tool": "game_info", "args": {}}', "")
        view.flush_stream()
        prose = [str(e.get("text") or "") for e in view.entries
                 if e.get("role") == "agent"]
        check("prose before a tool call is kept",
              "Checking the player list first." in prose, str(prose)[-120:])
        check("tool json is not kept as prose",
              not any('"action"' in text for text in prose), str(prose)[-120:])
        live = view._thought
        view.finish_answer("the answer after tools",
                           thinking="live reasoning while streaming")
        await pilot.pause(0.3)
        kept = list(view.transcript.query(ThoughtBlock))
        check("finished turn adds no duplicate block", len(kept) == after_tool,
              f"{after_tool} -> {len(kept)}")
        label = getattr(live._body.render(), "plain", "") if live else ""
        check("finished turn block holds the answer's reasoning",
              "live reasoning" in label, label[:60])
        check("reasoning still collapsed once the turn ends",
              live is not None and live.collapsed)
        check("reasoning block is still mounted after the turn",
              live is not None and live.is_mounted)
        view.reset_stream()
        app._open_session({"id": "persisted", "title": "persisted", "messages": {
            "scripter": [{"role": "agent", "text": "persisted answer",
                          "thinking": "stored reasoning"}],
            "exploit": []}})
        await pilot.pause(0.8)
        persisted = list(view.transcript.query(ThoughtBlock))
        check("persisted thinking renders collapsed",
              bool(persisted) and persisted[0].collapsed,
              f"{len(persisted)} blocks")

        ran = [call for call in sidecar.calls if call[0] == "agent.run"]
        check("agent.run called once", len(ran) == 1, str(ran)[:80])
        check("agent.run carried the mode", ran and ran[0][1].get("mode") == "scripter")
        check("agent.run carries the workbench buffer",
              bool(ran) and "Hello, World!" in str(ran[0][1].get("workbench") or ""),
              str(ran[0][1].get("workbench"))[:60] if ran else "")

        from opensploit.tui.app import ModelPicker, ProviderPicker

        app.query_one("#btn-model", Button).press()
        await pilot.pause(0.8)
        check("provider picker is a modal", isinstance(app.screen, ProviderPicker),
              type(app.screen).__name__)
        app.query_one("#btn-chats", Button).press()
        await pilot.pause(0.3)
        check("a second dialog is refused", isinstance(app.screen, ProviderPicker),
              type(app.screen).__name__)
        picker = app.screen
        index = next((i for i, row in enumerate(picker._rows)
                      if row["kind"] == "provider" and row["id"] == "fake"), None)
        check("provider row found", index is not None, str(picker._rows[:3]))
        if index is not None:
            picker._select_provider(picker._rows[index]["provider"])
            picker._open_model_picker()
            await pilot.pause(1.0)
            check("model picker follows", isinstance(app.screen, ModelPicker),
                  type(app.screen).__name__)
            if isinstance(app.screen, ModelPicker):
                filt = app.screen.query_one("#model-filter")
                filt.value = "gpt"
                await pilot.pause(0.4)
                await pilot.press("enter")
                await pilot.pause(0.8)
        check("dialog closes after choosing", app.screen.__class__.__name__ == "Screen",
              app.screen.__class__.__name__)
        chosen = [c for c in sidecar.calls if c[0] == "providers.set"]
        check("filtered choice applies a model",
              bool(chosen) and chosen[-1][1].get("model", "").startswith("gpt"),
              str(chosen[-1] if chosen else None))

        check("stream is inside the transcript",
              view._stream is not None and view._stream.parent is view.transcript)
        check("empty state cleared after a message", view._empty is None)

        from opensploit.tui.widgets import partial_json_text

        check("half-streamed JSON renders its answer text",
              partial_json_text('{"action":"final","text":"## live\\n- one')
              == "## live\n- one")
        check("tool JSON has no answer text",
              partial_json_text('{"action":"tool","tool":"x"}') is None)

        app._open_session({"id": "with-bench", "title": "with-bench",
                           "messages": {"scripter": [], "exploit": []},
                           "workbench": {
                               "scripter": {"code": "-- restored\nprint(1)",
                                            "name": "saved.lua"},
                               "exploit": {"code": "", "name": None}}})
        await pilot.pause(0.8)
        check("workbench code restored from the chat",
              app.query_one("#code-scripter").text == "-- restored\nprint(1)",
              app.query_one("#code-scripter").text[:40])
        check("workbench name restored from the chat",
              app.query_one("#workbench-scripter", Workbench).filename == "saved.lua",
              str(app.query_one("#workbench-scripter", Workbench).filename))
        check("empty workbench falls back to the starter",
              "Hello, World!" in app.query_one("#code-exploit").text,
              app.query_one("#code-exploit").text[:40])

        prompt.focus()
        await pilot.press("up")
        await pilot.pause(0.15)
        check("up recalls the last prompt", prompt.value == "hello agent",
              prompt.value)
        prompt.value = ""

        app.query_one("#code-scripter").focus()
        await pilot.press("ctrl+s")
        await pilot.pause(0.3)
        from opensploit.tui.app import PromptModal, ScriptModal

        check("save dialog opens", isinstance(app.screen, PromptModal),
              type(app.screen).__name__)
        if isinstance(app.screen, PromptModal):
            app.screen.query_one("#prompt-value").value = "smoke.lua"
            await pilot.press("enter")
            await pilot.pause(0.8)
        writes = [c for c in sidecar.calls if c[0] == "scripts.write"]
        check("save writes through the engine",
              bool(writes) and writes[-1][1].get("name") == "smoke.lua",
              str(writes[-1] if writes else None))

        await pilot.press("ctrl+o")
        await pilot.pause(0.8)
        check("open dialog opens", isinstance(app.screen, ScriptModal),
              type(app.screen).__name__)
        if isinstance(app.screen, ScriptModal):
            await pilot.press("enter")
            await pilot.pause(0.9)
        reads = [c for c in sidecar.calls if c[0] == "scripts.read"]
        check("open reads through the engine", bool(reads), str(reads[-1] if reads else None))
        check("opened script lands in the editor",
              "print('loaded')" in app.query_one("#code-scripter").text)

        app._event_agent_workbench({"mode": "scripter", "code": "print('bench')"})
        await pilot.pause(0.3)
        check("agent writes land in the workbench",
              "print('bench')" in app.query_one("#code-scripter").text)
        meta = app.query_one("#meta-scripter", Static).render()
        meta_text = meta.plain if hasattr(meta, "plain") else str(meta)
        check("workbench footer marks agent edits", "agent" in meta_text, meta_text)
        app._event_agent_workbench({"mode": "scripter", "code": "print('bench')\nprint('two')",
                                    "origin": "edit", "line": 2})
        await pilot.pause(0.2)
        check("in-place edits update the buffer",
              "print('two')" in app.query_one("#code-scripter").text)

        app.query_one("#workbench-scripter", Workbench).mark_saved()
        app.action_new_chat()
        await pilot.pause(1.0)
        check("new chat resets a clean workbench",
              "Hello, World!" in app.query_one("#code-scripter").text,
              app.query_one("#code-scripter").text[:40])
        check("new chat resets both workbenches",
              "Hello, World!" in app.query_one("#code-exploit").text,
              app.query_one("#code-exploit").text[:40])
        app.query_one("#code-scripter").load_text("-- keep me")
        app.action_new_chat()
        await pilot.pause(1.0)
        check("new chat starts a fresh workbench",
              "Hello, World!" in app.query_one("#code-scripter").text,
              app.query_one("#code-scripter").text[:40])

        app.query_one("#code-scripter").focus()
        await pilot.press("ctrl+comma")
        await pilot.pause(0.9)
        from opensploit.tui.app import ClientsModal, SettingsModal

        check("settings dialog opens", isinstance(app.screen, SettingsModal),
              type(app.screen).__name__)
        if isinstance(app.screen, SettingsModal):
            await pilot.press("enter")
            await pilot.pause(0.5)
        sets = [c for c in sidecar.calls if c[0] == "settings.set"]
        check("settings toggle reaches the engine", bool(sets), str(sets[-1] if sets else None))
        if isinstance(app.screen, SettingsModal):
            app.screen.action_close()
        await pilot.pause(0.3)

        app.action_settings()
        await pilot.pause(0.9)
        from opensploit.tui.app import StorageModal

        if isinstance(app.screen, SettingsModal):
            app.screen._activate({"key": "local_data"})
        await pilot.pause(0.8)
        check("local data dialog opens", isinstance(app.screen, StorageModal),
              type(app.screen).__name__)
        if isinstance(app.screen, StorageModal):
            check("only caches are selected by default",
                  app.screen.selected == {"cache"}, str(app.screen.selected))
            app.screen.action_wipe()
            await pilot.pause(0.5)
            from opensploit.tui.app import ConfirmModal as ClearConfirm

            check("clearing local data asks first",
                  isinstance(app.screen, ClearConfirm), type(app.screen).__name__)
            await pilot.press("y")
            await pilot.pause(1.2)
        wipes = [c for c in sidecar.calls if c[0] == "storage.clear"]
        check("clear sends the selected scopes",
              bool(wipes) and wipes[-1][1].get("scopes") == ["cache"],
              str(wipes[-1] if wipes else None))
        if isinstance(app.screen, SettingsModal):
            app.screen.action_close()
        await pilot.pause(0.3)

        await pilot.press("ctrl+t")
        await pilot.pause(0.9)
        check("client picker opens", isinstance(app.screen, ClientsModal),
              type(app.screen).__name__)
        if isinstance(app.screen, ClientsModal):
            await pilot.press("enter")
            await pilot.pause(0.4)
        check("choosing a client sets the target", app.active_client == "c1",
              str(app.active_client))
        status = app.query_one("#status", Static).render()
        shown = status.plain if hasattr(status, "plain") else str(status)
        check("status names the attached client", "Alice" in shown, shown)
        app.run_worker(lambda: app._execute("print('targeted')"), thread=True)
        await pilot.pause(0.6)
        execs = [c for c in sidecar.calls if c[0] == "execute"]
        check("execute carries the selected client",
              bool(execs) and execs[-1][1].get("client_id") == "c1",
              str(execs[-1] if execs else None))

        await pilot.press("ctrl+p")
        await pilot.pause(0.9)
        if type(app.screen).__name__ == "ProviderPicker":
            current = app.screen
            fake = next((row["provider"] for row in current._rows
                         if row["kind"] == "provider" and row["id"] == "fake"), None)
            if fake is not None:
                current._select_provider(fake)
                await pilot.pause(0.2)
            current.action_focus_key()
            await pilot.pause(0.3)
            field = current.query_one("#input-api-key")
            check("key field is masked", bool(field.password))
            field.value = "sk-test-123"
            await pilot.pause(0.2)
            current._save_key_for_current()
            await pilot.pause(1.2)
            keys = [c for c in sidecar.calls if c[0] == "providers.set"
                    and c[1].get("api_key")]
            check("api key reaches the engine", bool(keys),
                  str(keys[-1] if keys else None))
            current.action_close()
            await pilot.pause(0.4)
            await pilot.pause(0.3)

        app._busy_modes.add("scripter")
        app._set_running(True)
        await pilot.pause(0.2)
        check("toolbar shows the running state",
              app.query_one("#toolbar").has_class("running"))
        app.action_stop()
        await pilot.pause(0.6)
        check("stop cancels the agent",
              any(c[0] == "agent.cancel" for c in sidecar.calls))

        sidecar.calls.clear()
        app._last_escape = 0.0
        await pilot.press("escape")
        await pilot.pause(0.2)
        check("one escape does not stop the agent",
              not any(c[0] == "agent.cancel" for c in sidecar.calls))
        check("one escape arms the stop", app._last_escape > 0)
        await pilot.press("escape")
        await pilot.pause(0.6)
        check("double escape stops the agent",
              any(c[0] == "agent.cancel" for c in sidecar.calls))
        check("stop disarms after firing", app._last_escape == 0.0)

        await pilot.press("escape")
        await pilot.pause(1.4)
        await pilot.press("escape")
        await pilot.pause(0.4)
        check("escape outside the window does not stop",
              len([c for c in sidecar.calls if c[0] == "agent.cancel"]) == 1)
        app._busy_modes.clear()
        app._set_running(False)

        app.query_one("#code-scripter").load_text("-- unsaved edit\nprint('x')")
        await pilot.pause(0.3)
        app._flush_workbenches()
        await pilot.pause(0.3)
        from opensploit.tui.app import ConfirmModal

        flushed = [c for c in sidecar.calls if c[0] == "agent.session.workbench"
                   and "unsaved edit" in str(c[1].get("code") or "")]
        check("quit flushes the workbench into the chat", bool(flushed),
              str(flushed)[-90:])
        check("quit no longer prompts about unsaved work",
              isinstance(app.screen, ConfirmModal) is False,
              type(app.screen).__name__)
        app.query_one("#code-scripter").load_text("-- saved again\n")

        for _ in range(2):
            for button in ("btn-logs", "btn-swap", "btn-attach", "btn-new"):
                app.query_one(f"#{button}", Button).press()
                await pilot.pause(0.2)
        check("rapid button presses survive",
              app.screen.__class__.__name__ == "Screen", app.screen.__class__.__name__)

        before = len([c for c in sidecar.calls if c[0] == "agent.run"])
        prompt.focus()
        prompt.value = "/chats"
        await pilot.press("enter")
        await pilot.pause(0.4)
        after = len([c for c in sidecar.calls if c[0] == "agent.run"])
        check("slash commands stay local", before == after, f"{before} -> {after}")
        await pilot.press("escape")

    narrow = OpenSploitApp(sidecar=FakeSidecar(settings={"active_agent": "exploit"}))
    async with narrow.run_test(size=(88, 30)) as pilot:
        await pilot.pause(1.4)
        bar = narrow.query_one("#toolbar")
        check("narrow window trims buttons",
              "hidden-swap" in bar.classes and "hidden-logs" in bar.classes,
              str(sorted(bar.classes)))
        status = narrow.query_one("#status")
        check("status still readable when narrow", status.region.width >= 12,
              str(status.region))
        check("narrow window stacks the panes",
              "stacked" in narrow.screen.classes, str(sorted(narrow.screen.classes)))
        check("body switches to a vertical layout",
              "vertical" in str(narrow.query_one("#body").styles.layout).lower(),
              str(narrow.query_one("#body").styles.layout))
        check("saved agent tab is restored",
              narrow.query_one(TabbedContent).active == "exploit",
              str(narrow.query_one(TabbedContent).active))

    print("all checks passed" if failures == 0 else f"{failures} failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
