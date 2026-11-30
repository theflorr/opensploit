from __future__ import annotations

import ctypes
import struct
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core.rosemary import pipe_exists, roblox_pids

k32 = ctypes.WinDLL("kernel32", use_last_error=True)

MEM_COMMIT = 0x1000
MEM_IMAGE = 0x1000000
MEM_PRIVATE = 0x20000
PAGE_EXECUTE = 0x10
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
READABLE = 0x02 | 0x04 | 0x20 | 0x40 | 0x80

PATCH_SIGNATURE = bytes.fromhex("4989cab84a0000000f05c3")

OUT = Path.home() / "AppData/Local/Temp/opensploit_capture"
WINDOW = 900


class MEMORY_BASIC_INFORMATION64(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong),
        ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", wintypes.DWORD),
        ("__alignment1", wintypes.DWORD),
        ("RegionSize", ctypes.c_ulonglong),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("__alignment2", wintypes.DWORD),
    ]


k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                               ctypes.POINTER(MEMORY_BASIC_INFORMATION64), ctypes.c_size_t]
k32.ReadProcessMemory.restype = wintypes.BOOL
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')}  {message}"
    print(line, flush=True)
    with (OUT / "capture.log").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def regions(handle) -> list[MEMORY_BASIC_INFORMATION64]:
    found = []
    address = 0
    info = MEMORY_BASIC_INFORMATION64()
    limit = 0x7FFFFFFFFFFF
    while address < limit:
        written = k32.VirtualQueryEx(handle, ctypes.c_void_p(address), ctypes.byref(info),
                                     ctypes.sizeof(info))
        if not written:
            address += 0x1000
            continue
        found.append(MEMORY_BASIC_INFORMATION64.from_buffer_copy(info))
        address = info.BaseAddress + info.RegionSize
    return found


def read(handle, address: int, size: int) -> bytes:
    buffer = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not k32.ReadProcessMemory(handle, ctypes.c_void_p(address), buffer, size,
                                 ctypes.byref(got)):
        return b""
    return buffer.raw[: got.value]


def main() -> int:
    pids = roblox_pids()
    if not pids:
        print("no game client running")
        return 2
    pid = pids[-1]
    OUT.mkdir(parents=True, exist_ok=True)
    handle = k32.OpenProcess(0x1F0FFF, False, pid)
    if not handle:
        print(f"cannot open pid {pid}")
        return 2
    log(f"watching pid {pid}; press Inject in the official window now")

    known = {r.BaseAddress: (r.RegionSize, r.Protect, r.Type)
             for r in regions(handle) if r.State == MEM_COMMIT}
    captured = set()
    started = time.time()
    pipe_seen = False

    tick = 0
    while time.time() - started < WINDOW:
        tick += 1
        for info in (regions(handle) if tick % 2 == 1 else []):
            if info.State != MEM_COMMIT or info.Type != MEM_PRIVATE:
                continue
            key = info.BaseAddress
            if key in known or info.RegionSize > 0x40000:
                continue
            known[key] = (info.RegionSize, info.Protect, info.Type)
            data = read(handle, info.BaseAddress, min(info.RegionSize, 0x1000))
            if not data:
                continue
            stamp = f"{info.BaseAddress:x}"
            if stamp in captured:
                continue
            captured.add(stamp)
            (OUT / f"region_{stamp}.bin").write_bytes(data)
            log(f"new private region {info.BaseAddress:#x} size={info.RegionSize:#x} "
                f"protect={info.Protect:#x} head={data[:32].hex()}")

        for info in (regions(handle) if tick % 5 == 0 else []):
            if info.State != MEM_COMMIT:
                continue
            if not (info.Protect & (PAGE_EXECUTE | PAGE_EXECUTE_READ |
                                    PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)):
                continue
            span = info.RegionSize
            chunk = b""
            if span <= 0x400000:
                chunk = read(handle, info.BaseAddress, span)
            else:
                for skip in range(0, min(span, 0x8000000), 0x400000):
                    piece = read(handle, info.BaseAddress + skip, 0x400000)
                    if PATCH_SIGNATURE in piece:
                        chunk = piece
                        info.BaseAddress += skip
                        break
            if not chunk:
                continue
            index = chunk.find(PATCH_SIGNATURE)
            if index >= 0:
                site = info.BaseAddress + index
                stamp = f"patch_{site:x}"
                if stamp not in captured:
                    captured.add(stamp)
                    start = max(0, index - 32)
                    window = chunk[start:index + 96]
                    (OUT / f"{stamp}.bin").write_bytes(window)
                    log(f"PATCH FOUND at {site:#x} in region {info.BaseAddress:#x} "
                        f"protect={info.Protect:#x}")
                    log(f"  before: {window[:32].hex()}")
                    log(f"  after : {window[32:].hex()}")

        if not pipe_seen and pipe_exists(pid):
            pipe_seen = True
            log("pipe is up - injection finished")
            time.sleep(1.0)
            break
        time.sleep(0.25)

    k32.CloseHandle(handle)
    log(f"done; dumps in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
