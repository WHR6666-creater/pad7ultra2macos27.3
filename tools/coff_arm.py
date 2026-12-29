"""Inspect ordinary ARM64 COFF comparison objects, never images, archives or BIGOBJ."""

import hashlib
import struct


def need(test, label):
    if not test:
        raise ValueError("coff." + label)


def parse(b):
    need(type(b) is bytes and 64 <= len(b) <= 1 << 20, "size")
    machine, count, time, off, n, header, flags = struct.unpack_from("<HHIIIHH", b)
    need(machine == 0xAA64 and 0 < count <= 64 and not header and not flags, "arm64_object_only")
    start = 20 + 40 * count
    table = off + 18 * n
    need(start <= off and 0 < n <= 16384 and table + 4 <= len(b), "symbols")
    total = struct.unpack_from("<I", b, table)[0]
    need(total >= 4 and table + total == len(b), "strings")

    def string(i):
        need(4 <= i < total, "name_index")
        e = b.find(b"\0", table + i)
        need(e > table + i, "name_end")
        return b[table + i : e].decode("ascii")

    def name(s):
        return s.rstrip(b"\0").decode("ascii")

    sections = {}
    spans = []

    def occupy(pos, size):
        if size:
            need(start <= pos and pos + size <= off, "section_range")
            spans.append((pos, pos + size))

    relocations = []
    for k in range(count):
        key, pa, va, size, pos, rel, ln, nrel, nln, attrs = struct.unpack_from(
            "<8s6IHHI", b, 20 + 40 * k
        )
        key = name(key)
        if key.startswith("/"):
            need(key[1:].isdigit(), "section_long_name")
            key = string(int(key[1:]))
        need(
            key in {".text", ".data", ".bss", ".rdata", ".debug$S", ".llvm_addrsig"}, "section_kind"
        )
        need(not pa and not va and not ln and not nln, "section_fields")
        need(
            (key == ".text") == bool(attrs & 0x20000000)
            and not (key == ".text" and attrs & 0x80000000),
            "executable",
        )
        if key == ".text":
            need(size > 0 and size % 4 == 0 and attrs & 32, "code")
        if key == ".bss":
            need(pos == 0 and not size, "global_state")
        else:
            occupy(pos, size)
        need((not nrel) == (not rel), "relocation_ptr")
        occupy(rel, 10 * nrel)
        for j in range(nrel):
            target, sym, kind = struct.unpack_from("<IIH", b, rel + 10 * j)
            need(target + 4 <= size and sym < n and 0 < kind <= 0x11, "relocation")
            relocations.append(sym)
        sections[k + 1] = (key, pos, size)
    end = start
    for a, z in sorted(spans):
        need(a >= end, "overlap")
        end = z
    need(sum(1 for k, _, _ in sections.values() if k == ".text") == 1, "text")
    primary = set()
    imports = set()
    functions = set()
    layout = None
    i = 0
    while i < n:
        primary.add(i)
        key, val, sec, t, storage, aux = struct.unpack_from("<8sIhHBB", b, off + 18 * i)
        need(i + aux < n and -2 <= sec <= count, "symbol")
        k = string(int.from_bytes(key[4:], "little")) if key[:4] == bytes(4) else name(key)
        if storage == 2:
            need(k and 0 <= sec and not aux, "global")
            if not sec:
                need(not val and k not in imports, "undefined")
                imports.add(k)
            else:
                section, pos, size = sections[sec]
                need(val < size, "offset")
                if section == ".text":
                    need(val % 4 == 0 and t == 0x20 and k not in functions, "function")
                    functions.add(k)
                elif k == "jh_uefi_abi":
                    need(section == ".rdata" and layout is None and val + 28 * 4 <= size, "abi")
                    layout = list(struct.unpack_from("<28I", b, pos + val))
                else:
                    need(section == ".rdata" and k.startswith("??_C@"), "constant")
        i += 1 + aux
    need(set(relocations) <= primary and functions and not functions & imports, "symbol_links")
    return dict(
        machine="ARM64",
        kind="COFF-object",
        functions=sorted(functions),
        imports=sorted(imports),
        abi=layout,
        text_bytes=sum(sz for k, p, sz in sections.values() if k == ".text"),
        bytes=len(b),
        section_count=count,
        relocations=len(relocations),
        timestamp=time,
        sha256=hashlib.sha256(b).hexdigest(),
        sha256_without_timestamp=hashlib.sha256(b[:4] + bytes(4) + b[8:]).hexdigest(),
    )
