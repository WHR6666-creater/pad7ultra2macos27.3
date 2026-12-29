"""Check component dependency declarations and file identities without updating the KC."""
from __future__ import annotations

import ctypes as c
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import tomllib
from types import ModuleType

from . import edges, prelink, restore, sources
from .restore import require

VERSION_SOURCE = "d1f38765aa3a0056e10604b509d41a85541bba20ec82ae0a2771be141eb8ad84"
ORDER = {"d": 1, "a": 3, "b": 5, "f": 7, "fc": 7, None: 9}


def version(value):
    """Strict subset of OSKextVersion accepted on the 26C62 input."""
    require(type(value) is str and len(value) <= 20, "unknown version")
    m = re.fullmatch(r"([0-9]{1,4})(?:\.([0-9]{1,4})(?:\.([0-9]{1,4}))?)?"
                     r"(?:(d|a|b|fc?)([0-9]{1,3}))?", value)
    require(m, "unrecognized version")
    parts = [int(x or 0) for x in m.group(1, 2, 3)]
    level = int(m[5] or 0)
    require(level <= 255 and (m[4] not in ("f", "fc") or level), "release level")
    return (*parts, ORDER[m[4]], level)


def number(value):
    out = 0
    for n, radix in zip(version(value), (10000, 10000, 10000, 10, 1000)):
        out = out * radix + n
    return out


def declarations(rows, table, group):
    versions, edges = set(), 0
    too_old = too_new = external = 0
    require(group and group <= table.keys() and group <= rows.keys(), "unknown group")
    for owner in group:
        row = rows[owner]
        require(row["CFBundleIdentifier"] == owner, "bundle identity")
        current = row["CFBundleVersion"]
        versions.add(current)
        if "OSBundleCompatibleVersion" in row:
            floor = row["OSBundleCompatibleVersion"]
            require(version(floor) <= version(current), "inverted compatibility range")
            versions.add(floor)
        deps = row.get("OSBundleLibraries", {})
        require(table[owner] == deps.keys(), "library set changed")
        for other, requested in deps.items():
            require(other in rows and "OSBundleCompatibleVersion" in rows[other],
                    "dependency lacks published compatibility range")
            edges += 1
            versions.add(requested)
            external += int(other not in group)
            lo = version(rows[other]["OSBundleCompatibleVersion"])
            hi = version(rows[other]["CFBundleVersion"])
            require(lo <= hi, "invalid provider")
            too_old += int(version(requested) < lo)
            too_new += int(version(requested) > hi)
    return dict(declarations=edges, outside_selection=external, below_floor=too_old, above_version=too_new,
                unique_versions=len(versions)), versions


def native_parser(path, texts):
    # Only the pinned, unmodified version parser is compiled. No Apple binary code is called.
    src = sources.load(path, VERSION_SOURCE)
    first = src.index("#define VERS_MAJOR_DIGITS")
    end = src.index("Boolean\nOSKextVersionGetString(")
    require(first < end, "version parser boundaries")
    preamble = ("#include <stdint.h>\n#include <stddef.h>\n"
                "#define OS_FALLTHROUGH __attribute__((fallthrough))\n"
                "typedef int64_t OSKextVersion;\n")
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "version.so"
        cmd = ["clang", "-fPIC", "-shared", "-O2", "-fsanitize=undefined",
               "-fno-sanitize-recover=all", "-fno-sanitize-link-runtime", "-x", "c",
               "-", "-lubsan", "-o", str(out)]
        subprocess.run(cmd, input=preamble + src[first:end], text=True, check=True, timeout=45)
        parse = c.CDLL(str(out)).OSKextParseVersionString
        parse.argtypes, parse.restype = [c.c_char_p], c.c_int64
        for text in sorted(texts):
            require(number(text) == parse(text.encode("ascii")), "different version parse")
    return len(texts)


def verify_images(raw, cache, image, rows):
    executable = set(cache.entries)-{prelink.KERNEL}
    require(executable == {name for name, row in rows.items() if row.get("_PrelinkExecutableSize")},
            "mismatch between fileset and prelink metadata")
    for name in executable:
        base, offset = cache.entries[name]
        require(offset <= len(raw)-32, "truncated extension")
        magic, cpu, sub, kind = struct.unpack_from("<4I", raw, offset)
        require((magic, cpu, sub & 0xffffff, kind) == (0xfeedfacf, 0x100000c, 2, 11),
                "expected arm64e MH_KEXT_BUNDLE")
        member = image(raw, offset)
        require(base and member.base == base, "fileset entry mismatch")
        require(all(s["fileoff"] + s["filesize"] <= len(raw) for s in member.segments),
                "extension file range")
    return len(executable)


def run():
    raw = restore.read_file(Path("/stock.kc"), restore.CACHE)
    reader = ModuleType("pinned_kc_image")
    code = sources.verified("/prelink", "prelink")["kc_image.py"]
    exec(compile(code, "pinned_kc_image.py", "exec"), vars(reader))
    cache = reader.Image(raw)
    items = prelink.metadata_rows(cache)
    graph = prelink.inventory(items)
    rows = {row["CFBundleIdentifier"]: row for row in items}
    cfg = tomllib.loads(sources.verified("/core", "core")[sources.PROFILE])
    _, _, declared, selected = prelink.sets(graph, cfg["kernel"]["prelink"]["roots"])
    groups, versions = {}, set()
    for label, group in [("collection", set(graph)), ("declared", declared), ("upstream_profile", selected)]:
        counts, texts = declarations(rows, graph, group)
        groups[label] = counts
        versions.update(texts)
    require(prelink.KERNEL in cache.entries and
            sum(c[0] == 0x80000035 for c in cache.commands) == len(cache.entries),
            "ambiguous reference inventory")
    owner = prelink.regions(reader.Image, raw, cache.entries)
    pairs = edges.census(cache.fixups(), owner, set(cache.entries) - {prelink.KERNEL})
    observations = edges.compare(pairs, graph, selected, declared)
    return dict(groups=groups, bundles=len(rows), real_apple_payload_executed=False,
                references=observations,
                cache_sha256=restore.CACHE[1], parser_sha256=VERSION_SOURCE,
                compared_versions=native_parser(Path("/version.c"), versions),
                arm64e_kexts=verify_images(raw, cache, reader.Image, rows),
                complete_abi_verified=False, system_prelinked=False, bootable=False, device_verified=False)


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2))
