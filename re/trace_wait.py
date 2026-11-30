import os
import time
from pathlib import Path

import frida

LOG = Path(os.environ.get("TEMP", ".")) / "opencode" / "attach_trace4.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("", encoding="utf-8")
RUN = int(os.environ.get("TRACE_SECONDS", "900"))

JS = Path(__file__).with_name("_hooks.js")

JS_SRC = r"""
const wanted = [
  "NtOpenProcess", "NtAllocateVirtualMemory", "NtProtectVirtualMemory",
  "NtWriteVirtualMemory", "NtReadVirtualMemory", "NtQueueApcThread",
  "NtQueueApcThreadEx", "NtCreateThreadEx", "NtSetContextThread",
  "NtGetContextThread", "NtSuspendThread", "NtResumeThread",
  "NtMapViewOfSection", "NtUnmapViewOfSection", "NtCreateSection",
  "NtDuplicateObject", "DeviceIoControl", "NtDeviceIoControlFile",
  "VirtualAllocEx", "VirtualProtectEx", "WriteProcessMemory", "ReadProcessMemory",
  "QueueUserAPC", "CreateRemoteThread", "CreateRemoteThreadEx", "OpenProcess",
  "SetWindowsHookExW", "RtlCreateUserThread", "LdrLoadDll", "LoadLibraryW",
  "CreateProcessW", "ShellExecuteW", "WinExec"
];
function resolve(n) {
  try { const a = Module.findGlobalExportByName(n); if (a) return a; } catch (e) {}
  try { const a = Module.findExportByName(null, n); if (a) return a; } catch (e) {}
  try { const a = Module.getExportByName(null, n); if (a) return a; } catch (e) {}
  return null;
}
function num(a) { try { return a.toUInt32(); } catch (e) { return -1; } }
let installed = 0;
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
        }
        try {
          p.bt = Thread.backtrace(this.context, Backtracer.ACCURATE)
            .map(DebugSymbol.fromAddress).slice(0, 5).map(s => s.toString());
        } catch (e) { p.bt = []; }
        send(p);
      }
    });
    installed++;
  } catch (e) {}
}
send({ fn: "agent-ready", installed: installed });

(function hookStart(attempt) {
  let dll = null;
  try { dll = Process.getModuleByName("SolaraV3.dll"); } catch (e) {}
  if (!dll) {
    if (attempt < 30) setTimeout(() => hookStart(attempt + 1), 1000);
    return;
  }
  try {
    const start = dll.getExportByName("Start");
    Interceptor.attach(start, {
      onEnter(args) {
        try { this.guid = args[0].readUtf8String(); } catch (e) { this.guid = "?"; }
      },
      onLeave(ret) {
        send({ fn: "SOLARA_START", guid: this.guid, port: ret.toInt32() });
      }
    });
    send({ fn: "start-hooked", base: dll.base.toString() });
  } catch (e) {
    send({ fn: "start-hook-failed", err: String(e) });
  }
})(0);
"""


def log(line: str) -> None:
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def main() -> int:
    device = frida.get_local_device()
    sessions = {}
    deadline = time.time() + RUN
    log("[*] waiting for a Solara window …")

    while time.time() < deadline:
        for proc in device.enumerate_processes():
            if "solara" not in proc.name.lower() or proc.pid in sessions:
                continue
            try:
                session = device.attach(proc.pid)
                script = session.create_script(JS_SRC)

                def on_message(message, _data, _pid=proc.pid):
                    if message.get("type") != "send":
                        log(f"[{_pid}] [frida] {message.get('description') or message}")
                        return
                    p = message["payload"]
                    if p.get("fn") == "agent-ready":
                        log(f"[{_pid}] agent ready hooks={p.get('installed')}")
                        return
                    bt = " <- ".join(x.split("!")[-1] for x in p.get("bt", [])[:5])
                    log(f"[{_pid}] {p['fn']:<24} a0={p['a0']} a1={p['a1']} "
                        f"a2={p['a2']} a3={p['a3']}"
                        f"{' app=' + str(p.get('app')) if p.get('app') else ''}   {bt}")

                script.on("message", on_message)
                script.load()
                sessions[proc.pid] = session
                log(f"[*] hooked pid={proc.pid} name={proc.name}")
            except Exception as exc:
                log(f"[!] attach {proc.pid} ({proc.name}) failed: {exc}")
        time.sleep(1)

    for session in sessions.values():
        try:
            session.detach()
        except Exception:
            pass
    log("[*] stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
