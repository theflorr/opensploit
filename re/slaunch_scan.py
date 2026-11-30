import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from opensploit.core.pe import PE

from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_OP_MEM, CS_OP_REG, CS_OP_IMM
from capstone.x86 import X86_REG_RIP

TARGET = Path(sys.argv[1] if len(sys.argv) > 1
              else ROOT / "solara_executor/dist/0.1.9a/SLaunch.exe")

pe = PE(TARGET)
data = pe.data
ib = pe.image_base
print(f"== {TARGET.name}  {len(data):,} bytes  base {ib:#x}  entry {pe.entrypoint:#x}")
for s in pe.sections:
    print(f"   {s.name:10} va {s.vaddr:#08x} vs {s.vsize:#08x} raw {s.rawsize:#08x} @ {s.rawptr:#08x}")


def import_map():
    out = {}
    rva, _ = pe._data_dir(1)
    off = pe.rva_to_off(rva)
    i = 0
    while off:
        desc = off + i * 20
        olt, ts, fwd, name_rva, ft = struct.unpack_from("<IIIII", data, desc)
        if not any((olt, ts, fwd, name_rva, ft)):
            break
        dll = pe.read_cstr_rva(name_rva)
        t_off = pe.rva_to_off(olt or ft)
        j = 0
        while t_off:
            val = struct.unpack_from("<Q", data, t_off + j * 8)[0]
            if val == 0:
                break
            slot = ft + j * 8
            if val >> 63:
                out[ib + slot] = f"{dll}!#{val & 0xFFFF}"
            else:
                out[ib + slot] = f"{dll}!{pe.read_cstr_rva(val & 0x7FFFFFFF)}"
            j += 1
        i += 1
    return out


IAT = import_map()
print(f"\n== imports: {len(IAT)}")
for va, name in sorted(IAT.items()):
    if "KERNEL32" in name or "SHELL32" in name or "USER32" in name:
        print(f"   {va:#x}  {name}")


def harvest():
    out = {}
    for sec in pe.sections:
        if sec.rawsize == 0:
            continue
        blob = data[sec.rawptr:sec.rawptr + sec.rawsize]
        run = bytearray()
        start = 0
        for i, b in enumerate(blob):
            if 0x20 <= b < 0x7f or b == 9:
                if not run:
                    start = i
                run.append(b)
            else:
                if len(run) >= 5:
                    out[ib + sec.vaddr + start] = run.decode("latin-1")
                run = bytearray()
        run = []
        start = 0
        i = 0
        while i + 1 < len(blob):
            lo, hi = blob[i], blob[i + 1]
            if hi == 0 and (0x20 <= lo < 0x7f or lo == 9):
                if not run:
                    start = i
                run.append(chr(lo))
            else:
                if len(run) >= 4:
                    out[ib + sec.vaddr + start] = "".join(run)
                run = []
            i += 2
        if len(run) >= 4:
            out[ib + sec.vaddr + start] = "".join(run)
    return out


STR = harvest()
print(f"\n== strings: {len(STR)}")
KEYS = ("roblox", "solar", "launch", "install", "http", "dll", "exe", "job", "resume",
        "suspend", "arg", "http", "place", "cookie", "auth", "sign", "trust", "crypt",
        "%", "cmd", "path", "appdata", "local", "user", "version", "flag", "wait",
        "handle", "inherit", "debug", "pipe", "seek")
seen = set()
for va, s in sorted(STR.items()):
    low = s.lower()
    if any(k in low for k in KEYS) and s not in seen:
        seen.add(s)
        print(f"   {va:#08x}  {s[:150]!r}")


def disasm_all():
    insns = []
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    for sec in pe.sections:
        if sec.name != ".text":
            continue
        code = data[sec.rawptr:sec.rawptr + sec.rawsize]
        for insn in md.disasm(code, ib + sec.vaddr):
            insns.append(insn)
    return insns


def rip_target(insn):
    for op in insn.operands:
        if op.type == CS_OP_MEM and op.mem.base == X86_REG_RIP:
            return insn.address + insn.size + op.mem.disp
    return None


INSN = disasm_all()
print(f"\n== instructions: {len(INSN)}")

calls = []
for idx, insn in enumerate(INSN):
    if insn.mnemonic != "call":
        continue
    tgt = rip_target(insn)
    if tgt in IAT:
        calls.append((idx, insn.address, IAT[tgt]))
print(f"== indirect calls: {len(calls)}")

INTEREST = ("CreateProcessW", "ResumeThread", "AssignProcessToJobObject", "OpenProcess",
            "TerminateProcess", "QueryFullProcessImageNameW", "GetExitCodeProcess",
            "LoadLibrary", "GetProcAddress", "CommandLineToArgvW", "WinHttp",
            "WinVerifyTrust", "CreateJobObject", "SetInformationJobObject",
            "WaitForSingleObject", "CreateToolhelp32Snapshot", "ShellExecute",
            "CreateMutex", "GetEnvironmentVariable", "RegOpenKey", "Sleep")

for idx, addr, name in calls:
    if not any(k in name for k in INTEREST):
        continue
    print(f"\n### {addr:#x}  {name}")
    lo = max(0, idx - 18)
    for insn in INSN[lo:idx + 3]:
        mark = ">>" if insn.address == addr else "  "
        extra = ""
        tgt = rip_target(insn)
        if tgt is not None:
            if tgt in STR:
                extra = f"   ; {STR[tgt][:90]!r}"
            elif tgt in IAT:
                extra = f"   ; {IAT[tgt]}"
        print(f" {mark} {insn.address:#08x}  {insn.mnemonic:<7} {insn.op_str}{extra}")
