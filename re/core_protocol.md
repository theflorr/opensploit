# Solara V3 core — protocol notes (0.1.9a)

Everything below was confirmed against a live `SolaraV3.dll` loaded by our own
host (not the official UI).

## Boot

```
LoadLibraryW(SolaraV3.dll)
SetEventSink(callback)          ; optional, but the client list arrives here
Start(guid) -> port             ; crow HTTP server on 127.0.0.1, POST-only routes
```

`SetEventSink(void*)` takes a pointer to a callback. Observed call:

```
callback(a=0x0000d3f1..., b=2, c=<char* json>)
  c -> {"7136":{"username":"...","thumb":"","status":0}}
```

So the sink is how the UI gets its client list. The payload is a map keyed by
pid, with `username`, `thumb` and `status`. `status: 0` = detected but not
attached (no injected module connected back). A healthy attached client would
move off 0.

## HTTP surface

Auth is a plain header on every request:

```
Guid: <the exact string passed to Start>
```

`POST` only; `GET` returns `405`.

| route | body | result |
|---|---|---|
| `/execute_script` | `{"client_id": <pid>, "script": "<lua>"}` | `200` empty on a known client, `404 Client not found` otherwise |
| `/request` | `{"request": "<name>", "client_id": <pid>, ...}` | builtin RPC (see below) |
| `/client_manager` | anything | `500 Internal Server Error`, unconditionally |
| `/state` | anything | `500 Internal Server Error` |

`/execute_script` validates the pid (only Roblox pids pass) and then answers
`200` even when the client has no injected module — the script is dropped. It is
**not** proof of execution.

## `/request` vocabulary

`/request` is a remote call into the core's native builtin table. Names are
looked up in a map; unknown names answer `400 Unknown request type`. Confirmed
accepted names (with their missing-argument errors):

```
WS_CONNECT   -> {"status":"ERROR","error":"missing url"}
WS_SEND      -> {"status":"ERROR","error":"missing or invalid id"}
WS_POLL      -> {"status":"ERROR","error":"missing or invalid id"}
WS_CLOSE     -> {"status":"ERROR","error":"missing or invalid id"}
getgenv      -> 400 Bad Request: cannot find key: address
readfile     -> 400 Bad Request: cannot find key: path
getscriptbytecode -> 400 Bad Request: cannot find key: address
```

`attach`, `inject`, `list_clients`, `attach_client`, `execute` etc. are **not**
request types — the attach verb is not exposed here.

## Client detection

The core finds Roblox without our help:

- `local_clients()` equivalent: it scans for `RobloxPlayerBeta.exe` and reports
  the pid, plus a username read from the process.
- `client_id` is always that pid.
- It does **not** connect to an already-running client, and it does not inject
  one that started before or after the core — verified both orders.

## Consequence

A client only becomes usable when an injected module inside Roblox opens a
loopback connection back to the core. Until then `/execute_script` returns 200
and nothing runs. Our host detects that with `established_pids(port)` and refuses
to report success (`Session.wait_for_channel`).

The official UI must perform that attach step through a path outside this HTTP
surface.
