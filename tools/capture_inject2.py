from __future__ import annotations

import ctypes
import struct
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import inject
from opensploit.core.rosemary import pipe_exists, roblox_pids

OUT = Path.home() / "AppData/Local/Temp/opensploit_capture"
WINDOW = 900
THREAD_QUERY_INFORMATION = 0x0040
ThreadQuerySetWin32StartAddress = 9

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")


class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ThreadID", wintypes.DWORD), ("th32OwnerProcessID", wintypes.DWORD),
                ("tpBasePri", ctypes.c_long), ("tpDeltaPri", ctypes.c_long),
                ("dwFlags", wintypes.DWORD)]


k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.OpenThread.restype = wintypes.HANDLE
ntdll.NtQueryInformationThread.restype = ctypes.c_long


def log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')}.{int(time.time()*1000)%1000:03d}  {message}"
    print(line, flush=True)
    with (OUT / "capture2.log").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def thread_ids(pid: int) -> set[int]:
    snapshot = k32.CreateToolhelp32Snapshot(0x4, 0)
    entry = THREADENTRY32()
    entry.dwSize = ctypes.sizeof(THREADENTRY32)
    found: set[int] = set()
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return found
    try:
        more = k32.Thread32First(snapshot, ctypes.byref(entry))
        while more:
            if entry.th32OwnerProcessID == pid:
                found.add(int(entry.th32ThreadID))
            more = k32.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snapshot)
    return found


def start_address(tid: int) -> int:
    thread = k32.OpenThread(THREAD_QUERY_INFORMATION, False, tid)
    if not thread:
        return 0
    try:
        value = ctypes.c_ulonglong()
        size = wintypes.ULONG()
        status = ntdll.NtQueryInformationThread(
            wintypes.HANDLE(thread), ThreadQuerySetWin32StartAddress,
            ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(size))
        return int(value.value) if status == 0 else 0
    finally:
        k32.CloseHandle(thread)


def main() -> int:
    pids = roblox_pids()
    if not pids:
        print("no game client running")
        return 2
    pid = pids[-1]
    OUT.mkdir(parents=True, exist_ok=True)
    handle = inject._open_process(pid)
    log(f"watching pid {pid}")

    remote_ntdll = inject._module_base(pid, handle, "ntdll.dll")
    sites = {}
    for name in inject.GUARDED_SYSCALLS:
        local = inject._local_stub(name)
        if not local:
            continue
        rva, clean = local
        site = inject._guard_site(pid, handle, remote_ntdll, rva)
        if site is None:
            continue
        sites[name] = (site, clean, inject._read_bytes(handle, site, inject.STUB_SIZE))
        log(f"guard {name:24} site {site:#x} bytes {sites[name][2][:5].hex()}")

    threads = thread_ids(pid)
    modules = {n for n, _b, _s in inject._modules(pid, handle)}
    log(f"baseline: {len(threads)} threads, {len(modules)} modules")

    started = time.time()
    patched: dict[str, float] = {}
    while time.time() - started < WINDOW:
        for name, (site, clean, original) in sites.items():
            current = inject._read_bytes(handle, site, inject.STUB_SIZE)
            if not current:
                continue
            if current != original and name not in patched:
                patched[name] = time.time()
                log(f"PATCHED {name} at {site:#x} -> {current[:11].hex()}")
            elif current == original and name in patched:
                log(f"restored {name} after {time.time() - patched.pop(name):.2f}s")

        now_threads = thread_ids(pid)
        for tid in sorted(now_threads - threads):
            log(f"new thread {tid} start={start_address(tid):#x}")
        threads = now_threads

        now_modules = {n for n, _b, _s in inject._modules(pid, handle)}
        for name in sorted(now_modules - modules):
            base = inject._module_base(pid, handle, name)
            log(f"new module {name} base={base:#x}")
        modules = now_modules

        if pipe_exists(pid):
            log("pipe up - injection finished")
            time.sleep(0.6)
            break
        time.sleep(0.1)

    log(f"done; log at {OUT / 'capture2.log'}")
    k32.CloseHandle(handle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
