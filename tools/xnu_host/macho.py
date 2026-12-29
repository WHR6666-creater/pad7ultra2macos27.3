"""Read-only, little-endian arm64e Mach-O checks for the O80 Linux link.

Only examine structural integrity and symbol provenance. Never load a target image.
"""
from __future__ import annotations

import hashlib
import struct

MAGIC = 0xFEEDFACF
ARM64 = 0x0100000C
ARM64E = 2
MH_OBJECT, MH_EXECUTE = 1, 2
LC_SEGMENT_64, LC_SYMTAB, LC_UNIXTHREAD, LC_BUILD_VERSION = 0x19, 0x2, 0x5, 0x32
MAX64 = (1 << 64) - 1


def check(ok, message):
    if not ok:
        raise ValueError(message)


def label(raw):
    return raw.split(b"\0", 1)[0].decode("ascii")


def bounds(start, size, limit, what):
    check(0 <= start <= limit and 0 <= size <= limit - start, "outside " + what)
    return start + size


def commands(data, kind):
    check(len(data) >= 32, "short Mach-O header")
    magic, cpu, sub, found, count, size, flags, _ = struct.unpack_from("<8I", data)
    check(magic == MAGIC and cpu == ARM64 and sub & 0xFFFFFF == ARM64E, "wrong arm64e header")
    check(found == kind and kind in (MH_OBJECT, MH_EXECUTE), "wrong Mach-O file type")
    check(kind != MH_EXECUTE or flags & 1, "MH_NOUNDEFS absent")
    end = bounds(32, size, len(data), "load commands")
    check(0 < count <= min(size // 8, 4096), "load command count")
    pos = 32
    result = []
    for _ in range(count):
        bounds(pos, 8, end, "command header")
        cmd, length = struct.unpack_from("<II", data, pos)
        check(length >= 8 and length % 8 == 0, "bad command size")
        new = bounds(pos, length, end, "command table")
        result.append((cmd, pos, length))
        pos = new
    check(pos == end, "trailing command bytes")
    return result


def version(data, cmds):
    records = [(p, n) for tag, p, n in cmds if tag == LC_BUILD_VERSION]
    check(len(records) == 1, "expected one LC_BUILD_VERSION")
    start, length = records[0]
    check(length >= 24, "truncated build version")
    platform, minimum, sdk, count = struct.unpack_from("<4I", data, start + 8)
    check(length == 24 + count * 8, "invalid build version tools")
    check((platform, minimum) == (2, 27 << 16), "expected iOS platform deployment 27.0")
    return sdk


def audit_object(data):
    return version(data, commands(data, MH_OBJECT))


def parse_segments(data, cmds):
    segments = {}
    sections = {}
    section_index = 0
    for tag, pos, length in cmds:
        if tag != LC_SEGMENT_64:
            continue
        check(length >= 72, "short segment")
        name, vm, vs, file, fs, maximum, init, count, _ = struct.unpack_from("<16s4Q4I", data, pos + 8)
        seg = label(name)
        check(seg and seg not in segments, "duplicate or empty segment")
        check(length == 72 + count * 80, "section count")
        check(not init & ~maximum and fs <= vs, "invalid segment permissions or size")
        file_end = bounds(file, fs, len(data), "segment file")
        vm_end = bounds(vm, vs, MAX64, "segment vm")
        segments[seg] = (vm, vm_end, file, file_end, init)
        for i in range(count):
            at = pos + 72 + 80 * i
            raw, parent, addr, size, off, align, _, _, flags = struct.unpack_from("<16s16s2Q5I", data, at)
            key = (seg, label(raw))
            check(label(parent) == seg and key not in sections, "invalid section identity")
            check(vm <= addr and align < 64, "invalid section address")
            end = bounds(addr, size, vm_end, "section vm")
            if size and flags & 255 not in (1, 12, 18):
                check(off >= file, "section before segment")
                bounds(off, size, file_end, "section file")
            section_index += 1
            sections[key] = (addr, end, off, section_index, flags & 255)
    return segments, sections


def symbol_table(data, cmds, wanted):
    sym = [(p, n) for tag, p, n in cmds if tag == LC_SYMTAB]
    check(len(sym) == 1 and sym[0][1] == 24, "invalid LC_SYMTAB")
    start, count, strings, size = struct.unpack_from("<4I", data, sym[0][0] + 8)
    check(count > 0 and size > 0, "empty symbols")
    sym_end = bounds(start, count * 16, len(data), "symbol data")
    str_end = bounds(strings, size, len(data), "string table")
    check(sym_end <= strings or str_end <= start, "overlapping tables")
    found = {}
    for i in range(count):
        ix, kind, section, _, value = struct.unpack_from("<IBBHQ", data, start + i * 16)
        if kind & 0xE0:
            continue
        check(kind & 0x0E not in (0, 12), "unresolved symbol")
        check(ix < size, "bad symbol index")
        stop = data.find(b"\0", strings + ix, str_end)
        check(stop != -1, "unterminated symbol")
        name = bytes(data[strings + ix:stop])
        if name in wanted:
            check(kind & 0x0E == 0x0E and name not in found, "invalid or duplicate definition")
            found[name] = (value, section, kind)
    missing = sorted(wanted.difference(found))
    check(not missing, "missing linked names " + repr(missing[:4]))
    return found, count


def audit_kernel(data, api=()):
    """Require the real thread PC, executable mapping and definitions, independent of llvm-nm."""
    cmds = commands(data, MH_EXECUTE)
    sdk = version(data, cmds)
    threads = [(p, n) for c, p, n in cmds if c == LC_UNIXTHREAD]
    check(len(threads) == 1 and threads[0][1] == 288, "invalid LC_UNIXTHREAD")
    start = threads[0][0]
    check(struct.unpack_from("<2I", data, start + 8) == (6, 68), "unexpected thread state")
    pc, = struct.unpack_from("<Q", data, start + 16 + 32 * 8)
    check(pc and pc % 4 == 0, "invalid entry PC")
    segments, sections = parse_segments(data, cmds)
    code = ("__TEXT_EXEC", "__text")
    chain = ("__TEXT", "__thread_starts")
    check(code in sections and chain in sections, "kernel text or threaded starts absent")
    vm, _, file, _, prot = segments[code[0]]
    first, end, offset, text_id, kind = sections[code]
    check(prot & 4 and not prot & 2 and kind == 0, "entry mapping is not executable read-only text")
    check(first <= pc < end and pc + 4 <= end and offset == file + first - vm, "PC outside text")
    check(data[offset + pc - first:offset + pc - first + 4] != b"\0" * 4, "empty entry instruction")
    lo, hi, _, _, ctype = sections[chain]
    check(hi - lo >= 4 and (hi - lo) % 4 == 0 and ctype == 0, "invalid threaded starts")
    api = list(api)
    check(len(set(api)) == len(api), "duplicate interface")
    names = {("_" + name).encode("ascii") for name in api}
    symbols, count = symbol_table(data, cmds, names | {b"__start"})
    check(symbols[b"__start"][:2] == (pc, text_id), "__start disagrees with PC")
    for name in names:
        address, section, flags = symbols[name]
        check(section == text_id and first <= address < end and flags & 1, "board code outside text")
    return dict(format="Mach-O 64", arch="arm64e", kind="MH_EXECUTE", flags_noundefs=True,
                platform="iOS", minimum="27.0", sdk_field=sdk, entry_symbol="__start", entry=hex(pc),
                entry_section="__TEXT_EXEC,__text", symbols=count, commands=len(cmds),
                segments=len(segments), sections=len(sections), thread_starts_bytes=hi-lo,
                api_symbols=len(names), undefined=0, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
