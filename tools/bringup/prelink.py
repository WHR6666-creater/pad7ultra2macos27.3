"""Strict, read-only prelink analysis of one arm64e kernel collection.

Nothing is relocated or executed. No addresses or proprietary metadata are written
out. An exact symbol is a necessary condition here, not an ABI guarantee.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import plistlib
import re
import struct
import sys
import tomllib
from types import ModuleType

from . import restore, sources
from .restore import require
from ..xnu_host.macho import audit_kernel

KERNEL = "com.apple.kernel"
CODE = ("__TEXT_EXEC", "__TEXT_BOOT_EXEC", "__KLD", "__LAST")


def inventory(rows):
    table = {}
    for row in rows:
        name = row["CFBundleIdentifier"]
        require(type(name) is str and name and name not in table, "empty or duplicate bundle")
        libs = row.get("OSBundleLibraries", {})
        require(type(libs) is dict and all(type(k) is str and k and type(v) is str and v
                                          for k, v in libs.items()), "malformed library metadata")
        table[name] = frozenset(libs)
    return table


def dependencies(table, roots, excluded=()):
    """Closure over the actual declared dependencies. Missing library = hard failure."""
    pending, omitted = set(roots), set(excluded)
    require(pending and not pending & omitted and omitted <= table.keys(), "inconsistent roots")
    visited = set()
    while pending:
        link = pending.pop()
        require(link in table, "declared dependency absent")
        visited.add(link)
        pending.update(table[link] - visited - omitted)
    return visited


def sets(table, roots):
    require(type(roots) is list and len(set(roots)) == len(roots) and
            all(type(s) is str and re.fullmatch(r"!?[A-Za-z0-9_][.\w-]+", s) for s in roots),
            "ambiguous prelink roots")
    seeds = {s for s in roots if not s.startswith("!")}
    exclusions = {s[1:] for s in roots if s.startswith("!")}
    full = dependencies(table, seeds)
    reference = dependencies(table, seeds, exclusions)
    require(reference <= full, "selection grows closure")
    return seeds, exclusions, full, reference


def classes(names, definitions, public, code_target, is_code):
    """Resolve aliases only if they all agree. Do not turn an offset into a symbol."""
    if not names:
        return "unnamed"
    mapped = {definitions[n] for n in names if n in definitions}
    if not mapped:
        return "absent"
    if len(mapped) != 1:
        return "conflict"
    address = next(iter(mapped))
    if is_code(address) != code_target:
        return "different_kind"
    if not any(public.get(n) == address for n in names):
        return "local_only"
    return "code" if code_target else "data"


def native_symbols(native):
    """Independent of the reference matcher's local fallback. Ignore STAB and undefined."""
    at, size = native.command(2)
    require(size == 24, "invalid symbol table")
    data = native.data
    start, n, strings, length = struct.unpack_from("<4I", data, at + 8)
    require(start + n * 16 <= len(data) and strings + length <= len(data), "symbol bounds")
    groups = [defaultdict(set) for _ in range(3)]
    for i in range(n):
        idx, kind, _, _, value = struct.unpack_from("<IBBHQ", data, start + i * 16)
        if kind & 0xE0 or kind & 0x0E != 0x0E:
            continue
        require(idx < length, "symbol outside string table")
        end = data.find(b"\0", strings + idx, strings + length)
        require(end >= 0, "unterminated name")
        name = data[strings+idx:end].decode("utf-8")
        groups[kind & 1][name].add(value)
        if kind & 0x11 == 1:
            groups[2][name].add(value)
    local, ext, public = groups

    def unique(entries):
        return {name: next(iter(a)) for name, a in entries.items() if len(a) == 1}

    return unique({**local, **ext}), unique(public)


def regions(reader, raw, entries):
    from bisect import bisect_right
    mapped = []
    for name, (_, offset) in entries.items():
        for first, end in reader(raw, offset).mapped():
            require(0 <= first < end <= 1 << 64, "invalid fileset range")
            mapped.append((first, end, name))
    mapped.sort()
    require(all(a[1] <= b[0] for a, b in zip(mapped, mapped[1:])), "ambiguous segment owner")
    starts = [r[0] for r in mapped]

    def find(va):
        j = bisect_right(starts, va) - 1
        return mapped[j][2] if j >= 0 and va < mapped[j][1] else None

    return find


def metadata_rows(cache):
    segs = [s for s in cache.segments if s["name"] == "__PRELINK_INFO"]
    require(len(segs) == 1, "ambiguous prelink info")
    at, n = segs[0]["fileoff"], segs[0]["filesize"]
    require(n and at + n <= len(cache.data), "prelink info out of file")
    raw = cache.data[at:at+n].split(b"\0", 1)[0]
    return plistlib.loads(raw)["_PrelinkInfoDictionary"]


def classify(old, native, owners, fixups):
    original = old.symbols()
    definitions, public = native_symbols(native)

    def code(image):
        intervals = [(s["va"], s["va"]+s["size"]) for s in image.segments if s["name"] in CODE]
        return lambda p: any(start <= p < end for start, end in intervals)

    old_code, new_code = code(old), code(native)
    targets = defaultdict(Counter)
    for site, fixup in fixups.items():
        target = fixup[0]
        if owners(target) != KERNEL:
            continue
        name = owners(site)
        if name == KERNEL:
            continue
        require(name is not None, "unattributed kernel reference")
        targets[target][name] += 1
    records = []
    for target, refs in targets.items():
        names = original.get(target, ())
        kind = classes(names, definitions, public, old_code(target), new_code)
        records.append((kind, refs, old_code(target)))
    return records


def summarize(rows, active, binaries):
    totals = Counter()
    consumers, unresolved, internal = set(), set(), set()
    for result, by_owner, function in rows:
        chosen = by_owner.keys() & active
        if not chosen:
            continue
        consumers.update(chosen)
        totals["reference_sites"] += sum(by_owner[key] for key in chosen)
        totals["unique_targets"] += 1
        totals[result] += 1
        if result in ("code", "data", "local_only", "different_kind"):
            totals["matched_functions" if function else "matched_data"] += 1
        else:
            unresolved.update(chosen)
        if result in ("local_only", "different_kind"):
            internal.update(chosen)
    counts = {k: totals[k] for k in
              ("reference_sites", "unique_targets", "matched_functions", "matched_data", "unnamed",
               "absent", "conflict", "different_kind", "local_only", "code", "data")}
    counts.update(bundles=len(active), with_image=len(active & binaries), consumers=len(consumers),
                  consumers_with_unresolved=len(unresolved), consumers_with_nonpublic_or_mismatched=len(internal))
    counts["unresolved"] = counts["unnamed"] + counts["absent"] + counts["conflict"]
    counts["strict_blockers"] = counts["unique_targets"] - counts["code"] - counts["data"]
    return counts


def verify_totals(row):
    require(all(type(x) is int and x >= 0 for x in row.values()), "invalid count")
    require(0 <= row["consumers"] <= row["with_image"] <= row["bundles"] and
            row["consumers_with_unresolved"] <= row["consumers"] and
            row["consumers_with_nonpublic_or_mismatched"] <= row["consumers"], "owner count")
    require(row["unresolved"] == row["unnamed"] + row["absent"] + row["conflict"] and
            row["unique_targets"] == row["matched_functions"] + row["matched_data"] + row["unresolved"]
            == row["code"] + row["data"] + row["strict_blockers"] <= row["reference_sites"] and
            row["strict_blockers"] == row["local_only"] + row["different_kind"] + row["unresolved"],
            "inconsistent coverage")


def preflight(members, cache_path, kernel, core, prelink, *, extended=False):
    receipt = restore.verify(members, cache_path)
    raw = restore.read_file(cache_path, restore.CACHE)
    native_bytes = restore.read_file(kernel, sources.EXTENDED_IMAGE if extended else sources.HOST_IMAGE)
    header = audit_kernel(native_bytes)
    cfg = tomllib.loads(sources.verified(core, "core")[sources.PROFILE])
    settings = cfg["kernel"]["prelink"]
    require(settings["kernelcache_sha256"] == receipt["cache"]["sha256"] and
            cfg["ipsw"]["build"] == receipt["build"] and cfg["os"]["xnu_version"] == "12377.121.6",
            "wrong profile")
    # Use the upstream parser only, with verified source bytes and no sys.path search.
    src = sources.verified(prelink, "prelink")["kc_image.py"]
    reader = ModuleType("pinned_kc_image")
    exec(compile(src, "pinned_kc_image.py", "exec"), vars(reader))
    cache = reader.Image(raw)
    require(KERNEL in cache.entries and
            sum(c[0] == 0x80000035 for c in cache.commands) == len(cache.entries),
            "missing kernel or ambiguous fileset ID")
    old = reader.Image(raw, cache.entries[KERNEL][1])
    native = reader.Image(native_bytes)
    table = inventory(metadata_rows(cache))
    for_image = set(cache.entries) - {KERNEL}
    require(for_image <= table.keys(), "executable without prelink metadata")
    roots, exclusions, full, reference = sets(table, settings["roots"])
    owners = regions(reader.Image, raw, cache.entries)
    rows = classify(old, native, owners, cache.fixups())
    groups = dict(collection=set(table), declared=full, upstream_profile=reference)
    counts = {name: summarize(rows, group, for_image) for name, group in groups.items()}
    for row in counts.values():
        verify_totals(row)
    return dict(build=receipt["build"], apple_xnu=receipt["cache"]["xnu"],
                open_xnu=cfg["os"]["xnu_version"], host_sha256=header["sha256"],
                cache_sha256=receipt["cache"]["sha256"], roots=len(roots),
                exclusions_in_profile=len(exclusions), difference=len(full-reference),
                fileset_entries=len(cache.entries), counts=counts,
                comparison="symbol-start-and-visibility", status="blocked",
                complete_abi_verified=False, system_prelinked=False, output_image=False,
                bootable=False, device_verified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("members", "cache", "kernel", "core", "prelink"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--extended", action="store_true", help="select the 30-module image pin")
    p.add_argument("--require-prelinked", action="store_true")
    args = p.parse_args()
    try:
        result = preflight(args.members, args.cache, args.kernel, args.core, args.prelink,
                           extended=args.extended)
    except (KeyError, TypeError, ValueError, OSError, struct.error, plistlib.InvalidFileException) as exc:
        print("blocked:", type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 2 if args.require_prelinked else 0


if __name__ == "__main__":
    raise SystemExit(main())
