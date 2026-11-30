# Rosemary — architecture notes (build `DA16E356…`)

## Binaries

| file | size | type | protection |
|---|---|---|---|
| `Rosemary.exe` | 11,718,656 | Rust / Tauri 2 | none — no VM, no packer, normal section entropy |
| `module.dll` (payload) | 4,457,472 | MSVC C++ | none — no VM; contains Luau + `getgenv` + builtins |

Payload source (hardcoded in the exe):

```
https://github.com/thefreakingthings/files/raw/refs/heads/main/module.dll
```

Rust source paths leaked in the exe: `src\injector.rs`, `src\multiclient.rs`,
`src\updates.rs`, `src\logcrypto.rs`.

## Host ↔ module transport

Not HTTP. Verified live:

- The **in-game module creates a named pipe server**:

  ```
  \\.\pipe\rosemary-<RobloxPid>
  ```

  `GetNamedPipeServerProcessId` on a client handle returns the Roblox pid, so
  the module (inside Roblox) is the server and the host is a client.

- Byte-mode pipe (`NamedPipeType = 0`), no message boundaries.

- The pipe survives after `Rosemary.exe` is killed — the module keeps serving.

- A foreign client can open the pipe (we get a valid handle), but the module
  sends no greeting and ignores:

  ```
  {"type":"ping"}\n
  {"type":"execute","script":"print(1)"}\n
  4-byte LE/BE length + JSON
  plain "hello\n"
  raw Lua source
  ```

  So there is a handshake/auth or a framing we haven't matched. Strings inside
  `module.dll` are encrypted (`logcrypto` in the host), so no plain JSON keys
  (`"type"`, `"script"`, …) exist in the image.

- The module also bundles mbedTLS + a WebSocket stack, but those belong to the
  Lua-side `request` / `websocket` builtins, not to the host link.

- `127.0.0.1:63636` listening on the Roblox pid is Roblox's own local service,
  unrelated to the executor.

## What is left to make our own host

1. Locate the module's pipe handler: the dynamically resolved
   `CreateNamedPipeW`, the `ReadFile` call site and the code that frames /
   decrypts a request. The module has no VM, so this is bounded work.
2. Recover the handshake (likely a token or a length-prefixed encrypted blob).
3. Implement a Python host: connect to `\\.\pipe\rosemary-<pid>`, handshake,
   send `execute`, read stdout back.
4. Swap it into `opensploit.core.session.Session` in place of the Solara
   bridge.

## Triage comparison (this run)

| binary | runtime | packer/VM | payload location |
|---|---|---|---|
| SolaraV3.dll | MSVC | no packer, **in-function VM** in the 21.9 KB client manager | n/a (self-contained) |
| Rosemary.exe | Rust/Tauri | none | GitHub `module.dll` |
| Rosemary module.dll | MSVC | none | — |
| JJSploit.exe | Rust | none | fetched module |
| Fluxus.exe | — | **packed** (sections raw=0, 30 MB section, entropy 7.79, mangled name) | — |

Tooling: `re/triage_pe.py`, `re/ws_host.py`.


---

## Recovered pipe protocol (working)

Static route:

1. `0x18005d660` — pipe server: decrypts its own strings, `GetCurrentProcessId`,
   builds the pipe name, `CreateNamedPipe`, then loops:
2. `ReadFile(8)` → header. `dword[0] == 0x52534d59` (`"YMSR"`),
   `dword[4] == payload length` (1 .. 0x800000).
3. `ReadFile(len)` → payload into a `std::string`.
4. `0x1800dcac0` → lock, push the string onto a global `std::vector<std::string>`,
   unlock. Response written immediately: two bytes from `0x1803d7bbc` = **`"OK"`**.
5. Worker (`0x1800d7d00`) pops the queue and executes it as **Luau source**.

Live confirmation: `YMSR` + length + `print("OpenSploit host OK")` printed in the
game's F9 console, with Rosemary.exe closed.

### Notes

- Only one pipe instance: Rosemary's own UI holds it while open. Close the
  window after attaching; the module persists and frees the instance.
- Payload size cap 8 MiB; long scripts should be chunked.
- Output returns through the game console only; `read_console` is not exposed on
  this transport.
