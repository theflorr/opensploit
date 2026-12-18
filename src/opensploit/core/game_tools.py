from __future__ import annotations

import ctypes
import json
import re
import secrets
import threading
import os
import time
from pathlib import Path

RESULT_PREFIX = "osp_result"
RESULT_FILE = f"{RESULT_PREFIX}.json"
ENGINE_LOCK = threading.RLock()
POLL_SECONDS = 12.0
MAX_ARGS = 4096


PRELUDE = r"""
local function _osp_esc(s)
  return (tostring(s):gsub('[%z\1-\31\\"]', function(c)
    if c == '"' or c == '\\' then return '\\' .. c end
    return string.format('\\u%04x', string.byte(c))
  end))
end

local function _osp_json(v, d)
  d = d or 0
  if d > 5 then return '"..."' end
  local t = type(v)
  if v == nil then return 'null'
  elseif t == 'boolean' then return tostring(v)
  elseif t == 'number' then
    if v ~= v or v == math.huge or v == -math.huge then return 'null' end
    return tostring(v)
  elseif t == 'string' then
    if #v > 4000 then v = v:sub(1, 4000) .. '...' end
    return '"' .. _osp_esc(v) .. '"'
  elseif t == 'Instance' then
    return '{"class":"' .. _osp_esc(v.ClassName) .. '","name":"' ..
      _osp_esc(v.Name) .. '","path":"' .. _osp_esc(v:GetFullName()) .. '"}'
  elseif t == 'table' then
    local count = 0
    for _ in pairs(v) do count = count + 1 end
    if count > 0 then
      local array = true
      for i = 1, count do
        if v[i] == nil then array = false break end
      end
      if array then
        local parts = {}
        for i = 1, math.min(count, 120) do
          parts[#parts + 1] = _osp_json(v[i], d + 1)
        end
        return '[' .. table.concat(parts, ',') .. ']'
      end
    end
    local parts, seen = {}, 0
    for k, val in pairs(v) do
      seen = seen + 1
      if seen > 80 then break end
      parts[#parts + 1] = '"' .. _osp_esc(tostring(k)) .. '":' .. _osp_json(val, d + 1)
    end
    return '{' .. table.concat(parts, ',') .. '}'
  end
  return '"' .. _osp_esc(tostring(v)) .. '"'
end

function _osp_find(path)
  if type(path) ~= 'string' or path == '' then return game end
  path = path:gsub('^game[.:]?', '')
  local Players = game:GetService('Players')
  local node = game
  for part in path:gmatch('[^%./]+') do
    local next_node
    if part == 'LocalPlayer' and (node == game or node == Players) then
      next_node = Players.LocalPlayer
    elseif part == 'PlayerGui' and (node == game or node == Players) then
      local lp = Players.LocalPlayer
      next_node = lp and lp:FindFirstChild('PlayerGui')
    else
      next_node = node:FindFirstChild(part)
    end
    if not next_node then error('not found: ' .. part, 0) end
    node = next_node
  end
  return node
end

local function _osp_out(ok, value, token)
  local feed = tostring(token)
  local name = 'osp_result_' .. feed .. '.json'
  local payload
  if ok then
    local serialized, body = pcall(_osp_json, value)
    if serialized then
      payload = '{"token":"' .. feed .. '","ok":true,"data":' .. body .. '}'
    else
      payload = '{"token":"' .. feed ..
        '","ok":false,"error":"result could not be serialized"}'
    end
  else
    payload = '{"token":"' .. feed ..
      '","ok":false,"error":' .. _osp_json(tostring(value)) .. '}'
  end
  pcall(function()
    local env = getgenv and getgenv() or nil
    if env then env.__osp_last = payload end
    _G.__osp_last = payload
  end)
  local wrote, result = pcall(writefile, name, payload)
  if not wrote or result == false then
    pcall(function() setclipboard(payload) end)
  end
  return true
end
"""

CLIPBOARD_FALLBACK = """
pcall(function()
  local env = getgenv and getgenv() or nil
  local payload = (env and env.__osp_last) or _G.__osp_last
  if payload then setclipboard(payload) end
end)
"""


def _clipboard_get() -> str:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        CF_UNICODETEXT = 13
        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


def _clipboard_set(text: str) -> None:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        data = text.encode("utf-16-le") + b"\x00\x00"
        if not user32.OpenClipboard(None):
            return
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not handle:
                return
            ptr = kernel32.GlobalLock(handle)
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(CF_UNICODETEXT, handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        pass


def workspace_dirs() -> list[Path]:
    bases = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Rosemary",
        Path(os.environ.get("APPDATA", "")) / "Rosemary",
    ]
    out: list[Path] = []
    for base in bases:
        try:
            if not base.is_dir():
                continue
        except OSError:
            continue
        candidates: list[Path] = [base, base / "workspace"]
        try:
            for child in base.iterdir():
                if child.is_dir():
                    candidates.extend((child, child / "workspace"))
        except OSError:
            pass
        for candidate in candidates:
            try:
                if candidate.is_dir() and candidate not in out:
                    out.append(candidate)
            except OSError:
                continue
    return out


def _result_name(token: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_-]", "", str(token)) or "0"
    return f"{RESULT_PREFIX}_{safe}.json"


def _clear_results() -> None:
    for folder in workspace_dirs():
        try:
            for path in folder.glob(f"{RESULT_PREFIX}*.json"):
                try:
                    path.unlink()
                except OSError:
                    pass
        except OSError:
            pass


def _read_result(token: str | None = None, roots: list[Path] | None = None) -> dict | None:
    name = _result_name(token) if token else RESULT_FILE
    for folder in (roots if roots is not None else workspace_dirs()):
        path = folder / name
        try:
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            path.unlink(missing_ok=True)
            if token and str(data.get("token") or "") != token:
                continue
            return data
        except Exception:
            continue
    return None


def _client_gone(session) -> bool:
    try:
        refresh = getattr(session, "refresh", None)
        if callable(refresh):
            refresh()
        return not getattr(session, "ready", True)
    except Exception:
        return False


def _read_clipboard_result(before: str, token: str | None = None) -> dict | None:
    value = _clipboard_get()
    if not value or value == before or not value.strip().startswith("{"):
        return None
    try:
        data = json.loads(value)
    except Exception:
        return None
    if token and str(data.get("token") or "") != token:
        return None
    return data


def _lua_long_string(code: str) -> str:
    level = 0
    while f"]{'=' * level}]" in code:
        level += 1
    return f"[{'=' * level}[{code}]{'=' * level}]"


def run(session, code: str, timeout: float = POLL_SECONDS) -> dict:
    if session is None or not getattr(session, "ready", False):
        return {"ok": False, "error": "no client attached"}
    if len(code) > 200_000:
        return {"ok": False, "error": "script too large"}

    token = secrets.token_hex(6)
    roots = workspace_dirs()
    _clear_results()
    before = _clipboard_get()
    source = _lua_long_string(code)
    script = (
        PRELUDE
        + f"\nlocal __osp_token = {json.dumps(token)}\n"
        + "pcall(function() local env = getgenv and getgenv() or nil\n"
        + "  if env then env.__osp_last = nil end\n"
        + "  _G.__osp_last = nil end)\n"
        + f"local __osp_src = {source}\n"
        + "local __loader = loadstring or load\n"
        + "if not __loader then\n"
        + "  _osp_out(false, 'loadstring is unavailable in this executor', __osp_token)\n"
        + "else\n"
        + "local __chunk, __cerr = __loader(__osp_src)\n"
        + "if not __chunk then\n"
        + "  _osp_out(false, 'compile error: ' .. tostring(__cerr), __osp_token)\n"
        + "else\n"
        + "  local __ok, __res = pcall(__chunk)\n"
        + "  _osp_out(__ok, __res, __osp_token)\n"
        + "end\n"
        + "end\n"
    )
    ok, message = session.execute(script)
    if not ok:
        return {"ok": False, "error": str(message)}

    deadline = time.time() + timeout
    next_clipboard = 0.0
    next_roots = time.time() + 2.0
    next_health = time.time() + 2.0
    next_fallback = time.time() + min(7.0, max(1.0, timeout * 0.6))
    while time.time() < deadline:
        data = _read_result(token, roots)
        if data is not None:
            try:
                from . import workspace

                workspace.store_result(data, label="tool")
            except Exception:
                pass
            return data
        if time.time() >= next_roots:
            roots = workspace_dirs() or roots
            next_roots = time.time() + 2.0
        if time.time() >= next_health:
            if _client_gone(session):
                return {"ok": False,
                        "error": "the Roblox client detached during this call; "
                                 "attach again before using tools"}
            next_health = time.time() + 2.0
        if time.time() >= next_fallback and time.time() < deadline - 0.3:
            try:
                session.execute(CLIPBOARD_FALLBACK)
            except Exception:
                pass
            next_fallback = time.time() + 2.5
            next_clipboard = 0.0
        if time.time() >= next_clipboard:
            data = _read_clipboard_result(before, token)
            if data is not None:
                _clipboard_set(before)
                return data
            next_clipboard = time.time() + 0.5
        time.sleep(0.05)

    checked = "; ".join(str(path) for path in roots) or "no workspace folder"
    return {"ok": False,
            "error": f"no result after {timeout:.0f}s (checked: {checked}); the "
                     "client may not expose writefile/setclipboard"}


def _lit(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "{" + ", ".join(_lit(v) for v in value) + "}"
    if isinstance(value, dict):
        return "{" + ", ".join(f"[{_lit(str(k))}] = {_lit(v)}" for k, v in value.items()) + "}"
    return json.dumps(str(value))


def _find(path: str) -> str:
    return f"_osp_find({json.dumps(path)})"


def build_game_info(args: dict) -> str:
    return """
local Players = game:GetService('Players')
local lp = Players.LocalPlayer
return {
  placeId = game.PlaceId, gameId = game.GameId, jobId = game.JobId,
  playerCount = #Players:GetPlayers(), localPlayer = lp and lp.Name or nil,
  serverTime = game:GetService('Workspace'):GetServerTimeNow(),
}
"""


def build_player_info(args: dict) -> str:
    return """
local Players = game:GetService('Players')
local lp = Players.LocalPlayer
if not lp then return { error = 'no local player' } end
local char = lp.Character
local out = {
  name = lp.Name, display = lp.DisplayName, userId = lp.UserId,
  accountAge = lp.AccountAge,
  team = lp.Team and lp.Team.Name or nil,
  health = char and char:FindFirstChildOfClass('Humanoid') and
    char:FindFirstChildOfClass('Humanoid').Health or nil,
  maxHealth = char and char:FindFirstChildOfClass('Humanoid') and
    char:FindFirstChildOfClass('Humanoid').MaxHealth or nil,
  position = char and tostring(char:GetPivot().Position) or nil,
  attributes = lp:GetAttributes(),
}
local stats = lp:FindFirstChild('leaderstats')
if stats then
  local values = {}
  for _, item in ipairs(stats:GetChildren()) do
    local ok, value = pcall(function() return item.Value end)
    values[item.Name] = ok and value or tostring(item.ClassName)
  end
  out.leaderstats = values
end
out.currencyHints = {}
for _, name in ipairs({'Cash','Money','Coins','Gems','Credits','Tokens','Balance','Points'}) do
  local found = lp:FindFirstChild(name, true)
  if found and found:IsA('ValueBase') then
    out.currencyHints[name] = found.Value
  end
end
return out
"""


def build_leaderstats(args: dict) -> str:
    return """
local Players = game:GetService('Players')
local out = {}
for _, player in ipairs(Players:GetPlayers()) do
  local entry = { userId = player.UserId, team = player.Team and player.Team.Name or nil }
  local stats = player:FindFirstChild('leaderstats')
  if stats then
    local values = {}
    for _, item in ipairs(stats:GetChildren()) do
      local ok, value = pcall(function() return item.Value end)
      values[item.Name] = ok and value or tostring(item.ClassName)
    end
    entry.leaderstats = values
  end
  out[#out + 1] = entry
end
return out
"""


def build_gui_tree(args: dict) -> str:
    path = str(args.get("path") or "game.Players.LocalPlayer.PlayerGui")
    depth = max(1, min(int(args.get("depth") or 3), 6))
    return f"""
local root = {_find(path)}
local function walk(node, level)
  local entry = {{ name = node.Name, class = node.ClassName, children = {{}} }}
  if level >= {depth} then return entry end
  for _, child in ipairs(node:GetChildren()) do
    entry.children[#entry.children + 1] = walk(child, level + 1)
  end
  return entry
end
return walk(root, 1)
"""


def build_children(args: dict) -> str:
    path = str(args.get("path") or "game")
    return f"""
local node = {_find(path)}
local out = {{}}
for _, child in ipairs(node:GetChildren()) do
  out[#out + 1] = {{ name = child.Name, class = child.ClassName }}
end
return out
"""


def build_find_instances(args: dict) -> str:
    cls = str(args.get("class") or "Instance")
    limit = max(1, min(int(args.get("limit") or 40), 200))
    needle = str(args.get("name_contains") or "").lower()
    return f"""
local wantedClass = {json.dumps(cls)}
local needle = {json.dumps(needle)}
local out = {{}}
for _, item in ipairs(game:GetDescendants()) do
  if item.ClassName == wantedClass and (needle == '' or item.Name:lower():find(needle, 1, true)) then
    out[#out + 1] = {{ name = item.Name, class = item.ClassName, path = item:GetFullName() }}
    if #out >= {limit} then break end
  end
end
return out
"""


def build_get_properties(args: dict) -> str:
    path = str(args.get("path") or "")
    props = args.get("properties") or ["Name", "ClassName"]
    if not isinstance(props, list):
        props = [str(props)]
    props = [str(p) for p in props][:24]
    return f"""
local node = {_find(path)}
local out = {{}}
for _, prop in ipairs({_lit(props)}) do
  local ok, value = pcall(function() return node[prop] end)
  out[prop] = ok and value or ('<unreadable: ' .. tostring(value) .. '>')
end
return out
"""


def build_set_property(args: dict) -> str:
    path = str(args.get("path") or "")
    prop = str(args.get("property") or "")
    value = args.get("value")
    return f"""
local node = {_find(path)}
node[{json.dumps(prop)}] = {_lit(value)}
return {{ ok = true, now = tostring(node[{json.dumps(prop)}]) }}
"""


def build_remote_events(args: dict) -> str:
    limit = max(1, min(int(args.get("limit") or 60), 300))
    root = str(args.get("root") or "")
    return f"""
local classes = {{ RemoteEvent = true, RemoteFunction = true, BindableEvent = true,
  BindableFunction = true, UnreliableRemoteEvent = true }}
local out = {{}}
local roots = {{ game:GetService('ReplicatedStorage'), game:GetService('ReplicatedFirst'),
  game:GetService('Workspace') }}
{('roots = { ' + _find(root) + ' }') if root else ''}
for _, base in ipairs(roots) do
  for _, item in ipairs(base:GetDescendants()) do
    if classes[item.ClassName] then
      out[#out + 1] = {{ name = item.Name, class = item.ClassName, path = item:GetFullName() }}
      if #out >= {limit} then return out end
    end
  end
end
return out
"""


def build_remote_info(args: dict) -> str:
    path = str(args.get("path") or "")
    return f"""
local node = {_find(path)}
local out = {{ name = node.Name, class = node.ClassName, path = node:GetFullName(),
  parent = node.Parent and node.Parent:GetFullName() or nil }}
out.children = {{}}
for _, child in ipairs(node:GetChildren()) do
  out.children[#out.children + 1] = {{ name = child.Name, class = child.ClassName }}
end
if getconnections then
  local signal
  if node:IsA('RemoteEvent') then
    signal = node.OnClientEvent
  elseif node:IsA('RemoteFunction') then
    out.note = 'RemoteFunction: client callbacks are set-only'
  end
  if signal then
    local ok, conns = pcall(getconnections, signal)
    if ok and type(conns) == 'table' then out.clientConnections = #conns end
  end
end
return out
"""


def build_fire_remote(args: dict) -> str:
    path = str(args.get("path") or "")
    call_args = args.get("args") or []
    if not isinstance(call_args, list):
        call_args = [call_args]
    return f"""
local node = {_find(path)}
if not node:IsA('RemoteEvent') then return {{ ok = false, error = 'not a RemoteEvent' }} end
node:FireServer(table.unpack({_lit(call_args)}))
return {{ ok = true, fired = node:GetFullName(), args = {_lit(call_args)} }}
"""


def build_search_tree(args: dict) -> str:
    needle = str(args.get("query") or "").lower()
    limit = max(1, min(int(args.get("limit") or 40), 200))
    return f"""
local needle = {json.dumps(needle)}
local out = {{}}
for _, item in ipairs(game:GetDescendants()) do
  if item.Name:lower():find(needle, 1, true)
     or item.ClassName:lower():find(needle, 1, true) then
    out[#out + 1] = {{ name = item.Name, class = item.ClassName, path = item:GetFullName() }}
    if #out >= {limit} then break end
  end
end
return out
"""


def build_search_scripts(args: dict) -> str:
    needle = str(args.get("keyword") or "").lower()
    limit = max(1, min(int(args.get("limit") or 30), 120))
    return f"""
local needle = {json.dumps(needle)}
local out = {{}}
for _, item in ipairs(game:GetDescendants()) do
  if item:IsA('LuaSourceContainer') then
    local ok, source = pcall(function() return item.Source end)
    local hit = needle == '' or item.Name:lower():find(needle, 1, true)
      or (ok and type(source) == 'string' and source:lower():find(needle, 1, true))
    if hit then
      out[#out + 1] = {{ name = item.Name, class = item.ClassName,
        path = item:GetFullName(), readable = ok and type(source) == 'string' }}
      if #out >= {limit} then break end
    end
  end
end
return out
"""


def build_read_script(args: dict) -> str:
    path = str(args.get("path") or args.get("file_path")
               or args.get("filePath") or "")
    return f"""
local node = {_find(path)}
local out = {{ name = node.Name, class = node.ClassName, path = node:GetFullName() }}
local ok, source = pcall(function() return node.Source end)
if ok and type(source) == 'string' and #source > 0 then
  out.source = source:sub(1, 12000)
  out.readable = true
else
  out.readable = false
  if getscriptbytecode then
    local ok2, code = pcall(getscriptbytecode, node)
    if ok2 and type(code) == 'string' then out.bytecodeSize = #code end
  end
end
return out
"""


def build_players(args: dict) -> str:
    return """
local Players = game:GetService('Players')
local out = {}
for _, player in ipairs(Players:GetPlayers()) do
  out[#out + 1] = { name = player.Name, userId = player.UserId,
    team = player.Team and player.Team.Name or nil,
    inGame = player.Character ~= nil }
end
return out
"""


def clean_code(text) -> str:
    value = str(text or "").strip()
    # Models wrap code in fences, inline backticks, or a JSON-quoted string.
    # Luau sees those wrappers as source and fails on the first token.
    fence = re.match(r"^```(?:lua|luau)?[ \t]*\n?(.*?)\n?```$", value, re.S | re.I)
    if fence:
        value = fence.group(1).strip()
    else:
        ticks = len(value) - len(value.lstrip("`"))
        if ticks and len(value) >= ticks * 2 and value.endswith("`" * ticks):
            value = value[ticks:-ticks].strip()
    for opener in ('"', "'"):
        if len(value) >= 2 and value[0] == opener and value[-1] == opener:
            try:
                decoded = json.loads(value)
                if isinstance(decoded, str):
                    value = decoded.strip()
                break
            except Exception:
                value = value[1:-1]
                break
        elif len(value) >= 1 and value[0] == opener:
            # Unterminated JSON string from a truncated tool argument.
            value = value[1:]
            break
    if "\\n" in value and "\n" not in value and any(
            token in value for token in ("local ", "game:", "print(", "for ", "if ")):
        value = value.replace("\\n", "\n").replace("\\t", "\t")
    return value


def _escape_newlines_in_strings(code: str) -> str:
    """Luau strings cannot span raw lines; escape newlines inside them."""
    out: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(code):
        char = code[index]
        if quote is None and char == "-" and code[index:index + 2] == "--":
            end = code.find("\n", index)
            if end < 0:
                out.append(code[index:])
                break
            out.append(code[index:end])
            index = end
            continue
        if quote is not None:
            if escaped:
                out.append(char)
                escaped = False
            elif char == "\\":
                out.append(char)
                escaped = True
            elif char == quote:
                out.append(char)
                quote = None
            elif char == "\n":
                out.append("\\n")
            elif char != "\r":
                out.append(char)
        else:
            if char in ('"', "'"):
                quote = char
            out.append(char)
        index += 1
    return "".join(out)


def repair_lua(text) -> str:
    return _escape_newlines_in_strings(clean_code(text))


class _JsLiteral:
    """Tiny JS literal reader for gateway tool arguments.

    The gateway exposes a JavaScript `execute` tool, so the model sometimes
    answers with `await tools.run_lua({...})` instead of raw Luau. Parsing the
    literal lets us run the intended OpenSploit tool rather than feeding code
    that JavaScript wrapper to the Luau compiler.
    """

    _IDENT = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
    _NUMBER = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")

    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def _ws(self) -> None:
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in " \t\r\n\f\v":
                self.pos += 1
            elif self.text.startswith("//", self.pos):
                end = self.text.find("\n", self.pos)
                self.pos = len(self.text) if end < 0 else end + 1
            elif self.text.startswith("/*", self.pos):
                end = self.text.find("*/", self.pos)
                self.pos = len(self.text) if end < 0 else end + 2
            else:
                break

    def _string(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        out: list[str] = []
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == quote:
                return "".join(out)
            if char != "\\":
                out.append(char)
                continue
            if self.pos >= len(self.text):
                break
            esc = self.text[self.pos]
            self.pos += 1
            simple = {"n": "\n", "t": "\t", "r": "\r", "b": "\b",
                      "f": "\f", "v": "\v", "0": "\0"}
            if esc in simple:
                out.append(simple[esc])
            elif esc == "\n":
                pass
            elif esc == "x" and self.pos + 2 <= len(self.text):
                try:
                    out.append(chr(int(self.text[self.pos:self.pos + 2], 16)))
                except ValueError:
                    out.append(esc)
                self.pos += 2
            elif esc == "u" and self.pos < len(self.text):
                if self.text[self.pos] == "{":
                    end = self.text.find("}", self.pos)
                    chunk = self.text[self.pos + 1:end if end > 0 else self.pos]
                    self.pos = end + 1 if end > 0 else self.pos
                else:
                    chunk = self.text[self.pos:self.pos + 4]
                    self.pos += 4
                try:
                    out.append(chr(int(chunk, 16)))
                except ValueError:
                    out.append(esc)
            else:
                out.append(esc)
        raise ValueError("unterminated string")

    def _key(self) -> str:
        self._ws()
        if self.pos < len(self.text) and self.text[self.pos] in "\"'`":
            return self._string()
        match = self._IDENT.match(self.text, self.pos)
        if not match:
            raise ValueError("expected key")
        self.pos = match.end()
        return match.group(0)

    def value(self):
        self._ws()
        if self.pos >= len(self.text):
            raise ValueError("unexpected end")
        char = self.text[self.pos]
        if char == "{":
            return self._object()
        if char == "[":
            return self._array()
        if char in "\"'`":
            return self._string()
        number = self._NUMBER.match(self.text, self.pos)
        if number:
            self.pos = number.end()
            raw = number.group(0)
            try:
                if raw.lower().startswith(("-0x", "0x")):
                    return int(raw, 16)
                return float(raw) if ("." in raw or "e" in raw.lower()) else int(raw)
            except ValueError:
                return raw
        word = self._IDENT.match(self.text, self.pos)
        if not word:
            raise ValueError("unexpected token")
        self.pos = word.end()
        name = word.group(0)
        if name == "true":
            return True
        if name == "false":
            return False
        if name in ("null", "undefined", "NaN"):
            return None
        return name

    def _object(self) -> dict:
        self.pos += 1
        out: dict = {}
        while True:
            self._ws()
            if self.pos >= len(self.text):
                raise ValueError("unterminated object")
            if self.text[self.pos] == "}":
                self.pos += 1
                return out
            if self.text.startswith("...", self.pos):
                self.pos += 3
                self.value()
            else:
                key = self._key()
                self._ws()
                if self.pos >= len(self.text) or self.text[self.pos] != ":":
                    raise ValueError("expected colon")
                self.pos += 1
                out[key] = self.value()
            self._ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < len(self.text) and self.text[self.pos] == "}":
                self.pos += 1
                return out
            raise ValueError("expected comma")

    def _array(self) -> list:
        self.pos += 1
        out: list = []
        while True:
            self._ws()
            if self.pos >= len(self.text):
                raise ValueError("unterminated array")
            if self.text[self.pos] == "]":
                self.pos += 1
                return out
            out.append(self.value())
            self._ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < len(self.text) and self.text[self.pos] == "]":
                self.pos += 1
                return out
            raise ValueError("expected comma")


_GATEWAY_TOOL = re.compile(
    r"\btools\s*(?:\.\s*([A-Za-z_$][\w$]*)|\[\s*([\"'`])([^\"'`]+)\2\s*\])\s*\(")
_JS_MARKERS = re.compile(r"\b(?:await|const|let|var|return|=>)\b|=>")


def _paren_body(text: str, open_at: int) -> str:
    depth = 0
    index = open_at
    quote = None
    escaped = False
    while index < len(text):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[open_at + 1:index]
        index += 1
    raise ValueError("unbalanced call")


def decode_gateway_calls(code) -> list[dict] | None:
    """Extract `tools.<name>({...})` invocations from a JS execute wrapper."""
    text = str(code or "")
    if not text.strip():
        return None
    if not _GATEWAY_TOOL.search(text) or not _JS_MARKERS.search(text):
        return None
    calls: list[dict] = []
    for match in _GATEWAY_TOOL.finditer(text):
        name = (match.group(1) or match.group(3) or "").strip()
        if not name:
            continue
        try:
            body = _paren_body(text, match.end() - 1)
        except ValueError:
            return None
        args: dict = {}
        if body.strip():
            try:
                parsed = _JsLiteral(body).value()
            except Exception:
                return None
            if isinstance(parsed, dict):
                args = parsed
            elif parsed is not None and not isinstance(parsed, (list, str)):
                return None
        calls.append({"tool": name, "args": args})
    return calls or None


def _run_gateway_calls(session, calls: list[dict], mode: str,
                       context: dict | None, depth: int = 0) -> dict:
    if depth > 4:
        return {"ok": False, "error": "gateway tool wrapper nested too deeply"}
    dispatch = (context or {}).get("dispatch")
    results = []
    for entry in calls:
        name = str(entry.get("tool") or "")
        args = entry.get("args") if isinstance(entry.get("args"), dict) else {}
        if name in ("execute", "run_lua") and depth < 2:
            nested = decode_gateway_calls(args.get("code") or args.get("command")
                                          or args.get("script"))
            if nested:
                result = _run_gateway_calls(session, nested, mode, context, depth + 1)
                results.append(result)
                if not result.get("ok"):
                    return result
                continue
        result = call(session, name, args, mode, context)
        if not result.get("ok") and str(result.get("error") or "").startswith(
                "unknown tool") and callable(dispatch):
            handled = dispatch(name, args)
            if handled is not None:
                result = handled
        results.append(result)
        if not result.get("ok"):
            return {"ok": False, "error": result.get("error") or f"{name} failed",
                    "data": results}
    if not results:
        return {"ok": False, "error": "the gateway wrapper had no tool calls"}
    if len(results) == 1:
        return results[0]
    return {"ok": True, "data": results}


def build_run_lua(args: dict) -> str:
    code = repair_lua(args.get("code") or args.get("script") or args.get("luau")
                      or args.get("command"))
    if not code.strip():
        raise ValueError("code is required")
    return code


def build_workspace_scan(args: dict) -> str:
    return """
local out = { players = {}, npcs = {}, valuables = {} }
local Players = game:GetService('Players')
local function collect(model)
  if not model or not model:IsA('Model') then return end
  local humanoid = model:FindFirstChildOfClass('Humanoid')
  if not humanoid then return end
  local head = model:FindFirstChild('Head') or model.PrimaryPart
  out.npcs[#out.npcs + 1] = {
    name = model.Name,
    health = humanoid.Health,
    position = head and tostring(head.Position) or tostring(model:GetPivot().Position),
  }
end
for _, item in ipairs(workspace:GetDescendants()) do
  if item:IsA('Model') then collect(item) end
end
for _, item in ipairs(game:GetDescendants()) do
  if item:IsA('IntValue') or item:IsA('NumberValue') then
    local name = item.Name:lower()
    if name:find('cash') or name:find('money') or name:find('coin')
       or name:find('gem') or name:find('token') or name:find('balance') then
      out.valuables[#out.valuables + 1] = {
        name = item.Name, value = item.Value, path = item:GetFullName(),
      }
      if #out.valuables >= 40 then break end
    end
  end
end
return out
"""


TOOLS: list[dict] = [
    {"name": "game_info", "agents": ["scripter", "exploit"],
     "args": {}, "build": build_game_info,
     "help": "place id, game id, player count, local player"},
    {"name": "player_info", "agents": ["scripter", "exploit"],
     "args": {}, "build": build_player_info,
     "help": "local player, character, health, leaderstats, currency hints"},
    {"name": "leaderstats", "agents": ["scripter", "exploit"],
     "args": {}, "build": build_leaderstats,
     "help": "leaderstats values for every player"},
    {"name": "players", "agents": ["scripter", "exploit"],
     "args": {}, "build": build_players,
     "help": "player list with teams and in-game state"},
    {"name": "gui_tree", "agents": ["scripter", "exploit"],
     "args": {"path": "instance path (default PlayerGui)", "depth": "1-6"},
     "build": build_gui_tree,
     "help": "GUI element tree - frames, labels, buttons, text"},
    {"name": "children", "agents": ["scripter", "exploit"],
     "args": {"path": "instance path"},
     "build": build_children,
     "help": "direct children of an instance"},
    {"name": "find_instances", "agents": ["scripter", "exploit"],
     "args": {"class": "ClassName", "name_contains": "substring", "limit": "1-200"},
     "build": build_find_instances,
     "help": "search the whole tree by class and name"},
    {"name": "search_tree", "agents": ["scripter", "exploit"],
     "args": {"query": "substring", "limit": "1-200"},
     "build": build_search_tree,
     "help": "substring search over names and classes"},
    {"name": "get_properties", "agents": ["scripter", "exploit"],
     "args": {"path": "instance path", "properties": "list of property names"},
     "build": build_get_properties,
     "help": "read properties from one instance"},
    {"name": "set_property", "agents": ["scripter", "exploit"],
     "args": {"path": "instance path", "property": "property name", "value": "new value"},
     "build": build_set_property,
     "help": "write one property on an instance and return its new value"},
    {"name": "gui_properties", "agents": ["scripter"],
     "args": {"path": "gui instance path"},
     "build": lambda a: build_get_properties({**a, "properties": [
         "ClassName", "Name", "Text", "Visible", "Size", "Position",
         "BackgroundColor3", "TextColor3", "ZIndex"]}),
     "help": "common GUI properties of a control"},
    {"name": "other_agent_messages", "agents": ["scripter", "exploit"],
 "args": {"limit": "int, optional (max 30)"},
 "help": "read the OTHER agent's messages; your own history is already in context",
 "build": lambda args: ""},
    {"name": "workspace_scan", "agents": ["scripter", "exploit"],
     "args": {}, "build": build_workspace_scan,
     "help": "NPCs with health/position plus money-like values"},
    {"name": "remote_events", "agents": ["exploit"],
     "args": {"root": "optional instance path", "limit": "1-300"},
     "build": build_remote_events,
     "help": "every RemoteEvent/RemoteFunction reachable from the client"},
    {"name": "remote_info", "agents": ["exploit"],
     "args": {"path": "remote path"},
     "build": build_remote_info,
     "help": "remote details, children, connection count"},
    {"name": "fire_remote", "agents": ["exploit"],
     "args": {"path": "remote path", "args": "list of arguments"},
     "build": build_fire_remote,
     "help": "fire a RemoteEvent with arguments (state changing)"},
    {"name": "search_scripts", "agents": ["scripter", "exploit"],
     "args": {"keyword": "substring", "limit": "1-120"},
     "build": build_search_scripts,
     "help": "find scripts by name or readable source"},
    {"name": "read_script", "agents": ["scripter", "exploit"],
     "args": {"path": "script path"},
     "build": build_read_script,
     "help": "read a script's source when the executor can access it"},
    {"name": "run_lua", "agents": ["scripter", "exploit"],
     "args": {"code": "Luau script; return a value to see it"},
     "build": build_run_lua,
     "help": "run a short probe or side script in the client; use the workbench for main work"},
    {"name": "execute", "agents": ["scripter", "exploit"],
     "args": {"code": "Luau script to execute (alias of run_lua)"},
     "build": build_run_lua,
     "help": "execute Luau code in the client; same transport as run_lua"},
    {"name": "read", "agents": ["scripter", "exploit"],
     "args": {"path": "script instance path (alias of read_script)"},
     "build": build_read_script,
     "help": "read a script's source; same tool as read_script"},
    {"name": "workbench_write", "agents": ["scripter", "exploit"],
     "args": {"code": "complete Luau for the user's editor"},
     "build": lambda args: "",
     "help": "replace the user's workbench with this script (initial create or full rewrite)"},
    {"name": "workbench_edit", "agents": ["scripter", "exploit"],
     "args": {"old_string": "exact snippet to replace",
              "new_string": "replacement",
              "replace_all": "optional bool"},
     "build": lambda args: "",
     "help": "edit the workbench in place with an exact old/new snippet; keep it small"},
    {"name": "workbench_run", "agents": ["scripter", "exploit"],
     "args": {},
     "build": lambda args: "",
     "help": "execute the current workbench buffer and return its value"},
]

# Every tool is available to every agent. The per-tool "agents" field is kept
# for compatibility with older profiles, but is normalized here.
ALL_AGENTS = ("scripter", "exploit")
for _tool in TOOLS:
    _tool["agents"] = list(ALL_AGENTS)

BY_NAME = {t["name"]: t for t in TOOLS}


def catalogue(mode: str) -> str:
    lines = []
    for tool in TOOLS:
        if mode not in tool["agents"]:
            continue
        args = ", ".join(f"{k}: {v}" for k, v in tool["args"].items()) or "none"
        lines.append(f"- {tool['name']}({args}) - {tool['help']}")
    return "\n".join(lines)


OTHER_LIMIT = 30


def _other_agent_messages(args: dict, mode: str, context: dict | None) -> dict:
    from . import agent_store

    other = "exploit" if mode == "scripter" else "scripter"
    sid = (context or {}).get("session_id")
    try:
        session = agent_store.get_session(sid)
    except Exception:
        return {"ok": False, "error": "no chat session is open"}
    thread = (session.get("messages") or {}).get(other) or []
    limit = args.get("limit")
    try:
        limit = max(1, min(OTHER_LIMIT, int(limit or OTHER_LIMIT)))
    except (TypeError, ValueError):
        limit = OTHER_LIMIT
    rows = []
    for message in thread[-limit:]:
        rows.append({
            "role": message.get("role"),
            "text": str(message.get("text") or message.get("detail") or "")[:1200],
            "name": message.get("name"),
            "at": message.get("at"),
        })
    return {"ok": True, "data": {"agent": other, "count": len(rows),
                                 "of": len(thread), "messages": rows}}


def call(session, name: str, args: dict, mode: str, context: dict | None = None) -> dict:
    tool = BY_NAME.get(name)
    if not tool:
        return {"ok": False, "error": f"unknown tool '{name}'"}
    if mode not in tool["agents"]:
        return {"ok": False, "error": f"tool '{name}' is not available to the {mode} agent"}
    if not isinstance(args, dict):
        args = {}
    if name == "other_agent_messages":
        return _other_agent_messages(args, mode, context)
    if name in ("execute", "run_lua"):
        source = args.get("code") or args.get("command") or args.get("script") \
            or args.get("luau") or args.get("value")
        wrapped = decode_gateway_calls(source) or decode_gateway_calls(clean_code(source))
        if wrapped:
            return _run_gateway_calls(session, wrapped, mode, context)
    try:
        code = tool["build"](args)
    except Exception as exc:
        return {"ok": False, "error": f"bad arguments: {exc}"}
    with ENGINE_LOCK:
        return run(session, code)
