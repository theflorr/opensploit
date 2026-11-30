from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

import pefile
from capstone import CS_ARCH_X86, CS_MODE_64, Cs

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PE = ROOT / "re/vendors/rosemary_auto/Rosemary.exe"


class Binary:
    def __init__(self, path: Path):
        self.pe = pefile.PE(str(path), fast_load=False)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        self.text = next(s for s in self.pe.sections if b".text" in s.Name)
        self.raw = self.text.get_data()
        self.text_rva = self.text.VirtualAddress
        self.sections = [
            (s.Name.rstrip(b"\0").decode(errors="replace"), s.VirtualAddress,
             max(s.Misc_VirtualSize, s.SizeOfRawData), s.get_data())
            for s in self.pe.sections
        ]
        self.iat: dict[int, str] = {}
        for entry in getattr(self.pe, "DIRECTORY_ENTRY_IMPORT", []):
            dll = entry.dll.decode()
            for imp in entry.imports:
                if imp.name:
                    self.iat[imp.address] = f"{dll}!{imp.name.decode()}"
        self.functions = self._runtime_functions()
        self.md = Cs(CS_ARCH_X86, CS_MODE_64)

    def _runtime_functions(self) -> list[tuple[int, int]]:
        bounds: list[tuple[int, int]] = []
        directory = self.pe.OPTIONAL_HEADER.DATA_DIRECTORY[3]
        if not directory.VirtualAddress or not directory.Size:
            return bounds
        offset = self.pe.get_offset_from_rva(directory.VirtualAddress)
        data = self.pe.__data__
        for index in range(directory.Size // 12):
            begin, end, _unwind = struct.unpack_from("<III", data, offset + index * 12)
            if begin and end > begin:
                bounds.append((begin, end))
        bounds.sort()
        return bounds

    def function_of(self, rva: int) -> tuple[int, int] | None:
        for begin, end in self.functions:
            if begin <= rva < end:
                return begin, end
        return None

    def bytes_at(self, rva: int, size: int) -> bytes:
        if self.text_rva <= rva < self.text_rva + len(self.raw):
            offset = rva - self.text_rva
            return self.raw[offset:offset + size]
        for _name, va, _size, data in self.sections:
            if va <= rva < va + len(data):
                return data[rva - va:rva - va + size]
        return b""

    def cstring(self, rva: int, limit: int = 160) -> str:
        data = self.bytes_at(rva, limit)
        return data.split(b"\0")[0].decode("utf-8", "replace")

    def wide_string(self, rva: int, limit: int = 160) -> str:
        data = self.bytes_at(rva, limit * 2)
        text = data.decode("utf-16-le", "ignore")
        return text.split("\0")[0]

    def annotate(self, mnemonic: str, operands: str, rva: int, insn: str) -> str:
        note = []
        match = re.search(r"\[rip \+ (0x[0-9a-f]+)\]", operands)
        if match:
            target = rva + len(insn) + int(match.group(1), 16)
            slot = self.base + target
            if slot in self.iat:
                note.append(f"-> {self.iat[slot]}")
            elif "call" in mnemonic:
                note.append(f"-> sub_{target:x}")
            else:
                text = self.cstring(target, 96)
                if text.isprintable() and len(text) >= 3:
                    note.append(f'-> "{text}"')
                else:
                    wide = self.wide_string(target, 64)
                    if wide.isprintable() and len(wide) >= 3:
                        note.append(f'-> L"{wide}"')
                    else:
                        note.append(f"-> data_{target:x}")
        if mnemonic == "call" and re.fullmatch(r"0x[0-9a-f]+", operands):
            target = int(operands, 16) - self.base
            bounds = self.function_of(target)
            label = f"sub_{target:x}"
            if bounds:
                label += f" (func {bounds[0]:#x}-{bounds[1]:#x}, {bounds[1]-bounds[0]} bytes)"
            note.append(f"-> {label}")
        return "   ; ".join(note)

    def dump_function(self, rva: int, limit: int = 0x40000) -> list[str]:
        bounds = self.function_of(rva)
        if not bounds:
            start, end = rva, rva + limit
        else:
            start, end = bounds
        code = self.bytes_at(start, min(end - start, limit))
        lines = [f"; function {start:#x} .. {end:#x} ({(end - start)} bytes)"]
        for ins in self.md.disasm(code, self.base + start):
            rva = ins.address - self.base
            raw = ins.bytes.hex()
            mnemonic = ins.mnemonic
            operands = ins.op_str
            note = self.annotate(mnemonic, operands, rva, ins.bytes)
            line = f"  {rva:08x}  {raw:<20} {mnemonic} {operands}"
            if note:
                line += f"  {note}"
            lines.append(line)
        return lines


def main(argv: list[str]) -> int:
    path = DEFAULT_PE
    if not path.is_file():
        print(f"missing {path}")
        return 2
    image = Binary(path)
    if len(argv) < 2:
        print(__doc__)
        return 1
    mode = argv[1]
    if mode == "func" and len(argv) > 2:
        for line in image.dump_function(int(argv[2], 0)):
            print(line)
    elif mode == "range" and len(argv) > 3:
        start, end = int(argv[2], 0), int(argv[3], 0)
        current = None
        for begin, finish in image.functions:
            if begin < start or begin >= end:
                continue
            if current is not None:
                print()
            current = begin
            for line in image.dump_function(begin):
                if int(line.split()[0], 16) >= end if line.startswith("  ") else False:
                    break
                print(line)
    elif mode == "callsites" and len(argv) > 2:
        want = argv[2]
        for entry, name in image.iat.items():
            if name.lower() != want.lower():
                continue
            rva = entry - image.base
            print(f"{name} slot {rva:#x}")
    elif mode == "xrefs" and len(argv) > 2:
        want = argv[2].lower()
        slots = {entry for entry, name in image.iat.items() if name.lower() == want}
        if not slots:
            print(f"no import matching {want}")
            return 1
        raw, base_rva = image.raw, image.text_rva
        for slot in sorted(slots):
            index = 0
            while True:
                index = raw.find(b"\xff\x15", index)
                if index < 0:
                    break
                if index + 6 <= len(raw):
                    disp = struct.unpack_from("<i", raw, index + 2)[0]
                    if image.base + base_rva + index + 6 + disp == slot:
                        site = base_rva + index
                        bounds = image.function_of(site)
                        extra = f" in func {bounds[0]:#x}+{site - bounds[0]:#x}" if bounds else ""
                        print(f"  {site:#08x}{extra}")
                index += 2
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
