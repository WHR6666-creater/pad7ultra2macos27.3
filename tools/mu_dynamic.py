"""O80 host-only comparison of contiguous Mu truncation and hole subtraction.

Only synthetic FDT+EFI blobs generated in memory. No input path, firmware
fallback, device operations, allocation or boot configuration are supported.
"""
from hashlib import sha256
from pathlib import Path
import json
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from fixtures.fdt.make_fixture import build_dtb, descriptor, u32, u64
from tools import jinghu_memory as m
from tools import jinghu_fdt as fdt
from tools import window

OUT = ROOT / "reports/memory/dynamic"
MU = "d2056215c99dee6fc2facd9a0a2dd2490889603b"
OLD = "4dccb88119fe24788c847506da57f095996b7e79"
STATIC_ID = "092027cf0a69c71db2b09ec8508dc529a0273208fdd23bfde6de45059894e478"
M, G = 1 << 20, 1 << 30
GUARD = 8192
FIRMWARE = "synthetic-mu-" + MU[:12]
HANDOFF = struct.Struct("<8sQQQ")


def policy():
    src = json.loads((ROOT / "reports/memory/source-delta.json").read_text("utf8"))
    keys = ["descriptor_table", "banks_from_comments", "static_after_fixed_and_heap", "evidence"]
    stable = json.dumps({k: src[k] for k in keys}, sort_keys=True, separators=(",", ":")).encode()
    m.need(sha256(stable).hexdigest() == STATIC_ID and src["evidence"][0]["sha"] == OLD
           and not src["differences"]["conv_conflicts"], "E_SOURCE_CEILING")
    banks = tuple(tuple(src["banks_from_comments"][k]) for k in m.BANKS)
    areas = {r["name"]: r for r in src["descriptor_table"]}
    ceiling = [m.interval(r) for r in src["static_after_fixed_and_heap"]]
    start = areas["System RAM Main"]["start"]
    m.need([b-a for a, b in banks] == [3*G, 8*G, G] and m.total(banks) == 12*G
           and start - banks[1][0] == 192*M and not m.intersect(ceiling, [banks[2]])
           and m.intersect(ceiling, [banks[1]]) == [(start, banks[1][1]-GUARD)], "E_SOURCE_SHAPE")
    return dict(banks=banks, main=start, heap=areas["DXE Heap"]["start"], ceiling=ceiling)


def inventory(banks):
    """Use disjoint occupied lengths, never the address envelope or SMBIOS span."""
    m.need(len(banks) == 3 and all(m.u64(a) < m.u64(b) for a, b in banks), "E_INVENTORY")
    lengths = [b-a for a, b in banks]
    union = m.merge(banks)
    m.need(len(union) == 3 and sorted(banks) == list(banks) and
           sum(lengths) == m.total(union), "E_OVERLAPPING_BANKS")
    m.need(m.total(union) == 12*G, "E_INSTALLED_CONSERVATION")
    m.need(lengths == [3*G, 8*G, G], "E_BANK_SIZES")
    gaps = m.subtract([(union[0][0], union[-1][1])], union)
    return dict(declared_bytes=m.total(union), low_two_bytes=sum(lengths[:2]),
                bank2_included_bytes=lengths[2], physical_envelope_bytes=union[-1][1]-union[0][0],
                outside_declared_banks=m.encoded(gaps), declared_banks=m.encoded(banks),
                aliasing_established=False, hidden_ram_established=False,
                remap_established=False, bank2_authorized_bytes=0)


def cases():
    return json.loads((ROOT / "fixtures/mu_dynamic/cases.json").read_text("utf8"))


def fixture(p, case, *, banks=None, fixed=(), unresolved=None):
    """Offsets in the regression file are relative to the extracted Bank1 end."""
    banks = banks or p["banks"]
    cells = {"#address-cells": u32(2), "#size-cells": u32(2)}
    body = {"/": dict(cells, **{"compatible": b"synthetic,jinghu-o80\0", "jinghu,synthetic": b""}),
            "/memory@0": {"reg": b"".join(u64(a, b-a) for a, b in banks),
                          "device_type": b"memory\0"},
            "/reserved-memory": dict(cells, ranges=b""), "/chosen": {}}
    ma, top = p["main"], banks[1][1]
    held = [*fixed]
    for back, size in case.get("from_bank1_end", []):
        m.need(0 < size <= back and ma < top-back, "E_FIXTURE_EXTENT")
        held.append((top-back, top-back+size))
    if case.get("high_reserved"):
        held.append((banks[2][0], banks[2][0]+M))
    for a, b in held:
        body[f"/reserved-memory/held@{a:x}"] = {"reg": u64(a, b-a), "no-map": b""}
    reserve_map = []
    if case.get("low_memreserve"):
        reserve_map.append((p["ceiling"][0][0]+32769, 1))
    if case.get("main_memreserve"):
        reserve_map.append((ma+512*M, 16*M))
    ident = dict(kind="synthetic", device="jinghu", board="O80",
                 firmware=FIRMWARE, capture_id="mu-" + case["name"])
    source = "synthetic-mu-dynamic"
    dynamic = {}
    if case.get("dma"):
        path = "/reserved-memory/dma"
        body[path] = {"compatible": b"shared-dma-pool\0", "size": u64(2*M),
                      "alignment": u64(2*M), "alloc-ranges": u64(ma, top-ma)}
        dynamic[path] = dict(start=ma+256*M, size=2*M, source=source,
                             capture_id=ident["capture_id"], firmware=FIRMWARE)
    for name, req in (unresolved or {}).items():
        a, b = req["allowed"]
        props = {"size": u64(req["bytes"]), "alloc-ranges": u64(a, b-a)}
        if req["alignment"] is not None:
            props["alignment"] = u64(req["alignment"])
        body["/reserved-memory/"+name] = props
    dtb = build_dtb(body, reserve_map)
    # Deliberately broad synthetic EFI permissions force both ceiling checks.
    # The optional runtime slice must stay excluded even in the hole-only view.
    def efi_rows():
        for i, (a, b) in enumerate(banks):
            if i == 1 and case.get("runtime"):
                at = ma + 384*M
                yield descriptor(7, a, (at-a)//4096)
                yield descriptor(6, at, M//4096, (1 << 63) | 8)
                a = at + M
            yield descriptor(7, a, (b-a)//4096)
    efi = b"".join(efi_rows())
    meta = dict(**ident, schema_version=1, build="26C62", compatible="synthetic,jinghu-o80",
                source=source, page_size=4096, installed_bytes=12*G, live=[], dynamic=dynamic,
                expected_firmware=FIRMWARE, dynamic_revision=MU,
                bank_by_reg={"/memory@0": list(m.BANKS)},
                dtb=dict(ident, start=p["heap"], sha256=sha256(dtb).hexdigest()),
                efi=dict(ident, start=p["heap"]+65536, sha256=sha256(efi).hexdigest(),
                         descriptor_size=48, descriptor_version=1, byteorder="little"))
    return dtb, efi, meta


def geometry(p, dtb):
    """Strict 2+2-cell, flat, synthetic O80 subset. Not a general FDT decoder."""
    m.need(40 <= len(dtb) <= 2*M, "E_SYNTH_SIZE")
    nodes, _ = fdt.parse_dtb(dtb)
    root, reserved = nodes["/"], nodes["/reserved-memory"]
    m.need(root.widths() == reserved.widths() == (2, 2) and reserved.props.get("ranges") == b""
           and root.props.get("jinghu,synthetic") == b""
           and root.props.get("compatible") == b"synthetic,jinghu-o80\0", "E_SYNTH_PROFILE")
    memory = [n for n in nodes.values() if fdt.is_memory(n)]
    m.need(len(memory) == 1 and memory[0].path == "/memory@0"
           and memory[0].props.get("device_type") == b"memory\0", "E_MEMORY_NODE")
    banks = tuple(root.tuples(memory[0].props["reg"]))
    m.need(len(banks) == 3 and all(a == x for (a, _), (x, _) in zip(banks, p["banks"]))
           and m.total(banks) == sum(b-a for a, b in banks), "E_BANK_ORDER")
    lo, hi = banks[1]
    m.need(G <= hi-lo <= 16*G, "E_BANK1_RANGE")
    held = []
    for n in nodes.values():
        if n.parent is not reserved:
            continue
        m.need(not n.has_children and n.props.get("status", b"okay\0") in (b"ok\0", b"okay\0"),
               "E_RESERVED_PROFILE")
        if "reg" in n.props:
            rows = list(reserved.tuples(n.props["reg"]))
            m.need(len(rows) <= 8 and len(held)+len(rows) <= 32, "E_RESERVED_LIMIT")
            held.extend(rows)
    start = p["main"]
    m.need(all(any(a <= l < h <= b for a, b in banks) and not l < start < h for l, h in held),
           "E_HELD_EXTENT")
    cap = min([hi-GUARD] + [a for a, _ in held if a >= start]) & ~4095
    m.need(cap > start+256*M, "E_NO_MAIN")
    return dict(banks=banks, fixed=held, values=(cap, m.total(banks), hi-lo))


def record_digest(meta):
    """Bind loader-side data, especially dynamic/live ranges absent from DTB bytes."""
    data = json.dumps(meta,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
    return sha256(data.encode("ascii")).hexdigest()


def observation(p, dtb, efi, meta):
    """Construct a marked test record. Production provenance cannot be inferred from magic."""
    return dict(capture_id=meta["capture_id"], firmware=meta["firmware"], mode="fresh-synthetic",
                metadata_sha256=record_digest(meta),
                revision=MU, dtb_sha256=sha256(dtb).hexdigest(), efi_sha256=sha256(efi).hexdigest(),
                wire=HANDOFF.pack(b"ODYNRAM1", *geometry(p, dtb)["values"]))


def validated(p, data, obs):
    dtb, efi, meta = data
    m.need(meta.get("kind") == "synthetic" and meta.get("dynamic_revision") == MU
           and meta.get("expected_firmware") == meta.get("firmware") == FIRMWARE
           and "mu_commit" not in meta, "E_DYNAMIC_SOURCE")
    m.need(obs.get("mode") == "fresh-synthetic" and obs.get("capture_id") == meta["capture_id"]
           and obs.get("revision") == MU and obs.get("firmware") == FIRMWARE
           and obs.get("dtb_sha256") == sha256(dtb).hexdigest()
           and obs.get("efi_sha256") == sha256(efi).hexdigest(), "E_UNBOUND_HANDOFF")
    shape = geometry(p, dtb)
    m.need(shape["banks"] == p["banks"], "E_12G_GEOMETRY")
    inventory(shape["banks"])
    wire = obs.get("wire")
    m.need(isinstance(wire, bytes) and len(wire) == HANDOFF.size
           and HANDOFF.unpack(wire) == (b"ODYNRAM1", *shape["values"]), "E_HANDOFF_VALUES")
    snap = fdt.to_snapshot(*data)
    m.need([(r["bank"], m.interval(r)) for r in snap["ram"]] == list(zip(m.BANKS, p["banks"])),
           "E_BANK_BINDING")
    m.need(all(r["reason"] != "unknown" and r["reason"] != "unknown-physical-reg"
               for r in snap["exclude"]), "E_UNRESOLVED_OWNER")
    m.need(obs.get("metadata_sha256")==record_digest(meta), "E_UNBOUND_METADATA")
    for a, b in m.subtract(p["banks"], p["ceiling"]):
        snap["exclude"].append(dict(start=a, end=b, source="Mu-MiCode-"+OLD[:12],
                                    reason="outside locked source ceiling or DXE heap"))
    return shape, snap


def clipped(p, snap, cap):
    tail = dict(start=cap, end=p["banks"][1][1], source="synthetic-Mu-"+MU[:12],
                reason="contiguous Bank1 descriptor ends here")
    return dict(snap, exclude=[*snap["exclude"], tail])


def evaluate(p, data, obs):
    try:
        shape, snap = validated(p, data, obs)
        cap, installed, raw = shape["values"]
        hypothetical = m.audit(snap)
        limited = m.audit(clipped(p, snap, cap))
        for view in (limited, hypothetical):
            if view["status"] != "evaluated":
                return m.blocked(*view["reasons"])
        pages = {}
        for page in m.PAGES:
            key = str(page)
            current = limited["pages"][key]
            by_bank = current["banks"]
            low, main, high = ([m.interval(r) for r in by_bank[k]["ranges"]] for k in m.BANKS)
            single = max((b-a for a, b in main), default=0)
            n = current["handoff_candidate_bytes"]
            upper = hypothetical["pages"][key]["handoff_candidate_bytes"]
            m.need(not high and n > 0 and n <= upper <= m.total(m.align(p["ceiling"], page))
                   and not m.subtract(low+main, p["ceiling"]), "E_DYNAMIC_OVERGRANT")
            # Same illustrative 128 MiB and zero offset as tools/window.py.
            # A rejected loader model has no eligible-byte estimate.
            try:
                loader = window.model(main, low, page, layout_used=128*M, offset=0,
                                      dram_bounds=(p["banks"][0][0], p["banks"][1][1]))
                eligible = loader["eligible_before_kernel_overhead"]
                m.need(eligible <= n, "E_WINDOW_OVERGRANT")
            except ValueError as err:
                if str(err) == "E_WINDOW_OVERGRANT":
                    raise
                loader = {"status": "blocked", "reason": str(err)}
                eligible = None
            pages[key] = dict(**current, main_end_after_alignment=hex(cap & -page),
                              largest_main_run_bytes=single, hole_only_counterfactual_bytes=upper,
                              loss_from_contiguous_cut_bytes=upper-n, loader_model=loader["status"],
                              eligible_before_kernel_overhead=eligible,
                              loader_reason=loader.get("reason"))
        return dict(status="synthetic-only", kind="synthetic", device_verified=False,
                    xnu_owned_bytes=None, runtime_free_bytes=None, authorized_increment_bytes=0,
                    mu_end=hex(cap), total_ram_bytes=installed, raw_bank1_bytes=raw, pages=pages)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as err:
        return m.blocked(str(err))


def report(p):
    results = {}
    for case in cases():
        data = fixture(p, case)
        result = evaluate(p, data, observation(p, *data))
        m.need(result["status"] == "synthetic-only", str(result))
        results[case["name"]] = result
    return dict(status="host-model-only", static_mu=OLD, dynamic_mu=MU, source_ceiling_id=STATIC_ID,
                inventory=inventory(p["banks"]),
                device_verified=False, xnu_owned_bytes=None, runtime_free_bytes=None,
                handoff_candidate_bytes=None, authorized_increment_bytes=0, cases=results)


def save(name, result):
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT/name).write_text(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True)+"\n",
                           encoding="utf8")


if __name__ == "__main__":
    save("summary.json", m.blocked("incomplete"))
    results = report(policy())
    save("summary.json", results)
    print("Synthetic Mu + EFI + static ceiling:", len(results["cases"]), "cases x 2 page sizes")
