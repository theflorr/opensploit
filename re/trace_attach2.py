import os
import time
from pathlib import Path

import frida

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "solara_executor/dist/0.1.9a/SolaraV3.exe"
LOG = Path(os.environ.get("TEMP", ".")) / "opencode" / "attach_trace2.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("", encoding="utf-8")
RUN = int(os.environ.get("TRACE_SECONDS", "300"))

JS = r"""
const wanted = [
  "NtOpenProcess", "NtAllocateVirtualMemory", "NtAllocateVirtualMemoryEx",
  "NtProtectVirtualMemory", "NtWriteVirtualMemory", "NtReadVirtualMemory",
  "NtQueueApcThread", "NtQueueApcThreadEx", "NtCreateThreadEx",
  "NtSetContextThread", "NtGetContextThread", "NtSuspendThread", "NtResumeThread",
  "NtMapViewOfSection", "NtUnmapViewOfSection", "NtCreateSection",
  "NtOpenSection", "NtDuplicateObject", "NtCreateUserProcess",
  "DeviceIoControl", "NtDeviceIoControlFile", "NtFsControlFile",
  "VirtualAllocEx", "VirtualProtectEx", "WriteProcessMemory", "ReadProcessMemory",
  "QueueUserAPC", "CreateRemoteThread", "CreateRemoteThreadEx", "OpenProcess",
  "SetWindowsHookExW", "SetWindowsHookExA", "RtlCreateUserThread",
  "LdrLoadDll", "LoadLibraryW", "CreateProcessW"
];

function resolve(name) {
  try { const a = Module.findGlobalExportByName(name); if (a) return a; } catch (e) {}
  try { const a = Module.findExportByName(null, name); if (a) return a; } catch (e) {}
  try { const a = Module.getExportByName(null, name); if (a) return a; } catch (e) {}
  return null;
}
function num(a) { try { return a.toUInt32(); } catch (e) { return -1; } }

for (const name of wanted) {
  const addr = resolve(name);
  if (!addr) continue;
  try {
    Interceptor.attach(addr, {
      onEnter(args) {
        const p = { fn: name, a0: num(args[0]), a1: num(args[1]),
                    a2: num(args[2]), a3: num(args[3]) };
        if (name === "CreateProcessW" || name === "LoadLibraryW") {
          try { p.app = args[0].readUtf16String(); } catch (e) {}
          try { p.cmd = args[1] ? args[1].readUtf16String() : null; } catch (e) {}
        }
        try {
          p.bt = Thread.backtrace(this.context, Backtracer.ACCURATE)
            .map(DebugSymbol.fromAddress).slice(0, 6).map(s => s.toString());
        } catch (e) { p.bt = []; }
        send(p);
      }
    });
  } catch (e) {}
}
send({ fn: "agent-ready" });
"""


def find_or_spawn(device):
    for proc in device.enumerate_processes():
        if proc.name.lower().startswith("solarav3"):
            return proc.pid, False
    pid = device.spawn([str(EXE)], cwd=str(EXE.parent))
    return pid, True


def main() -> int:
    device = frida.get_local_device()
    pid, spawned = find_or_spawn(device)
    msg = f"{'spawned' if spawned else 'attached to existing'} SolaraV3.exe pid={pid}"
    print("[*] " + msg, flush=True)
    LOG.write_text(msg + "\n", encoding="utf-8")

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
                bt = " <- ".join(x.split("!")[-1] for x in p.get("bt", [])[:5])
                line = (f"{p['fn']:<26} a0={p['a0']} a1={p['a1']} a2={p['a2']} a3={p['a3']}"
                        f"{' app=' + str(p.get('app')) if p.get('app') else ''}"
                        f"   {bt}")
        print(line, flush=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    script.on("message", on_message)
    script.load()
    if spawned:
        device.resume(pid)
    print(f"[*] tracing {RUN}s", flush=True)

    end = time.time() + RUN
    while time.time() < end:
        time.sleep(1)
    try:
        session.detach()
    except Exception:
        pass
    print("[*] stopped", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
