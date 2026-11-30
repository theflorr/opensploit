import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from opensploit.core.pe import PE

from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_OP_MEM
from capstone.x86 import X86_REG_RIP

DLL = Path.home() / "AppData/Roaming/OpenSploit/internals/0.1.9a/SolaraV3.dll"
WANT = ("VirtualAllocEx", "WriteProcessMemory", "QueueUserAPC", "OpenProcess",
        "VirtualProtectEx", "CreateRemoteThread", "LoadLibraryW", "CreateThread",
        "SetEventSink", "Start")

pe = PE(DLL)
data = pe.data
ib = pe.image_base


def imports_with_slots():
    out = {}
    rva, _ = pe._data_dir(1)
    off = pe.rva_to_off(rva)
    i = 0
    while off:
        olt, ts, fwd, name_rva, ft = struct.unpack_from("<IIIII", data, off + i * 20)
        if not any((olt, ts, fwd, name_rva, ft)):
            break
        dll = pe.read_cstr_rva(name_rva)
        t_off = pe.rva_to_off(olt or ft)
        j = 0
        while t_off:
            val = struct.unpack_from("<Q", data, t_off + j * 8)[0]
            if val == 0:
                break
            if not (val >> 63):
                fn = pe.read_cstr_rva(val & 0x7FFFFFFF)
                out[ib + ft + j * 8] = (dll, fn)
            j += 1
        i += 1
    return out


IAT = imports_with_slots()
SLOT = {name: va for va, (_dll, name) in IAT.items()}

text = next(s for s in pe.sections if s.name == ".text")
tb = data[text.rawptr:text.rawptr + text.rawsize]
tva = ib + text.vaddr

hits = []
for off in range(len(tb) - 6):
    if tb[off] != 0xFF or tb[off + 1] != 0x15:
        continue
    disp = struct.unpack_from("<i", tb, off + 2)[0]
    va = tva + off
    tgt = va + 6 + disp
    entry = IAT.get(tgt)
    if not entry:
        continue
    _dll, raw_name = entry
    fn = raw_name.lstrip("".join(chr(c) for c in range(0, 32)) + "\x7f")
    for want in WANT:
        if fn.endswith(want):
            hits.append((va, want))
            break

print(f"hits: {len(hits)}")
for va, fn in hits:
    print(f"  {va:#x}  {fn}")

rva, size = pe._data_dir(3)
pdata_off = pe.rva_to_off(rva)
FUNCS = []
for i in range(size // 12):
    b, e, _u = struct.unpack_from("<III", data, pdata_off + i * 12)
    if b and e:
        FUNCS.append((ib + b, ib + e))
FUNCS.sort()


def func_of(va):
    for b, e in FUNCS:
        if b <= va < e:
            return b, e
    return None


md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True


def dump(va, before=0x80, after=0x120):
    start = max(va - before, tva)
    off = start - tva
    code = tb[off:off + before + after]
    for insn in md.disasm(code, start):
        extra = ""
        for op in insn.operands:
            if op.type == CS_OP_MEM and op.mem.base == X86_REG_RIP:
                t = insn.address + insn.size + op.mem.disp
                if t in IAT:
                    extra = f"   ; {IAT[t][1]}"
        print(f"   {insn.address:#012x}  {insn.mnemonic:<7} {insn.op_str}{extra}")


def callers_of(fstart):
    out = []
    needle = 0xE8
    for off in range(len(tb) - 5):
        if tb[off] != needle:
            continue
        rel = struct.unpack_from("<i", tb, off + 1)[0]
        va = tva + off
        if va + 5 + rel == fstart:
            out.append(va)
    return out


relevant = []
for va, fn in hits:
    span = func_of(va)
    if not span:
        continue
    if span not in relevant:
        relevant.append(span)
        print(f"\n===== function {span[0]:#x}..{span[1]:#x} contains {fn}")
        dump(va)
        for c in callers_of(span[0]):
            print(f"      called from {c:#x}  (in {func_of(c)})")
