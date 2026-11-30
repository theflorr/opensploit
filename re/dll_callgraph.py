import struct
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from opensploit.core.pe import PE

DLL = Path.home() / "AppData/Roaming/OpenSploit/internals/0.1.9a/SolaraV3.dll"
pe = PE(DLL)
data = pe.data
ib = pe.image_base
text = next(s for s in pe.sections if s.name == ".text")
tb = data[text.rawptr:text.rawptr + text.rawsize]
tva = ib + text.vaddr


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

rva, size = pe._data_dir(3)
poff = pe.rva_to_off(rva)
FUNCS = []
for i in range(size // 12):
    b, e, _u = struct.unpack_from("<III", data, poff + i * 12)
    if b and e and b < text.vsize:
        FUNCS.append((ib + b, ib + e))
FUNCS.sort()
STARTS = {b for b, _e in FUNCS}


def func_of(va):
    lo, hi = 0, len(FUNCS) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        b, e = FUNCS[mid]
        if va < b:
            hi = mid - 1
        elif va >= e:
            lo = mid + 1
        else:
            return b
    return None


edges = defaultdict(set)
uses = defaultdict(set)
module_ofs = defaultdict(set)

INTEREST = ("OpenProcess", "VirtualAllocEx", "WriteProcessMemory", "QueueUserAPC",
            "CreateToolhelp32Snapshot", "Module32FirstW", "Module32NextW",
            "Process32FirstW", "Process32NextW", "ReadProcessMemory",
            "VirtualProtectEx", "CreateRemoteThread", "NtCreateThreadEx",
            "LoadLibraryW", "GetProcAddress", "EnumWindows", "GetClassNameW",
            "QueryFullProcessImageNameW", "GetModuleFileNameW")

for b, e in FUNCS:
    off = b - tva
    end = min(e - tva, len(tb))
    for i in range(off, max(off, end - 5)):
        op = tb[i]
        if op == 0xE8:
            rel = struct.unpack_from("<i", tb, i + 1)[0]
            tgt = tva + i + 5 + rel
            if tgt in STARTS:
                edges[b].add(tgt)
            elif func_of(tgt):
                edges[b].add(func_of(tgt))
        elif op == 0xFF and i + 6 <= len(tb) and tb[i + 1] == 0x15:
            disp = struct.unpack_from("<i", tb, i + 2)[0]
            tgt = tva + i + 6 + disp
            name = IAT.get(tgt)
            if name:
                short = name.split("!")[-1]
                uses[b].add(short)
                if any(k in short for k in INTEREST):
                    module_ofs[b].add(i)

candidates = [b for b in uses
              if {"OpenProcess", "VirtualAllocEx", "WriteProcessMemory"} <=
              {x for u in uses[b] for x in (u,)}
              or ("OpenProcess" in uses[b] and "VirtualAllocEx" in uses[b])]
print(f"functions={len(FUNCS)} edges={sum(len(v) for v in edges.values())}")
print(f"injector candidates ({len(candidates)}):")
for b in sorted(candidates):
    print(f"  {b:#012x}  imports={sorted(uses[b])[:10]}")


def bfs(src, targets, max_depth=8):
    prev = {src: None}
    q = deque([(src, 0)])
    while q:
        node, d = q.popleft()
        if node in targets:
            path = []
            n = node
            while n is not None:
                path.append(n)
                n = prev[n]
            return list(reversed(path))
        if d >= max_depth:
            continue
        for nxt in edges.get(node, ()):
            if nxt not in prev:
                prev[nxt] = node
                q.append((nxt, d + 1))
    return None


start = ib + 0xB92590
print(f"\nStart at {start:#x} in {func_of(start)}")
target_set = set(candidates)
path = bfs(start, target_set)
if path:
    print("path from Start:")
    for p in path:
        print(f"   {p:#012x}  imports={sorted(uses.get(p, ()))[:8]}")
else:
    print("no path from Start to an injector candidate")

print("\ncallers of candidates:")
for b in sorted(candidates):
    cs = [f for f in edges if b in edges[f]]
    print(f"  {b:#012x} <- {[hex(c) for c in cs[:6]]}")
