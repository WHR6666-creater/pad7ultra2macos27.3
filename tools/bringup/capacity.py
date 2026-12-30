"""O80 dual-SKU inventory and detached EFI/FDT review.

The 16 GiB layouts are hypotheses for exercising policy, not firmware defaults.
Only an explicit, separately identified capture can reach the observation path.
This code neither reads a device nor creates boot files.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

from .. import jinghu_fdt as dt, jinghu_memory as mem, mu_dynamic as mu, variants
from .restore import require
from . import route, sources

M, G = 1 << 20, 1 << 30
PROFILES = variants.PAIRS
SPLITS = ((12, 8),) + tuple((16, main) for main in range(8, 13))
PAGES = (4096, 16384)
FRESH = {"synthetic": "fresh-synthetic", "capture": "fresh-observation"}
HEADER = struct.Struct("<8sQQQ")


def supported(ram, storage):
    require(variants.supported(ram, storage), "sku")


def inventory(ram, storage, banks, fixed=()):
    """Reconcile lengths, not the sparse address envelope or SMBIOS type 19."""
    supported(ram, storage)
    require(len(banks) == 3 and len(fixed) <= 32, "tuple_count")
    require(all(type(a) is type(b) is int and 0 <= a < b <= mem.MAX
                for a, b in (*banks, *fixed)), "bad_extent")
    lo, middle, high = banks
    require(tuple(lo) == (0, 3*G) and middle[0] == 4*G and 12*G <= middle[1] <= 16*G and
            high[0] == 32*G and 33*G <= high[1] <= 37*G and
            not ((middle[1] | high[1]) % 16384) and mem.total(banks) == ram*G, "bank_geometry")
    start = 4*G + 192*M
    require(all(any(a <= x < y <= b for a, b in banks) and not x < start < y
                for x, y in fixed), "reservation_geometry")
    cap = min([middle[1] - 8192] + [x for x, _ in fixed if x >= start]) & ~4095
    require(cap > start + 256*M, "main_too_short")
    return cap, ram*G, middle[1]-middle[0]


def example_source(ram, main):
    """Only the in-memory simulator creates a hypothetical larger main bank."""
    require(type(ram) is type(main) is int and (ram, main) in SPLITS, "synthetic_split")
    p = mu.policy()
    high = p["banks"][2][0]
    banks = (p["banks"][0], (p["banks"][1][0], (4+main)*G), (high, high+(ram-3-main)*G))
    storage = 1024 if ram == 16 else 512
    end, _, _ = inventory(ram, storage, banks)
    return dict(p, banks=banks, ceiling=p["ceiling"][:-1]+[(p["main"], end)],
                ram=ram, storage=storage)


def example(p, name, *, fixed=(), options=None, unresolved=None):
    dtb, efi, meta = mu.fixture(p, dict(name=name, **(options or {})), fixed=fixed,
                                 unresolved=unresolved)
    meta.update(installed_bytes=p["ram"]*G, ram_sku_gb=p["ram"], storage_sku_gb=p["storage"])
    return dtb, efi, meta


def model_record(data):
    """Synthetic test source only. Real handoffs must come from a separate record."""
    dtb, efi, meta = data
    require(meta["kind"] == "synthetic", "cannot_synthesize_observation")
    shape = mu.geometry(mu.policy(), dtb)
    return dict(schema="jinghu-inventory-v1", mode="fresh-synthetic",
                capture_id=meta["capture_id"], firmware=meta["firmware"], mu_revision=mu.MU,
                dtb_sha256=sha256(dtb).hexdigest(), efi_sha256=sha256(efi).hexdigest(),
                metadata_sha256=mu.record_digest(meta), fallback=False, cached=False,
                pools_resolved=True, owners_confirmed=True,
                handoff_hex=HEADER.pack(b"ODYNRAM1", *shape["values"]).hex())


def verify_input(data, record):
    dtb, efi, meta = data
    require(type(meta) is dict and type(record) is dict, "document")
    ram, storage = meta.get("ram_sku_gb"), meta.get("storage_sku_gb")
    supported(ram, storage)
    revision = meta.get("dynamic_revision")
    require(revision in (mu.MU, sources.pins()["mu"]["commit"], route.NEW_MENU)
            and meta.get("kind") in FRESH and meta.get("expected_firmware") == meta["firmware"]
            and "mu_commit" not in meta, "firmware_identity")
    expected = dict(schema="jinghu-inventory-v1", mode=FRESH[meta["kind"]],
                    capture_id=meta["capture_id"], firmware=meta["firmware"], mu_revision=revision,
                    dtb_sha256=sha256(dtb).hexdigest(), efi_sha256=sha256(efi).hexdigest(),
                    metadata_sha256=mu.record_digest(meta), fallback=False, cached=False,
                    pools_resolved=True, owners_confirmed=True)
    require(set(record) == set(expected) | {"handoff_hex"} and all(
        type(record[k]) is type(v) and record[k] == v for k, v in expected.items()), "mixed_capture")
    wire = record["handoff_hex"]
    require(type(wire) is str and len(wire) == 64 and all(x in "0123456789abcdef" for x in wire),
            "record_length")
    snap = dt.to_snapshot(dtb, efi, meta, expected_gib=ram)
    nodes, _ = dt.parse_dtb(dtb)
    root, rs = nodes["/"], nodes["/reserved-memory"]
    require(root.widths() == rs.widths() == (2, 2) and rs.props.get("ranges") == b"" and
            [n.path for n in nodes.values() if dt.is_memory(n)] == ["/memory@0"] and
            nodes["/memory@0"].props.get("device_type") == b"memory\0", "unsupported_tree")
    banks = tuple(root.tuples(nodes["/memory@0"].props["reg"]))
    require([(r["bank"], mem.interval(r)) for r in snap["ram"]] ==
            list(zip(mem.BANKS, banks)), "bank_identity")
    fixed = []
    for node in nodes.values():
        if node.parent is not rs:
            continue
        require(not node.has_children and node.props.get("status", b"okay\0") in
                (b"ok\0", b"okay\0"), "unsupported_reserved_node")
        if "reg" in node.props:
            items = list(rs.tuples(node.props["reg"]))
            require(0 < len(items) <= 8, "too_many_tuples_per_node")
            fixed.extend(items)
    require(not any(r["reason"].startswith("unknown") for r in snap["exclude"]),
            "unknown_ownership")
    cap, installed, raw = inventory(ram, storage, banks, fixed)
    require(HEADER.unpack(bytes.fromhex(wire)) == (b"ODYNRAM1", cap, installed, raw),
            "handoff_conflict")
    stride = meta["efi"]["descriptor_size"]
    require(meta["efi"]["byteorder"] == "little" and stride <= 128 and
            len(efi)//stride <= 512 and all(
                struct.unpack_from("<Q", efi, i+16)[0] == 0 for i in range(0, len(efi), stride))
            and len(list(dt.efi_ranges(efi, meta["efi"]))) == len(efi)//stride, "efi_profile")
    return dict(snap=snap, cap=cap, banks=banks, fixed=fixed, handoff=bytes.fromhex(wire))


def candidates(validated, page):
    """Conditional ceiling only. Bank2 and the address gap are never candidates."""
    require(type(page) is int and page in PAGES, "page")
    p = mu.policy()
    allowed = p["ceiling"][:-1] + [(p["main"], validated["cap"])]
    snap = validated["snap"]
    windows = [mem.interval(r) for r in snap["windows"] if r["owner"] == "conventional"
               and r["attributes"] & 8 and not (r["attributes"] & ~15)]
    removed = [mem.interval(r) for r in snap["exclude"]]
    return mem.align(mem.subtract(mem.intersect(allowed, windows), removed), page)


def review(data, record):
    val = verify_input(data, record)
    meta = data[2]
    report = dict(kind=meta["kind"], ram_gib=meta["ram_sku_gb"], storage_gb=meta["storage_sku_gb"],
                  status="blocked", device_verified=False, bootable=False, xnu_managed_bytes=None,
                  free_after_boot_bytes=None, bank2_offered=0, new_hardware_grants=0,
                  withheld_high_bytes=val["banks"][2][1]-val["banks"][2][0], pages={})
    for page in PAGES:
        runs = candidates(val, page)
        sizes = [mem.total(mem.intersect(runs, [b])) for b in val["banks"]]
        require(runs and sizes[1] and not sizes[2] and sum(sizes) == mem.total(runs), "no_main")
        report["pages"][str(page)] = dict(bank0=sizes[0], bank1=sizes[1], bank2=sizes[2],
                                           upper_before_layout=sum(sizes))
    return report


def mu_cross_check():
    """Only generated, structurally checked fixtures reach the pinned upstream parser."""
    import random
    from .. import mu_dynamic_native as native
    native.checked_header(mu.policy())
    dll = native.build()
    rng = random.Random(161024)
    hits = 0
    for ram, main in SPLITS:
        p = example_source(ram, main)
        for i in range(64):
            tails = rng.sample(range(2, 160), i % 5)
            opts = dict(high_reserved=bool(i & 1), low_memreserve=bool(i & 2),
                        runtime=bool(i & 4), main_memreserve=bool(i & 8), dma=bool(i & 16),
                        from_bank1_end=[(j*32*M + rng.randrange(64)*4096, M) for j in tails])
            data = example(p, f"native-{ram}-{main}-{i}", options=opts)
            result = verify_input(data, model_record(data))
            _, seen = native.oracle(dll, p, data)
            require(HEADER.unpack(result["handoff"])[1:] == seen, "Mu parser differs")
            for page in PAGES:
                spans = candidates(result, page)
                require(all(b <= result["cap"] for _, b in spans) and
                        not mem.intersect(spans, [p["banks"][2]]), "unexpected grant")
            hits += 1
    print("PASS Mu ODYNRAM1", hits, "synthetic DTBs and", 2*hits, "page-size checks")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    opt = ap.add_mutually_exclusive_group()
    opt.add_argument("--mu", action="store_true", help="Windows, requires pinned Mu source")
    opt.add_argument("--directory", type=Path, help="detached four-file input only")
    args = ap.parse_args()
    if args.mu:
        mu_cross_check()
        return 0
    if not args.directory:
        for ram, main in SPLITS:
            data = example(example_source(ram, main), "layout")
            print(json.dumps(review(data, model_record(data)), sort_keys=True))
        return 0
    try:
        base = args.directory.absolute()
        private = (mu.ROOT / "private").absolute()
        require(base.resolve() == base and base.is_relative_to(private), "not_private")
        def raw(name):
            path = base/name
            require(path.is_file() and path.resolve() == path, "file")
            return dt.read_capped(path)
        def load(name):
            return json.loads(raw(name).decode("utf-8-sig"), object_pairs_hook=dt.unique_object)
        data = (raw("memory.dtb"), raw("efi.bin"), load("meta.json"))
        print(json.dumps(review(data, load("inventory.json")), sort_keys=True))
        return 0
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError,
            struct.error, OverflowError, RecursionError):
        print("blocked: incomplete or inconsistent detached evidence", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
