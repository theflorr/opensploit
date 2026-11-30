from __future__ import annotations

import struct
import sys
from pathlib import Path

import pefile
from capstone import CS_ARCH_X86, CS_MODE_64, Cs

M64 = (1 << 64) - 1
GAMMA = 0x9E3779B97F4A7C15
C1 = 0xBF58476D1CE4E5B9
C2 = 0x94D049BB133111EB

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PE = ROOT / "re/vendors/rosemary_auto/Rosemary.exe"
DECRYPT_ROUTINE = 0xEB410


def decrypt(raw: bytes, key: int) -> str:
    out = bytearray()
    for index, value in enumerate(raw):
        z = (key + index * GAMMA) & M64
        z = ((z ^ (z >> 30)) * C1) & M64
        z = ((z ^ (z >> 27)) * C2) & M64
        z = (z ^ (z >> 31)) & M64
        out.append(value ^ ((z >> ((index % 8) * 8)) & 0xFF))
    return out.decode("utf-8", "replace")


def main(argv: list[str]) -> int:
    pe = pefile.PE(str(DEFAULT_PE), fast_load=False)
    base = pe.OPTIONAL_HEADER.ImageBase
    text = next(s for s in pe.sections if b".text" in s.Name)
    code = text.get_data()
    text_rva = text.VirtualAddress
    md = Cs(CS_ARCH_X86, CS_MODE_64)

    directory = pe.OPTIONAL_HEADER.DATA_DIRECTORY[3]
    table = pe.get_offset_from_rva(directory.VirtualAddress)
    functions = []
    for index in range(directory.Size // 12):
        begin, end, _unwind = struct.unpack_from("<III", pe.__data__, table + index * 12)
        if begin and end > begin:
            functions.append((begin, end))

    if len(argv) > 1:
        wanted = int(argv[1], 0)
        functions = [(b, e) for b, e in functions if b <= wanted < e]
        if not functions:
            print(f"no function contains {wanted:#x}")
            return 1

    found = 0
    for start, finish in functions:
        offset = start - text_rva
        pending_rva = pending_key = pending_len = None
        for insn in md.disasm(code[offset:offset + (finish - start)], base + start):
            if insn.mnemonic == "lea" and insn.op_str.startswith("rdx, [rip"):
                disp = int(insn.op_str.split("[rip + ")[1].split("]")[0], 0)
                pending_rva = (insn.address - base) + insn.size + disp
                pending_key = pending_len = None
            elif insn.mnemonic == "movabs" and insn.op_str.startswith("r9, "):
                pending_key = int(insn.op_str.split(",")[1].strip(), 0)
            elif insn.mnemonic == "mov" and insn.op_str.startswith("r8d, "):
                try:
                    pending_len = int(insn.op_str.split(",")[1].strip(), 0)
                except ValueError:
                    pending_len = None
            elif insn.mnemonic == "call" and insn.op_str.startswith("0x"):
                target = int(insn.op_str, 16) - base
                if target == DECRYPT_ROUTINE and pending_rva and pending_key and pending_len:
                    file_offset = pe.get_offset_from_rva(pending_rva)
                    raw = pe.__data__[file_offset:file_offset + pending_len]
                    line = decrypt(raw, pending_key)
                    if line.isprintable():
                        found += 1
                        print(f"{insn.address - base:08x} ({pending_len:2})  {line}")
    print(f"-- {found} strings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
