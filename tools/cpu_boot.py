"""Inspect detached O80 CPU metadata, not a driver loader or a hardware collector."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import jinghu_fdt as fdt, o80_platform as platform
from tools.os_records import digest, encode, parse_json, publish, read_bytes

DATA = ROOT / "fixtures/cpu-boot"
OUT = ROOT / "reports/cpu-boot"
PIN = "708dc0d1c128f69a48b90ee87a768055afcb13a8529ab9387f135992fc8fb533"
RECENT_MU = "d2056215c99dee6fc2facd9a0a2dd2490889603b"
PLATFORM_FIELDS = ("mpidr", "clusters", "ppi", "timer_intid", "method", "gic")
ROW_KEYS = ("cpu_index", "cluster", "mpidr", "gicr_slot", "gicr_affinity", "gicr_last",
            "online", "secondary_step", "failure", "cntfrq", "tick0", "tick1", "ipi_ack",
            "timer_irq", "timer_seen")
RAW, MACH = 38_400_000, 24_000_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def uint(value, width=64):
    require(type(value) is int and 0 <= value < (1 << width), "unsigned_value")
    return value


def packed_affinity(aff):
    require(not uint(aff) & ~0xff00ffffff, "mpidr_non_affinity_bits")
    return (aff & 0xffffff) | ((aff >> 32) << 24)


def counter_to_mach(raw, scaled):
    require(type(scaled) is bool, "scale_option")
    return uint(raw) * 5 // 8 if scaled else uint(raw)


def delay_to_counter(mach_ticks, scaled):
    require(type(scaled) is bool, "scale_option")
    ticks = uint(mach_ticks, 31)
    raw = (ticks * 8 + 4) // 5 if scaled else ticks
    return min(raw, 0x7fffffff), raw > 0x7fffffff


def source_projection():
    """Re-extract only declarations. The names of patches are not their results."""
    rows = parse_json(b'{"rows":' + read_bytes(ROOT / "repo-lock.json") + b"}")["rows"]
    baseline = platform.inspect(rows)
    facts = {k: baseline[k] for k in PLATFORM_FIELDS}
    originals = {r["slug"]: r for r in rows}
    sku = originals[platform.MI]
    cpu = platform.source(sku, "xring-dts/O1/soc/O1_cpu.dtsi")
    timer_dt = platform.source(sku, "xring-dts/O1/soc/O1_timer.dtsi")
    arch_timer = timer_dt.split("arch_timer: timer {", 1)[1].split("};", 1)[0]
    require(arch_timer.count("GIC_CPU_MASK_SIMPLE(10) | IRQ_TYPE_LEVEL_LOW") == 4, "timer_mask_source")
    capacities = [int(v) for v in re.findall(r"capacity-dmips-mhz\s*=\s*<(\d+)>;", cpu)]
    require(capacities == [362] * 2 + [532] * 6 + [558] * 2, "capacity_drift")
    common = originals[platform.SOC]
    series = platform.source(common, "patches/xnu/series").splitlines()
    extra = {}

    def locked(slug, rev, path):
        lock = parse_json(read_bytes(ROOT / "reports/rehearsal" / (slug.replace("/", "--") + ".json")))
        require(lock["slug"] == slug and lock["resolved_sha"] == rev and lock["remote_resolved"] is True
                and lock["local_modifications"] is False, "source_lock")
        raw = read_bytes(ROOT / "refs" / slug / rev / path)
        require(digest(raw) == lock["files"][path], "source_digest")
        extra[path] = digest(raw)
        return raw.decode("utf8")

    def soc(path):
        return locked(platform.SOC, common["resolved_sha"], path)

    names = ["01-xring-o1-smp-mpidr-mask.patch", "02-xring-o1-max-cpus-10.patch",
             "04-xring-o1-timebase-24mhz.patch"]
    require([line for line in series if line in names] == names, "series_order")
    mpidr, maximum, timer = (soc("patches/xnu/" + name) for name in names)
    require("HAS_CLUSTER || defined(BCM2837)" in mpidr and "#0xFFFF" in mpidr and
            re.search(r"^\+#define MAX_CPUS\s+10$", maximum, re.M), "smp_patch")
    require("hardware == 38400000ULL" in timer and "target = 24000000u" in timer and
            "timebase_from_counter" in timer and "timebase_decrementer_to_counter" in timer
            and "counter_value > 0x7fffffffULL" in timer and
            baseline["common_timer_hz_only"] == RAW, "timer_patch")
    arm = soc("drivers/ArmCpu/ArmCpu.cpp")
    require("BSD-2-Clause-Patent" in soc("drivers/ArmCpu/LICENSE") and
            all(token in arm for token in ("kVirtualTimerPpi = 27", "armcpu_smp_step[logicalId] = 7",
                "typer >> 32", "typer & 16", "(affinity >> 8) & 0xff000000", "cntfrq_el0")),
            "armcpu_driver")
    pcd = "Silicon/Xring/O1Pkg/O1Pkg.dsc.inc"
    updated = platform.parse_pcd(locked(platform.MU, RECENT_MU, pcd))
    prior = platform.parse_pcd(platform.source(originals[platform.MU], pcd))
    keys = ["PcdCoreCount", "PcdClusterCount", "PcdGicDistributorBase", "PcdGicRedistributorsBase",
            *["PcdArmArchTimer" + label + "IntrNum" for label in ("Sec", "", "Virt", "Hyp")]]
    require(all(updated[k] == prior[k] for k in keys), "uefi_cpu_declaration_drift")
    return {**facts, "kind": "source-only", "capacity_dmips_mhz": capacities,
            "common_counter_hz": RAW, "patch_scaled_mach_hz": MACH,
            "observed_o80_hz": None, "source_revisions": baseline["source_revisions"],
            "uefi_refresh": RECENT_MU, "supplemental_sha256": extra}


def facts():
    obj = parse_json(read_bytes(DATA / "source.json"))
    require(digest(encode(obj).encode("utf8")) == PIN, "source_fixture_drift")
    return obj


def synthetic_nodes(ref):
    """Generate a minimal test DT in memory. Never export a deployable device tree."""
    from fixtures.fdt.make_fixture import u32, u64
    nodes = {
        "/": {"compatible": b"synthetic,jinghu-o80\0", "jinghu,synthetic": b"",
              "#address-cells": u32(2), "#size-cells": u32(2)},
        "/chosen": {}, "/reserved-memory": {"#address-cells": u32(2), "#size-cells": u32(2), "ranges": b""},
        "/cpus": {"#address-cells": u32(2), "#size-cells": u32(0)},
        "/cpus/psci": {"compatible": b"arm,psci-1.0\0", "method": b"smc\0"},
        "/cpus/cpu-map": {},
        "/soc": {"#address-cells": u32(2), "#size-cells": u32(2), "ranges": b""},
        "/timer": {"compatible": b"arm,armv8-timer\0", "interrupt-parent": u32(87),
                   "interrupts": b"".join(u32(1, line, 8) for line in ref["ppi"])},
    }
    g = ref["gic"]
    nodes[f"/soc/interrupt-controller@{g['distributor'][0]:x}"] = {
        "phandle": u32(87), "compatible": b"arm,gic-v3\0", "interrupt-controller": b"",
        "#interrupt-cells": u32(3), "#redistributor-regions": u32(1),
        "reg": u64(*g["distributor"], *g["redistributors"]), "redistributor-stride": u64(g["stride"])}
    for i, aff in enumerate(ref["mpidr"]):
        nodes[f"/cpus/cpu@{aff:x}"] = {
            "phandle": u32(20 + i), "compatible": b"arm,armv8\0", "device_type": b"cpu\0",
            "enable-method": b"psci\0", "reg": u64(aff), "capacity-dmips-mhz": u32(ref["capacity_dmips_mhz"][i])}
    for ci, members in enumerate(ref["clusters"]):
        path = f"/cpus/cpu-map/cluster{ci}"
        nodes[path] = {}
        for core, i in enumerate(members):
            nodes[f"{path}/core{core}"] = {"cpu": u32(20 + i)}
    return nodes


def synthetic_blob(nodes=None):
    from fixtures.fdt.make_fixture import build_dtb
    return build_dtb(synthetic_nodes(facts()) if nodes is None else nodes, [])


def make_synthetic(ref, blob):
    # Intentionally reverse sample order and permute redistributor slots independently of CPU order.
    rows = []
    for i in reversed(range(10)):
        affinity, slot = ref["mpidr"][i], (7 * i + 3) % 10
        rows.append(dict(cpu_index=i, cluster=next(k for k, group in enumerate(ref["clusters"]) if i in group),
                         mpidr=affinity, gicr_slot=slot, gicr_affinity=packed_affinity(affinity),
                         gicr_last=slot == 9, online=True, secondary_step=7 if i else 0, failure=0,
                         cntfrq=RAW, tick0=38400 + i, tick1=76800 + i,
                         ipi_ack=True, timer_irq=27, timer_seen=True))
    return dict(schema_version=1, kind="synthetic", device="jinghu", board="O80", build="26C62",
                ram_gib=12, storage_gb=512, firmware="fixture", expected_firmware="fixture",
                capture_id="cpu-synthetic-001", compatible="synthetic,jinghu-o80",
                dtb_sha256=sha256(blob).hexdigest(), boot_cpu=0, scaled=True, mach_hz=MACH, samples=rows)

def extract(blob, meta, ref):
    """Take CPU, PSCI, timer and GIC declarations from one validated FDT v17."""
    nodes, _ = fdt.parse_dtb(blob)
    fdt.check_identity(nodes, meta)

    def okay(node):
        while node:
            require(node.props.get("status", b"okay\0") in (b"ok\0", b"okay\0"), "disabled_node")
            node = node.parent

    def token(node):
        p = node.props
        value = fdt.be(p.get("phandle", p.get("linux,phandle")), 1)
        require(value not in (0, 0xffffffff) and
                ("linux,phandle" not in p or value == fdt.be(p["linux,phandle"], 1)), "phandle")
        return value

    def compatible(name):
        matches = [n for n in nodes.values() if "compatible" in n.props and
                   name in fdt.strings(n.props["compatible"])]
        require(len(matches) == 1, "provider_missing_or_duplicate")
        okay(matches[0])
        return matches[0]

    cpus = nodes["/cpus"]
    okay(cpus)
    require(fdt.be(cpus.props["#address-cells"], 1) == 2 and fdt.be(cpus.props["#size-cells"], 1) == 0,
            "cpu_cells")
    phandles = [token(n) for n in nodes.values() if {"phandle", "linux,phandle"} & n.props.keys()]
    require(len(set(phandles)) == len(phandles), "phandle_collision")
    psci = compatible(b"arm,psci-1.0")
    require(psci.path in ("/cpus/psci", "/psci") and psci.props["method"] == b"smc\0", "psci")
    handles = {}
    for node in nodes.values():
        p = node.props
        if node.parent is not cpus or (node.name != "cpu" and p.get("device_type") != b"cpu\0"):
            continue
        okay(node)
        require(p["device_type"] == b"cpu\0" and p["enable-method"] == b"psci\0"
                and b"arm,armv8" in fdt.strings(p["compatible"]), "cpu_node")
        aff = fdt.be(p["reg"], 2)
        require(node.path.lower() == f"/cpus/cpu@{aff:x}" and aff in ref["mpidr"], "cpu_address")
        idx = ref["mpidr"].index(aff)
        if "capacity-dmips-mhz" in p:
            require(fdt.be(p["capacity-dmips-mhz"], 1) == ref["capacity_dmips_mhz"][idx], "capacity")
        handles[token(node)] = idx
    require(sorted(handles.values()) == list(range(10)), "cpu_set")
    base = "/cpus/cpu-map"
    wanted = {base}
    for ci, indexes in enumerate(ref["clusters"]):
        cluster = f"{base}/cluster{ci}"
        wanted.add(cluster)
        for core, idx in enumerate(indexes):
            path = f"{cluster}/core{core}"
            wanted.add(path)
            require(path in nodes, "topology_missing")
            okay(nodes[path])
            require(handles.get(fdt.be(nodes[path].props["cpu"], 1)) == idx, "cluster_assignment")
    require({p for p in nodes if p == base or p.startswith(base + "/")} == wanted, "topology_extra")
    gic = compatible(b"arm,gic-v3")
    gp = gic.props
    require(gp["interrupt-controller"] == b"" and fdt.be(gp["#interrupt-cells"], 1) == 3 and
            fdt.be(gp["#redistributor-regions"], 1) == 1 and gic.parent is not None, "gic_binding")
    regions = [[a, b - a] for a, b in gic.parent.tuples(gp["reg"])]
    require(len(regions) == 2, "gic_regions")
    observed = {"distributor": regions[0], "redistributors": regions[1],
                "stride": fdt.be(gp["redistributor-stride"], 2)}
    require(observed == ref["gic"], "gic_map_drift")
    timer = compatible(b"arm,armv8-timer")
    ancestor = timer
    while ancestor and "interrupt-parent" not in ancestor.props:
        ancestor = ancestor.parent
    require(ancestor and fdt.be(ancestor.props["interrupt-parent"], 1) == token(gic) and
            "interrupts-extended" not in timer.props, "timer_parent")
    entries = list(fdt.unpack_cells(timer.props["interrupts"], 1, 1, 1))
    # Common's 0x8 or MiCode's GIC_CPU_MASK_SIMPLE(10) | IRQ_TYPE_LEVEL_LOW.
    flags = {value for _, _, value in entries}
    require([line for _, line, _ in entries] == ref["ppi"] and all(kind == 1 for kind, _, _ in entries)
            and len(flags) == 1 and next(iter(flags)) in (8, ((1 << 10) - 1) << 8 | 8), "timer_ppi")
    declared = []
    for node, prop in ((cpus, "timebase-frequency"), (timer, "clock-frequency")):
        if prop in node.props:
            declared.append(fdt.be(node.props[prop]))
    require(all(hz == RAW for hz in declared), "dt_frequency_conflict")
    return {"gic_resources_match_reference": True, "cpu_nodes": len(handles),
            "cluster_sizes": list(map(len, ref["clusters"])), "timer_intid": [v + 16 for _, v, _ in entries],
            "declared_counter_hz": declared[0] if declared else None, "timer_flags": entries[0][2]}


def check_samples(ref, meta):
    boot = uint(meta["boot_cpu"], 32)
    require(boot < 10, "boot_cpu")
    scaled = meta["scaled"]
    require(type(scaled) is bool and uint(meta["mach_hz"], 32) == (MACH if scaled else RAW), "mach_clock")
    rows = meta["samples"]
    require(type(rows) is list and len(rows) == 10, "incomplete_cpu_set")
    slots, by_cpu = {}, {}
    for row in rows:
        require(type(row) is dict and set(row) == set(ROW_KEYS), "sample_fields")
        for name in ("online", "timer_seen", "ipi_ack", "gicr_last"):
            require(type(row[name]) is bool, "sample_boolean")
        idx, slot = uint(row["cpu_index"], 32), uint(row["gicr_slot"], 32)
        require(idx < 10 and idx not in by_cpu and slot < 10 and slot not in slots, "cpu_or_slot_collision")
        cluster = uint(row["cluster"], 32)
        require(cluster < 4 and idx in ref["clusters"][cluster], "sample_cluster")
        require(uint(row["mpidr"]) == ref["mpidr"][idx] and
                uint(row["gicr_affinity"], 32) == packed_affinity(row["mpidr"]), "gicr_affinity")
        require(row["gicr_last"] == (slot == 9), "gicr_last")
        require(row["online"] and uint(row["failure"], 32) == 0 and
                uint(row["secondary_step"], 32) == (0 if idx == boot else 7), "cpu_not_running")
        require(uint(row["cntfrq"], 32) == RAW and uint(row["tick1"]) > uint(row["tick0"]), "counter")
        require(row["timer_seen"] and row["ipi_ack"] and uint(row["timer_irq"], 32) == 27, "irq")
        slots[slot] = idx
        by_cpu[idx] = slot
    require(platform.trace(ref, rows) == RAW, "existing_platform_check")
    return {"cpu_count": len(rows), "gicr_slot_by_cpu": [by_cpu[i] for i in range(10)],
            "cpu_by_gicr_slot": [slots[i] for i in range(10)], "counter_hz": RAW,
            "mach_hz": meta["mach_hz"], "timebase_ratio": [5, 8] if scaled else [1, 1]}


def verify(meta, blob, ref=None):
    ref = facts() if ref is None else ref
    expected = {"schema_version": 1, "device": "jinghu", "board": "O80", "build": "26C62",
                "ram_gib": 12, "storage_gb": 512}
    extra = {"kind", "capture_id", "firmware", "expected_firmware", "compatible", "dtb_sha256",
             "boot_cpu", "scaled", "mach_hz", "samples"}
    require(type(meta) is dict and set(meta) == set(expected) | extra and
            all(type(meta[k]) is type(v) and meta[k] == v for k, v in expected.items()), "wrong_target")
    require(meta["kind"] in ("synthetic", "capture") and type(meta["compatible"]) is str, "kind")
    require(meta["firmware"] == meta["expected_firmware"] and all(
        type(meta[k]) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", meta[k])
        and meta[k].lower() not in ("unknown", "none", "null")
        for k in ("capture_id", "firmware")), "identity")
    if meta["kind"] == "capture":
        require(meta["firmware"] != "fixture" and not meta["capture_id"].startswith("cpu-synthetic"),
                "sample_is_not_capture")
    require(type(blob) is bytes and len(blob) <= fdt.MAX_BLOB and digest(blob) == meta["dtb_sha256"],
            "dtb_binding")
    tree = extract(blob, meta, ref)
    summary = check_samples(ref, meta)
    return {"kind": meta["kind"], "status": "consistent", "dtb_sha256": digest(blob),
            "fdt": tree, "trace": summary, "device_verified": False, "bootable": False,
            "observed_o80_hz": None, "native_target": "blocked",
            "blocked": ["origin_not_independently_verified", "arm64e_runtime_unverified",
                        "native_boot_not_demonstrated"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true")
    parser.add_argument("--trace", type=Path, help="Already sanitized JSON file")
    parser.add_argument("--dtb", type=Path, help="Matching detached DTB v17 file")
    parser.add_argument("--require-device", action="store_true")
    args = parser.parse_args(argv)
    supplied = args.trace is not None or args.dtb is not None
    name = ("detached" if supplied else "synthetic") + ("-sources" if args.sources else "")
    try:
        ref = facts()
        if args.sources:
            require(encode(source_projection()) == encode(ref), "source_projection_drift")
        if supplied:
            require(args.trace and args.dtb and args.dtb.is_file(), "input_pair")
            meta = parse_json(read_bytes(args.trace))
            blob = fdt.read_capped(args.dtb)
        else:
            meta = parse_json(read_bytes(DATA / "synthetic.json"))
            blob = synthetic_blob()
        result = verify(meta, blob, ref)
        result["source_rechecked"] = args.sources
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch("[A-Za-z0-9_]+", str(exc)) else "invalid_input"
        result = {"status": "invalid", "device_verified": False, "native_target": "blocked",
                  "bootable": False, "blocked": [reason]}
    publish(OUT, name, result, f"# O80 CPU 核对\n\n当前记录为 {result['status']}。"
            "实机启动仍受阻。详见 [判定范围](../../docs/cpu-boot.md)。\n")
    print(name, result["status"], "native target blocked", result["blocked"])
    return 2 if result["status"] != "consistent" or args.require_device else 0


if __name__ == "__main__":
    raise SystemExit(main())
