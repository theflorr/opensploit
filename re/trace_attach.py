import os
import sys
import time
from pathlib import Path

import frida

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "solara_executor/dist/0.1.9a/SolaraV3.exe"
LOG = Path(os.environ.get("TEMP", ".")) / "opencode" / "attach_trace.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("", encoding="utf-8")

RUN_SECONDS = int(os.environ.get("TRACE_SECONDS", "240"))

JS = r"""
const wanted = [
  "VirtualAllocEx", "VirtualFreeEx", "WriteProcessMemory", "ReadProcessMemory",
  "QueueUserAPC", "CreateRemoteThread", "CreateRemoteThreadEx",
  "NtCreateThreadEx", "RtlCreateUserThread", "SetThreadContext", "GetThreadContext",
  "OpenProcess", "OpenThread", "SuspendThread", "ResumeThread",
  "CreateProcessW", "LoadLibraryW", "LoadLibraryExW", "LoadLibraryA",
  "NtMapViewOfSection", "NtUnmapViewOfSection", "CreateJobObjectW",
  "AssignProcessToJobObject", "SetWindowsHookExW", "CreateToolhelp32Snapshot"
];

function resolve(name) {
  try { const a = Module.findGlobalExportByName(name); if (a) return a; } catch (e) {}
  try { const a = Module.findExportByName(null, name); if (a) return a; } catch (e) {}
  try { const a = Module.getExportByName(null, name); if (a) return a; } catch (e) {}
  return null;
}

function argnum(a) {
  try { return a.toUInt32(); } catch (e) { return -1; }
}

for (const name of wanted) {
  const addr = resolve(name);
  if (!addr) continue;
  try {
    Interceptor.attach(addr, {
      onEnter(args) {
        const info = { fn: name, a0: argnum(args[0]), a1: argnum(args[1]),
                       a2: argnum(args[2]), a3: argnum(args[3]) };
        if (name === "CreateProcessW" || name === "LoadLibraryW" ||
            name === "LoadLibraryExW" || name === "LoadLibraryA") {
          try { info.app = args[0].readUtf16String(); } catch (e) {}
          try { info.cmd = args[1] ? args[1].readUtf16String() : null; } catch (e) {}
        }
        try {
          info.bt = Thread.backtrace(this.context, Backtracer.ACCURATE)
              .map(DebugSymbol.fromAddress).slice(0, 5).map(s => s.toString());
        } catch (e) { info.bt = []; }
        send(info);
      }
    });
  } catch (e) {}
}
send({ fn: "agent-ready" });
"""


def main() -> int:
    device = frida.get_local_device()
    pid = device.spawn([str(EXE)], cwd=str(EXE.parent))
    print(f"[*] spawned {EXE.name} pid={pid}", flush=True)
    LOG.write_text(f"spawned pid={pid}\n", encoding="utf-8")

    session = device.attach(pid)
    script = session.create_script(JS)

    def on_message(message, data):
        if message.get("type") != "send":
            line = f"[frida:{message.get('type')}] {message.get('description') or message}"
        else:
            p = message["payload"]
            if p.get("fn") == "agent-ready":
                line = "[*] agent ready"
            else:
                bt = " <- ".join(x.split("!")[-1] for x in p.get("bt", [])[:4])
                line = (f"{p['fn']:<26} a0={p['a0']} a1={p['a1']} a2={p['a2']} a3={p['a3']}"
                        f"{' app=' + str(p.get('app')) if p.get('app') else ''}"
                        f"{' cmd=' + str(p.get('cmd')) if p.get('cmd') else ''}"
                        f"   {bt}")
        print(line, flush=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    script.on("message", on_message)
    script.load()
    device.resume(pid)
    print(f"[*] resumed, tracing for {RUN_SECONDS}s", flush=True)

    end = time.time() + RUN_SECONDS
    try:
        while time.time() < end:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    try:
        session.detach()
    except Exception:
        pass
    print("[*] tracing stopped (UI left running)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
