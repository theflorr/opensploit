from __future__ import annotations

import threading
import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (Button, Footer, Input, ListItem, ListView, RichLog,
                             Static, TabbedContent, TabPane, TextArea)

from .rpc import Sidecar
from .widgets import AgentView, MODE_LABEL, Workbench

INK = "#E8E2D9"
INK_DIM = "#A79E93"
INK_MUTED = "#7A7269"
INK_FAINT = "#5E574F"
AMBER = "#D08A47"
GREEN = "#A8B5A0"
RED = "#C05F4A"
YELLOW = "#C9A227"


def _tokens_label(value) -> str:
    number = int(value or 0)
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f}M".replace(".0M", "M")
    if number >= 1000:
        return f"{number / 1000:.0f}k"
    return str(number)


def _human_bytes(value) -> str:
    number = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if number < 1024 or unit == "GB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return "0 B"

STARTER_LUA = 'print("Hello, World!")\n'

CSS = """
Screen {
    background: #0A0908;
    color: #E8E2D9;
}


#toolbar {
    height: 2;              
    background: #0D0C0B;
    border-bottom: solid #201C19;
    padding: 0 1;
}
#toolbar Button {
    min-width: 0;
    width: auto;
    height: 1;
    border: none;
    margin: 0;
    padding: 0 1;
    background: #131110;
    color: #8B837A;
    text-style: none;
}
#toolbar Button:hover {
    background: #1A1715;
    color: #E8E2D9;
}
#toolbar Button:focus {
    background: #221C16;
    color: #F2ECE2;
    text-style: bold;
}
#toolbar Button.-active {
    background: #1E1712;
    color: #D08A47;
}
#btn-run { color: #D08A47; }
#btn-stop { display: none; color: #C05F4A; }
#toolbar.running #btn-stop { display: block; }
#brand {
    width: auto;
    padding: 0 2 0 0;
    content-align: left middle;
    color: #D08A47;
    text-style: bold;
}
#status {
    width: 1fr;
    min-width: 14;
    padding-left: 2;
    content-align: right middle;
    color: #6B645C;
}
#toolbar.hidden-swap #btn-swap,
#toolbar.hidden-logs #btn-logs,
#toolbar.hidden-model #btn-model,
#toolbar.hidden-brand #brand { display: none; }


#body { height: 1fr; }
#workspace { width: 40%; min-width: 30; background: #0A0908; }
#agents {
    width: 60%;
    background: #0A0908;
    border-left: solid #171310;
}

Screen.stacked #body { layout: vertical; }
Screen.stacked #workspace { width: 1fr; height: 1fr; min-height: 10; }
Screen.stacked #agents {
    width: 1fr;
    height: 1fr;
    border-left: none;
    border-top: solid #171310;
}


.workbench { height: 1fr; }
.workbench-bar {
    height: 1;
    background: #0D0C0B;
    color: #6B645C;
    padding: 0 1;
}
.workbench-title { width: auto; color: #6B645C; text-style: bold; }
.workbench-hint { width: auto; color: #4A443E; }
.workbench-hint:hover { color: #D08A47; }
.workbench:focus-within .workbench-title { color: #D08A47; }
.workbench-foot {
    height: 1;
    background: #0A0908;
    color: #4A443E;
    padding: 0 1;
    text-align: right;
}
.spacer { width: 1fr; }
.editor {
    height: 1fr;
    background: #0A0908;
    color: #DDD6CB;
    padding: 0 0 0 1;
}
.editor:focus { background: #0C0B09; }
TextArea > .text-area--cursor-line { background: #14110E; }
TextArea > .text-area--selection { background: #2A2116; }


.agent { height: 1fr; padding: 0 1 0 1; background: #0A0908; }
.transcript {
    height: 1fr;
    overflow-y: auto;
    scrollbar-size-vertical: 1;
    scrollbar-color: #171310;
    scrollbar-color-hover: #2A2320;
    scrollbar-background: #0A0908;
}
.who { height: 1; margin: 1 0 0 0; }
.message { margin: 0; }
.message.user {
    background: #12100D;
    border-left: thick #D08A47;
    padding: 0 1;
    margin: 0 1 0 0;
}
.empty {
    height: 1fr;
    content-align: center middle;
    color: #5E574F;
    padding: 1 2;
}
.streaming { min-height: 0; padding: 0 1 0 0; background: transparent; }
.prompt-hint { height: 1; color: #5C554E; padding: 0 1; }


.transcript * { background: transparent; }
.transcript Markdown { background: transparent; }
.transcript MarkdownFence { background: #100E0C; }
.transcript MarkdownTable { background: #100E0C; }
.transcript Static { background: transparent; }
.transcript ListView { background: transparent; }
.transcript .message.user { background: #12100D; }


.thought {
    width: 1fr;
    height: auto;
    background: #100E0C;
    border-top: none;
    padding: 0;
    margin: 0 1 0 0;
}
.thought CollapsibleTitle {
    background: #100E0C;
    color: #7A7269;
    height: 1;
    padding: 0 1;
    text-style: none;
}
.thought CollapsibleTitle:hover {
    background: #17140F;
    color: #D08A47;
}
.thought Contents {
    background: #100E0C;
    padding: 0 1 1 2;
}
.thought-body {
    color: #7A7269;
    text-style: italic;
}

Input {
    dock: bottom;
    height: 3;
    margin-top: 0;
    background: #100E0C;
    color: #E8E2D9;
    border: round #241F1B;
    padding: 0 1;
}
Input:focus {
    border: round #6B4A2A;
    background: #17140F;
}
Input > .input--placeholder { color: #57504A; }


TabbedContent { height: 1fr; }
Tabs {
    background: #0A0908;
    border-bottom: solid #171310;
}
Tab {
    background: #0A0908;
    color: #6B645C;
    padding: 0 2;
    text-style: none;
}
Tab.-active {
    color: #D08A47;
    text-style: bold underline;
    background: #141110;
}
Tab:hover { color: #E8E2D9; }
TabPane { padding: 0; }
ContentSwitcher { background: #0A0908; }


#logs {
    height: 30%;
    min-height: 5;
    max-height: 12;
    background: #0A0908;
    border-top: solid #201C19;
    display: none;
    padding: 0 1;
}
#logs.visible { display: block; }

Footer {
    background: #0D0C0B;
    color: #6B645C;
}
Footer > .footer--key {
    background: #171310;
    color: #A79E93;
}
Footer > .footer--description { color: #6B645C; }

ProviderPicker, ModelPicker, SessionModal, ScriptModal, PromptModal,
ClientsModal, SettingsModal, DiagnosticsModal, ConfirmModal, StorageModal {
    align: center middle;
    background: #050403 70%;
}
SessionModal > Vertical,
ScriptModal > Vertical, PromptModal > Vertical, ClientsModal > Vertical,
SettingsModal > Vertical, DiagnosticsModal > Vertical, ConfirmModal > Vertical,
StorageModal > Vertical {
    width: 90%;
    max-width: 84;
    height: auto;
    max-height: 80%;
    border: round #2A2320;
    background: #100E0C;
    padding: 1 2;
}
ProviderPicker > Vertical {
    width: 95%;
    max-width: 114;
    height: 86%;
    max-height: 86%;
    border: round #382E27;
    background: #100E0C;
    padding: 1 2;
}
ModelPicker > Vertical {
    width: 90%;
    max-width: 92;
    height: 82%;
    max-height: 82%;
    border: round #382E27;
    background: #100E0C;
    padding: 1 2;
}
#provider-topbar {
    height: 3;
    border-bottom: solid #201C18;
    margin-bottom: 0;
    align-vertical: middle;
}
#provider-main-title {
    width: auto;
    margin-right: 2;
}
#provider-main-subtitle {
    width: 1fr;
    color: #6B645C;
}
#provider-split {
    height: 1fr;
    margin-top: 1;
}
#provider-sidebar {
    width: 38;
    height: 1fr;
    border-right: solid #201C18;
    padding-right: 1;
}
#provider-details {
    width: 1fr;
    height: 1fr;
    padding-left: 2;
    padding-right: 1;
}
#detail-title {
    margin-top: 0;
    margin-bottom: 0;
}
#detail-badges {
    margin-top: 0;
    margin-bottom: 1;
}
#detail-desc {
    margin-bottom: 1;
}
.detail-section-title {
    color: #D08A47;
    text-style: bold;
    margin-top: 1;
    margin-bottom: 0;
    border-top: solid #1C1814;
    padding-top: 0;
}
.detail-field-row {
    height: 3;
    margin-top: 0;
    margin-bottom: 1;
    align-vertical: middle;
}
.detail-field-row .modal-input {
    width: 1fr;
    margin-right: 1;
}
.modal-input {
    dock: none;
    height: 3;
    background: #14110F;
    border: round #2A231E;
    color: #E8E2D9;
    padding: 0 1;
}
.modal-input:focus {
    border: round #D08A47;
    background: #1A1612;
}
.ui-btn {
    min-width: 10;
    height: 3;
    padding: 0 1;
    margin-right: 1;
    background: #171412;
    color: #B5ACA0;
    border: round #2D251F;
}
.ui-btn:hover {
    background: #241D17;
    border: round #D08A47;
    color: #FFF;
}
.ui-btn:focus {
    background: #282018;
    border: round #D08A47;
}
.ui-btn.-primary {
    background: #3B2412;
    border: round #D08A47;
    color: #EBB67B;
    text-style: bold;
}
.ui-btn.-primary:hover {
    background: #4E3018;
    color: #FFF;
}
.ui-btn.-success {
    background: #192617;
    border: round #487842;
    color: #A8B5A0;
}
.ui-btn.-danger {
    background: #2A1513;
    border: round #883028;
    color: #E87A6C;
}
#provider-footer-bar, #model-footer-bar {
    height: 3;
    margin-top: 1;
    border-top: solid #201C18;
    padding-top: 0;
    align-vertical: middle;
}
.footer-hints {
    color: #5E574F;
    width: 1fr;
}
#test-status-display {
    width: 1fr;
    padding-left: 1;
}
DiagnosticsModal > Vertical { height: 80%; max-width: 100; }
#diagnostics-body { height: 1fr; }
ListView { background: #100E0C; height: 1fr; }
ListItem { padding: 0 1; }
ListItem.-highlight { background: #1A1613; }
ListView:focus ListItem.-highlight { background: #241C15; }


Markdown { background: transparent; padding: 0; margin: 0; }
MarkdownH1 { color: #F2ECE2; text-style: bold; margin: 1 0 0 0; }
MarkdownH2 { color: #D08A47; text-style: bold; margin: 1 0 0 0; }
MarkdownH3 { color: #DDD6CB; text-style: bold; }
MarkdownH4, MarkdownH5, MarkdownH6 { color: #A79E93; text-style: bold; }
MarkdownBullet { color: #A8B5A0; }
MarkdownBlockQuote { color: #A79E93; text-style: italic; }
MarkdownLink { color: #D08A47; text-style: underline; }
MarkdownFence {
    background: #121010;
    border-left: thick #33291F;
    padding: 0 1;
}
MarkdownTable { background: #100E0C; }
MarkdownHorizontalRule { color: #221D19; }
MarkdownParagraph { margin: 0 0 1 0; }
"""


class Toolbar(Horizontal):

    def on_button_pressed(self, event: Button.Pressed) -> None:
        app = self.app
        name = str(event.button.id or "").removeprefix("btn-")
        handler = getattr(app, f"action_{name}", None)
        if handler is None:
            handler = {
                "new": app.action_new_chat,
                "chats": app.action_chats,
                "attach": app.action_attach,
                "run": app.action_run,
                "providers": app.action_providers,
                "model": app.action_model,
                "swap": app.action_swap,
                "logs": app.action_toggle_logs,
                "quit": app.action_quit,
            }.get(name)
        if handler:
            handler()


class ProviderPicker(ModalScreen[dict | None]):

    BINDINGS = [
        Binding("escape", "close", "Close", priority=True),
        Binding("ctrl+t", "test", "Test Connection"),
        Binding("ctrl+k", "focus_key", "Edit Key"),
        Binding("ctrl+b", "focus_url", "Edit URL"),
        Binding("ctrl+e", "toggle", "Toggle Enable"),
    ]
    TITLE = {"subscription": "SUBSCRIPTION & CLI", "api": "API KEY PROVIDERS", "local": "LOCAL ENDPOINTS"}

    def __init__(self, providers: list[dict]) -> None:
        super().__init__()
        self.providers = list(providers)
        self._rows: list[dict] = []
        self._current: dict | None = None
        self._filter_needle: str = ""

    def compose(self) -> ComposeResult:
        with Vertical():
            with Horizontal(id="provider-topbar"):
                yield Static(Text("AI PROVIDERS & MODELS", style=f"bold {AMBER}"), id="provider-main-title")
                yield Static(Text("Configure API keys, models & endpoints without guesswork", style=INK_MUTED), id="provider-main-subtitle")

            with Horizontal(id="provider-split"):
                with Vertical(id="provider-sidebar"):
                    yield Input(placeholder="Search providers...", id="provider-filter", classes="modal-input")
                    yield ListView(id="provider-list")

                with VerticalScroll(id="provider-details"):
                    yield Static("", id="detail-title")
                    yield Static("", id="detail-badges")
                    yield Static("", id="detail-desc")

                    with Horizontal(classes="detail-field-row", id="row-provider-actions"):
                        yield Button("Set as Active Provider", id="btn-set-active", classes="ui-btn -primary")
                        yield Button("Toggle Enable", id="btn-toggle-enable", classes="ui-btn")

                    yield Static("MODEL SELECTION", classes="detail-section-title")
                    yield Static("", id="detail-model-display")
                    with Horizontal(classes="detail-field-row"):
                        yield Input(placeholder="Type custom model name...", id="input-model", classes="modal-input")
                        yield Button("Apply", id="btn-apply-model", classes="ui-btn")
                        yield Button("Browse Models...", id="btn-browse-models", classes="ui-btn -primary")

                    yield Static("API KEY & CREDENTIALS", classes="detail-section-title", id="hdr-api-credentials")
                    yield Static("", id="detail-key-status")
                    with Horizontal(classes="detail-field-row", id="row-api-key"):
                        yield Input(placeholder="Paste API key here...", password=True, id="input-api-key", classes="modal-input")
                        yield Button("Save Key", id="btn-save-key", classes="ui-btn -success")
                        yield Button("Clear Key", id="btn-clear-key", classes="ui-btn -danger")

                    yield Static("BASE URL (ENDPOINT)", classes="detail-section-title", id="hdr-endpoint")
                    with Horizontal(classes="detail-field-row", id="row-endpoint"):
                        yield Input(placeholder="https://...", id="input-base-url", classes="modal-input")
                        yield Button("Save URL", id="btn-save-url", classes="ui-btn")
                        yield Button("Reset", id="btn-reset-url", classes="ui-btn")

                    yield Static("CONNECTION & STATUS TEST", classes="detail-section-title")
                    with Horizontal(classes="detail-field-row"):
                        yield Button("Test Connection", id="btn-test-connection", classes="ui-btn -primary")
                        yield Static("", id="test-status-display")

            with Horizontal(id="provider-footer-bar"):
                yield Static(Text("arrows select provider | enter browse models | tab navigate | esc close", style=INK_FAINT), classes="footer-hints")
                yield Button("Close", id="btn-close-modal", classes="ui-btn")

    def on_mount(self) -> None:
        self._fill("")
        try:
            self.query_one("#provider-filter", Input).focus()
        except Exception:
            pass

    def _fill(self, needle: str, keep_id: str | None = None) -> None:
        self._filter_needle = needle
        needle = needle.lower().strip()
        rows: list[dict] = []
        for group in ("subscription", "api", "local"):
            members = [row for row in self.providers if row.get("group") == group]
            members.sort(key=lambda row: (not row.get("active"), not row.get("enabled"), row["label"].lower()))
            if not members:
                continue
            if needle and not any(needle in row["label"].lower() or needle in row["id"].lower()
                                  or needle in (row.get("model") or "").lower() for row in members):
                continue
            rows.append({"kind": "header", "label": self.TITLE.get(group, group.upper())})
            for row in members:
                if needle and (needle not in row["label"].lower() and needle not in row["id"].lower()
                              and needle not in (row.get("model") or "").lower()):
                    continue
                if row.get("active"):
                    state = "active"
                elif row.get("enabled"):
                    state = "ready"
                elif row.get("kind") == "cli" and row.get("ide_only"):
                    state = "app only"
                elif row.get("kind") == "cli" and not row.get("detected"):
                    state = "not installed"
                elif row.get("kind") != "cli" and not row.get("has_key") and not row.get("local"):
                    state = "needs key"
                else:
                    state = "off"
                rows.append({
                    "kind": "provider",
                    "id": row["id"],
                    "label": row["label"],
                    "provider": row,
                    "state": state,
                })
        self._rows = rows
        view = self.query_one("#provider-list", ListView)
        view.clear()
        target_index = None
        for index, row in enumerate(rows):
            if row["kind"] == "header":
                view.append(ListItem(Static(Text(row["label"], style=f"bold {AMBER}"))))
            else:
                p = row["provider"]
                state = row["state"]
                item_text = Text()
                if p.get("active"):
                    item_text.append("* ", style=f"bold {AMBER}")
                    item_text.append(f"{p['label']:<18}", style=f"bold {INK}")
                    item_text.append(f" [ACTIVE]", style=f"bold {AMBER}")
                else:
                    bullet = "* " if p.get("enabled") and (p.get("has_key") or p.get("local") or p.get("detected")) else "  "
                    color = GREEN if state == "ready" else (YELLOW if state == "needs key" else INK_MUTED)
                    item_text.append(bullet, style=color)
                    item_text.append(f"{p['label']:<18}", style=INK)
                    state_label = f" [{state.upper()}]"
                    item_text.append(state_label, style=color)

                view.append(ListItem(Static(item_text)))
                if keep_id and row["id"] == keep_id:
                    target_index = index
                elif target_index is None and p.get("active"):
                    target_index = index

        if target_index is None:
            target_index = self._first_provider_index()

        if target_index is not None and 0 <= target_index < len(self._rows):
            view.index = target_index
            self._select_provider(self._rows[target_index]["provider"])
        elif self._rows:
            view.index = 0

    def _first_provider_index(self) -> int:
        for index, row in enumerate(self._rows):
            if row["kind"] == "provider":
                return index
        return 0

    def _select_provider(self, p: dict) -> None:
        self._current = p

        title_text = Text()
        title_text.append(p.get("label", p.get("id")), style=f"bold {INK}")
        title_text.append(f"  ({p.get('id')})", style=INK_MUTED)
        self.query_one("#detail-title", Static).update(title_text)

        badges = Text()
        if p.get("active"):
            badges.append(" ACTIVE ", style=f"bold {AMBER} on #2C1B0C")
            badges.append(" ")
        else:
            badges.append(" INACTIVE ", style=f"{INK_MUTED} on #181512")
            badges.append(" ")

        if p.get("enabled"):
            badges.append(" ENABLED ", style=f"bold {GREEN} on #142214")
            badges.append(" ")
        else:
            badges.append(" DISABLED ", style=f"{RED} on #241412")
            badges.append(" ")

        kind = str(p.get("kind", ""))
        group = str(p.get("group", ""))
        badges.append(f" [{group.upper()} · {kind.upper()}] ", style=f"{INK_DIM} on #1B1714")
        self.query_one("#detail-badges", Static).update(badges)

        desc = p.get("note") or ""
        docs = p.get("docs") or ""
        desc_text = Text()
        if desc:
            desc_text.append(desc, style=INK_DIM)
        if docs:
            if desc:
                desc_text.append(" · ", style=INK_MUTED)
            desc_text.append(docs, style=f"underline {AMBER}")
        self.query_one("#detail-desc", Static).update(desc_text)

        btn_active = self.query_one("#btn-set-active", Button)
        if p.get("active"):
            btn_active.label = "Current Active Provider"
            btn_active.disabled = True
        else:
            btn_active.label = "Set as Active Provider"
            btn_active.disabled = False

        btn_enable = self.query_one("#btn-toggle-enable", Button)
        btn_enable.label = "Disable Provider" if p.get("enabled") else "Enable Provider"

        cur_model = p.get("model") or "(default)"
        model_text = Text()
        model_text.append("Current: ", style=INK_MUTED)
        model_text.append(cur_model, style=f"bold {GREEN}")
        self.query_one("#detail-model-display", Static).update(model_text)
        self.query_one("#input-model", Input).value = p.get("model") or ""

        is_cli = p.get("kind") == "cli"
        is_local = bool(p.get("local"))
        key_status = self.query_one("#detail-key-status", Static)
        key_input = self.query_one("#input-api-key", Input)
        key_save_btn = self.query_one("#btn-save-key", Button)
        key_clear_btn = self.query_one("#btn-clear-key", Button)

        if is_cli:
            detected = p.get("detected")
            if detected:
                key_status.update(Text("CLI tool is detected and authenticated via its local environment", style=GREEN))
            else:
                key_status.update(Text("CLI tool not found in PATH (install it to use)", style=RED))
            key_input.disabled = True
            key_save_btn.disabled = True
            key_clear_btn.disabled = True
        elif is_local:
            key_status.update(Text("Local instance - no API key required", style=INK_MUTED))
            key_input.disabled = True
            key_save_btn.disabled = True
            key_clear_btn.disabled = True
        else:
            key_input.disabled = False
            key_save_btn.disabled = False
            if p.get("has_key"):
                key_status.update(Text("API Key is saved and active", style=GREEN))
                key_clear_btn.disabled = False
            else:
                key_status.update(Text("No API key configured (paste key below and click Save)", style=YELLOW))
                key_clear_btn.disabled = True
        key_input.value = ""

        base_input = self.query_one("#input-base-url", Input)
        base_input.value = p.get("base_url") or ""

        self.query_one("#test-status-display", Static).update(Text("Ready to test connection", style=INK_FAINT))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "provider-filter":
            self._fill(event.value, keep_id=self._current.get("id") if self._current else None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        input_id = event.input.id
        if input_id == "provider-filter":
            try:
                self.query_one("#provider-list", ListView).focus()
            except Exception:
                pass
        elif input_id == "input-model":
            self._apply_model_input()
        elif input_id == "input-api-key":
            self._save_key_for_current()
        elif input_id == "input-base-url":
            self._save_url_for_current()

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        index = event.list_view.index
        if index is not None and 0 <= index < len(self._rows):
            row = self._rows[index]
            if row["kind"] == "provider":
                self._select_provider(row["provider"])

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        if index is not None and 0 <= index < len(self._rows):
            row = self._rows[index]
            if row["kind"] == "provider":
                self._select_provider(row["provider"])
                self._open_model_picker()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "btn-set-active":
            self._activate_current()
        elif btn_id == "btn-toggle-enable":
            self._toggle_enable_current()
        elif btn_id == "btn-apply-model":
            self._apply_model_input()
        elif btn_id == "btn-browse-models":
            self._open_model_picker()
        elif btn_id == "btn-save-key":
            self._save_key_for_current()
        elif btn_id == "btn-clear-key":
            self._clear_key_for_current()
        elif btn_id == "btn-save-url":
            self._save_url_for_current()
        elif btn_id == "btn-reset-url":
            self._reset_url_for_current()
        elif btn_id == "btn-test-connection":
            self._test_current_provider()
        elif btn_id == "btn-close-modal":
            self.dismiss(None)

    def _test_current_provider(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]
        status_widget = self.query_one("#test-status-display", Static)
        status_widget.update(Text("Testing connection...", style=AMBER))

        def run_test() -> None:
            try:
                res = self.app.sidecar.call("providers.test", {"id": pid}, timeout=60) or {}
                ok = bool(res.get("ok"))
                detail = str(res.get("detail") or "")
                if ok:
                    msg = Text(f"Connected: {detail}", style=GREEN)
                else:
                    msg = Text(f"Failed: {detail}", style=RED)
            except Exception as exc:
                msg = Text(f"Error: {exc}", style=RED)

            self.app.call_from_thread(lambda: status_widget.update(msg))

        self.run_worker(run_test, thread=True)

    def _save_key_for_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]
        key = self.query_one("#input-api-key", Input).value.strip()
        if not key:
            self.app.notify("Please enter an API key", severity="warning", timeout=2)
            return

        def run_save() -> None:
            try:
                res = self.app.sidecar.call("providers.set", {"id": pid, "api_key": key}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                self.app.call_from_thread(self.app.notify, "API key saved successfully!", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error saving key: {exc}", severity="error", timeout=3)

        self.run_worker(run_save, thread=True)

    def _clear_key_for_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]

        def run_clear() -> None:
            try:
                res = self.app.sidecar.call("providers.clear", {"id": pid}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                self.app.call_from_thread(self.app.notify, "API key removed", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error clearing key: {exc}", severity="error", timeout=3)

        self.run_worker(run_clear, thread=True)

    def _save_url_for_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]
        url = self.query_one("#input-base-url", Input).value.strip()

        def run_save() -> None:
            try:
                res = self.app.sidecar.call("providers.set", {"id": pid, "base_url": url or None}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                self.app.call_from_thread(self.app.notify, "Base URL updated", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error updating URL: {exc}", severity="error", timeout=3)

        self.run_worker(run_save, thread=True)

    def _reset_url_for_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]

        def run_reset() -> None:
            try:
                res = self.app.sidecar.call("providers.set", {"id": pid, "base_url": None}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                self.app.call_from_thread(self.app.notify, "Base URL reset to default", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error resetting URL: {exc}", severity="error", timeout=3)

        self.run_worker(run_reset, thread=True)

    def _activate_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]

        def run_activate() -> None:
            try:
                res = self.app.sidecar.call("providers.activate", {"id": pid}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                label = f"{self._current.get('label', pid)}: {self._current.get('model') or 'default'}"
                self.app.call_from_thread(self.app.set_status, label, True)
                self.app.call_from_thread(self.app.log_line, f"active provider: {label}", "ok")
                self.app.call_from_thread(self.app.notify, f"Active provider set to {self._current.get('label', pid)}", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error activating: {exc}", severity="error", timeout=3)

        self.run_worker(run_activate, thread=True)

    def _toggle_enable_current(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]
        new_state = not self._current.get("enabled", False)

        def run_toggle() -> None:
            try:
                res = self.app.sidecar.call("providers.set", {"id": pid, "enabled": new_state}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                state_str = "enabled" if new_state else "disabled"
                self.app.call_from_thread(self.app.notify, f"{self._current.get('label', pid)} {state_str}", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error toggling provider: {exc}", severity="error", timeout=3)

        self.run_worker(run_toggle, thread=True)

    def _apply_model_input(self) -> None:
        if not self._current:
            return
        val = self.query_one("#input-model", Input).value.strip()
        self._apply_model(val)

    def _apply_model(self, model_name: str) -> None:
        if not self._current:
            return
        pid = self._current["id"]

        def run_set() -> None:
            try:
                res = self.app.sidecar.call("providers.set", {"id": pid, "model": model_name}) or {}
                self.app.sidecar.call("providers.activate", {"id": pid})
                self.app.call_from_thread(self._on_provider_updated, pid, res)
                label = f"{self._current.get('label', pid)}: {model_name or 'default'}"
                self.app.call_from_thread(self.app.set_status, label, True)
                self.app.call_from_thread(self.app.log_line, f"model: {label}", "ok")
                self.app.call_from_thread(self.app.notify, f"Model set to {model_name or 'default'}", timeout=2)
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Error setting model: {exc}", severity="error", timeout=3)

        self.run_worker(run_set, thread=True)

    def _open_model_picker(self) -> None:
        if not self._current:
            return
        pid = self._current["id"]
        cur_prov = self._current

        def fetch_models() -> None:
            try:
                detail = self.app.sidecar.call("providers.models", {"id": pid}) or {}
                models = detail.get("models") or []
                current = str(detail.get("current") or cur_prov.get("model") or "")
                picks = (self.app.sidecar.call("providers.suggest") or {}).get("picks") or []
            except Exception as exc:
                self.app.call_from_thread(self.app.notify, f"Failed fetching models: {exc}", severity="error")
                return

            def on_picked(choice: dict | None) -> None:
                if not choice:
                    return
                if choice.get("action") == "model":
                    model_val = choice.get("model", "")
                    self._apply_model(model_val)
                    self.dismiss(None)
                elif choice.get("action") == "suggest":
                    sug_pid = choice.get("provider")
                    if sug_pid:
                        self._activate_provider_id(sug_pid)

            self.app.call_from_thread(
                lambda: self.app.push_screen(ModelPicker(cur_prov, models, current, picks), on_picked)
            )

        self.run_worker(fetch_models, thread=True)

    def _activate_provider_id(self, pid: str) -> None:
        def run_act() -> None:
            try:
                res = self.app.sidecar.call("providers.activate", {"id": pid}) or {}
                self.app.call_from_thread(self._on_provider_updated, pid, res)
            except Exception:
                pass
        self.run_worker(run_act, thread=True)

    def _on_provider_updated(self, pid: str, res: dict) -> None:
        provs = res.get("providers")
        if provs:
            self.providers = list(provs)
            self.app.providers_cache = self.providers
        self._fill(self._filter_needle, keep_id=pid)

    def action_close(self) -> None:
        self.dismiss(None)

    def action_test(self) -> None:
        self._test_current_provider()

    def action_focus_key(self) -> None:
        try:
            self.query_one("#input-api-key", Input).focus()
        except Exception:
            pass

    def action_focus_url(self) -> None:
        try:
            self.query_one("#input-base-url", Input).focus()
        except Exception:
            pass

    def action_toggle(self) -> None:
        self._toggle_enable_current()


class ModelPicker(ModalScreen[dict | None]):

    BINDINGS = [
        Binding("escape", "close", "Close", priority=True),
    ]

    def __init__(self, provider: dict, models: list[str], current: str,
                 suggestions: list[dict] | None = None) -> None:
        super().__init__()
        self.provider = provider
        self.models = models
        self.current = current
        self.suggestions = suggestions or []
        self._rows: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            title = Text()
            title.append("CHOOSE MODEL", style=f"bold {AMBER}")
            title.append(f"   {self.provider.get('label', '')}", style=f"bold {INK}")
            if self.current:
                title.append(f"   (current: {self.current})", style=GREEN)
            yield Static(title)
            yield Static(Text("Select a model or type any custom model name below:", style=INK_MUTED))
            yield Input(placeholder="Search models or type custom name...", id="model-filter", classes="modal-input")
            yield ListView(id="model-list")
            with Horizontal(id="model-footer-bar"):
                yield Static(Text("enter select · esc cancel", style=INK_FAINT), classes="footer-hints")
                yield Button("Select", id="btn-select-model", classes="ui-btn -primary")
                yield Button("Cancel", id="btn-cancel-model", classes="ui-btn")

    def on_mount(self) -> None:
        self._fill("")
        try:
            self.query_one("#model-filter", Input).focus()
        except Exception:
            pass

    def _fill(self, needle: str) -> None:
        needle_raw = needle.strip()
        needle = needle_raw.lower()
        rows: list[dict] = []
        if not needle:
            rows.append({"kind": "back", "label": "<-- back to providers", "value": ""})
            if self.suggestions:
                rows.append({"kind": "header", "label": "SUGGESTED MODELS", "value": ""})
                for pick in self.suggestions:
                    rows.append({
                        "kind": "suggest",
                        "provider": pick.get("provider"),
                        "label": f"* {pick.get('label', pick.get('provider')):<24} {pick.get('model') or '-':<26} {pick.get('reason', '')}",
                        "value": pick.get("model") or "",
                    })
                rows.append({"kind": "header", "label": "ALL AVAILABLE MODELS", "value": ""})
            rows.append({"kind": "model", "label": "(provider default)", "value": ""})
        else:
            rows.append({"kind": "model", "label": f"Use custom model: \"{needle_raw}\"", "value": needle_raw})

        matching = [name for name in self.models if not needle or needle in name.lower()]
        for name in matching[:150]:
            if name == self.current:
                label = f"* {name} (active)"
                style = GREEN
            else:
                label = f"  {name}"
                style = INK_DIM
            rows.append({"kind": "model", "label": label, "value": name, "style": style})

        hidden = len(matching) - min(len(matching), 150)
        if hidden > 0:
            rows.append({"kind": "note", "label": f"... and {hidden} more matching models (type more to narrow down)", "value": ""})

        self._rows = rows
        view = self.query_one("#model-list", ListView)
        view.clear()
        for row in rows:
            kind = row["kind"]
            if kind == "header":
                view.append(ListItem(Static(Text(row["label"], style=f"bold {AMBER}"))))
            elif kind == "back":
                view.append(ListItem(Static(Text(row["label"], style=INK_MUTED))))
            elif kind == "suggest":
                view.append(ListItem(Static(Text(row["label"], style=YELLOW))))
            elif kind == "note":
                view.append(ListItem(Static(Text(row["label"], style=INK_FAINT))))
            else:
                st = row.get("style", INK)
                view.append(ListItem(Static(Text(row["label"], style=st))))
        view.index = 0 if rows else None

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "model-filter":
            self._fill(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._choose(self.query_one("#model-list", ListView).index or 0)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        self._choose(index if index is not None else 0)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "btn-select-model":
            index = self.query_one("#model-list", ListView).index
            self._choose(index if index is not None else 0)
        elif btn_id == "btn-cancel-model":
            self.dismiss(None)

    def _choose(self, index: int) -> None:
        if not self._rows or index < 0 or index >= len(self._rows):
            return
        row = self._rows[index]
        if row["kind"] == "back":
            self.dismiss({"action": "back"})
            return
        if row["kind"] == "suggest":
            self.dismiss({"action": "suggest", "provider": row["provider"]})
        elif row["kind"] == "model":
            self.dismiss({"action": "model", "model": row["value"]})

    def action_close(self) -> None:
        self.dismiss(None)


class SessionModal(ModalScreen[dict | None]):
    def __init__(self, sessions: list[dict]) -> None:
        super().__init__()
        self.session_rows = sessions

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("CHATS", style=f"bold {AMBER}"))
            if self.session_rows:
                yield ListView(*[
                    ListItem(Static(Text(
                        f"{str(row.get('title') or 'untitled'):<14} "
                        f"{MODE_LABEL.get(row.get('mode', 'scripter'), 'scripter'):<10} "
                        f"{row.get('count', 0):>3} msg", style=INK_MUTED)))
                    for row in self.session_rows
                ], id="session-list")
            else:
                yield Static(Text("no chats yet - ctrl+n starts one", style=INK_FAINT))
                yield ListView(id="session-list")
            yield Static(Text("enter open · n new · d delete · esc close",
                              style=INK_FAINT))

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        if index is None or index < 0 or index >= len(self.session_rows):
            return
        self.dismiss({"action": "open", "id": self.session_rows[index]["id"]})

    def key_n(self) -> None:
        self.dismiss({"action": "new"})

    def key_d(self) -> None:
        index = self.query_one("#session-list", ListView).index
        if index is None or index >= len(self.session_rows):
            return
        self.dismiss({"action": "delete", "id": self.session_rows[index]["id"]})

    def key_escape(self) -> None:
        self.dismiss(None)


class UndoModal(ModalScreen[dict | None]):
    def __init__(self, rows: list[dict]) -> None:
        super().__init__()
        self.rows = rows

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("UNDO - revert to a message", style=f"bold {AMBER}"))
            if self.rows:
                yield ListView(*[
                    ListItem(Static(Text(
                        f"{row['label']:<7} {row['snippet']}", style=INK_MUTED)))
                    for row in self.rows
                ], id="undo-list")
            else:
                yield Static(Text("nothing to undo", style=INK_FAINT))
                yield ListView(id="undo-list")
            yield Static(Text("enter revert here · esc cancel", style=INK_FAINT))

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        if index is None or index < 0 or index >= len(self.rows):
            return
        self.dismiss({"index": self.rows[index]["index"]})

    def key_escape(self) -> None:
        self.dismiss(None)


class PromptModal(ModalScreen[str | None]):

    def __init__(self, title: str, label: str = "name", initial: str = "",
                 *, password: bool = False, hint: str = "") -> None:
        super().__init__()
        self._title = title
        self._label = label
        self._initial = initial
        self._password = password
        self._hint = hint

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self._title, style=f"bold {AMBER}"))
            yield Static(Text(self._label, style=INK_MUTED))
            yield Input(value=self._initial, id="prompt-value",
                        placeholder=self._label, password=self._password)
            yield Static(Text(self._hint or "enter accept · esc cancel",
                              style=INK_FAINT))

    def on_mount(self) -> None:
        field = self.query_one("#prompt-value", Input)
        field.focus()
        field.cursor_position = len(field.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        value = event.value.strip()
        self.dismiss(value or None)

    def key_escape(self) -> None:
        self.dismiss(None)

    async def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.dismiss(None)


class ScriptModal(ModalScreen[dict | None]):

    BINDINGS = [Binding("ctrl+d", "delete", "delete", priority=True),
                Binding("ctrl+r", "rename", "rename", priority=True)]

    def __init__(self, scripts: list[dict]) -> None:
        super().__init__()
        self.scripts = scripts
        self._rows: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("OPEN SCRIPT", style=f"bold {AMBER}"))
            yield Input(placeholder="filter scripts", id="script-filter")
            yield ListView(id="script-list")
            yield Static(Text("enter open · ctrl+r rename · ctrl+d delete · esc",
                              style=INK_FAINT))

    def on_mount(self) -> None:
        self._fill("")
        self.query_one("#script-filter", Input).focus()

    def _fill(self, needle: str) -> None:
        needle = needle.lower()
        self._rows = [row for row in self.scripts
                      if not needle or needle in str(row.get("name", "")).lower()]
        view = self.query_one("#script-list", ListView)
        view.clear()
        if not self._rows:
            view.append(ListItem(Static(Text("no saved scripts yet", style=INK_FAINT))))
            view.index = None
            return
        for row in self._rows:
            name = str(row.get("name") or "?")
            size = int(row.get("size") or 0)
            view.append(ListItem(Static(Text(f"{name:<32} {size:>6} B",
                                            style=INK_MUTED))))
        view.index = 0

    def on_input_changed(self, event: Input.Changed) -> None:
        self._fill(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._choose(self.query_one("#script-list", ListView).index or 0)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        self._choose(index if index is not None else 0)

    def _choose(self, index: int) -> None:
        if not self._rows or index < 0 or index >= len(self._rows):
            return
        self.dismiss({"name": self._rows[index].get("name")})

    def _current(self) -> str | None:
        index = self.query_one("#script-list", ListView).index
        if index is None or not self._rows or index >= len(self._rows):
            return None
        return str(self._rows[index].get("name") or "") or None

    def action_delete(self) -> None:
        name = self._current()
        if name:
            self.dismiss({"action": "delete", "name": name})

    def action_rename(self) -> None:
        name = self._current()
        if name:
            self.dismiss({"action": "rename", "name": name})

    def key_escape(self) -> None:
        self.dismiss(None)

    async def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.dismiss(None)


class ClientsModal(ModalScreen[dict | None]):

    BINDINGS = [Binding("ctrl+r", "refresh", "refresh", priority=True)]

    def __init__(self, clients: list[dict], active=None) -> None:
        super().__init__()
        self.clients = clients
        self.active = active
        self._rows = list(clients)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("CLIENTS", style=f"bold {AMBER}"))
            yield ListView(id="client-list")
            yield Static(Text("enter target · ctrl+r refresh · esc close",
                              style=INK_FAINT))

    def on_mount(self) -> None:
        view = self.query_one("#client-list", ListView)
        if not self._rows:
            view.append(ListItem(Static(Text(
                "no Roblox clients - attach first (ctrl+a)", style=INK_FAINT))))
            view.index = None
            return
        for row in self._rows:
            cid = row.get("client_id")
            name = str(row.get("name") or "Roblox")
            pid = row.get("pid")
            state = str(row.get("state") or ("attached" if row.get("attached")
                                             else "not attached"))
            mark = "*" if cid == self.active else " "
            label = f"{mark} {name:<20} {str(pid or '-'):>8}  {state}"
            style = AMBER if cid == self.active else INK_MUTED
            view.append(ListItem(Static(Text(label, style=style))))
        view.index = 0
        view.focus()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        if index is None or index < 0 or index >= len(self._rows):
            return
        self.dismiss({"client_id": self._rows[index].get("client_id")})

    def action_refresh(self) -> None:
        self.dismiss({"action": "refresh"})

    def key_escape(self) -> None:
        self.dismiss(None)

    async def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.dismiss(None)


class DiagnosticsModal(ModalScreen[None]):

    BINDINGS = [Binding("escape", "close", "close"),
                Binding("ctrl+c", "copy", "copy")]

    def __init__(self, text: str, subtitle: str = "") -> None:
        super().__init__()
        self._text = text
        self._subtitle = subtitle

    def compose(self) -> ComposeResult:
        with Vertical():
            title = Text("DIAGNOSTICS", style=f"bold {AMBER}")
            if self._subtitle:
                title.append(f"   {self._subtitle}", style=INK_MUTED)
            yield Static(title)
            with VerticalScroll(id="diagnostics-body"):
                yield Static(Text(self._text or "(empty)", style=INK_MUTED))
            yield Static(Text("ctrl+c copy · esc close", style=INK_FAINT))

    def action_copy(self) -> None:
        try:
            self.app.copy_to_clipboard(self._text)
            self.app.notify("diagnostics copied", timeout=2)
        except Exception:
            pass

    def action_close(self) -> None:
        self.dismiss(None)


class SettingsModal(ModalScreen[None]):

    BINDINGS = [Binding("escape", "close", "close")]

    def __init__(self, info: dict) -> None:
        super().__init__()
        self.info = info
        self._rows: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("SETTINGS", style=f"bold {AMBER}"))
            yield ListView(id="settings-list")
            yield Static(Text("enter toggle / run · esc close", style=INK_FAINT))

    def on_mount(self) -> None:
        self._fill()
        try:
            self.query_one("#settings-list", ListView).focus()
        except Exception:
            pass

    def _fill(self, keep: int | None = None) -> None:
        settings = self.info.get("settings") or {}
        core = self.info.get("core") or {}
        version = self.info.get("version") or "?"
        engine = self.info.get("engine") or "?"
        python = self.info.get("python") or "?"
        data_dir = self.info.get("data_dir") or ""
        context = self.info.get("context") or {}
        window = int(context.get("tokens") or 0)
        override = int(context.get("override") or 0)
        source = str(context.get("source") or "table")
        window_label = f"{_tokens_label(window)} tokens" if window else "unknown"
        if override:
            window_label += " · override"
        elif source == "provider":
            window_label += " · provider"
        elif source == "catalog":
            window_label += " · catalog"
        else:
            window_label += " · estimate"

        rows: list[dict] = [
            {"key": "auto_update", "label": "check for updates on launch",
             "value": "on" if settings.get("auto_update", True) else "off"},
            {"key": "auto_attach", "label": "refresh clients before executing",
             "value": "on" if settings.get("auto_attach", True) else "off"},
            {"key": "agent_memory", "label": "remember earlier turns in a chat",
             "value": "on" if settings.get("agent_memory", True) else "off"},
            {"kind": "header", "label": "ENGINE"},
            {"key": "context_window", "label": "agent context window",
             "value": window_label},
            {"key": "update_now", "label": "check for updates now",
             "value": str(core.get("version") or "not installed")},
            {"key": "cache_clear", "label": "clear cached internals", "value": ""},
            {"key": "diagnostics", "label": "view diagnostics", "value": ""},
            {"kind": "header", "label": "DATA"},
            {"key": "local_data", "label": "local data & reset",
             "value": _human_bytes((self.info.get("storage") or {}).get("total"))},
            {"kind": "header", "label": "ABOUT"},
            {"key": "about", "label": f"OpenSploit {version} · {engine} · python {python}",
             "value": ""},
            {"key": "data", "label": "copy data folder", "value": data_dir},
        ]
        self._rows = rows
        view = self.query_one("#settings-list", ListView)
        index = keep if keep is not None else view.index
        view.clear()
        for row in rows:
            if row.get("kind") == "header":
                view.append(ListItem(Static(Text(row["label"],
                                                style=f"bold {INK_FAINT}"))))
                continue
            label = Text(f"{row['label']:<38}", style=INK_MUTED)
            label.append(f"{row.get('value') or ''}", style=AMBER)
            view.append(ListItem(Static(label)))
        if rows:
            view.index = max(0, min(index or 0, len(rows) - 1))

    def _current(self) -> dict | None:
        index = self.query_one("#settings-list", ListView).index
        if index is None or index < 0 or index >= len(self._rows):
            return None
        return self._rows[index]

    def _refresh(self) -> None:
        try:
            keep = self.query_one("#settings-list", ListView).index
        except Exception:
            keep = None
        self._fill(keep)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = event.list_view.index
        if index is None or index < 0 or index >= len(self._rows):
            return
        self._activate(self._rows[index])

    def _activate(self, row: dict) -> None:
        key = (row or {}).get("key")
        if not key:
            return
        if key in ("auto_update", "auto_attach", "agent_memory"):
            settings = self.info.setdefault("settings", {})
            value = not bool(settings.get(key, True))
            settings[key] = value
            self.app.set_setting(key, value)
            self._refresh()
        elif key == "update_now":
            self.app.start_update()
            self.app.notify("checking the feed", timeout=2)
        elif key == "context_window":
            context = self.info.get("context") or {}
            window = int(context.get("tokens") or 0)
            override = int(context.get("override") or 0)
            self.dismiss(None)
            self.app.call_after_refresh(
                lambda: self.app.edit_context_window(window, override))
        elif key == "cache_clear":
            self.app.clear_cache()
        elif key == "diagnostics":
            self.app.open_diagnostics()
        elif key == "local_data":
            self.dismiss(None)
            self.app.call_after_refresh(self.app.open_storage)
        elif key == "data":
            try:
                self.app.copy_to_clipboard(self.info.get("data_dir") or "")
                self.app.notify("data folder copied", timeout=2)
            except Exception:
                pass

    def note_update(self, payload: dict) -> None:
        phase = str(payload.get("phase") or "")
        for row in self._rows:
            if row.get("key") == "update_now":
                if phase == "progress":
                    row["value"] = f"{float(payload.get('pct') or 0):.0f}%"
                elif phase == "up_to_date":
                    row["value"] = f"{payload.get('version') or ''} · current"
                elif phase == "ready":
                    row["value"] = f"{payload.get('version') or ''} · updated"
                elif phase == "error":
                    row["value"] = "failed"
                elif phase:
                    row["value"] = phase
                self._refresh()
                break

    def action_close(self) -> None:
        self.dismiss(None)


class StorageModal(ModalScreen[dict | None]):

    BINDINGS = [Binding("space", "toggle", "toggle", priority=True),
                Binding("a", "all", "all", priority=True),
                Binding("enter", "wipe", "wipe", priority=True),
                Binding("escape", "close", "close")]

    def __init__(self, report: dict) -> None:
        super().__init__()
        self.report = report or {}
        self.items = [dict(item) for item in (report or {}).get("items") or []]
        self.selected = {item["id"] for item in self.items
                         if item.get("id") == "cache"}

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("LOCAL DATA", style=f"bold {AMBER}"))
            yield Static(Text(str(self.report.get("root") or ""), style=INK_FAINT))
            yield ListView(id="storage-list")
            yield Static(Text("space toggle · a all · enter clear · esc close",
                              style=INK_FAINT))

    def on_mount(self) -> None:
        self._fill()
        try:
            self.query_one("#storage-list", ListView).focus()
        except Exception:
            pass

    def _fill(self, keep: int | None = None) -> None:
        view = self.query_one("#storage-list", ListView)
        index = keep if keep is not None else view.index
        view.clear()
        for item in self.items:
            mark = "[x]" if item["id"] in self.selected else "[ ]"
            style = AMBER if item["id"] in self.selected else INK_MUTED
            label = Text(f"{mark} {item['label']:<32}", style=style)
            label.append(f"{item.get('detail') or '':>12}", style=INK_FAINT)
            label.append(f"{_human_bytes(item.get('bytes')):>12}", style=INK_FAINT)
            view.append(ListItem(Static(label)))
        if self.items:
            view.index = max(0, min(index or 0, len(self.items) - 1))

    def _current(self) -> dict | None:
        index = self.query_one("#storage-list", ListView).index
        if index is None or index < 0 or index >= len(self.items):
            return None
        return self.items[index]

    def action_toggle(self) -> None:
        item = self._current()
        if item is None:
            return
        ident = item["id"]
        if ident in self.selected:
            self.selected.discard(ident)
        else:
            self.selected.add(ident)
        self._fill()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self.action_toggle()

    def action_all(self) -> None:
        if len(self.selected) == len(self.items):
            self.selected.clear()
        else:
            self.selected = {item["id"] for item in self.items}
        self._fill()

    def action_wipe(self) -> None:
        if not self.selected:
            self.app.notify("select something to clear", severity="warning", timeout=2)
            return
        self.dismiss({"scopes": [item["id"] for item in self.items
                                 if item["id"] in self.selected]})

    def action_close(self) -> None:
        self.dismiss(None)


class ConfirmModal(ModalScreen[bool]):

    BINDINGS = [Binding("y", "yes", "yes"), Binding("n", "no", "no"),
                Binding("escape", "no", "no")]

    def __init__(self, title: str, message: str, confirm: str = "delete") -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._confirm = confirm

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self._title, style=f"bold {RED}"))
            yield Static(Text(self._message, style=INK_MUTED))
            yield Static(Text(f"y {self._confirm} · n / esc cancel",
                              style=INK_FAINT))

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class OpenSploitApp(App):
    CSS = CSS
    TITLE = "OpenSploit"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+r", "run", "run"),
        Binding("ctrl+s", "save", "save"),
        Binding("ctrl+o", "open", "open"),
        Binding("ctrl+a", "attach", "attach"),
        Binding("ctrl+n", "new_chat", "new"),
        Binding("ctrl+g", "chats", "chats"),
        Binding("ctrl+p", "providers", "providers"),
        Binding("ctrl+t", "clients", "target"),
        Binding("ctrl+comma", "settings", "settings"),
        Binding("ctrl+b", "swap", "swap"),
        Binding("ctrl+l", "toggle_logs", "logs"),
        Binding("ctrl+q", "quit", "quit"),
        Binding("ctrl+enter", "run", "run", show=False),
        Binding("f5", "run", "run", show=False),
        Binding("escape", "escape", "stop", show=False),
    ]
    ESC_WINDOW = 1.2
    THEME = Theme(
        name="opensploit",
        primary=AMBER,
        secondary=GREEN,
        accent=AMBER,
        warning=YELLOW,
        error=RED,
        success=GREEN,
        foreground=INK,
        background="#0A0908",
        surface="#0A0908",
        panel="#100E0C",
        dark=True,
    )

    def __init__(self, sidecar: Sidecar | None = None) -> None:
        super().__init__()
        self.sidecar = sidecar or Sidecar()
        self.order: list[str] = ["scripter", "exploit"]
        self.session_id: str | None = None
        self.attached = False
        self._dirty: set[str] = set()
        self._stream_mark: dict[str, int] = {"scripter": 0, "exploit": 0}
        self._busy_modes: set[str] = set()
        self._history: dict[str, list[str]] = {"scripter": [], "exploit": []}
        self._hist_pos: dict[str, int] = {"scripter": 0, "exploit": 0}
        self.script_names: dict[str, str] = {}
        self._bench_timers: dict[str, object] = {}
        self._bench_ready = False
        self._engine_down = False
        self._attaching = False
        self._booted = False
        self._last_escape = 0.0
        self.hello: dict = {}
        self.settings_state: dict = {}
        self.core_summary: dict = {}
        self.clients: list[dict] = []
        self.active_client = None
        self.providers_cache: list[dict] = []

    def compose(self) -> ComposeResult:
        with Toolbar(id="toolbar"):
            yield Static("OPENSPLOIT", id="brand")
            yield Button("attach", id="btn-attach")
            yield Button("run", id="btn-run")
            yield Button("stop", id="btn-stop")
            yield Button("new", id="btn-new")
            yield Button("chats", id="btn-chats")
            yield Button("model", id="btn-model")
            yield Button("swap", id="btn-swap")
            yield Button("logs", id="btn-logs")
            yield Button("quit", id="btn-quit")
            yield Static("", id="status")
        with Horizontal(id="body"):
            with Vertical(id="workspace"):
                for index, mode in enumerate(self.order):
                    yield Workbench(mode, first=index == 0)
            with Vertical(id="agents"):
                with TabbedContent(initial="scripter"):
                    for mode in ("scripter", "exploit"):
                        with TabPane(MODE_LABEL[mode], id=mode):
                            yield AgentView(mode)
                            yield Input(placeholder=f"message the {MODE_LABEL[mode]} agent",
                                        id=f"prompt-{mode}")
        yield RichLog(id="logs", markup=False, wrap=True, highlight=False)
        yield Footer()

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action == "attach" and isinstance(self.focused, (Input, TextArea)):
            return False
        return True

    def _push_modal(self, screen, callback=None) -> bool:
        if isinstance(self.screen, ModalScreen):
            self.notify("close the open dialog first", severity="warning", timeout=2)
            return False
        self.push_screen(screen, callback)
        return True

    def _handle_exception(self, error: Exception) -> None:
        try:
            self.log_line(f"ui error: {type(error).__name__}: {error}", "err")
            self.notify(f"{type(error).__name__}: {error}", severity="error", timeout=8)
        except Exception:
            pass
        import traceback

        traceback.print_exc()

    def on_resize(self, event) -> None:
        width = event.size.width
        self._fit_toolbar(width)
        self.screen.set_class(width < 100, "stacked")
        self.screen.set_class(event.size.height < 26, "short")

    def _fit_toolbar(self, width: int) -> None:
        try:
            bar = self.query_one("#toolbar", Toolbar)
        except Exception:
            return
        bar.set_class(width < 118, "hidden-swap")
        bar.set_class(width < 104, "hidden-logs")
        bar.set_class(width < 96, "hidden-model")
        bar.set_class(width < 88, "hidden-brand")

    def on_mount(self) -> None:
        self._fit_toolbar(self.size.width)
        self.screen.set_class(self.size.width < 100, "stacked")
        try:
            self.register_theme(self.THEME)
            self.theme = "opensploit"
        except Exception:
            pass
        self.set_interval(0.12, self._tick)
        self.set_interval(0.05, self._drain_events)
        self.log_line("starting engine", "dim")
        self._seed_workbenches()
        self.run_worker(self._boot, thread=True, exclusive=False)

    def _seed_workbenches(self) -> None:
        for mode in ("scripter", "exploit"):
            try:
                area = self.query_one(f"#code-{mode}", TextArea)
                bench = self.query_one(f"#workbench-{mode}", Workbench)
            except Exception:
                continue
            if area.text.strip():
                continue
            area.load_text(STARTER_LUA)
            bench.set_name("hello.lua")
            bench.mark_saved()

    def _reset_workbenches(self) -> None:
        skipped = False
        for mode in ("scripter", "exploit"):
            try:
                area = self.query_one(f"#code-{mode}", TextArea)
                bench = self.query_one(f"#workbench-{mode}", Workbench)
            except Exception:
                continue
            if bench.dirty:
                skipped = True
                continue
            area.load_text(STARTER_LUA)
            bench.set_name("hello.lua")
            bench.mark_saved()
        if skipped:
            self.notify("kept unsaved workbench edits", timeout=2)

    def log_line(self, text: str, kind: str = "dim") -> None:
        colour = {"ok": "green", "warn": "yellow", "err": "red"}.get(kind, "grey50")
        try:
            self.query_one("#logs", RichLog).write(Text(text, style=colour))
        except Exception:
            pass

    def _boot(self) -> None:
        try:
            self.sidecar.start()
            hello = self.sidecar.call("hello", timeout=45)
            self.call_from_thread(self._after_hello, hello)
        except Exception as exc:
            self.call_from_thread(self._engine_down_state, str(exc))

    def _engine_down_state(self, detail: str) -> None:
        self._engine_down = True
        self.log_line(f"engine: {detail}", "err")
        self.set_status("engine offline", good=False)
        self.notify("engine offline · press ctrl+a to restart", severity="error")

    def _after_hello(self, hello: dict) -> None:
        self._engine_down = False
        self.hello = dict(hello or {})
        self.settings_state = dict(self.hello.get("settings") or {})
        self.core_summary = dict(self.hello.get("core") or {})
        providers_blob = self.hello.get("providers")
        if isinstance(providers_blob, dict):
            self.providers_cache = list(providers_blob.get("providers") or [])
        elif isinstance(providers_blob, list):
            self.providers_cache = list(providers_blob)
        saved_agent = str(self.settings_state.get("active_agent") or "scripter")
        if saved_agent in ("scripter", "exploit"):
            try:
                tabs = self.query_one(TabbedContent)
                if tabs.active != saved_agent:
                    tabs.active = saved_agent
            except Exception:
                pass
        self._booted = True
        self.log_line("engine ready", "ok")
        self.session_id = self.sidecar.call("agent.session.activate",
                                            {"id": hello.get("active_session") or ""}) \
            if hello.get("active_session") else None
        self.run_worker(self._load_current_session, thread=True)
        self.run_worker(self._attach, thread=True)
        self.run_worker(self._maybe_first_run, thread=True)

    def _maybe_first_run(self) -> None:
        try:
            suggestion = self.sidecar.call("providers.suggest") or {}
        except Exception:
            return
        if suggestion.get("configured") and not suggestion.get("needs_model"):
            return
        self.call_from_thread(self.log_line, "no model chosen yet - pick one", "warn")
        self.call_from_thread(lambda: self.run_worker(self._open_provider_picker, thread=True))

    def _attach(self) -> None:
        if self._attaching:
            return
        self._attaching = True
        self.call_from_thread(self._attach_state, "attaching", None)
        try:
            result = self.sidecar.call("attach", timeout=180)
            self.call_from_thread(self._attached, result)
        except Exception as exc:
            self.call_from_thread(self._attach_state, "failed", str(exc))
        finally:
            self._attaching = False

    def _attach_state(self, state: str, detail: str | None) -> None:
        try:
            button = self.query_one("#btn-attach", Button)
        except Exception:
            button = None
        if state == "attaching":
            if button is not None:
                button.disabled = True
                button.label = "attaching"
            self.set_status("connecting to Roblox...", good=False)
            return
        if button is not None:
            button.disabled = False
            button.label = "attach"
        self.set_status(self._client_label(), good=False)
        if detail:
            self.log_line(f"attach: {detail}", "warn")

    def _attached(self, result: dict) -> None:
        self._attach_state("done", None)
        clients = (result or {}).get("clients") or []
        self.clients = list(clients)
        attached = [c for c in clients if c.get("attached")]
        if self.active_client is None and len(attached) == 1:
            self.active_client = attached[0].get("client_id")
        self.attached = bool(clients)
        self.set_status(self._client_label(), good=bool(clients))
        self.log_line(f"attached to Roblox · {len(clients)} client(s)",
                      "ok" if clients else "warn")

    def set_status(self, text: str, good: bool = False) -> None:
        try:
            colour = AMBER if good else "#6B645C"
            self.query_one("#status", Static).update(Text(text, style=colour))
        except Exception:
            pass

    def _drain_events(self) -> None:
        try:
            self._drain_events_inner()
        except Exception as exc:
            self.log_line(f"event: {exc}", "err")

    def _drain_events_inner(self) -> None:
        while True:
            try:
                kind, name, payload = self.sidecar.events.get_nowait()
            except Exception:
                break
            if kind != "event":
                continue
            if name == "sidecar.exit":
                if not self._engine_down:
                    self._engine_down_state("the engine exited")
                continue
            handler = getattr(self, f"_event_{name.replace('.', '_')}", None)
            if handler is not None:
                try:
                    handler(payload)
                except Exception as exc:
                    self.log_line(f"{name}: {exc}", "err")
            elif name == "log":
                self.log_line(str(payload.get("text") or ""), str(payload.get("kind") or "dim"))
            elif name == "stderr":
                text = str(payload.get("text") or "").strip()
                if text and "Traceback" not in text:
                    self.log_line(text, "dim")

    def _event_agent_delta(self, payload: dict) -> None:
        mode = payload.get("mode") if payload.get("mode") in ("scripter", "exploit") else "scripter"
        view = self.query_one(f"#agent-{mode}", AgentView)
        step = payload.get("step") or 0
        if step and step != self._stream_mark[mode]:
            self._stream_mark[mode] = step
            view.reset_stream(keep_thought=True)
        text = str(payload.get("text") or "")
        if payload.get("kind") == "thinking":
            view.buffer("", text)
        else:
            view.buffer(text, "")
        self._dirty.add(mode)

    def _event_agent_tool(self, payload: dict) -> None:
        if payload.get("state") == "running":
            return
        mode = payload.get("mode") if payload.get("mode") in ("scripter", "exploit") else "scripter"
        view = self.query_one(f"#agent-{mode}", AgentView)
        # Preserve any prose the model streamed before it emitted the call.
        view.flush_stream()
        view.add_tool(payload)

    def _event_agent_notice(self, payload: dict) -> None:
        text = str((payload or {}).get("text") or "").strip()
        if not text:
            return
        level = str(payload.get("level") or "dim")
        kind = {"err": "err", "warn": "warn", "repair": "ok"}.get(level, "dim")
        mode = payload.get("mode") if payload.get("mode") in ("scripter", "exploit") else ""
        label = f"{mode}: " if mode else ""
        self.log_line(label + text, kind)
        if level in ("warn", "repair", "err"):
            self.notify(text[:110], timeout=3)

    def _event_agent_workbench(self, payload: dict) -> None:
        mode = payload.get("mode") if payload.get("mode") in ("scripter", "exploit") else "scripter"
        code = str((payload or {}).get("code") or "")
        if not code:
            return
        try:
            area = self.query_one(f"#code-{mode}", TextArea)
        except Exception:
            return
        if area.text == code:
            return
        area.load_text(code)
        try:
            line = int((payload or {}).get("line") or 0)
            if line > 0:
                row = max(0, line - 1)
                area.move_cursor((row, 0))
                area.scroll_to(y=max(0, row - 2), animate=False)
        except Exception:
            pass
        name = None
        try:
            bench = self.query_one(f"#workbench-{mode}", Workbench)
            if not bench.filename:
                bench.set_name("agent.lua" if mode == "scripter" else "agent-exploit.lua")
            bench.note_agent()
            name = bench.filename
        except Exception:
            pass
        if self.session_id:
            sid = self.session_id
            self.run_worker(
                lambda: self._persist_workbench(sid, mode, code, name), thread=True)

    def _event_clients(self, payload: dict) -> None:
        clients = list((payload or {}).get("clients") or [])
        self.clients = clients
        if self.active_client is not None and not any(
                c.get("client_id") == self.active_client for c in clients):
            self.active_client = None
        if self.active_client is None:
            attached = [c for c in clients if c.get("attached")]
            if len(attached) == 1:
                self.active_client = attached[0].get("client_id")
            elif len(clients) == 1:
                self.active_client = clients[0].get("client_id")
        if clients:
            self.log_line(f"clients: {len(clients)}", "dim")
        self.set_status(self._client_label(), good=bool(clients))

    def _event_update(self, payload: dict) -> None:
        phase = str((payload or {}).get("phase") or "")
        version = (payload or {}).get("version")
        if phase == "progress":
            pct = float((payload or {}).get("pct") or 0)
            self.set_status(f"engine {pct:.0f}%", good=True)
        elif phase in ("checking", "manifest", "profiling"):
            self.set_status(f"engine: {phase}", good=True)
        elif phase in ("up_to_date", "ready"):
            self.set_status(f"core {version or ''}".strip(), good=True)
            if phase == "ready":
                self.run_worker(self._refresh_core, thread=True)
        elif phase == "error":
            self.set_status("engine update failed", good=False)
        if isinstance(self.screen, SettingsModal):
            try:
                self.screen.note_update(payload or {})
            except Exception:
                pass

    def _refresh_core(self) -> None:
        try:
            core = self.sidecar.call("core.summary") or {}
        except Exception:
            return
        self.core_summary = core
        self.hello["core"] = core

    def _tick(self) -> None:
        try:
            for mode in list(self._dirty):
                self.query_one(f"#agent-{mode}", AgentView).render_stream()
            for mode in self._busy_modes:
                self.query_one(f"#agent-{mode}", AgentView).tick_busy()
        except Exception:
            pass
        finally:
            self._dirty.clear()

    def action_attach(self) -> None:
        if self._engine_down:
            self.run_worker(self._restart_engine, thread=True)
            return
        self.run_worker(self._attach, thread=True)

    def _restart_engine(self) -> None:
        try:
            self.sidecar.restart()
            hello = self.sidecar.call("hello", timeout=45)
        except Exception as exc:
            self.call_from_thread(self._engine_down_state, str(exc))
            return
        self.call_from_thread(self._after_hello, hello)

    def action_swap(self) -> None:
        self.order.reverse()
        try:
            workspace = self.query_one("#workspace", Vertical)
            first = self.query_one(f"#workbench-{self.order[0]}", Workbench)
            workspace.move_child(first, before=0)
        except Exception as exc:
            self.log_line(f"swap: {exc}", "warn")

    def on_tabbed_content_tab_activated(self, _event) -> None:
        if not self._booted:
            return
        agent = self.active_agent()
        if agent in ("scripter", "exploit") and \
                agent != self.settings_state.get("active_agent"):
            self.set_setting("active_agent", agent)

    def on_workbench_swapped(self, event: Workbench.Swapped) -> None:
        event.stop()
        self.action_swap()

    def action_toggle_logs(self) -> None:
        self.query_one("#logs").toggle_class("visible")

    def _focus_mode(self) -> str:
        focused = self.focused
        if isinstance(focused, TextArea) and focused.id and focused.id.startswith("code-"):
            return focused.id.split("-", 1)[1]
        if isinstance(focused, Workbench):
            return focused.mode
        return self.active_agent() if self.active_agent() in ("scripter", "exploit") else "scripter"

    def action_run(self) -> None:
        mode = self._focus_mode()
        code = self.query_one(f"#code-{mode}", TextArea).text
        if not code.strip():
            self.notify("nothing to run", severity="warning")
            return
        self.log_line(f"running {mode} workbench", "dim")
        self.run_worker(lambda: self._execute(code), thread=True)

    def action_save(self) -> None:
        mode = self._focus_mode()
        body = self.query_one(f"#code-{mode}", TextArea).text
        if not body.strip():
            self.notify("nothing to save", severity="warning")
            return
        initial = self.script_names.get(mode) or \
            f"{mode}-{time.strftime('%H%M%S')}.lua"

        def done(value: str | None) -> None:
            if not value:
                return
            self.run_worker(lambda: self._save_script(mode, value, body), thread=True)

        self._push_modal(PromptModal("SAVE SCRIPT", "file name", initial), done)

    def _save_script(self, mode: str, name: str, body: str) -> None:
        try:
            result = self.sidecar.call("scripts.write",
                                       {"name": name, "content": body}) or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"save: {exc}", "err")
            return
        saved = str(result.get("name") or name)
        self.script_names[mode] = saved
        self.call_from_thread(self._saved_script, mode, saved, result.get("dir"))

    def _saved_script(self, mode: str, name: str, folder: str | None) -> None:
        try:
            bench = self.query_one(f"#workbench-{mode}", Workbench)
            bench.set_name(name)
            bench.mark_saved()
        except Exception:
            pass
        self.log_line(f"saved {name}", "ok")
        self.notify(f"saved {name}", timeout=2)

    def action_open(self) -> None:
        self.run_worker(self._open_scripts, thread=True)

    def _open_scripts(self) -> None:
        try:
            listing = self.sidecar.call("scripts.list") or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"open: {exc}", "err")
            return
        self.call_from_thread(self._show_scripts, listing.get("scripts") or [])

    def _show_scripts(self, rows: list[dict]) -> None:
        def done(choice: dict | None) -> None:
            if not choice:
                return
            action = choice.get("action")
            name = str(choice.get("name") or "")
            if action == "delete" and name:
                self._delete_script(name)
                return
            if action == "rename" and name:
                self._rename_script(name)
                return
            if name:
                self.run_worker(lambda: self._load_named(name), thread=True)

        self._push_modal(ScriptModal(rows), done)

    def _load_named(self, name: str) -> None:
        try:
            result = self.sidecar.call("scripts.read", {"name": name}) or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"open: {exc}", "err")
            return
        self.call_from_thread(self._opened_script, result)

    def _opened_script(self, result: dict) -> None:
        name = str(result.get("name") or "script.lua")
        mode = self._focus_mode()
        try:
            area = self.query_one(f"#code-{mode}", TextArea)
            area.load_text(str(result.get("content") or ""))
            area.focus()
            bench = self.query_one(f"#workbench-{mode}", Workbench)
            bench.set_name(name)
            bench.mark_saved()
        except Exception:
            return
        self.script_names[mode] = name
        self.log_line(f"opened {name}", "dim")
        self.notify(f"opened {name}", timeout=2)

    def _delete_script(self, name: str) -> None:
        def confirmed(ok: bool | None) -> None:
            if ok:
                self.run_worker(lambda: self._delete_script_do(name), thread=True)

        self.push_screen(ConfirmModal(
            "DELETE SCRIPT", f"{name} is removed from the scripts folder."), confirmed)

    def _delete_script_do(self, name: str) -> None:
        try:
            self.sidecar.call("scripts.delete", {"name": name})
        except Exception as exc:
            self.call_from_thread(self.log_line, f"delete: {exc}", "err")
            return
        self.call_from_thread(self.log_line, f"deleted {name}", "warn")
        self.call_from_thread(self.notify, f"deleted {name}", timeout=2)
        self._open_scripts()

    def _rename_script(self, name: str) -> None:
        def done(value: str | None) -> None:
            if value and value != name:
                self.run_worker(lambda: self._rename_script_do(name, value),
                                thread=True)

        self._push_modal(PromptModal("RENAME SCRIPT", "new file name", name), done)

    def _rename_script_do(self, old: str, new: str) -> None:
        try:
            result = self.sidecar.call("scripts.read", {"name": old}) or {}
            self.sidecar.call("scripts.write",
                              {"name": new, "content": result.get("content") or ""})
            self.sidecar.call("scripts.delete", {"name": old})
        except Exception as exc:
            self.call_from_thread(self.log_line, f"rename: {exc}", "err")
            return
        self.call_from_thread(self.log_line, f"renamed {old} -> {new}", "ok")
        self._open_scripts()

    def _execute(self, code: str) -> None:
        try:
            params = {"script": code}
            if self.active_client is not None:
                params["client_id"] = self.active_client
            result = self.sidecar.call("execute", params)
            self.call_from_thread(self._executed, result)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"run: {exc}", "err")

    def _executed(self, result: dict) -> None:
        if isinstance(result, dict) and result.get("ok"):
            self.log_line(str(result.get("message") or "sent"), "ok")
        else:
            self.log_line(str((result or {}).get("message") or "failed"), "err")

    def action_new_chat(self) -> None:
        self.run_worker(self._new_chat, thread=True)

    def _new_chat(self) -> None:
        try:
            session = self.sidecar.call("agent.session.new", {"mode": self.active_agent()})
            self.call_from_thread(self._opened_new_chat, session)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"new chat: {exc}", "err")

    def _opened_new_chat(self, session: dict) -> None:
        self._open_session(session)
        self._reset_workbenches()

    def active_agent(self) -> str:
        try:
            tabs = self.query_one(TabbedContent)
            return str(tabs.active or "scripter")
        except Exception:
            return "scripter"

    def action_chats(self) -> None:
        self.run_worker(self._open_chats, thread=True)

    def _open_chats(self) -> None:
        try:
            listing = self.sidecar.call("agent.sessions")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"chats: {exc}", "err")
            return
        self.call_from_thread(self._show_chats, listing.get("sessions") or [])

    def _show_chats(self, sessions: list[dict]) -> None:
        def done(choice: dict | None) -> None:
            if not choice:
                return
            if choice["action"] == "new":
                self.run_worker(self._new_chat, thread=True)
            elif choice["action"] == "open":
                self.run_worker(lambda: self._activate(choice["id"]), thread=True)
            elif choice["action"] == "delete":
                self._confirm_delete_chat(choice["id"])

        self._push_modal(SessionModal(sessions), done)

    def _confirm_delete_chat(self, sid: str) -> None:
        def confirmed(ok: bool | None) -> None:
            if ok:
                self.run_worker(lambda: self._delete(sid), thread=True)

        self.push_screen(ConfirmModal(
            "DELETE CHAT", "The transcript is removed for good."), confirmed)

    def _activate(self, sid: str) -> None:
        try:
            session = self.sidecar.call("agent.session.activate", {"id": sid})
            self.call_from_thread(self._open_session, session)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"open chat: {exc}", "err")

    def _delete(self, sid: str) -> None:
        try:
            self.sidecar.call("agent.session.delete", {"id": sid})
            self.call_from_thread(self._open_chats)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"delete chat: {exc}", "err")

    def _load_current_session(self) -> None:
        try:
            session = self.sidecar.call("agent.session.get")
            self.call_from_thread(self._open_session, session)
        except Exception:
            pass

    def _open_session(self, session: dict) -> None:
        self.session_id = session.get("id")
        threads = session.get("messages") or {}
        if isinstance(threads, list):
            threads = {"scripter": threads, "exploit": []}
        benches = session.get("workbench") or {}
        if not isinstance(benches, dict):
            benches = {}
        self._bench_ready = False
        for mode in ("scripter", "exploit"):
            view = self.query_one(f"#agent-{mode}", AgentView)
            view.load(threads.get(mode) or [])
            stored = benches.get(mode) if isinstance(benches.get(mode), dict) else {}
            code = str((stored or {}).get("code") or "")
            name = (stored or {}).get("name")
            try:
                area = self.query_one(f"#code-{mode}", TextArea)
                bench = self.query_one(f"#workbench-{mode}", Workbench)
            except Exception:
                continue
            if code.strip():
                if area.text != code:
                    area.load_text(code)
                bench.set_name(str(name) if name else f"{mode}.lua")
            else:
                if area.text != STARTER_LUA:
                    area.load_text(STARTER_LUA)
                bench.set_name("hello.lua")
            bench.mark_saved()
        self._bench_ready = True
        self.sub_title = session.get("title") or ""

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        ident = event.text_area.id or ""
        if not ident.startswith("code-") or not self.session_id or not self._bench_ready:
            return
        mode = ident.split("-", 1)[1]
        if mode not in ("scripter", "exploit"):
            return
        previous = self._bench_timers.pop(mode, None)
        if previous is not None:
            try:
                previous.stop()
            except Exception:
                pass
        self._bench_timers[mode] = self.set_timer(
            0.9, lambda m=mode: self._queue_bench_save(m))

    def _queue_bench_save(self, mode: str) -> None:
        self._bench_timers.pop(mode, None)
        sid = self.session_id
        if not sid:
            return
        try:
            area = self.query_one(f"#code-{mode}", TextArea)
            bench = self.query_one(f"#workbench-{mode}", Workbench)
            code = area.text
            name = bench.filename
        except Exception:
            return
        self.run_worker(lambda: self._persist_workbench(sid, mode, code, name),
                        thread=True)

    def _persist_workbench(self, sid: str, mode: str, code: str,
                           name: str | None) -> None:
        try:
            self.sidecar.call("agent.session.workbench",
                              {"id": sid, "mode": mode, "code": code,
                               "name": name}, timeout=15)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"workbench save: {exc}", "err")

    def on_key(self, event) -> None:
        if event.key not in ("up", "down"):
            return
        focused = self.focused
        if not isinstance(focused, Input):
            return
        ident = focused.id or ""
        if not ident.startswith("prompt-"):
            return
        mode = ident.split("-", 1)[1]
        history = self._history.get(mode) or []
        if not history:
            return
        index = self._hist_pos.get(mode, len(history))
        if event.key == "up":
            index = max(0, min(index, len(history)) - 1)
        else:
            index = min(len(history), index + 1)
        self._hist_pos[mode] = index
        focused.value = history[index] if index < len(history) else ""
        try:
            focused.cursor_position = len(focused.value)
        except Exception:
            pass
        event.stop()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        input_id = event.input.id or ""
        if not input_id.startswith("prompt-"):
            return
        mode = input_id.split("-", 1)[1]
        if mode not in ("scripter", "exploit"):
            return
        value = event.value.strip()
        if not value:
            return
        event.input.value = ""
        if value.startswith("/"):
            self._slash(mode, value)
            return
        history = self._history.setdefault(mode, [])
        if not history or history[-1] != value:
            history.append(value)
        if len(history) > 80:
            del history[:-80]
        self._hist_pos[mode] = len(history)
        self._send(mode, value)

    def _slash(self, mode: str, value: str) -> None:
        command, _, arg = value[1:].partition(" ")
        command = command.lower()
        if command in ("new",):
            self.run_worker(self._new_chat, thread=True)
        elif command in ("chats", "sessions"):
            self.action_chats()
        elif command == "clear":
            self.run_worker(self._clear_chat, thread=True)
        elif command == "undo":
            if arg.isdigit() and int(arg) > 0:
                self.run_worker(lambda: self._undo(mode, steps=int(arg)), thread=True)
            else:
                self.run_worker(lambda: self._open_undo(mode), thread=True)
        elif command == "undov2":
            self.run_worker(lambda: self._undo(mode, steps=1), thread=True)
        elif command == "stop":
            self.run_worker(lambda: self._stop_agent(mode), thread=True)
        elif command in ("clients", "target"):
            self.action_clients()
        elif command in ("settings", "config"):
            self.action_settings()
        elif command == "diagnostics":
            self.open_diagnostics()
        elif command in ("storage", "data"):
            self.open_storage()
        elif command == "update":
            self.start_update()
        elif command == "mode" and arg in ("scripter", "exploit"):
            self.query_one(TabbedContent).active = arg
        elif command in ("help", "?"):
            self.query_one(f"#agent-{mode}", AgentView).add_answer(
                "**commands**: `/new` new chat · `/chats` switch · `/clients` "
                "pick a target · `/clear` clear this transcript · `/undo` pick a "
                "message to revert to · `/undo N` revert N turns · `/undov2` revert "
                "the last message instantly · `/stop` cancel the running turn · "
                "`/settings` config · `/update` check the engine · `/diagnostics` "
                "core report · `/storage` local data · `/mode scripter|exploit`\n\n"
                "**keys**: `ctrl+r` run · `ctrl+s` save · `ctrl+o` open · "
                "`ctrl+a` attach · `ctrl+p` providers · `ctrl+t` target client · "
                "`ctrl+,` settings · `ctrl+b` swap · `ctrl+l` logs · "
                "`esc` `esc` stop the agent · `ctrl+q` quit")
        else:
            self.query_one(f"#agent-{mode}", AgentView).add_answer(f"unknown command /{command}")

    def _stop_agent(self, mode: str) -> None:
        try:
            self.sidecar.call("agent.cancel", {"mode": mode})
        except Exception as exc:
            self.call_from_thread(self.log_line, f"stop: {exc}", "err")

    def _clear_chat(self) -> None:
        try:
            if not self.session_id:
                return
            self.sidecar.call("agent.session.clear", {"id": self.session_id})
            self.call_from_thread(self._cleared)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"clear: {exc}", "err")

    def _cleared(self) -> None:
        for mode in ("scripter", "exploit"):
            self.query_one(f"#agent-{mode}", AgentView).clear()

    def _open_undo(self, mode: str) -> None:
        try:
            session = self.sidecar.call("agent.session.get", {"id": self.session_id})
        except Exception as exc:
            self.call_from_thread(self.log_line, f"undo: {exc}", "err")
            return
        thread = ((session.get("messages") or {}).get(mode)) or []
        self.call_from_thread(self._show_undo, mode, thread)

    def _show_undo(self, mode: str, thread: list[dict]) -> None:
        rows: list[dict] = []
        for index in range(len(thread) - 1, -1, -1):
            message = thread[index]
            role = str(message.get("role") or "")
            if role not in ("user", "agent"):
                continue
            text = str(message.get("text") or message.get("detail") or "").strip()
            rows.append({"index": index,
                         "label": "YOU" if role == "user" else "AGENT",
                         "snippet": " ".join(text.split())[:60] or "(empty)"})
            if len(rows) >= 30:
                break
        if not rows:
            self.notify("nothing to undo", timeout=2)
            return

        def done(choice: dict | None) -> None:
            if not choice:
                return
            self.run_worker(
                lambda: self._undo(mode, keep=choice["index"]), thread=True)

        self._push_modal(UndoModal(rows), done)

    def _undo(self, mode: str, steps: int = 1, keep: int | None = None) -> None:
        if mode in self._busy_modes:
            try:
                self.sidecar.call("agent.cancel", {"mode": mode})
            except Exception:
                pass
        params = {"id": self.session_id, "mode": mode}
        if keep is not None:
            params["keep"] = keep
        else:
            params["steps"] = steps
        try:
            session = self.sidecar.call("agent.session.undo", params)
            self.call_from_thread(self._open_session, session)
            removed = int(session.get("removed") or 0)
            self.call_from_thread(self.log_line,
                                  f"undo: reverted {removed} message(s) in {mode}")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"undo: {exc}", "err")

    def _send(self, mode: str, prompt: str) -> None:
        if mode not in ("scripter", "exploit"):
            return
        try:
            view = self.query_one(f"#agent-{mode}", AgentView)
        except Exception:
            return
        if mode in self._busy_modes:
            self.notify(f"{mode} is already working", severity="warning")
            return
        view.add_user(prompt)
        view.reset_stream()
        view.start_turn()
        view.set_busy(True)
        self._busy_modes.add(mode)
        self._set_running(True)
        try:
            workbench = self.query_one(f"#code-{mode}", TextArea).text
        except Exception:
            workbench = ""
        self.run_worker(lambda: self._run_agent(mode, prompt, workbench), thread=True)

    def _run_agent(self, mode: str, prompt: str, workbench: str = "") -> None:
        try:
            params = {"mode": mode, "prompt": prompt}
            if self.session_id:
                params["session_id"] = self.session_id
            if workbench.strip():
                params["workbench"] = workbench
            result = self.sidecar.call("agent.run", params)
            self.call_from_thread(self._agent_done, mode, result)
        except Exception as exc:
            self.call_from_thread(self._agent_failed, mode, str(exc))

    def _agent_done(self, mode: str, result: dict) -> None:
        view = self.query_one(f"#agent-{mode}", AgentView)
        cancelled = bool((result or {}).get("cancelled"))
        if not cancelled:
            view.finish_answer(str((result or {}).get("text") or "(no answer)"),
                               thinking=str((result or {}).get("thinking") or ""))
        view.set_busy(False)
        if cancelled:
            view.hint("stopped")
        self._busy_modes.discard(mode)
        self._dirty.discard(mode)
        self._set_running(bool(self._busy_modes))
        self.run_worker(self._refresh_sessions, thread=True)

    def _agent_failed(self, mode: str, message: str) -> None:
        view = self.query_one(f"#agent-{mode}", AgentView)
        view.finish_answer(f"({message})")
        view.set_busy(False)
        self._busy_modes.discard(mode)
        self._dirty.discard(mode)
        self._set_running(bool(self._busy_modes))

    def _set_running(self, running: bool) -> None:
        try:
            self.query_one("#toolbar").set_class(running, "running")
        except Exception:
            pass

    def action_escape(self) -> None:
        if not self._busy_modes:
            self._last_escape = 0.0
            return
        now = time.monotonic()
        if now - self._last_escape <= self.ESC_WINDOW:
            self._last_escape = 0.0
            self.action_stop()
            return
        self._last_escape = now
        self.notify("press esc again to stop the agent", timeout=2)

    def action_stop(self) -> None:
        if not self._busy_modes:
            self.notify("nothing is running", timeout=2)
            return
        for mode in list(self._busy_modes):
            try:
                self.query_one(f"#agent-{mode}", AgentView).hint("stopping...")
            except Exception:
                pass
        self.log_line("stopping the agent", "warn")
        modes = list(self._busy_modes)
        self.run_worker(lambda: self._cancel_modes(modes), thread=True)

    def _cancel_modes(self, modes: list[str]) -> None:
        for mode in modes:
            try:
                self.sidecar.call("agent.cancel", {"mode": mode})
            except Exception as exc:
                self.call_from_thread(self.log_line, f"stop: {exc}", "err")

    def _refresh_sessions(self) -> None:
        try:
            self.sidecar.call("agent.sessions")
        except Exception:
            pass

    def action_model(self) -> None:
        self.run_worker(self._open_provider_picker, thread=True)

    def _open_provider_picker(self) -> None:
        try:
            rows = (self.sidecar.call("providers.list") or {}).get("providers") or []
        except Exception as exc:
            self.call_from_thread(self.log_line, f"providers: {exc}", "err")
            return
        if not rows:
            self.call_from_thread(self.log_line, "no providers", "warn")
            return
        self.call_from_thread(self._show_provider_picker, rows)

    def _show_provider_picker(self, rows: list[dict]) -> None:
        self.providers_cache = rows

        def done(choice: dict | None) -> None:
            if not choice:
                return
            action = choice.get("action")
            pid = str(choice.get("id") or "")
            if action == "provider":
                self.run_worker(lambda: self._open_models_for(pid), thread=True)
            elif action == "test":
                self.run_worker(lambda: self._provider_action(choice), thread=True)
            elif action == "key":
                self._provider_edit(pid, "api_key", "API key", password=True)
            elif action == "base":
                self._provider_edit(pid, "base_url", "Base URL")
            elif action == "clear":
                self.run_worker(lambda: self._provider_set(pid, {"api_key": None}),
                                thread=True)
            elif action == "toggle":
                row = next((r for r in self.providers_cache if r.get("id") == pid), None)
                if row is not None:
                    self.run_worker(lambda: self._provider_set(
                        pid, {"enabled": not row.get("enabled")}), thread=True)

        self._push_modal(ProviderPicker(rows), done)

    def _provider_edit(self, pid: str, field: str, label: str,
                       *, password: bool = False) -> None:
        def done(value: str | None) -> None:
            if value is None:
                return
            self.run_worker(lambda: self._provider_set(pid, {field: value}),
                            thread=True)

        self._push_modal(PromptModal(label.upper(), label, "",
                                     password=password,
                                     hint="enter save · esc cancel"), done)

    def _provider_set(self, pid: str, fields: dict) -> None:
        try:
            result = self.sidecar.call("providers.set", {"id": pid, **fields}) or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"provider: {exc}", "err")
            return
        self.providers_cache = list(result.get("providers") or [])
        self.call_from_thread(self.log_line, f"provider {pid} updated", "ok")
        self.call_from_thread(
            lambda: self.run_worker(self._open_provider_picker, thread=True))

    def _open_models_for(self, pid: str) -> None:
        try:
            rows = (self.sidecar.call("providers.list") or {}).get("providers") or []
            provider = next((row for row in rows if row.get("id") == pid), None)
            if provider is None:
                return
            detail = self.sidecar.call("providers.models", {"id": pid}) or {}
            models = detail.get("models") or []
            current = str(detail.get("current") or "")
            picks = (self.sidecar.call("providers.suggest") or {}).get("picks") or []
        except Exception as exc:
            self.call_from_thread(self.log_line, f"models: {exc}", "err")
            return
        self.call_from_thread(self._show_models, provider, models, current, picks)

    def _show_models(self, provider: dict, models: list[str], current: str,
                     picks: list[dict]) -> None:
        def done(choice: dict | None) -> None:
            if not choice:
                return
            action = choice.get("action")
            if action == "back":
                self.run_worker(self._open_provider_picker, thread=True)
                return
            if action == "suggest":
                self.run_worker(lambda: self._activate_provider(choice["provider"]), thread=True)
                return
            model = choice.get("model")
            if model is not None:
                self.run_worker(lambda: self._set_model(provider, model), thread=True)

        self._push_modal(ModelPicker(provider, models, current, picks), done)

    def _activate_provider(self, pid: str) -> None:
        try:
            self.sidecar.call("providers.activate", {"id": pid})
            self.call_from_thread(self.log_line, f"provider: {pid}", "ok")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"provider: {exc}", "err")
            return
        self._open_models_for(pid)

    def _set_model(self, provider: dict, model: str) -> None:
        try:
            self.sidecar.call("providers.set", {"id": provider["id"], "model": model})
            self.sidecar.call("providers.activate", {"id": provider["id"]})
            label = f"{provider['label']}: {model or 'default'}"
            self.call_from_thread(self.set_status, label, True)
            self.call_from_thread(self.log_line, label, "ok")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"model: {exc}", "err")

    def action_providers(self) -> None:
        self.action_model()

    def _provider_action(self, choice: dict) -> None:
        try:
            result = self.sidecar.call("providers.test", {"id": choice["id"]},
                                       timeout=180)
            ok = bool((result or {}).get("ok"))
            detail = str((result or {}).get("detail") or "")
            self.call_from_thread(self.log_line,
                                  f"test {choice['id']}: {detail}",
                                  "ok" if ok else "err")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"provider: {exc}", "err")

    def _client_label(self) -> str:
        if not self.clients:
            return "client: none"
        row = next((c for c in self.clients
                    if c.get("client_id") == self.active_client), None)
        if row is not None:
            name = row.get("name") or "Roblox"
            pid = row.get("pid")
            return f"client: {name} · {pid}" if pid else f"client: {name}"
        if len(self.clients) == 1:
            only = self.clients[0]
            name = only.get("name") or "Roblox"
            pid = only.get("pid")
            return f"client: {name} · {pid}" if pid else f"client: {name}"
        return f"clients: {len(self.clients)}"

    def action_clients(self) -> None:
        self.run_worker(self._load_clients, thread=True)

    def _load_clients(self) -> None:
        try:
            result = self.sidecar.call("clients") or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"clients: {exc}", "err")
            return
        self.clients = list(result.get("clients") or [])
        self.call_from_thread(self._show_clients, list(self.clients))

    def _show_clients(self, clients: list[dict]) -> None:
        def done(choice: dict | None) -> None:
            if not choice:
                return
            if choice.get("action") == "refresh":
                self.run_worker(self._load_clients, thread=True)
                return
            cid = choice.get("client_id")
            if cid is None:
                return
            self.active_client = cid
            row = next((c for c in clients if c.get("client_id") == cid), {})
            name = row.get("name") or cid
            self.set_status(self._client_label(), good=True)
            self.log_line(f"target client {name}", "dim")
            self.notify(f"targeting {name}", timeout=2)

        self._push_modal(ClientsModal(clients, self.active_client), done)

    def action_settings(self) -> None:
        self.run_worker(self._open_settings, thread=True)

    def _open_settings(self) -> None:
        try:
            settings = self.sidecar.call("settings.get") or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"settings: {exc}", "err")
            settings = dict(self.settings_state)
        try:
            report = self.sidecar.call("storage.report") or {}
        except Exception:
            report = {}
        try:
            context = self.sidecar.call("context.get") or {}
        except Exception:
            context = {"tokens": int(self.hello.get("context_window") or 0)}
        info = {
            "settings": settings,
            "storage": report,
            "context": context,
            "core": self.core_summary,
            "version": self.hello.get("version") or "?",
            "engine": self.hello.get("engine") or "?",
            "python": self.hello.get("python") or "?",
            "platform": self.hello.get("platform") or "?",
            "data_dir": self.hello.get("data_dir") or "",
        }
        self.call_from_thread(self._show_settings, info)

    def _show_settings(self, info: dict) -> None:
        self._push_modal(SettingsModal(info))

    def set_setting(self, key: str, value) -> None:
        self.settings_state[key] = value
        self.run_worker(lambda: self._push_setting(key, value), thread=True)

    def edit_context_window(self, current: int, override: int = 0) -> None:
        def done(value: str | None) -> None:
            if value is None:
                return
            text = value.strip().lower()
            try:
                tokens = 0 if text in ("", "auto", "default", "0") else int(text)
            except ValueError:
                self.notify("enter a token count, or 0 for auto",
                            severity="warning", timeout=3)
                return
            self.set_setting("context_window", max(0, tokens))
            self.notify("context window updated · 0 means auto", timeout=2)
            self.run_worker(self._open_settings, thread=True)

        self._push_modal(PromptModal("CONTEXT WINDOW", "tokens (0 = auto)",
                                     str(override or current),
                                     hint="enter save · 0 restores auto"), done)

    def _push_setting(self, key: str, value) -> None:
        try:
            self.sidecar.call("settings.set", {"key": key, "value": value})
        except Exception as exc:
            self.call_from_thread(self.log_line, f"settings: {exc}", "err")
            return
        state = "on" if value else "off"
        self.call_from_thread(self.log_line, f"{key}: {state}", "dim")

    def start_update(self) -> None:
        self.run_worker(self._update_now, thread=True)

    def _update_now(self) -> None:
        self.call_from_thread(self.set_status, "engine: checking", True)
        try:
            self.sidecar.call("update.check", {"force": False}, timeout=900)
        except Exception as exc:
            self.call_from_thread(self.log_line, f"update: {exc}", "err")
            self.call_from_thread(self.set_status, "engine update failed", False)

    def clear_cache(self) -> None:
        def confirmed(ok: bool | None) -> None:
            if ok:
                self.run_worker(self._clear_cache_do, thread=True)

        self.push_screen(ConfirmModal(
            "CLEAR CACHE",
            "Delete the downloaded cores? The next launch re-fetches them."),
            confirmed)

    def _clear_cache_do(self) -> None:
        try:
            self.sidecar.call("core.clear")
        except Exception as exc:
            self.call_from_thread(self.log_line, f"clear: {exc}", "err")
            return
        self.core_summary = {}
        self.hello["core"] = {}
        self.call_from_thread(self.log_line, "cached internals cleared", "warn")
        self.call_from_thread(self.notify, "cache cleared", timeout=2)

    def open_diagnostics(self) -> None:
        self.run_worker(self._load_diagnostics, thread=True)

    def _load_diagnostics(self) -> None:
        try:
            result = self.sidecar.call("diagnostics") or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"diagnostics: {exc}", "err")
            return
        subtitle = str(self.core_summary.get("version") or "")
        self.call_from_thread(self._show_diagnostics,
                              str(result.get("text") or ""), subtitle)

    def _show_diagnostics(self, text: str, subtitle: str = "") -> None:
        self.push_screen(DiagnosticsModal(text, subtitle))

    def open_storage(self) -> None:
        self.run_worker(self._load_storage, thread=True)

    def _load_storage(self) -> None:
        try:
            report = self.sidecar.call("storage.report") or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"storage: {exc}", "err")
            return
        self.call_from_thread(self._show_storage, report)

    def _show_storage(self, report: dict) -> None:
        items = {str(item.get("id")): item
                 for item in report.get("items") or []}

        def chosen(choice: dict | None) -> None:
            if not choice:
                return
            scopes = list(choice.get("scopes") or [])
            if not scopes:
                return
            labels = ", ".join(str(items.get(scope, {}).get("label") or scope)
                               for scope in scopes)
            total = sum(int(items.get(scope, {}).get("bytes") or 0)
                        for scope in scopes)

            def confirmed(ok: bool | None) -> None:
                if ok:
                    self.run_worker(lambda: self._clear_storage(scopes),
                                    thread=True)

            self.push_screen(ConfirmModal(
                "CLEAR LOCAL DATA",
                f"Delete {labels} ({_human_bytes(total)})? "
                "This cannot be undone."), confirmed)

        self._push_modal(StorageModal(report), chosen)

    def _clear_storage(self, scopes: list[str]) -> None:
        try:
            result = self.sidecar.call("storage.clear", {"scopes": scopes}) or {}
        except Exception as exc:
            self.call_from_thread(self.log_line, f"storage: {exc}", "err")
            return
        cleared = list(result.get("cleared") or [])
        removed = int(result.get("removed_bytes") or 0)
        self.call_from_thread(self._after_storage_clear, cleared, removed)

    def _after_storage_clear(self, cleared: list[str], removed: int) -> None:
        if "chats" in cleared:
            self.session_id = None
            for mode in ("scripter", "exploit"):
                try:
                    self.query_one(f"#agent-{mode}", AgentView).clear()
                except Exception:
                    pass
        if "cache" in cleared:
            self.core_summary = {}
            self.hello["core"] = {}
            self.set_status("core: none", good=False)
        if "settings" in cleared:
            self.settings_state = {}
        if "providers" in cleared:
            self.providers_cache = []
        summary = ", ".join(cleared) if cleared else "nothing"
        self.log_line(f"cleared {summary} · {_human_bytes(removed)}", "warn")
        self.notify(f"cleared {_human_bytes(removed)}", timeout=2)
        self.run_worker(self._open_settings, thread=True)

    def _flush_workbenches(self) -> None:
        sid = self.session_id
        if not sid:
            return
        for mode in ("scripter", "exploit"):
            try:
                area = self.query_one(f"#code-{mode}", TextArea)
                bench = self.query_one(f"#workbench-{mode}", Workbench)
                self.sidecar.call("agent.session.workbench",
                                  {"id": sid, "mode": mode, "code": area.text,
                                   "name": bench.filename}, timeout=15)
            except Exception:
                pass

    def action_quit(self) -> None:
        # The workbench now lives with the chat, so flush any pending edit and
        # exit without an unsaved-work prompt.
        self._flush_workbenches()
        self.exit()

    def on_unmount(self) -> None:
        threading.Thread(target=self.sidecar.stop, daemon=True).start()


def run() -> int:
    sidecar = Sidecar()
    OpenSploitApp(sidecar=sidecar).run()
    return 0
