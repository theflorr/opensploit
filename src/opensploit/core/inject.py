from __future__ import annotations

import ctypes
import os
import re
import struct
import sys
import time
from ctypes import wintypes
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

PROCESS_ALL_ACCESS = 0x1F0FFF
PROCESS_MIN = 0x0002 | 0x0008 | 0x0010 | 0x0020 | 0x0040 | 0x0400 | 0x0800
THREAD_MIN = 0x0002 | 0x0008 | 0x0010 | 0x0040
MEM_COMMIT_RESERVE = 0x3000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
PAGE_EXECUTE_READWRITE = 0x40
TH32CS_SNAPTHREAD = 0x00000004
CONTEXT_AMD64 = 0x00100000
CONTEXT_FULL = CONTEXT_AMD64 | 0x0000000B
CONTEXT_SIZE = 0x4D0
OFFSET_CONTEXT_FLAGS = 0x30
OFFSET_RIP = 0xF8
STILL_ACTIVE = 259
GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS = 0x00000004
GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT = 0x00000002

DIR_IMPORT = 1
DIR_BASERELOC = 5
DIR_TLS = 9

REL_BASED_DIR64 = 10

GUARDED_SYSCALLS = (
    "NtCreateSection",
    "NtCreateThreadEx",
    "NtAllocateVirtualMemory",
    "NtProtectVirtualMemory",
    "NtMapViewOfSection",
)
STUB_SIZE = 11

STUB_MODULES = {"winhttp.dll", "cabinet.dll"}

if IS_WINDOWS:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
else:
    k32 = psapi = None


def _log(msg: str) -> None:
    try:
        from . import config

        logdir = config.data_dir() / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        with (logdir / "inject.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}  {msg}\n")
    except Exception:
        pass


class InjectError(RuntimeError):
    pass


if IS_WINDOWS:
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]

    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    k32.VirtualAllocEx.restype = ctypes.c_void_p
    k32.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                   wintypes.DWORD, wintypes.DWORD]

    k32.VirtualFreeEx.restype = wintypes.BOOL
    k32.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                  wintypes.DWORD]

    k32.WriteProcessMemory.restype = wintypes.BOOL
    k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

    k32.ReadProcessMemory.restype = wintypes.BOOL
    k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

    k32.VirtualProtectEx.restype = wintypes.BOOL
    k32.VirtualProtectEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]

    k32.GetModuleHandleW.restype = ctypes.c_void_p
    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    k32.GetModuleHandleExW.restype = wintypes.BOOL
    k32.GetModuleHandleExW.argtypes = [wintypes.DWORD, ctypes.c_void_p,
                                       ctypes.POINTER(ctypes.c_void_p)]

    k32.GetModuleFileNameW.restype = wintypes.DWORD
    k32.GetModuleFileNameW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD]

    k32.LoadLibraryW.restype = ctypes.c_void_p
    k32.LoadLibraryW.argtypes = [wintypes.LPCWSTR]

    k32.GetProcAddress.restype = ctypes.c_void_p
    k32.GetProcAddress.argtypes = [ctypes.c_void_p, wintypes.LPCSTR]

    k32.GetExitCodeThread.restype = wintypes.BOOL
    k32.GetExitCodeThread.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]

    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

    if hasattr(k32, "CreateRemoteThreadEx"):
        k32.CreateRemoteThreadEx.restype = wintypes.HANDLE
        k32.CreateRemoteThreadEx.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD)]

    k32.CreateRemoteThread.restype = wintypes.HANDLE
    k32.CreateRemoteThread.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]

    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]

    k32.OpenThread.restype = wintypes.HANDLE
    k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]

    k32.SuspendThread.restype = wintypes.DWORD
    k32.SuspendThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.ResumeThread.argtypes = [wintypes.HANDLE]

    k32.GetThreadTimes.restype = wintypes.BOOL
    k32.GetThreadTimes.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.c_void_p]

    k32.GetThreadContext.restype = wintypes.BOOL
    k32.GetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.SetThreadContext.restype = wintypes.BOOL
    k32.SetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]

    psapi.EnumProcessModulesEx.restype = wintypes.BOOL
    psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    psapi.GetModuleBaseNameW.restype = wintypes.DWORD
    psapi.GetModuleBaseNameW.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                         wintypes.LPWSTR, wintypes.DWORD]
    psapi.GetModuleInformation.restype = wintypes.BOOL
    psapi.GetModuleInformation.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                           ctypes.c_void_p, wintypes.DWORD]


class _THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", ctypes.c_long),
        ("tpDeltaPri", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
    ]


def module_path() -> Path:
    override = os.environ.get("OPENSPLOIT_MODULE_DLL")
    if override and Path(override).is_file():
        return Path(override)

    here = Path(__file__).resolve()
    roots = [here.parents[3], here.parents[2], here.parents[1]]
    for root in roots:
        for rel in ("re/vendors/rosemary_auto/module.dll",
                    "re/vendors/rosemary_auto/bin/module.dll"):
            candidate = root / rel
            if candidate.is_file():
                return candidate

    try:
        from . import config

        for name in ("module.dll", "engine/module.dll"):
            candidate = config.data_dir() / name
            if candidate.is_file():
                return candidate
    except Exception:
        pass

    raise InjectError("The engine module is missing. Update the engine, then retry.")


class PEImage:

    def __init__(self, raw: bytes):
        self.raw = raw
        if raw[:2] != b"MZ":
            raise InjectError("The engine module is damaged. Update the engine.")
        lfanew = struct.unpack_from("<I", raw, 0x3C)[0]
        if raw[lfanew:lfanew + 4] != b"PE\0\0":
            raise InjectError("The engine module is damaged. Update the engine.")
        coff = lfanew + 4
        self.machine, self.nsections = struct.unpack_from("<HH", raw, coff)
        opt_size = struct.unpack_from("<H", raw, coff + 16)[0]
        opt = coff + 20
        self.magic = struct.unpack_from("<H", raw, opt)[0]
        if self.magic != 0x20B:
            raise InjectError("The engine module is not 64-bit. Update the engine.")
        self.entry_rva = struct.unpack_from("<I", raw, opt + 16)[0]
        self.image_base = struct.unpack_from("<Q", raw, opt + 24)[0]
        self.size_of_image = struct.unpack_from("<I", raw, opt + 56)[0]
        self.size_of_headers = struct.unpack_from("<I", raw, opt + 60)[0]
        self.dir_offset = opt + 112
        self.sections: list[tuple[str, int, int, int, int]] = []
        table = opt + opt_size
        for index in range(self.nsections):
            base = table + index * 40
            name = raw[base:base + 8].rstrip(b"\0").decode("ascii", "replace")
            vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", raw, base + 8)
            self.sections.append((name, vaddr, vsize, rawptr, rawsize))

    def directory(self, index: int) -> tuple[int, int]:
        if self.dir_offset + (index + 1) * 8 > len(self.raw):
            return 0, 0
        return struct.unpack_from("<II", self.raw, self.dir_offset + index * 8)

    def offset(self, rva: int) -> int:
        for _name, vaddr, vsize, rawptr, rawsize in self.sections:
            span = max(vsize, rawsize)
            if vaddr <= rva < vaddr + span:
                return rawptr + (rva - vaddr)
        return rva

    def exports(self) -> tuple[dict[str, int], list[int]]:
        rva, size = self.directory(0)
        if not rva:
            return {}, []
        base = self.offset(rva)
        (num_functions, num_names, functions_rva, names_rva,
         ordinals_rva) = struct.unpack_from("<IIIII", self.raw, base + 20)
        names: dict[str, int] = {}
        try:
            for index in range(num_names):
                name_rva = struct.unpack_from(
                    "<I", self.raw, self.offset(names_rva) + index * 4)[0]
                ordinal = struct.unpack_from(
                    "<H", self.raw, self.offset(ordinals_rva) + index * 2)[0]
                function_rva = struct.unpack_from(
                    "<I", self.raw, self.offset(functions_rva) + ordinal * 4)[0]
                if rva <= function_rva < rva + size:
                    name = self.raw[self.offset(name_rva):].split(b"\0")[0].decode(
                        "ascii", "replace")
                    names[name] = -self.offset(function_rva)
                else:
                    name = self.raw[self.offset(name_rva):].split(b"\0")[0].decode(
                        "ascii", "replace")
                    names[name] = function_rva
        except Exception:
            pass
        ordinals = []
        try:
            for index in range(num_functions):
                ordinals.append(struct.unpack_from(
                    "<I", self.raw, self.offset(functions_rva) + index * 4)[0])
        except Exception:
            pass
        return names, ordinals

    def forwarder(self, name: str) -> tuple[str, str]:
        names, _ = self.exports()
        value = names.get(name)
        if value is None or value >= 0:
            raise InjectError("The engine module is damaged. Update the engine.")
        text = self.raw[value:].split(b"\0")[0].decode("ascii", "replace")
        module, _, symbol = text.partition(".")
        if not symbol:
            symbol = name
        return (module if module.lower().endswith(".dll") else module + ".dll"), symbol


def _open_process(pid: int) -> int:
    handle = k32.OpenProcess(PROCESS_MIN, False, pid)
    if not handle:
        handle = k32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
    if not handle:
        _log(f"OpenProcess pid={pid} failed err={ctypes.get_last_error()}")
        raise InjectError("Could not reach the game client.")
    return handle


def _module_base(pid: int, handle: int, name: str) -> int | None:
    needed = wintypes.DWORD()
    arr = (ctypes.c_void_p * 2048)()
    if not psapi.EnumProcessModulesEx(handle, arr, ctypes.sizeof(arr),
                                      ctypes.byref(needed), 0x03):
        return None
    count = min(2048, needed.value // ctypes.sizeof(ctypes.c_void_p))
    buf = ctypes.create_unicode_buffer(260)
    info = (ctypes.c_ubyte * 48)()
    for index in range(count):
        base = arr[index]
        if not psapi.GetModuleBaseNameW(handle, base, buf, 260):
            continue
        if buf.value.lower() != name.lower():
            continue
        if psapi.GetModuleInformation(handle, base, info, 48):
            return int(struct.unpack_from("<Q", bytes(info), 0)[0])
        return int(base or 0)
    return None


def _modules(pid: int, handle: int) -> list[tuple[str, int, int]]:
    needed = wintypes.DWORD()
    arr = (ctypes.c_void_p * 2048)()
    if not psapi.EnumProcessModulesEx(handle, arr, ctypes.sizeof(arr),
                                      ctypes.byref(needed), 0x03):
        return []
    count = min(2048, needed.value // ctypes.sizeof(ctypes.c_void_p))
    buf = ctypes.create_unicode_buffer(260)
    info = (ctypes.c_ubyte * 48)()
    found: list[tuple[str, int, int]] = []
    for index in range(count):
        entry = arr[index]
        if not psapi.GetModuleBaseNameW(handle, entry, buf, 260):
            continue
        if not psapi.GetModuleInformation(handle, entry, info, 48):
            continue
        base = struct.unpack_from("<Q", bytes(info), 0)[0]
        size = struct.unpack_from("<I", bytes(info), 8)[0]
        found.append((buf.value.lower(), base, size))
    return found


PIPE_GUARD_PATTERN = re.compile(
    rb"\x84\xdb\x0f\x84.{4}\x49\x8b\xce\xe8", re.S)
PIPE_GUARD_NOPS = b"\x90" * 6


def find_pipe_guard(code: bytes) -> int | None:
    match = PIPE_GUARD_PATTERN.search(code)
    if not match:
        return None
    return match.start() + 2


def _read_memory(handle, address: int, size: int) -> bytes | None:
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not k32.ReadProcessMemory(handle, ctypes.c_void_p(address),
                                 ctypes.cast(buf, ctypes.c_void_p), size,
                                 ctypes.byref(got)) or got.value != size:
        return None
    return buf.raw


def _patch_jcc(handle, address: int) -> bool:
    old = wintypes.DWORD()
    if not k32.VirtualProtectEx(handle, ctypes.c_void_p(address), 6,
                                PAGE_EXECUTE_READWRITE, ctypes.byref(old)):
        return False
    try:
        _write(handle, address, PIPE_GUARD_NOPS)
    finally:
        restore = wintypes.DWORD()
        k32.VirtualProtectEx(handle, ctypes.c_void_p(address), 6,
                             old.value, ctypes.byref(restore))
    return True


def unlock_pipe(pid: int) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        handle = _open_process(pid)
    except InjectError as exc:
        _log(f"pipe unlock pid={pid}: {exc}")
        return False
    try:
        target = None
        for name, base, _size in _modules(pid, handle):
            if name == "module.dll" or "rosemary" in name:
                target = base
                break
        if not target:
            return False
        base = target
        try:
            from .rosemary_profile import PROFILE

            offset = PROFILE.get("pipe_guard_offset")
        except Exception:
            offset = None
        rva = 0
        if offset:
            try:
                rva = int(offset, 0) if isinstance(offset, str) else int(offset)
            except Exception:
                rva = 0
        if rva:
            raw = _read_memory(handle, base + rva, 6)
            if raw == PIPE_GUARD_NOPS:
                return True
            if raw and raw[:2] == b"\x0f\x84":
                if _patch_jcc(handle, base + rva):
                    _log(f"pipe guard unlocked pid={pid} rva={rva:#x}")
                    return True

        header = _read_memory(handle, base, 0x1000)
        if not header or header[:2] != b"MZ":
            return False
        pe_off = struct.unpack_from("<I", header, 0x3C)[0]
        if header[pe_off:pe_off + 4] != b"PE\0\0":
            return False
        sections = struct.unpack_from("<H", header, pe_off + 6)[0]
        opt_size = struct.unpack_from("<H", header, pe_off + 20)[0]
        table = pe_off + 24 + opt_size
        for index in range(sections):
            entry = header[table + index * 40: table + (index + 1) * 40]
            if len(entry) < 40:
                break
            vsize, vaddr, rawsize = struct.unpack_from("<III", entry, 8)
            flags = struct.unpack_from("<I", entry, 36)[0]
            if not flags & 0x20000000:
                continue
            length = min(rawsize or vsize, 0x2000000)
            code = _read_memory(handle, base + vaddr, length)
            if not code:
                continue
            pos = find_pipe_guard(code)
            if pos is None:
                continue
            if code[pos:pos + 6] == PIPE_GUARD_NOPS:
                return True
            if _patch_jcc(handle, base + vaddr + pos):
                _log(f"pipe guard unlocked pid={pid} addr={base + vaddr + pos:#x}")
                return True
        return False
    except Exception as exc:
        _log(f"pipe unlock pid={pid} failed: {exc}")
        return False
    finally:
        k32.CloseHandle(handle)


def _base_of_module(modules, address: int) -> int:
    for _name, base, size in modules:
        if base <= address < base + size:
            return base
    return 0


def _owning_module(modules, address: int) -> str | None:
    for name, base, size in modules:
        if base <= address < base + size:
            return name
    return None


def _write(handle, address, data: bytes) -> None:
    written = ctypes.c_size_t()
    buffer = ctypes.create_string_buffer(data, len(data))
    ok = k32.WriteProcessMemory(handle, ctypes.c_void_p(address),
                                ctypes.cast(buffer, ctypes.c_void_p),
                                len(data), ctypes.byref(written))
    if not ok or written.value != len(data):
        _log(f"WriteProcessMemory addr={address:#x} failed err={ctypes.get_last_error()}")
        raise InjectError("Could not reach the game client.")


def _read_qword(handle, address) -> int:
    buf = ctypes.create_string_buffer(8)
    got = ctypes.c_size_t()
    if not k32.ReadProcessMemory(handle, ctypes.c_void_p(address),
                                 ctypes.cast(buf, ctypes.c_void_p), 8,
                                 ctypes.byref(got)) or got.value != 8:
        return 0
    return struct.unpack("<Q", buf.raw)[0]


def _alloc(handle, size: int, protect: int = PAGE_READWRITE, at: int | None = None) -> int:
    address = k32.VirtualAllocEx(handle, ctypes.c_void_p(at) if at else None,
                                 size, MEM_COMMIT_RESERVE, protect)
    if not address:
        if at:
            return 0
        _log(f"VirtualAllocEx {size} failed err={ctypes.get_last_error()}")
        raise InjectError("Could not reach the game client.")
    return int(address)


def _free(handle, address: int) -> None:
    try:
        k32.VirtualFreeEx(handle, ctypes.c_void_p(address), 0, MEM_RELEASE)
    except Exception:
        pass


def _threads_of(pid: int) -> list[int]:
    snapshot = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return []
    entry = _THREADENTRY32()
    entry.dwSize = ctypes.sizeof(_THREADENTRY32)
    found: list[int] = []
    try:
        more = k32.Thread32First(snapshot, ctypes.byref(entry))
        while more:
            if entry.th32OwnerProcessID == pid:
                found.append(int(entry.th32ThreadID))
            more = k32.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snapshot)
    return found


def _cpu_micros(thread) -> int:
    created = (wintypes.DWORD * 2)()
    exited = (wintypes.DWORD * 2)()
    kernel = (wintypes.DWORD * 2)()
    user = (wintypes.DWORD * 2)()
    if not k32.GetThreadTimes(thread, ctypes.byref(created), ctypes.byref(exited),
                              ctypes.byref(kernel), ctypes.byref(user)):
        return 0
    return ((kernel[1] << 32) | kernel[0]) + ((user[1] << 32) | user[0])


def _busy_threads(pid: int, sample: float = 0.3) -> list[int]:
    handles: list[tuple[int, int]] = []
    for tid in _threads_of(pid):
        thread = k32.OpenThread(THREAD_MIN, False, tid)
        if thread:
            handles.append((tid, thread))
    if not handles:
        return []
    before = [_cpu_micros(thread) for _tid, thread in handles]
    time.sleep(sample)
    scored: list[tuple[int, int]] = []
    for index, (tid, thread) in enumerate(handles):
        delta = _cpu_micros(thread) - before[index]
        scored.append((delta, tid))
    for _tid, thread in handles:
        k32.CloseHandle(thread)
    scored.sort(reverse=True)
    return [tid for delta, tid in scored if delta > 0]


_GOOD_THREADS: dict[int, list[int]] = {}


def _hijack_run(pid: int, handle, stub: int, slot: int, timeout: float,
                restore_on_timeout: bool = True) -> int:
    errors: list[str] = []
    modules = _modules(pid, handle)
    busy = _busy_threads(pid)
    known = [t for t in _GOOD_THREADS.get(pid, []) if t in _threads_of(pid)]
    busy = [t for t in busy if t not in known]
    rest = [t for t in _threads_of(pid) if t not in known and t not in busy]
    order = known + busy + rest
    for position, tid in enumerate(order):
        patient = position < max(1, len(known)) or tid in busy
        thread = k32.OpenThread(THREAD_MIN, False, tid)
        if not thread:
            continue
        try:
            if k32.SuspendThread(thread) == 0xFFFFFFFF:
                continue
            context = ctypes.create_string_buffer(CONTEXT_SIZE)
            struct.pack_into("<I", context, OFFSET_CONTEXT_FLAGS, CONTEXT_FULL)
            if not k32.GetThreadContext(thread, ctypes.cast(context, ctypes.c_void_p)):
                k32.ResumeThread(thread)
                continue
            saved = context.raw
            rip = struct.unpack_from("<Q", context, OFFSET_RIP)[0]
            owner = _owning_module(modules, rip)
            blocked = bool(owner and ("ntdll" in owner or "kernelbase" in owner
                                      or "win32u" in owner))
            if blocked and position >= max(1, len(known)):
                k32.ResumeThread(thread)
                continue
            struct.pack_into("<Q", context, OFFSET_RIP, stub)
            if not k32.SetThreadContext(thread, ctypes.cast(context, ctypes.c_void_p)):
                k32.ResumeThread(thread)
                continue
            k32.ResumeThread(thread)

            result = 0
            deadline = time.time() + (min(timeout, 25.0) if patient else 0.8)
            while time.time() < deadline:
                result = _read_qword(handle, slot)
                if result:
                    break
                time.sleep(0.01)

            if not result and not restore_on_timeout:
                _log(f"tid {tid} still inside the call; leaving it parked")
                raise InjectError("the loader did not finish in time")

            k32.SuspendThread(thread)
            if not result:
                probe = ctypes.create_string_buffer(CONTEXT_SIZE)
                struct.pack_into("<I", probe, OFFSET_CONTEXT_FLAGS, CONTEXT_FULL)
                if k32.GetThreadContext(thread, ctypes.cast(probe, ctypes.c_void_p)):
                    stuck = struct.unpack_from("<Q", probe, OFFSET_RIP)[0]
                    where = _owning_module(modules, stuck)
                    _log(f"tid {tid} still inside {where} at {stuck:#x} "
                         f"(offset {stuck - _base_of_module(modules, stuck):#x})")
            restored = ctypes.create_string_buffer(saved, CONTEXT_SIZE)
            k32.SetThreadContext(thread, ctypes.cast(restored, ctypes.c_void_p))
            k32.ResumeThread(thread)
            if result:
                _log(f"hijacked tid {tid}")
                _GOOD_THREADS.setdefault(pid, [])
                if tid not in _GOOD_THREADS[pid]:
                    _GOOD_THREADS[pid].insert(0, tid)
                return result
            errors.append(f"thread {tid} produced nothing")
        finally:
            k32.CloseHandle(thread)
    raise InjectError("; ".join(errors[-2:]) or "no running thread could be used")


def _spawn_thread(handle, start: int, timeout: float) -> bool:
    tid = wintypes.DWORD()
    thread = None
    if hasattr(k32, "CreateRemoteThreadEx"):
        thread = k32.CreateRemoteThreadEx(handle, None, 0, ctypes.c_void_p(start),
                                          None, 0, None, ctypes.byref(tid))
    if not thread:
        thread = k32.CreateRemoteThread(handle, None, 0, ctypes.c_void_p(start),
                                        None, 0, ctypes.byref(tid))
    if not thread:
        _log(f"CreateRemoteThread failed err={ctypes.get_last_error()}")
        return False
    try:
        if k32.WaitForSingleObject(thread, int(timeout * 1000)) != 0:
            return False
        code = wintypes.DWORD()
        k32.GetExitCodeThread(thread, ctypes.byref(code))
        return code.value == 0
    finally:
        k32.CloseHandle(thread)


def _call_stub(args: list[int], function: int, slot: int) -> bytes:
    a1, a2, a3, a4, a5 = (list(args) + [0] * 5)[:5]
    return b"".join([
        b"\x48\x83\xE4\xF0",
        b"\x48\x83\xEC\x30",
        b"\x48\xB9", struct.pack("<Q", a1),
        b"\x48\xBA", struct.pack("<Q", a2),
        b"\x49\xB8", struct.pack("<Q", a3),
        b"\x49\xB9", struct.pack("<Q", a4),
        b"\x48\xB8", struct.pack("<Q", a5),
        b"\x48\x89\x44\x24\x20",
        b"\x48\xB8", struct.pack("<Q", function),
        b"\xFF\xD0",
        b"\x48\xA3", struct.pack("<Q", slot),
    ])


def _remote_call(pid: int, handle, function: int, args: list[int],
                 timeout: float = 15.0, method: str = "auto") -> int:
    region = _alloc(handle, 0x1000, PAGE_EXECUTE_READWRITE)
    slot = region + 0x200
    _write(handle, slot, b"\x00" * 8)
    body = _call_stub(args, function, slot)
    try:
        exit_thread = _remote_address(pid, handle, "kernel32.dll", "ExitThread")
        finish = b"".join([
            b"\x48\x31\xC9",
            b"\x48\xB8", struct.pack("<Q", exit_thread),
            b"\xFF\xD0",
        ])
        if method != "hijack":
            _write(handle, region, body + finish + b"\xEB\xFE")
            if _spawn_thread(handle, region, timeout):
                value = _read_qword(handle, slot)
                if value:
                    return value

        _write(handle, region, body + b"\xEB\xFE")
        return _hijack_run(pid, handle, region, slot, timeout)
    finally:
        _free(handle, region)


def _local_path(name: str) -> str:
    handle = k32.LoadLibraryW(name)
    if not handle:
        raise InjectError("A library the engine needs is missing. Update the engine.")
    buf = ctypes.create_unicode_buffer(520)
    if not k32.GetModuleFileNameW(ctypes.c_void_p(handle), buf, 520):
        raise InjectError("A library the engine needs is missing. Update the engine.")
    return buf.value


def _owner_of(address: int) -> tuple[int, str]:
    owner = ctypes.c_void_p()
    ok = k32.GetModuleHandleExW(
        GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        ctypes.c_void_p(address), ctypes.byref(owner))
    if not ok or not owner.value:
        raise InjectError("Could not reach the game client.")
    buf = ctypes.create_unicode_buffer(260)
    psapi.GetModuleBaseNameW(ctypes.c_void_p(-1), owner, buf, 260)
    return int(owner.value), buf.value


def _read_bytes(handle, address: int, size: int) -> bytes:
    buffer = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not k32.ReadProcessMemory(handle, ctypes.c_void_p(address),
                                 ctypes.cast(buffer, ctypes.c_void_p), size,
                                 ctypes.byref(got)) or got.value != size:
        return b""
    return buffer.raw


def _local_stub(name: str) -> tuple[int, bytes] | None:
    ntdll = k32.GetModuleHandleW("ntdll.dll")
    address = k32.GetProcAddress(ctypes.c_void_p(ntdll), name.encode())
    if not ntdll or not address:
        return None
    rva = int(address) - int(ntdll)
    head = ctypes.create_string_buffer(16)
    ctypes.memmove(head, ctypes.c_void_p(address), 16)
    raw = head.raw
    if raw[:3] != b"\x4c\x8b\xd1" or raw[3] != 0xB8:
        return None
    number = struct.unpack_from("<I", raw, 4)[0]
    return rva, b"\x4C\x8B\xD1\xB8" + struct.pack("<I", number) + b"\x0F\x05\xC3"


def _guard_site(pid: int, handle, remote_ntdll: int, rva: int) -> int | None:
    stub_address = remote_ntdll + rva
    head = _read_bytes(handle, stub_address, 5)
    if len(head) == 5 and head[0] == 0xE9:
        return stub_address + 5 + struct.unpack("<i", head[1:5])[0]
    return stub_address


def lift_syscall_guards(pid: int, handle,
                       names=GUARDED_SYSCALLS) -> list[tuple[int, bytes, int]]:
    remote_ntdll = _module_base(pid, handle, "ntdll.dll")
    if not remote_ntdll:
        raise InjectError("Could not reach the game client.")
    saved: list[tuple[int, bytes, int]] = []
    for name in names:
        local = _local_stub(name)
        if not local:
            continue
        rva, stub = local
        site = _guard_site(pid, handle, remote_ntdll, rva)
        if site is None:
            continue
        current = _read_bytes(handle, site, STUB_SIZE)
        if not current:
            _log(f"cannot read guard for {name} at {site:#x}")
            continue
        if current == stub:
            continue
        old = wintypes.DWORD()
        if not k32.VirtualProtectEx(handle, ctypes.c_void_p(site), STUB_SIZE,
                                    PAGE_EXECUTE_READWRITE, ctypes.byref(old)):
            _log(f"protect failed for {name} at {site:#x} err={ctypes.get_last_error()}")
            continue
        try:
            _write(handle, site, stub)
        except InjectError as exc:
            _log(f"write failed for {name}: {exc}")
            continue
        saved.append((site, current, old.value))
        _log(f"lifted {name} at {site:#x} (was {current[:5].hex()})")
    return saved


def restore_syscall_guards(handle, saved: list[tuple[int, bytes, int]]) -> None:
    for address, original, protect in reversed(saved):
        try:
            _write(handle, address, original)
            old = wintypes.DWORD()
            k32.VirtualProtectEx(handle, ctypes.c_void_p(address), STUB_SIZE,
                                 protect, ctypes.byref(old))
        except Exception as exc:
            _log(f"restore failed at {address:#x}: {exc}")


def _strategy_remote_thread(pid, handle, path_addr: int) -> None:
    load = _remote_address(pid, handle, "kernel32.dll", "LoadLibraryW")
    tid = wintypes.DWORD()
    thread = None
    if hasattr(k32, "CreateRemoteThreadEx"):
        thread = k32.CreateRemoteThreadEx(handle, None, 0, ctypes.c_void_p(load),
                                          ctypes.c_void_p(path_addr), 0, None,
                                          ctypes.byref(tid))
    if not thread:
        thread = k32.CreateRemoteThread(handle, None, 0, ctypes.c_void_p(load),
                                        ctypes.c_void_p(path_addr), 0, ctypes.byref(tid))
    if not thread:
        raise InjectError(f"no remote thread ({ctypes.get_last_error()})")
    try:
        k32.WaitForSingleObject(thread, 20000)
        code = wintypes.DWORD()
        k32.GetExitCodeThread(thread, ctypes.byref(code))
        if not code.value:
            raise InjectError("remote thread returned 0")
    finally:
        k32.CloseHandle(thread)


def _remote_address(pid, handle, module: str, export: str) -> int:
    remote = _module_base(pid, handle, module)
    local = k32.GetModuleHandleW(module)
    if not remote or not local:
        _log(f"module lookup failed: {module} remote={remote} local={local}")
        raise InjectError("Could not reach the game client.")
    offset = k32.GetProcAddress(ctypes.c_void_p(local), export.encode())
    if not offset:
        raise InjectError("Could not reach the game client.")
    return int(remote) + (int(offset) - int(local))


def _strategy_hijack(pid: int, handle, path_addr: int) -> None:
    load = _remote_address(pid, handle, "kernel32.dll", "LoadLibraryW")
    result = _remote_call(pid, handle, load, [path_addr], timeout=12.0)
    if not result:
        raise InjectError("the module did not load (call returned 0)")


def _strategy_threaded_load(pid: int, handle, dll: Path) -> None:
    target = dll
    sibling = dll.parent / "bin" / dll.name
    if sibling.is_file():
        target = sibling

    saved = lift_syscall_guards(pid, handle,
                                names=("NtCreateSection", "NtCreateThreadEx"))
    remote_path = _alloc(handle, 0x1000)
    try:
        _write(handle, remote_path, str(target).encode("utf-16-le") + b"\x00\x00")
        load = _remote_address(pid, handle, "kernel32.dll", "LoadLibraryW")
        module = _remote_call(pid, handle, load, [remote_path],
                              timeout=30.0, method="hijack")
        if not module:
            raise InjectError("the loader refused the module")
        _log(f"loader returned {module:#x} for {target.name}")
    finally:
        _free(handle, remote_path)
        restore_syscall_guards(handle, saved)


def _strategy_stealth(pid: int, handle, dll: Path) -> None:
    from . import stealth

    target = dll
    sibling = dll.parent / "bin" / dll.name
    if sibling.is_file():
        target = sibling

    undo = None
    try:
        undo = stealth.hide_notifications(pid, handle)
    except InjectError as exc:
        _log(f"notifications not hidden: {exc}")

    saved = lift_syscall_guards(pid, handle, names=("NtCreateSection",
                                                    "NtMapViewOfSection",
                                                    "NtCreateThreadEx"))
    try:
        stealth.start_loader(pid, handle, str(target), timeout=25.0)
    finally:
        _log(f"guards left patched: {len(saved)}")
        if undo:
            stealth.restore_notifications(handle, undo)


class _Mapper:

    def __init__(self, pid: int, handle: int, force_map: bool = False):
        self.pid = pid
        self.handle = handle
        self.mapped: dict[str, int] = {}
        self.force_map = force_map
        self._null_thunk: int | None = None

    def base_of(self, name: str) -> int | None:
        resident = _module_base(self.pid, self.handle, name)
        if resident:
            return resident
        return self.mapped.get(name.lower())

    def ensure(self, name: str) -> int:
        base = self.base_of(name)
        if base:
            return base
        alias = Path(_local_path(name)).name
        base = self.base_of(alias)
        if base:
            self.mapped[name.lower()] = base
            return base
        if not self.force_map:
            base = self._load_resident(name)
            if base:
                self.mapped[name.lower()] = base
                return base
            _log(f"loader refused {name}; placing it by hand")
        base = self.map(_local_path(name))
        self.mapped[name.lower()] = base
        _log(f"mapped dependency {name} at {base:#x}")
        return base

    def _load_resident(self, name: str) -> int | None:
        path = _local_path(name)
        size = len(str(path).encode("utf-16-le")) + 2
        remote = _alloc(self.handle, max(0x1000, size))
        try:
            _write(self.handle, remote, str(path).encode("utf-16-le") + b"\x00\x00")
            load = _remote_address(self.pid, self.handle, "kernel32.dll", "LoadLibraryW")
            _remote_call(self.pid, self.handle, load, [remote], timeout=20.0)
        except InjectError:
            _log(f"dependency load failed: {name}")
            return None
        finally:
            _free(self.handle, remote)
        base = _module_base(self.pid, self.handle, name)
        if base:
            _log(f"loaded dependency {name} at {base:#x}")
        return base

    def symbol(self, module: str, name: str) -> int:
        local = k32.LoadLibraryW(module)
        if not local:
            raise InjectError("A library the engine needs is missing. Update the engine.")
        address = k32.GetProcAddress(ctypes.c_void_p(local), name.encode())
        if not address:
            return self._symbol_from_file(module, name)
        owner_base, owner_name = _owner_of(int(address))
        target_owner = self.ensure(owner_name)
        return target_owner + (int(address) - owner_base)

    def symbol_ordinal(self, module: str, ordinal: int) -> int:
        local = k32.LoadLibraryW(module)
        if local:
            address = k32.GetProcAddress(
                ctypes.c_void_p(local),
                ctypes.cast(ctypes.c_void_p(ordinal), ctypes.c_char_p))
            if address:
                owner_base, owner_name = _owner_of(int(address))
                return self.ensure(owner_name) + (int(address) - owner_base)
        image = PEImage(Path(_local_path(module)).read_bytes())
        _names, ordinals = image.exports()
        if ordinal - 1 < len(ordinals):
            return self.ensure(module) + ordinals[ordinal - 1]
        raise InjectError("The engine module is damaged. Update the engine.")

    def _symbol_from_file(self, module: str, name: str) -> int:
        image = PEImage(Path(_local_path(module)).read_bytes())
        names, _ordinals = image.exports()
        if name not in names:
            raise InjectError("The engine module is damaged. Update the engine.")
        rva = names[name]
        if rva < 0:
            forwarded_module, forwarded_name = image.forwarder(name)
            return self.symbol(forwarded_module, forwarded_name)
        return self.ensure(module) + rva

    def map(self, path: str) -> int:
        name = Path(path).name
        key = name.lower()
        if key in self.mapped:
            return self.mapped[key]

        raw = Path(path).read_bytes()
        image = PEImage(raw)
        size = image.size_of_image
        preferred = image.image_base

        base = _alloc(self.handle, size, PAGE_EXECUTE_READWRITE, at=preferred)
        if not base:
            base = _alloc(self.handle, size, PAGE_EXECUTE_READWRITE)
        delta = base - preferred
        self.mapped[key] = base
        _log(f"map start {name} base={base:#x} size={size:#x} delta={delta:#x}")

        try:
            buffer = bytearray(size)
            headers = min(image.size_of_headers, size)
            buffer[0:headers] = raw[0:headers]
            for _n, vaddr, _vsize, rawptr, rawsize in image.sections:
                if rawsize and vaddr + rawsize <= size:
                    buffer[vaddr:vaddr + rawsize] = raw[rawptr:rawptr + rawsize]

            if delta:
                self._relocate(image, buffer, delta)
                struct.pack_into("<Q", buffer, image.offset(self._base_reloc_field(image)), base)

            self._bind_imports(image, buffer)
            callbacks = self._tls_callbacks(image, buffer, delta)
            tls = self._prepare_tls(image, buffer)

            _write(self.handle, base, bytes(buffer))
            _log(f"map written {name} at {base:#x}")
            self._register_cfg(base, size)

            for callback in callbacks:
                _log(f"tls callback {name} at {callback:#x}")
                try:
                    _remote_call(self.pid, self.handle, callback, [base, 1, 0],
                                 timeout=6.0)
                except InjectError as exc:
                    _log(f"tls callback skipped for {name}: {exc}")
            if image.entry_rva:
                _log(f"entry call {name} at {base + image.entry_rva:#x}")
                if not self._call_entry(base + image.entry_rva, base, tls):
                    raise InjectError("the module refused to initialise")
            _log(f"map done {name} at {base:#x}")
            return base
        except Exception:
            self.mapped.pop(key, None)
            _free(self.handle, base)
            raise

    def _prepare_tls(self, image: PEImage, buffer: bytearray) -> dict | None:
        rva, size = image.directory(DIR_TLS)
        if not rva or size < 40:
            return None
        at = image.offset(rva)
        try:
            (raw_va, raw_end, index_va, _callbacks, zero_fill,
             _characteristics) = struct.unpack_from("<QQQQII", image.raw, at)
        except Exception:
            return None

        allocate = _remote_address(self.pid, self.handle, "kernel32.dll", "TlsAlloc")
        index = _remote_call(self.pid, self.handle, allocate, [], timeout=8.0)
        if index == 0xFFFFFFFF or index > 0x1000:
            _log("TlsAlloc failed inside the target")
            return None

        index_rva = index_va - image.image_base
        if 0 <= index_rva + 4 <= len(buffer):
            struct.pack_into("<I", buffer, index_rva, index)

        raw_size = (raw_end - raw_va) if raw_end > raw_va else 0
        template = b""
        if raw_size and raw_va:
            offset = image.offset(raw_va - image.image_base)
            template = image.raw[offset:offset + raw_size]
        block_size = max(1, raw_size + zero_fill)
        block = _alloc(self.handle, block_size)
        if template:
            _write(self.handle, block, template)
        _log(f"tls index={index} block={block:#x} size={block_size} template={raw_size}")
        return {"index": int(index), "block": block, "size": block_size}

    def _register_cfg(self, base: int, size: int) -> None:
        try:
            target = _remote_address(self.pid, self.handle, "kernelbase.dll",
                                     "SetProcessValidCallTargets")
        except InjectError:
            _log("SetProcessValidCallTargets unavailable")
            return
        pages = max(1, (size + 0xFFF) // 0x1000)
        table = _alloc(self.handle, pages * 16)
        try:
            _write(self.handle, table, b"".join(
                struct.pack("<QQ", page * 0x1000, 1) for page in range(pages)))
            ok = _remote_call(self.pid, self.handle, target,
                              [0xFFFFFFFFFFFFFFFF, base, size, pages, table],
                              timeout=10.0)
            _log(f"cfg registered {pages} pages: {ok}")
        except InjectError as exc:
            _log(f"cfg registration failed: {exc}")
        finally:
            _free(self.handle, table)

    def _call_entry(self, entry: int, base: int, tls: dict | None) -> int:
        if not tls:
            return _remote_call(self.pid, self.handle, entry, [base, 1, 0],
                                timeout=20.0)
        region = _alloc(self.handle, 0x1000, PAGE_EXECUTE_READWRITE)
        slot = region + 0x200
        _write(self.handle, slot, b"\x00" * 8)
        code = b"".join([
            b"\x65\x48\x8B\x04\x25\x58\x00\x00\x00",
            b"\x48\xB9", struct.pack("<Q", tls["index"] * 8),
            b"\x48\xBA", struct.pack("<Q", tls["block"]),
            b"\x48\x89\x14\x08",
            b"\x48\xB9", struct.pack("<Q", base),
            b"\x48\xBA", struct.pack("<Q", 1),
            b"\x45\x31\xC0",
            b"\x48\xB8", struct.pack("<Q", entry),
            b"\xFF\xD0",
            b"\x48\xA3", struct.pack("<Q", slot),
            b"\xEB\xFE",
        ])
        _write(self.handle, region, code)
        try:
            return _hijack_run(self.pid, self.handle, region, slot, 30.0)
        finally:
            _free(self.handle, region)

    def null_thunk(self) -> int:
        if not self._null_thunk:
            thunk = _alloc(self.handle, 0x1000, PAGE_EXECUTE_READWRITE)
            _write(self.handle, thunk, b"\x31\xC0\xC3")
            self._null_thunk = thunk
        return self._null_thunk

    @staticmethod
    def _base_reloc_field(image: PEImage) -> int:
        return image.dir_offset - 112 + 24

    def _relocate(self, image: PEImage, buffer: bytearray, delta: int) -> None:
        rva, size = image.directory(DIR_BASERELOC)
        if not rva:
            raise InjectError("The engine module is damaged. Update the engine.")
        cursor = image.offset(rva)
        end = cursor + size
        while cursor < end:
            page, block_size = struct.unpack_from("<II", image.raw, cursor)
            if block_size < 8:
                break
            count = (block_size - 8) // 2
            for index in range(count):
                entry = struct.unpack_from("<H", image.raw, cursor + 8 + index * 2)[0]
                if (entry >> 12) != REL_BASED_DIR64:
                    continue
                where = page + (entry & 0x0FFF)
                if where + 8 > len(buffer):
                    continue
                value = struct.unpack_from("<Q", buffer, where)[0]
                struct.pack_into("<Q", buffer, where, value + delta)
            cursor += block_size

    def _bind_imports(self, image: PEImage, buffer: bytearray) -> None:
        rva, _size = image.directory(DIR_IMPORT)
        if not rva:
            return
        cursor = image.offset(rva)
        while True:
            (original_thunk, _stamp, _chain, name_rva,
             first_thunk) = struct.unpack_from("<IIIII", image.raw, cursor)
            if not name_rva and not first_thunk:
                break
            module = image.raw[image.offset(name_rva):].split(b"\0")[0].decode(
                "ascii", "replace")
            stub_bind = module.lower() in STUB_MODULES
            if stub_bind:
                _log(f"binding {module} to the null thunk")
            thunk_rva = original_thunk or first_thunk
            index = 0
            while True:
                value = struct.unpack_from("<Q", image.raw, image.offset(thunk_rva) + index * 8)[0]
                if not value:
                    break
                if stub_bind:
                    address = self.null_thunk()
                elif value & (1 << 63):
                    ordinal = value & 0xFFFF
                    address = self.symbol_ordinal(module, ordinal)
                else:
                    hint_name = image.offset(value & 0x7FFFFFFF)
                    symbol = image.raw[hint_name + 2:].split(b"\0")[0].decode(
                        "ascii", "replace")
                    address = self.symbol(module, symbol)
                target = first_thunk + index * 8
                if target + 8 <= len(buffer):
                    struct.pack_into("<Q", buffer, target, address)
                index += 1
            cursor += 20

    def _tls_callbacks(self, image: PEImage, buffer: bytearray,
                       delta: int = 0) -> list[int]:
        rva, size = image.directory(DIR_TLS)
        if not rva or size < 40:
            return []
        base_at = image.offset(rva)
        try:
            callbacks_va = struct.unpack_from("<Q", image.raw, base_at + 24)[0]
            index_rva = struct.unpack_from("<Q", image.raw, base_at + 16)[0]
            if not callbacks_va:
                return []
            callbacks_rva = callbacks_va - image.image_base
            restart_rva = (index_rva - image.image_base) if index_rva else 0
            if restart_rva and restart_rva + 4 <= len(buffer):
                struct.pack_into("<I", buffer, restart_rva, 0)
            found: list[int] = []
            offset = image.offset(callbacks_rva)
            for _ in range(32):
                value = struct.unpack_from("<Q", image.raw, offset)[0]
                if not value:
                    break
                found.append(value + delta)
                offset += 8
            return found
        except Exception:
            return []


def _strategy_manual_map(pid: int, handle, dll: Path, force_map: bool = False) -> None:
    mapper = _Mapper(pid, handle, force_map=force_map)

    raw = Path(dll).read_bytes()
    image = PEImage(raw)
    rva, _size = image.directory(DIR_IMPORT)
    if rva:
        cursor = image.offset(rva)
        while True:
            (_t, _s, _c, name_rva, first_thunk) = struct.unpack_from(
                "<IIIII", image.raw, cursor)
            if not name_rva and not first_thunk:
                break
            name = image.raw[image.offset(name_rva):].split(b"\0")[0].decode(
                "ascii", "replace")
            try:
                mapper.ensure(name)
            except InjectError:
                raise
            cursor += 20

    base = mapper.map(str(dll))
    _log(f"manual map complete: {dll.name} at {base:#x}")


def inject(pid: int, dll: Path | None = None,
           strategies=("stealth", "threaded"),
           wait: float = 6.0, verify=None) -> str:
    if not IS_WINDOWS:
        raise InjectError("Attaching needs Windows with the game running.")
    target = Path(dll) if dll else module_path()
    if not target.is_file():
        raise InjectError("The engine module is missing. Update the engine, then retry.")
    if struct.calcsize("P") != 8:
        raise InjectError("This build of OpenSploit needs a 64-bit Python.")

    if verify is None:
        from .rosemary import pipe_exists as verify

    handle = _open_process(pid)
    try:
        if verify(pid):
            return "already attached"

        path_addr = _alloc(handle, 0x1000)
        _write(handle, path_addr, str(target).encode("utf-16-le") + b"\x00\x00")

        failures: list[str] = []
        try:
            for name in strategies:
                try:
                    if name == "remote_thread":
                        _strategy_remote_thread(pid, handle, path_addr)
                    elif name == "hijack":
                        _strategy_hijack(pid, handle, path_addr)
                    elif name == "stealth":
                        _strategy_stealth(pid, handle, target)
                    elif name == "threaded":
                        _strategy_threaded_load(pid, handle, target)
                    elif name == "manual_map":
                        _strategy_manual_map(pid, handle, target)
                    else:
                        continue
                except InjectError as exc:
                    failures.append(f"{name}: {exc}")
                    _log(f"inject pid={pid} strategy={name} failed: {exc}")
                    continue

                deadline = time.time() + wait
                while time.time() < deadline:
                    if verify(pid):
                        _log(f"inject pid={pid} strategy={name} ok")
                        return name
                    time.sleep(0.1)
                failures.append(f"{name}: loaded but never answered")
                _log(f"inject pid={pid} strategy={name} loaded but silent")
        finally:
            _free(handle, path_addr)

        _log(f"inject pid={pid} all strategies failed: {failures}")
        raise InjectError("The client refused the module. Close the game and "
                          "reopen it, then retry.")
    finally:
        k32.CloseHandle(handle)


def wait_for_pipe(pid: int, timeout: float = 8.0) -> bool:
    from .rosemary import pipe_exists

    deadline = time.time() + timeout
    while time.time() < deadline:
        if pipe_exists(pid):
            return True
        time.sleep(0.1)
    return False


def _windowed_client(candidates: list[int]) -> int | None:
    if not IS_WINDOWS or not candidates:
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except Exception:
        return None

    user32.EnumWindows.restype = wintypes.BOOL
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    wanted = set(int(c) for c in candidates)
    hits: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _param):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in wanted and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                title = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, title, length + 1)
                if "roblox" in title.value.lower():
                    hits.append(int(pid.value))
        return True

    user32.EnumWindows(ctypes.cast(visit, ctypes.c_void_p), 0)
    return hits[0] if hits else None


def attach(pid: int | None = None, timeout: float = 8.0) -> dict:
    from .rosemary import pipe_exists, roblox_pids

    if pid is None:
        running = roblox_pids()
        if not running:
            raise InjectError("No game client is running.")
        live = [p for p in running if pipe_exists(p)]
        if live:
            pid = live[0]
        else:
            pid = _windowed_client(running) or running[-1]
    pid = int(pid)

    if pipe_exists(pid):
        return {"pid": pid, "strategy": "already attached", "attached": True}

    strategy = inject(pid, wait=timeout)
    return {"pid": pid, "strategy": strategy, "attached": True}
