import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from opensploit.core.pe import PE

from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CS_OP_MEM
from capstone.x86 import X86_REG_RIP

PE_PATH = ROOT / "solara_executor/dist/0.1.9a/SLaunch.exe"
pe = PE(PE_PATH)
data = pe.data
ib = pe.image_base
text = next(s for s in pe.sections if s.name == ".text")
code = data[text.rawptr:text.rawptr + text.rawsize]
base = ib + text.vaddr

md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True
INSN = list(md.disasm(code, base))
BY_ADDR = {i.address: n for n, i in enumerate(INSN)}


def rip_target(insn):
    for op in insn.operands:
        if op.type == CS_OP_MEM and op.mem.base == X86_REG_RIP:
            return insn.address + insn.size + op.mem.disp
    return None


def read_str(va, limit=200):
    rva = va - ib
    off = pe.rva_to_off(rva)
    if off is None:
        return None
    wide = data[off:off + limit]
    try:
        end = wide.find(b"\x00\x00")
        if end >= 2 and end % 2 == 0:
            s = wide[:end].decode("utf-16-le", "ignore")
            if s.isprintable() and len(s) >= 3:
                return "L" + repr(s)
    except Exception:
        pass
    end = data.find(b"\x00", off, off + limit)
    if end > off:
        s = data[off:end].decode("latin-1", "replace")
        if s.isprintable() and len(s) >= 3:
            return repr(s)
    return None


rva, size = pe._data_dir(3)
pdata_off = pe.rva_to_off(rva)
FUNCS = []
for i in range(size // 12):
    b, e, u = struct.unpack_from("<III", data, pdata_off + i * 12)
    if b and e:
        FUNCS.append((ib + b, ib + e))
FUNCS.sort()


def function_of(va):
    for b, e in FUNCS:
        if b <= va < e:
            return b, e
    return None


def dump_func(va):
    span = function_of(va)
    if not span:
        print(f"{va:#x}: not inside a known function")
        return
    b, e = span
    print(f"== function {b:#x} .. {e:#x}  ({(e-b)} bytes)")
    start = BY_ADDR.get(b)
    if start is None:
        print("   (start not at an instruction boundary)")
        return
    for insn in INSN[start:]:
        if insn.address >= e:
            break
        extra = ""
        tgt = rip_target(insn)
        if tgt is not None:
            s = read_str(tgt)
            if s:
                extra = f"   ; {s[:110]}"
            elif tgt in {ib + 0x310b0, ib + 0x310b8, ib + 0x310c8, ib + 0x311b8,
                         ib + 0x31058, ib + 0x31060, ib + 0x31118, ib + 0x310e8}:
                extra = "   ; import"
        print(f" {insn.address:#08x}  {insn.mnemonic:<7} {insn.op_str}{extra}")


def xrefs_to_text(needle):
    hits = []
    for insn in INSN:
        tgt = rip_target(insn)
        if tgt is None:
            continue
        s = read_str(tgt)
        if s and needle in s:
            span = function_of(insn.address)
            hits.append((insn.address, span, s))
    print(f"== xrefs to {needle!r}: {len(hits)}")
    seen = set()
    for addr, span, s in hits:
        print(f"  {addr:#x}  func={span[0]:#x}..{span[1]:#x}  {s[:100]}")
        seen.add(span)
    return sorted(seen)


if __name__ == "__main__":
    arg = sys.argv[1]
    if arg.startswith("xref:"):
        spans = xrefs_to_text(arg[5:])
        if len(sys.argv) > 2:
            for b, _e in spans:
                print()
                dump_func(b)
    else:
        dump_func(int(arg, 0))
