import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from opensploit.core.pe import PE

VM_SECTIONS = (".vmp0", ".vmp1", ".vmp2", ".themida", ".enigma", ".aspack", ".upx0", ".upx1")
VM_STRINGS = ("VMProtect", "Themida", "WinLicense", "Enigma protector", "Code Virtualizer",
              ".vmp", "VMProtectSDK", "VMProtectBegin")
INJECT = ("VirtualAllocEx", "WriteProcessMemory", "QueueUserAPC", "CreateRemoteThread",
          "NtCreateThreadEx", "RtlCreateUserThread", "SetThreadContext", "NtMapViewOfSection")


def entropy(blob):
    if not blob:
        return 0.0
    c = Counter(blob)
    n = len(blob)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def report(path: Path):
    data = path.read_bytes()
    print(f"\n=== {path.name}  ({len(data):,} bytes)")
    try:
        pe = PE(path)
    except Exception as exc:
        print(f"    not a PE: {exc}")
        return
    print(f"    machine {pe.machine:#06x}  subsystem {pe.subsystem}  entry {pe.entrypoint:#x}"
          f"  base {pe.image_base:#x}")

    cli_rva, _ = pe._data_dir(14)
    lang = []
    if cli_rva:
        lang.append(".NET")
    ascii_blob = data.decode("latin-1", "ignore")
    if "/rustc/" in ascii_blob:
        lang.append("Rust")
    if "Go build ID" in ascii_blob or "runtime.morestack" in ascii_blob:
        lang.append("Go")
    if "RTTI" in ascii_blob or ".?AV" in ascii_blob:
        lang.append("MSVC C++ RTTI")
    if not lang:
        lang.append("native (unknown)")
    print(f"    runtime: {', '.join(lang)}")

    packed = []
    print("    sections:")
    for s in pe.sections:
        raw = data[s.rawptr:s.rawptr + s.rawsize]
        e = entropy(raw)
        flag = ""
        if s.name.lower() in VM_SECTIONS:
            flag = "  <-- PACKER SECTION"
        elif raw and e > 7.2 and s.rawsize > 65536 and s.name not in (".rsrc",):
            flag = "  <-- high entropy"
        if flag:
            packed.append(s.name)
        print(f"      {s.name:10} raw {s.rawsize:>9,}  entropy {e:5.2f}{flag}")

    hits = [m for m in VM_STRINGS if m in ascii_blob]
    print(f"    vm/packer strings: {hits or 'none'}")

    ex = pe.exports()["functions"]
    print(f"    exports: {len(ex)}" + (f"  {[n for _o, n, _r in ex][:8]}" if ex else ""))

    imports = pe.imports()
    names = {f for i in imports for f in i["functions"]}
    inj = [n for n in INJECT if n in names]
    print(f"    inject imports: {inj or 'none'}")
    pipes = sorted(set(re.findall(r"\\\\.\\pipe\\[A-Za-z0-9_.{}%-]+", ascii_blob)))
    print(f"    pipes: {pipes or 'none'}")
    if re.search(r"\bcrow\b", ascii_blob, re.I):
        print("    http: crow mentions found")
    for probe in ("HTTP/1.1 200 OK", "/execute_script", "/client_manager", "127.0.0.1"):
        if probe in ascii_blob:
            print(f"    http probe: {probe!r}")

    luau = len(re.findall(r"luau", ascii_blob, re.I))
    print(f"    'luau' strings: {luau}   getgenv: {'getgenv' in ascii_blob}")

    print(f"    rtti names: {len(re.findall(r'[.]?[?]?AV[A-Za-z0-9_@?$]+@@', ascii_blob))}")

    res = pe.resources()
    big = []
    for rpath, rva, size in res:
        off = pe.rva_to_off(rva)
        if off is None:
            continue
        blob = data[off:off + size]
        big.append((rpath, size, entropy(blob), blob[:2]))
    if big:
        print("    resources (top):")
        for rpath, size, e, head in sorted(big, key=lambda x: -x[1])[:5]:
            print(f"      {rpath:22} {size:>10,}  entropy {e:4.2f}  head {head.hex()}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        report(Path(arg))
