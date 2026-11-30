import os
import time
from pathlib import Path

import frida

LOG = Path(os.environ.get("TEMP", ".")) / "opencode" / "attach_trace3.log"
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("", encoding="utf-8")
RUN = int(os.environ.get("TRACE_SECONDS", "300"))

JS = r"""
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
"""


def main() -> int:
    device = frida.get_local_device()
    targets = [p for p in device.enumerate_processes() if "solara" in p.name.lower()]
    if not targets:
        print("[!] no Solara process running", flush=True)
        return 1

    sessions = []

    def on_message(message, data):
        if message.get("type") != "send":
            line = f"[frida] {message.get('description') or message}"
        else:
            p = message["payload"]
            if p.get("fn") == "agent-ready":
                line = f"[*] agent ready, hooks={p.get('installed')}"
            else:
                bt = " <- ".join(x.split("!")[-1] for x in p.get("bt", [])[:5])
                line = (f"{p['fn']:<26} a0={p['a0']} a1={p['a1']} a2={p['a2']} a3={p['a3']}"
                        f"{' app=' + str(p.get('app')) if p.get('app') else ''}   {bt}")
        print(line, flush=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    for proc in targets:
        try:
            session = device.attach(proc.pid)
            script = session.create_script(JS)
            script.on("message", on_message)
            script.load()
            sessions.append((proc.pid, proc.name, session))
            head = f"[*] attached pid={proc.pid} name={proc.name}"
            print(head, flush=True)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(head + "\n")
        except Exception as exc:
            print(f"[!] attach {proc.pid} failed: {exc}", flush=True)

    if not sessions:
        return 1

    end = time.time() + RUN
    while time.time() < end:
        time.sleep(1)
    for _pid, _name, session in sessions:
        try:
            session.detach()
        except Exception:
            pass
    print("[*] stopped", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
