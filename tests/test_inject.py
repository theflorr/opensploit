from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensploit.core import inject


def check(name, fn):
    try:
        fn()
        print(f"  ok   {name}")
        return True
    except AssertionError as exc:
        print(f"  FAIL {name}: {exc}")
        return False


def module_resolves():
    path = inject.module_path()
    assert path.is_file(), f"missing {path}"
    size = path.stat().st_size
    assert size > 1_000_000, f"module looks truncated: {size} bytes"
    assert path.name == "module.dll", path.name


def arch_is_64():
    assert sys.maxsize > 2**32, "64-bit python required for the injector"
    assert inject.IS_WINDOWS


def no_client_message():
    from opensploit.core import rosemary

    saved = rosemary.roblox_pids
    rosemary.roblox_pids = lambda: []
    try:
        inject.attach(None)
    except inject.InjectError as exc:
        assert "No game client" in str(exc), str(exc)
    else:
        raise AssertionError("attach() should refuse with no client")
    finally:
        rosemary.roblox_pids = saved


def protocol_constants():
    from opensploit.core import rosemary

    assert rosemary.MAGIC == b"YMSR", rosemary.MAGIC
    assert rosemary.PIPE_PREFIX == "rosemary-", rosemary.PIPE_PREFIX
    assert rosemary.MAX_PAYLOAD == 0x800000, hex(rosemary.MAX_PAYLOAD)


def hijack_stub_shape():
    import struct

    a1, a2, a3 = 0x1111, 0x2222, 0x3333
    fn, slot = 0x8877665544332211, 0x99AABBCCDDEEFF00
    code = b"".join([
        b"\x48\x83\xE4\xF0",
        b"\x48\x83\xEC\x20",
        b"\x48\xB9", struct.pack("<Q", a1),
        b"\x48\xBA", struct.pack("<Q", a2),
        b"\x49\xB8", struct.pack("<Q", a3),
        b"\x48\xB8", struct.pack("<Q", fn),
        b"\xFF\xD0",
        b"\x48\xA3", struct.pack("<Q", slot),
        b"\xEB\xFE",
    ])
    assert code[:8] == b"\x48\x83\xE4\xF0\x48\x83\xEC\x20"
    assert struct.unpack_from("<Q", code, 10)[0] == a1
    assert struct.unpack_from("<Q", code, 20)[0] == a2
    assert code[28:30] == b"\x49\xB8"
    assert struct.unpack_from("<Q", code, 30)[0] == a3
    assert struct.unpack_from("<Q", code, 40)[0] == fn
    assert code[48:50] == b"\xFF\xD0"
    assert struct.unpack_from("<Q", code, 52)[0] == slot
    assert code[60:62] == b"\xEB\xFE"
    assert len(code) == 62


def thread_selection_rules():
    assert inject.OFFSET_RIP == 0xF8
    assert inject.THREAD_MIN & 0x0040, "needs THREAD_QUERY_INFORMATION for CPU sampling"
    assert inject.THREAD_MIN & 0x0008 and inject.THREAD_MIN & 0x0010
    assert callable(inject._busy_threads)
    assert callable(inject._owning_module)
    sample = [("ntdll.dll", 0x1000, 0x1000), ("robloxplayerbeta.exe", 0x2000, 0x1000)]
    assert inject._owning_module(sample, 0x1500) == "ntdll.dll"
    assert inject._owning_module(sample, 0x2500) == "robloxplayerbeta.exe"
    assert inject._owning_module(sample, 0x9999) is None


def guard_model():
    import struct

    assert inject.STUB_SIZE == 11
    assert "NtCreateSection" in inject.GUARDED_SYSCALLS
    assert "NtCreateThreadEx" in inject.GUARDED_SYSCALLS
    stub_rva = 0x1000
    landing = 0x9000
    disp = landing - (stub_rva + 5)
    jump = b"\xE9" + struct.pack("<i", disp)
    assert jump[0] == 0xE9
    assert stub_rva + 5 + struct.unpack("<i", jump[1:5])[0] == landing
    clean = b"\x4C\x8B\xD1\xB8" + struct.pack("<I", 0x4A) + b"\x0F\x05\xC3"
    assert len(clean) == inject.STUB_SIZE
    assert clean[:3] == b"\x4C\x8B\xD1" and clean[3] == 0xB8
    assert clean[8:10] == b"\x0F\x05" and clean[10] == 0xC3


def local_stub_matches_ktdll():
    rva, stub = inject._local_stub("NtCreateSection")
    assert rva > 0
    assert stub[:3] == b"\x4C\x8B\xD1" and stub[3] == 0xB8, stub.hex()
    assert stub[8:11] == b"\x0F\x05\xC3", stub.hex()
    number = int.from_bytes(stub[4:8], "little")
    assert 0 < number < 0x400, hex(number)


def official_helper():
    from opensploit.core import official

    exe = official.frontend_path()
    assert exe.is_file(), exe
    assert official.INVOKE_PS1.is_file(), official.INVOKE_PS1
    assert "Inject" in official.INVOKE_PS1.read_text(encoding="utf-8")
    assert official.WINDOW_SIZE == (1018, 635)


def context_offsets():
    assert inject.OFFSET_CONTEXT_FLAGS == 0x30
    assert inject.OFFSET_RIP == 0xF8
    assert inject.CONTEXT_SIZE == 0x4D0
    assert inject.CONTEXT_FULL == 0x0010000B


def main() -> int:
    print("injector checks")
    results = [
        check("module resolvable", module_resolves),
        check("64-bit windows", arch_is_64),
        check("no client message", no_client_message),
        check("protocol constants", protocol_constants),
        check("hijack stub layout", hijack_stub_shape),
        check("thread selection", thread_selection_rules),
        check("guard model", guard_model),
        check("local ntdll stub", local_stub_matches_ktdll),
        check("front-end helper", official_helper),
        check("context offsets", context_offsets),
    ]
    print("all checks passed" if all(results) else f"{results.count(False)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
