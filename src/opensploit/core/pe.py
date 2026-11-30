from __future__ import annotations

import struct


class Section:
    __slots__ = ("name", "vaddr", "vsize", "rawptr", "rawsize", "chars")

    def __init__(self, name, vaddr, vsize, rawptr, rawsize, chars):
        self.name = name
        self.vaddr = vaddr
        self.vsize = vsize
        self.rawptr = rawptr
        self.rawsize = rawsize
        self.chars = chars

    def __repr__(self):
        return f"<Section {self.name} vaddr={self.vaddr:#x}>"


class PE:
    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = f.read()
        self.path = str(path)
        d = self.data
        if d[:2] != b"MZ":
            raise ValueError("not an MZ file")
        self.e_lfanew = struct.unpack_from("<I", d, 0x3C)[0]
        if d[self.e_lfanew:self.e_lfanew + 4] != b"PE\x00\x00":
            raise ValueError("not a PE file")
        pe = self.e_lfanew
        self.machine, self.nsections = struct.unpack_from("<HH", d, pe + 4)
        self.timestamp = struct.unpack_from("<I", d, pe + 8)[0]
        opt_size = struct.unpack_from("<H", d, pe + 20)[0]
        self.opt = pe + 24
        magic = struct.unpack_from("<H", d, self.opt)[0]
        self.pe32plus = magic == 0x20B
        self.subsystem = struct.unpack_from("<H", d, self.opt + 0x44)[0]
        self.image_base = struct.unpack_from(
            "<Q" if self.pe32plus else "<I", d, self.opt + 0x18)[0]
        self.entrypoint = struct.unpack_from("<I", d, self.opt + 0x10)[0]
        self.checksum = struct.unpack_from("<I", d, self.opt + 0x40)[0]
        self.num_rva = struct.unpack_from("<I", d, self.opt + 0x6C)[0]
        self.sec_table = self.opt + opt_size
        self.sections = []
        for i in range(self.nsections):
            o = self.sec_table + i * 40
            name = d[o:o + 8].rstrip(b"\x00").decode("latin-1")
            vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", d, o + 8)
            chars = struct.unpack_from("<I", d, o + 36)[0]
            self.sections.append(Section(name, vaddr, vsize, rawptr, rawsize, chars))

    def rva_to_off(self, rva):
        for s in self.sections:
            size = max(s.vsize, s.rawsize)
            if s.vaddr <= rva < s.vaddr + size:
                delta = rva - s.vaddr
                if delta >= s.rawsize:
                    return None
                return s.rawptr + delta
        return None

    def off_to_rva(self, off):
        for s in self.sections:
            if s.rawptr <= off < s.rawptr + s.rawsize:
                return s.vaddr + (off - s.rawptr)
        return None

    def read_rva(self, rva, size):
        off = self.rva_to_off(rva)
        return b"" if off is None else self.data[off:off + size]

    def section_of_rva(self, rva):
        for s in self.sections:
            size = max(s.vsize, s.rawsize)
            if s.vaddr <= rva < s.vaddr + size:
                return s
        return None

    def read_cstr_rva(self, rva, limit=512):
        off = self.rva_to_off(rva)
        if off is None:
            return ""
        end = self.data.find(b"\x00", off, off + limit)
        if end < 0:
            end = off + limit
        return self.data[off:end].decode("latin-1", "replace")

    def _data_dir(self, idx):
        if self.num_rva <= idx:
            return 0, 0
        return struct.unpack_from("<II", self.data, self.opt + 0x70 + idx * 8)

    def exports(self):
        rva, _size = self._data_dir(0)
        out = {"name": "", "functions": []}
        if not rva:
            return out
        off = self.rva_to_off(rva)
        if off is None:
            return out
        d = self.data
        name_rva, base, _nfuncs, nnames, a_funcs, a_names, a_ord = \
            struct.unpack_from("<IIIIIII", d, off + 12)
        out["name"] = self.read_cstr_rva(name_rva)
        for i in range(nnames):
            nr = struct.unpack_from("<I", d, self.rva_to_off(a_names) + i * 4)[0]
            fname = self.read_cstr_rva(nr)
            ordi = struct.unpack_from("<H", d, self.rva_to_off(a_ord) + i * 2)[0]
            frva = struct.unpack_from(
                "<I", d, self.rva_to_off(a_funcs) + ordi * 4)[0]
            out["functions"].append((base + ordi, fname, frva))
        return out

    def imports(self):
        rva, _size = self._data_dir(1)
        out = []
        if not rva:
            return out
        d = self.data
        off = self.rva_to_off(rva)
        if off is None:
            return out
        while True:
            ilt, ts, fwd, nm, iat = struct.unpack_from("<IIIII", d, off)
            if not any((ilt, ts, fwd, nm, iat)):
                break
            dll = self.read_cstr_rva(nm)
            names = []
            tbl = self.rva_to_off(ilt or iat)
            thunk = 8 if self.pe32plus else 4
            j = 0
            while tbl is not None:
                val = struct.unpack_from("<Q" if self.pe32plus else "<I",
                                        d, tbl + j * thunk)[0]
                if val == 0:
                    break
                if (val >> (63 if self.pe32plus else 31)) == 0:
                    names.append(self.read_cstr_rva(val & 0x7FFFFFFF))
                else:
                    names.append(f"#{val & 0xFFFF}")
                j += 1
            out.append({"dll": dll, "functions": names})
            off += 20
        return out

    def resources(self):
        rva, _size = self._data_dir(2)
        out = []
        if not rva:
            return out
        base_off = self.rva_to_off(rva)
        if base_off is None:
            return out

        def name_of(entry):
            if entry & 0x80000000:
                nrva = entry & 0x7FFFFFFF
                o = base_off + nrva
                ln = struct.unpack_from("<H", self.data, o)[0]
                return self.data[o + 2:o + 2 + ln * 2].decode("utf-16-le", "replace")
            return str(entry)

        def walk(dir_off, depth, path):
            if depth > 8:
                return
            n_named, n_id = struct.unpack_from("<HH", self.data, dir_off + 12)
            for i in range(n_named + n_id):
                o = dir_off + 16 + i * 8
                name, off_field = struct.unpack_from("<II", self.data, o)
                label = name_of(name)
                target = off_field & 0x7FFFFFFF
                if off_field & 0x80000000:
                    walk(base_off + target, depth + 1, path + [label])
                else:
                    drva, dsize = struct.unpack_from("<II", self.data,
                                                     base_off + target)
                    out.append(("/".join(path + [label]), drva, dsize))

        walk(base_off, 0, [])
        return out


def read_strings(path, min_len=4):
    with open(path, "rb") as f:
        data = f.read()
    out, cur = [], bytearray()
    for b in data:
        if 32 <= b < 127:
            cur.append(b)
        else:
            if len(cur) >= min_len:
                out.append(cur.decode("latin-1"))
            cur = bytearray()
    if len(cur) >= min_len:
        out.append(cur.decode("latin-1"))
    return out
