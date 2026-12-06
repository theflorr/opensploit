from __future__ import annotations

import re
import time
from typing import Iterable

from rich import box
from rich.console import Group, RenderableType
from rich.markdown import Markdown as RichMarkdown
from rich.panel import Panel
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import (Collapsible, Markdown, Static, TextArea)

MODE_LABEL = {"scripter": "scripter", "exploit": "exploiter"}
SPINNER = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"

INK = "#E8E2D9"
INK_DIM = "#A79E93"
INK_MUTED = "#7A7269"
INK_FAINT = "#5E574F"
AMBER = "#D08A47"
GREEN = "#A8B5A0"
RED = "#C05F4A"
YELLOW = "#C9A227"
RULE = "#262119"


def _short(text: str, limit: int = 220) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "..."


_JSON_CALL = re.compile(r'(?:`{3,}\s*(?:json)?\s*)?\{\s*"(?:action|tool|thought)"',
                        re.I | re.S)
_FENCE_TAIL = re.compile(r"`{3,}\s*(?:json)?\s*$", re.I)


def stream_prose(text: str) -> str:
    """Return the plain prose a streamed reply wrote before its JSON call."""
    value = str(text or "")
    match = _JSON_CALL.search(value)
    if match:
        value = value[:match.start()]
    value = _FENCE_TAIL.sub("", value)
    return value.strip()


_JSON_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/",
                 "b": "\b", "f": "\f"}


def partial_json_text(raw: str) -> str | None:
    marker = raw.find('"text"')
    if marker < 0:
        return None
    index = raw.find('"', raw.find(":", marker) + 1)
    if index < 0:
        return None
    index += 1
    out: list[str] = []
    while index < len(raw):
        char = raw[index]
        if char == '"':
            break
        if char != "\\":
            out.append(char)
            index += 1
            continue
        if index + 1 >= len(raw):
            break
        escape = raw[index + 1]
        if escape in _JSON_ESCAPES:
            out.append(_JSON_ESCAPES[escape])
            index += 2
        elif escape == "u":
            chunk = raw[index + 2:index + 6]
            if len(chunk) < 4:
                break
            try:
                out.append(chr(int(chunk, 16)))
            except ValueError:
                pass
            index += 6
        else:
            out.append(escape)
            index += 2
    return "".join(out)


class Workbench(Vertical):

    class Swapped(Message):
        pass

    def __init__(self, mode: str, *, first: bool) -> None:
        super().__init__(id=f"workbench-{mode}", classes="workbench")
        self.mode = mode
        self.first = first
        self.filename: str | None = None
        self._saved_text = ""
        self.agent_written = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="workbench-bar"):
            yield Static(f"workbench - {MODE_LABEL.get(self.mode, self.mode)}",
                         classes="workbench-title")
            yield Static("", classes="spacer")
            if self.first:
                yield Static("[swap]", classes="workbench-hint",
                             id=f"swap-{self.mode}")
        yield TextArea("", language="lua", soft_wrap=True,
                       show_line_numbers=True, id=f"code-{self.mode}",
                       classes="editor")
        yield Static("", classes="workbench-foot", id=f"meta-{self.mode}")

    @property
    def code(self) -> str:
        return self.query_one(f"#code-{self.mode}", TextArea).text

    def on_mount(self) -> None:
        self.mark_saved()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == f"code-{self.mode}":
            self._describe()

    def set_name(self, name: str | None) -> None:
        self.filename = name
        self._describe()

    def mark_saved(self) -> None:
        try:
            self._saved_text = self.query_one(f"#code-{self.mode}", TextArea).text
        except Exception:
            self._saved_text = ""
        self.agent_written = False
        self._describe()

    def note_agent(self) -> None:
        self.agent_written = True
        self._describe()

    @property
    def dirty(self) -> bool:
        try:
            body = self.query_one(f"#code-{self.mode}", TextArea).text
        except Exception:
            return False
        return bool(body.strip()) and body != self._saved_text

    def _describe(self) -> None:
        try:
            area = self.query_one(f"#code-{self.mode}", TextArea)
            body = area.text
            lines = body.count("\n") + 1 if body else 0
            bits = [self.filename or "untitled"]
            bits.append(f"{lines} lines")
            bits.append(f"{len(body)} chars")
            if self.dirty:
                bits.append("edited by agent" if self.agent_written else "edited")
            else:
                bits.append("saved")
            bits.append("ctrl+r run")
            self.query_one(f"#meta-{self.mode}", Static).update(
                Text(" | ".join(bits), style=YELLOW if self.dirty else INK_FAINT))
        except Exception:
            pass

    def on_click(self, event) -> None:
        widget = event.widget
        if widget is not None and widget.id == f"swap-{self.mode}":
            self.post_message(Workbench.Swapped())


def tool_card(name: str, hint: str, detail: str, state: str,
              ms: int | None) -> Panel:
    ok = state == "ok"
    bad = state == "err"
    running = state in ("running", "start")
    status_colour = GREEN if ok else RED if bad else YELLOW
    status_word = "ok" if ok else "err" if bad else "run"

    title = Text()
    title.append(name or "tool", style=f"bold {INK}")
    if hint and hint != "()":
        title.append(f"  {_short(hint, 70)}", style=INK_MUTED)
    title.append(f"   {status_word}", style=status_colour)
    if ms:
        title.append(f"  {ms}ms", style=INK_FAINT)

    body = Text(_short(detail, 600) or ("working..." if running else ""),
                style=RED if bad else INK_MUTED)
    return Panel(
        body,
        title=title,
        title_align="left",
        box=box.SIMPLE,
        border_style=RED if bad else (YELLOW if running else RULE),
        padding=(0, 1),
        expand=True,
    )


class ThoughtBlock(Collapsible):

    def __init__(self, text: str = "", *, collapsed: bool = True) -> None:
        self._body = Static(Text(text, style=f"italic {INK_FAINT}"),
                            classes="thought-body")
        super().__init__(self._body, title="Thought block",
                         collapsed=collapsed, classes="thought")

    def set_text(self, text: str) -> None:
        try:
            self._body.update(Text(text, style=f"italic {INK_FAINT}"))
        except Exception:
            pass


class AgentView(Vertical):

    def __init__(self, mode: str) -> None:
        super().__init__(id=f"agent-{mode}", classes="agent")
        self.mode = mode
        self._stream_text = ""
        self._stream_think = ""
        self._stream: Static | None = None
        self._thought: ThoughtBlock | None = None
        self._empty: Static | None = None
        self._turn_header: Static | None = None
        self._rendered_len = 0
        self._rendered_think = 0
        self._last_render = 0.0
        self.entries: list = []
        self.busy = False
        self._busy_since = 0.0

    def compose(self) -> ComposeResult:
        self.transcript = VerticalScroll(id=f"transcript-{self.mode}",
                                         classes="transcript")
        self.transcript.can_focus = True
        yield self.transcript
        yield Static("", id=f"promptstate-{self.mode}", classes="prompt-hint")

    def on_mount(self) -> None:
        self._rebuild()

    def _rebuild(self) -> None:
        self.transcript.remove_children()
        self._stream = None
        self._thought = None
        self._empty = None
        self._turn_header = None
        self.call_after_refresh(self._paint)

    def _paint(self) -> None:
        if self._stream is not None:
            return
        self._empty = Static(
            Text(f"no messages yet - ask the {MODE_LABEL[self.mode]} agent",
                 style=INK_FAINT),
            classes="empty")
        self.transcript.mount(self._empty)
        self._stream = Static("", id=f"stream-{self.mode}",
                              classes="streaming")
        self.transcript.mount(self._stream)
        for message in self.entries:
            self._render_entry(message)
        self._drop_empty_if_needed()
        self._pin()

    def _drop_empty_if_needed(self) -> None:
        if self.entries and self._empty is not None:
            try:
                self._empty.remove()
            except Exception:
                pass
            self._empty = None
        if not self.entries and self._empty is None and self._stream is not None:
            self._empty = Static(
                Text(f"no messages yet - ask the {MODE_LABEL[self.mode]} agent",
                     style=INK_FAINT),
                classes="empty")
            self.transcript.mount(self._empty, before=self._stream)

    def load(self, messages: Iterable[dict]) -> None:
        self.entries = list(messages or [])
        self.reset_stream()
        self._rebuild()

    def clear(self) -> None:
        self.entries = []
        self._rebuild()

    def start_turn(self) -> None:
        if self._stream is None:
            return
        header = Text()
        header.append("agent", style=f"bold {AMBER}")
        header.append(f"   {MODE_LABEL.get(self.mode, self.mode)}", style=INK_FAINT)
        self._turn_header = Static(header, classes="who")
        self.transcript.mount(self._turn_header, before=self._stream)
        self._drop_empty_if_needed()

    def finish_answer(self, text: str, thinking: str = "") -> None:
        entry = {"role": "agent", "text": text}
        if thinking:
            entry["thinking"] = thinking
        self.entries.append(entry)
        pinned = self._at_end()
        if self._stream is None:
            if pinned:
                self._pin()
            return
        self._stream_text = ""
        self._rendered_len = 0
        try:
            self._stream.update("")
        except Exception:
            pass
        if thinking:
            if self._thought is not None:
                self._thought.set_text(thinking)
            else:
                self._thought = ThoughtBlock(thinking)
                self.transcript.mount(self._thought, before=self._stream)
        self._thought = None
        self._stream_think = ""
        self._rendered_think = 0
        self._last_render = 0.0
        self._render_entry(entry, include_header=self._turn_header is None,
                           include_thought=False)
        self._turn_header = None
        self._drop_empty_if_needed()
        if pinned:
            self._pin()

    def _render_entry(self, message: dict, *, include_header: bool = True,
                      include_thought: bool = True) -> None:
        role = message.get("role")
        if role == "tool":
            self.transcript.mount(Static(tool_card(
                str(message.get("name") or "tool"),
                str(message.get("hint") or ""),
                str(message.get("detail") or ""),
                str(message.get("state") or "ok"),
                message.get("ms") if isinstance(message.get("ms"), int) else None),
                classes="tool"), before=self._stream)
            return
        you = role == "user"
        if include_header:
            header = Text()
            header.append("you" if you else "agent",
                          style=f"bold {GREEN}" if you else f"bold {AMBER}")
            header.append(f"   {MODE_LABEL.get(self.mode, self.mode)}",
                          style=INK_FAINT)
            self.transcript.mount(Static(header, classes="who"),
                                  before=self._stream)
        body = str(message.get("text") or "")
        thinking = str(message.get("thinking") or "").strip()
        if include_thought and thinking and self._stream is not None:
            self.transcript.mount(ThoughtBlock(thinking), before=self._stream)
        if you:
            self.transcript.mount(
                Static(Text(body, style=INK), classes="message user"),
                before=self._stream)
        else:
            self.transcript.mount(Markdown(body, classes="message"),
                                  before=self._stream)

    def add_user(self, text: str) -> None:
        self.entries.append({"role": "user", "text": text})
        self._append({"role": "user", "text": text})

    def add_answer(self, text: str, thinking: str = "") -> None:
        entry = {"role": "agent", "text": text}
        if thinking:
            entry["thinking"] = thinking
        self.entries.append(entry)
        self._append(entry)

    def add_tool(self, payload: dict) -> None:
        entry = {
            "role": "tool",
            "name": payload.get("name"),
            "detail": payload.get("detail") or "",
            "state": payload.get("state") or "ok",
            "ms": payload.get("ms"),
            "hint": payload.get("hint") or "",
        }
        self.entries.append(entry)
        self._append(entry)

    def _append(self, entry: dict) -> None:
        pinned = self._at_end()
        if self._stream is not None:
            self._render_entry(entry)
            self._drop_empty_if_needed()
        if pinned:
            self._pin()

    def buffer(self, text: str, thinking: str) -> None:
        self._stream_text += text
        self._stream_think += thinking

    def flush_stream(self) -> None:
        """Keep the prose a model streamed before it switched to a tool call.

        `reset_stream` clears the live buffer, which used to delete any text
        the model wrote ahead of its JSON tool call. This moves that prose into
        the transcript first, dropping only the JSON payload itself.
        """
        prose = stream_prose(self._stream_text)
        if prose:
            entry = {"role": "agent", "text": prose}
            self.entries.append(entry)
            if self._stream is not None:
                self._render_entry(entry, include_header=self._turn_header is None,
                                   include_thought=False)
                self._turn_header = None
                self._drop_empty_if_needed()
        self.reset_stream(keep_thought=True)

    def set_stream(self, text: str, thinking: str) -> None:
        self._stream_text = text
        self._stream_think = thinking
        self.render_stream(force=True)

    def render_stream(self, force: bool = False) -> None:
        if self._stream is None:
            return
        if not self._stream_text and not self._stream_think:
            if self._rendered_len:
                self._stream.update("")
                self._rendered_len = 0
            return
        if not force:
            now = time.monotonic()
            interval = 0.05 + min(0.45, len(self._stream_text) / 80000)
            if (now - self._last_render) < interval and \
                    len(self._stream_text) - self._rendered_len < 24 and \
                    len(self._stream_think) - self._rendered_think < 24:
                return
        pinned = self._at_end()
        self._last_render = time.monotonic()
        self._rendered_len = len(self._stream_text)
        self._rendered_think = len(self._stream_think)

        if self._stream_think and self._stream is not None:
            if self._thought is None:
                self._thought = ThoughtBlock(self._stream_think)
                self.transcript.mount(self._thought, before=self._stream)
            else:
                self._thought.set_text(self._stream_think)

        parts: list[RenderableType] = []
        if self._stream_text:
            stripped = self._stream_text.lstrip()
            if stripped.startswith("{") or stripped.startswith("["):
                live = partial_json_text(self._stream_text)
                if live and live.strip():
                    parts.append(RichMarkdown(live))
                    parts.append(Text("|", style=AMBER))
                elif live is not None:
                    parts.append(Text("writing...", style=INK_MUTED))
                else:
                    parts.append(Text("working...", style=INK_MUTED))
            else:
                parts.append(RichMarkdown(self._stream_text))
                parts.append(Text("|", style=AMBER))
        self._stream.update(Group(*parts))
        if pinned:
            self._pin()

    def reset_stream(self, keep_thought: bool = False) -> None:
        self._stream_text = ""
        self._rendered_len = 0
        self._last_render = 0.0
        if keep_thought:
            pinned = self._at_end()
            if self._stream is not None:
                try:
                    self._stream.update("")
                except Exception:
                    pass
            if pinned:
                self._pin()
            return
        self._stream_think = ""
        self._rendered_think = 0
        if self._thought is not None:
            try:
                self._thought.remove()
            except Exception:
                pass
            self._thought = None
        if self._stream is not None:
            try:
                self._stream.update("")
            except Exception:
                pass

    def _at_end(self) -> bool:
        try:
            return (self.transcript.scroll_offset.y
                    >= self.transcript.max_scroll_y - 2)
        except Exception:
            return True

    def _pin(self) -> None:
        self.call_after_refresh(self._scroll_end)

    def _scroll_end(self) -> None:
        try:
            self.transcript.scroll_end(animate=False)
        except Exception:
            pass

    def hint(self, text: str) -> None:
        try:
            self.query_one(f"#promptstate-{self.mode}", Static).update(
                Text(text, style=INK_FAINT))
        except Exception:
            pass

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._busy_since = time.monotonic() if busy else 0.0
        if not busy:
            self.hint("")

    def tick_busy(self) -> None:
        if not self.busy:
            return
        frame = SPINNER[int(time.monotonic() * 12) % len(SPINNER)]
        elapsed = int(time.monotonic() - self._busy_since)
        line = Text()
        line.append(f"{frame} ", style=AMBER)
        line.append(f"{MODE_LABEL.get(self.mode, self.mode)} working", style=INK_DIM)
        line.append(f" {elapsed}s", style=INK_FAINT)
        try:
            self.query_one(f"#promptstate-{self.mode}", Static).update(line)
        except Exception:
            pass
