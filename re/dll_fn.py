import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from opensploit.core.pe import PE

from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_OP_MEM
from capstone.x86 import X86_REG_RIP

DLL = Path.home() / "AppData/Roaming/OpenSploit/internals/0.1.9a/SolaraV3.dll"
pe = PE(DLL)
data = pe.data
ib = pe.image_base
text = next(s for s in pe.sections if s.name == ".text")
tb = data[text.rawptr:text.rawptr + text.rawsize]
tva = ib + text.vaddr

md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True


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
                raw = pe.read_cstr_rva(val & 0x7FFFFFFF)
                clean = raw.lstrip("".join(chr(c) for c in range(0, 32)) + "\x7f")
                out[ib + ft + j * 8] = f"{dll}!{clean}"
            j += 1
        i += 1
    return out


IAT = imports_with_slots()


def read_str(va, limit=160):
    off = pe.rva_to_off(va - ib)
    if off is None:
        return None
    blob = data[off:off + limit]
    if len(blob) >= 6 and blob[1] == 0 and blob[0] != 0:
        end = blob.find(b"\x00\x00")
        if end >= 4 and end % 2 == 0:
            s = blob[:end].decode("utf-16-le", "ignore")
            if s.isprintable() and len(s) >= 3:
                return "L" + repr(s)
    end = blob.find(b"\x00")
    if end >= 3:
        s = blob[:end].decode("latin-1", "replace")
        if s.isprintable():
            return repr(s)
    return None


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


def dump_func(va, max_insn=400):
    span = func_of(va)
    if not span:
        print(f"{va:#x}: no .pdata entry")
        return
    b, e = span
    print(f"== function {b:#x} .. {e:#x} ({(e-b)} bytes)")
    start = max(b, tva)
    off = start - tva
    code = tb[off:off + (e - start)]
    for n, insn in enumerate(md.disasm(code, start)):
        if n > max_insn:
            print("   ...")
            break
        extra = ""
        for op in insn.operands:
            if op.type == CS_OP_MEM and op.mem.base == X86_REG_RIP:
                t = insn.address + insn.size + op.mem.disp
                if t in IAT:
                    extra = f"   ; {IAT[t]}"
                else:
                    s = read_str(t)
                    if s:
                        extra = f"   ; {s[:110]}"
        print(f"   {insn.address:#012x}  {insn.mnemonic:<7} {insn.op_str}{extra}")


def callers_of(fstart, depth=1):
    out = []
    for off in range(len(tb) - 5):
        if tb[off] != 0xE8:
            continue
        rel = struct.unpack_from("<i", tb, off + 1)[0]
        va = tva + off
        if va + 5 + rel == fstart:
            out.append(va)
    print(f"== callers of {fstart:#x}: {len(out)}")
    for c in out:
        print(f"   {c:#x}   in {func_of(c)}")
    if depth > 1:
        for c in out[:4]:
            span = func_of(c)
            if span:
                print()
                dump_func(span[0], 120)
    return out


if __name__ == "__main__":
    va = int(sys.argv[1], 0)
    dump_func(va)
    span = func_of(va)
    if span:
        print()
        callers_of(span[0], depth=int(sys.argv[2]) if len(sys.argv) > 2 else 1)
