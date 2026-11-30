import ctypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import inject
from opensploit.core.rosemary import live_pids, pipe_exists, roblox_pids


def alive(pid: int, handle) -> bool:
    return bool(inject._module_base(pid, handle, "kernel32.dll"))


def main() -> int:
    pids = roblox_pids()
    print("roblox:", pids, "live:", live_pids(), flush=True)
    if not pids:
        return 2
    pid = pids[-1]
    handle = inject._open_process(pid)
    print("module already loaded:", hex(inject._module_base(pid, handle, "module.dll") or 0))

    saved = inject.lift_syscall_guards(pid, handle, names=("NtCreateSection",))
    print(f"lifted {len(saved)} guard(s)")
    time.sleep(1.5)
    survived = alive(pid, handle)
    print("alive after lift:", survived)
    inject.restore_syscall_guards(handle, saved)
    time.sleep(0.4)
    print("alive after restore:", alive(pid, handle))
    if not survived:
        ctypes.windll.kernel32.CloseHandle(handle)
        print("RESULT: the lift alone is fatal")
        return 1
    ctypes.windll.kernel32.CloseHandle(handle)

    started = time.time()
    try:
        out = inject.attach(pid, timeout=10)
        print("ATTACH OK:", out, "in", round(time.time() - started, 1), "s")
    except Exception as exc:
        print("ATTACH FAILED:", type(exc).__name__, exc,
              "in", round(time.time() - started, 1), "s")
    print("pipes:", live_pids())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
