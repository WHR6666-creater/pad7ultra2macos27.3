"""Read-only 26C62 memory hunk audit. Compare line fingerprints only, never emit or run patches."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import kernel_series as ks
from tools.os_profile import require
from tools.os_records import digest, encode, parse_json, publish, read_bytes

OUTPUT = ROOT / "reports/kernel-memory"
VM_INIT = "osfmk/arm64/arm_vm_init.c"
MACHINE = "osfmk/arm64/machine_routines.c"
PMAP = "osfmk/arm/pmap/pmap.c"
SPTM = "osfmk/arm64/sptm/pmap/pmap.c"
PROC = "osfmk/arm64/proc_reg.h"
RESIDENT = "osfmk/vm/vm_resident.c"
FILES = (
    "bsd/kern/kern_sysctl.c", "bsd/vm/vm_unix.c", "iokit/Kernel/IOMemoryDescriptor.cpp", PMAP,
    "osfmk/arm/pmap/pmap.h", "osfmk/arm/pmap/pmap_data.c", "osfmk/arm/pmap/pmap_data.h",
    VM_INIT, MACHINE, PROC, "osfmk/arm64/sleh.c", SPTM, "osfmk/mach/arm/thread_status.h",
    "osfmk/vm/pmap.h", RESIDENT,
)
ARM_INIT = "osfmk/arm/arm_init.c"
TYPES = ("osfmk/mach/vm_param.h", "osfmk/mach/vm_types.h", "osfmk/mach/arm/vm_types.h")
FOCUS = (13, 14, 91, 122, 132, 146)
# One-based positions in the pinned three-layer list. Second value counts in-scope hunks only.
EXPECTED = {
    1: ("bcm2837-machine-config", 1),
    8: ("native-4k-bootstrap-capacity", 1),
    13: ("zzx-pmap-sync-64bit-pa", 2),
    14: ("native-quiet-managed-page-report", 2),
    67: ("native-4k-block-split", 1),
    72: ("arm64-pmap-remove-batch", 2),
    77: ("arm64-bcm2837-16k-option", 3),
    90: ("arm64-aff2-mpidr-and-16cpus", 1),
    91: ("05-xring-o1-pmap-wc-and-sh-inner", 5),
    92: ("zzz-boot-progress", 4),
    105: ("macos-user-address-space", 1),
    118: ("macos-droidvm-k27-parity", 6),
    122: ("window-memory-excluded-ranges", 19),
    129: ("kperf-timebase-scale-no-division", 3),
    132: ("payload-boot-memory-report", 4),
    133: ("payload-addon-release", 4),
    136: ("timebase-user-scaled-read", 1),
    139: ("payload-radix-root-at-startup", 2),
    141: ("gpupool-device-pager-close", 3),
    142: ("memwired-kc-segment-release", 5),
    145: ("platform-error-name-address", 1),
    146: ("window-outside-memory-adoption", 24),
}
ACCEPTED = ("unique", "repeated_at_dual_anchor")


@dataclass(frozen=True)
class Hunk:
    path: str
    patch_line: int
    old: int
    new: int
    before: tuple[bytes, ...]
    after: tuple[bytes, ...]


def fingerprint(line):
    return hashlib.sha256(line.encode("utf8")).digest()


def rows(text):
    require(text.endswith("\n") and "\0" not in text and "\r" not in text, "source.unexpected_format")
    return text[:-1].split("\n")


def tokens(text):
    return tuple(map(fingerprint, rows(text)))


def sections(text, paths=FILES):
    """Only parse selected a/b pairs. Nothing in a patch is used as an input filename."""
    lines = rows(text)
    selected, seen = [], set()
    i = 0
    while i < len(lines):
        if lines[i].startswith("+++ b/") and lines[i][6:].split("\t")[0] in paths:
            raise ValueError("diff.orphan_destination")
        if not lines[i].startswith("--- "):
            i += 1
            continue
        left = lines[i][4:].split("\t")[0]
        i += 1
        right = lines[i][4:].split("\t")[0] if i < len(lines) and lines[i].startswith("+++ ") else ""
        if not ((left.startswith("a/") and left[2:] in paths) or
                (right.startswith("b/") and right[2:] in paths)):
            continue
        path = left[2:]
        require(left == "a/" + path and right == "b/" + path and path in paths, "diff.path")
        require(path not in seen, "diff.duplicate_file")
        seen.add(path)
        i += 1
        require(i < len(lines) and lines[i].startswith("@@ "), "diff.header")
        prev_old = prev_new = 1
        while i < len(lines) and lines[i].startswith("@@"):
            match = ks.HUNK.match(lines[i])
            require(match is not None, "diff.hunk")
            old, n, new, m = (int(value or "1") for value in match.groups())
            require(0 < n < 8192 and 0 < m < 8192, "diff.size")
            require(prev_old <= old < 2**31 and prev_new <= new < 2**31, "diff.order")
            prev_old, prev_new = old + n, new + m
            start = i + 1
            i += 1
            a, b = [], []
            while len(a) < n or len(b) < m:
                require(i < len(lines) and lines[i][:1] in {" ", "+", "-"}, "diff.truncated")
                line = lines[i]
                token = fingerprint(line[1:])
                if line[0] != "+":
                    a.append(token)
                if line[0] != "-":
                    b.append(token)
                i += 1
            require(len(a) == n and len(b) == m and a != b, "diff.count")
            selected.append(Hunk(path, start, old, new, tuple(a), tuple(b)))
        require(i == len(lines) or lines[i] in ("", "-- ") or
                lines[i].startswith(("diff ", "--- ", "index ", "Index: ")), "diff.trailing")
    require(selected, "diff.out_of_scope")
    return tuple(selected)


def locate(body, before):
    """All exact hits. Never select a nearest occurrence or discard a context line."""
    start = 0
    while True:
        try:
            i = body.index(before[0], start)
        except ValueError:
            return
        if body[i:i + len(before)] == before:
            yield i + 1
        start = i + 1


def compare(inputs, hunks):
    """Transactional per patch. A failed file cannot seed later hunks or another patch."""
    require(hunks, "audit.empty")
    working = inputs.copy()
    blocked, offsets, last_end = set(), Counter(), Counter()
    evidence = []
    for seq, hunk in enumerate(hunks, 1):
        name = hunk.path
        old, new = hunk.before, hunk.after
        delta = offsets[name]
        mismatch = hunk.new - (hunk.old + delta)
        result = {"hunk": seq, "file": name, "patch_line": hunk.patch_line,
                  "declared_before": hunk.old, "declared_after": hunk.new,
                  "header_delta_error": mismatch, "net_lines": len(new) - len(old)}
        evidence.append(result)
        offsets[name] += len(new) - len(old)
        if name in blocked:
            result.update(state="blocked_by_predecessor")
            continue
        body = working[name]
        hits = list(locate(body, old))
        result["exact_hits"] = len(hits)
        if len(hits) == 1:
            position = hits[0]
            state = "unique"
        elif hits and mismatch == 0 and hunk.new in hits:
            position = hunk.new
            state = "repeated_at_dual_anchor"
        else:
            position = None
            state = "ambiguous" if hits else "missing"
        if len(hits) > 1:
            result["candidate_lines"] = hits[:8]
        if position is not None and position <= last_end[name]:
            state = "overlapping_actual_ranges"
        result["state"] = state
        if state in ACCEPTED:
            result["shift_from_header"] = position - hunk.new
        if state not in ACCEPTED or mismatch:
            blocked.add(name)
            continue
        begin = position - 1
        last_end[name] = begin + len(new)
        working[name] = body[:begin] + new + body[begin + len(old):]
    return (inputs if blocked else working), {
        "consistent": not blocked,
        "fingerprints_matched": sum(x["state"] in ACCEPTED for x in evidence),
        "events": evidence,
    }


def project(inputs, sequence, omit=()):
    """If a projection fails, subsequent entries are diagnostic checks against the last accepted state."""
    require(tuple(sequence) == tuple(sorted(sequence)) and len(sequence) > 0, "audit.order")
    require(set(omit) <= set(sequence) and len(set(omit)) < len(sequence), "audit.omission")
    current, checks, failed = inputs, {}, []
    for slot, hunks in sequence.items():
        if slot in omit:
            continue
        current, check = compare(current, hunks)
        check["diagnostic_after_rollback"] = bool(failed)
        checks[slot] = check
        if not check["consistent"]:
            failed.append(slot)
    return checks, failed


def source_files():
    slug, sha = ks.XNU
    base = ROOT / "refs" / slug / sha
    primary = parse_json(b'{"rows":' + read_bytes(ROOT / "reports/p1-lock.json") + b"}")["rows"]
    xnu = [x for x in primary if x["slug"] == slug]
    require(len(xnu) == 1, "xnu.p1")
    extra = parse_json(read_bytes(ROOT / "reports/rehearsal/apple-oss-distributions--xnu.json"))
    for ref in (xnu[0], extra):
        require(ref["slug"] == slug and ref["resolved_sha"] == sha and ref["remote_resolved"] is True
                and ref["local_modifications"] is False, "xnu.lock")
    index = {}
    for line in read_bytes(base / ".index").decode("utf8").splitlines():
        meta, name = line.split("\t", 1)
        require(name not in index, "xnu.duplicate")
        index[name] = meta.split()
    texts, records = {}, {}
    for name in FILES + TYPES + (ARM_INIT,):
        path = base / name
        require(path.resolve() == path.absolute(), "xnu.path")
        raw = read_bytes(path)
        blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
        require(index[name] == ["100644", "blob", blob], "xnu.index")
        locks = [x for x in (xnu[0], extra) if name in x["files"]]
        require(locks and all(lock["files"][name] == digest(raw) and lock["git_blob_ids"][name] == blob
                              for lock in locks), "xnu.content")
        records[name] = {"git_blob": blob, "sha256": digest(raw)}
        texts[name] = raw.decode("utf8")
    return texts, records


def ordered_inputs():
    ks.read_board()
    snap = ks.dry.verify_inputs()
    stats, _ = ks.layer_plan(snap)
    layers = [
        ("arch", "candidate", ks.ARCH_DIR + "/patches/xnu",
         ks.rehearsal("candidate", ks.ARCH_DIR + "/patches/xnu/series")),
        ("soc", "device", "patches/xnu", read_bytes(ks.BOARD / "patches/xnu/series").decode("utf8")),
        ("os", "candidate", ks.OS_DIR + "/patches/xnu",
         snap["candidate"].source(ks.OS_DIR + "/patches/xnu/series")),
    ]
    plan = ks.ordered(layers, {role: s.index for role, s in snap.items()})
    require(digest(encode(plan).encode("utf8")) == stats["order_sha256"], "series.order_changed")
    profile = snap["candidate"].doc(ks.OS_DIR + "/profile.toml")
    require(profile["os"]["xnu_revision"] == ks.XNU[1] and profile["ipsw"]["build"] == "26C62"
            and profile["os"]["xnu_version"] == "12377.121.6", "series.target")
    ordered, notes, selected = {}, {}, {}
    for slot, (name, count) in EXPECTED.items():
        layer, role, path, blob = plan[slot - 1]
        require(path.split("/")[-1] == name + ".patch", "series.position")
        body = ks.rehearsal(role, path)
        require(snap[role].source(path) == body, "series.files_changed")
        hunks = sections(body)
        require(len(hunks) == count, "series.coverage")
        total = sum(line.startswith("@@ ") for line in rows(body))
        if slot in FOCUS:
            require(total == count, "series.unsupported_target")
        ordered[slot] = hunks
        notes[slot] = {"slot": slot, "role": role, "layer": layer, "path": path, "git_blob": blob,
                       "sha256": digest(body.encode("utf8")), "in_scope_hunks": count, "all_hunks": total,
                       "focus": slot in FOCUS}
        if slot in FOCUS or slot in (133, 139):
            selected[slot] = body
    require({h.path for i in FOCUS for h in ordered[i]} == set(FILES), "series.target_files")
    stats["inspected_slots"] = len(ordered)
    stats["unexamined_slots"] = len(plan) - len(ordered)
    stats["unexamined_through_last_focus"] = max(FOCUS) - len(ordered)
    return ordered, notes, selected, stats


def page_width(page):
    require(type(page) is int and page in (4096, 16384), "type.page_size")
    shift = page.bit_length() - 1
    boundary = 1 << (32 - shift)
    result = []
    for pp in (boundary - 1, boundary, boundary + 1, (1 << 32) - 1):
        widened = pp << shift
        narrow = widened & ((1 << 32) - 1)
        require(widened < (1 << 64), "type.overflow")
        result.append({"ppnum": pp, "shift_then_widen_bytes": narrow, "widen_then_shift_bytes": widened,
                       "loss": widened != narrow})
    return {"page_bytes": page, "ppnum_at_4_gib": boundary, "synthetic_examples": result}


def accounting_contract(texts, patch):
    """Identify the lower bound and page-count owner without simulating a page adoption."""
    initial = rows(texts[ARM_INIT])
    resident = rows(texts[RESIDENT])
    require('SecureDTGetProperty(chosen, "dram-base",' in initial[559]
            and 'SecureDTGetProperty(chosen, "dram-size",' in initial[563]
            and initial[567].strip() == "gDramBase = *dram_base;"
            and initial[568].strip() == "gDramSize = *dram_size;"
            and initial[569].strip() == "pmap_first_pnum = (ppnum_t)atop(gDramBase);", "memory.dram_input")
    require(resident[2899].startswith("#if XNU_VM_HAS_LINEAR_PAGES_ARRAY")
            and "[pmap_first_pnum, vm_pages_first_pnum)" in resident[2901]
            and "vm_pages_first_pnum - pmap_first_pnum - 1" in resident[2964]
            and resident[3093].strip() == "index = pnum - pmap_first_pnum;"
            and "vm_pages_first_pnum > pmap_first_pnum" in patch[139]
            and "+STARTUP(ZALLOC, STARTUP_RANK_LAST, vm_pages_radix_startup);" in patch[139],
            "memory.radix_precondition")
    require(resident[3193].strip() == "if (canonical) {"
            and resident[3200].strip() == "vm_pages_radix_insert(phys_page, m);"
            and resident[3203].strip() == "vm_page_pages++;"
            and resident[3219].strip() == "vm_page_create_canonical(ppnum_t phys_page)"
            and resident[3223].strip() == "m = vm_page_create(phys_page, true, Z_WAITOK);"
            and resident[3224].strip() == "vm_page_release(m, VMP_RELEASE_NONE);", "memory.canonical_count")
    return {"chosen_inputs": ["dram-base", "dram-size"], "dram_source_lines": [560, 564, 568, 569, 570],
            "linear_array_radix_range": "[pmap_first_pnum, vm_pages_first_pnum)",
            "conditional_radix_startup_slot": 139, "canonical_counter_owner": "vm_page_create",
            "counter_source_lines": [3194, 3201, 3204, 3220, 3224, 3225],
            "counter_is_free_bytes": False, "runtime_page_bounds_verified": False}


def contracts(texts, patch):
    """Check named declarations statically. No preprocessor assumptions become observations."""
    param, vm_types, arm_types = (texts[n] for n in TYPES)
    require(re.search(r"#if 1\n#define atop\(x\)[^\n]*\n#define ptoa\(x\) "
                      r"\(\(vm_address_t\)\(x\) << PAGE_SHIFT\)", param)
            and re.search(r"typedef\s+uint32_t\s+ppnum_t\b", vm_types)
            and re.search(r"typedef\s+vm_offset_t\s+vm_address_t\b", vm_types)
            and re.search(r"#ifdef __LP64__\ntypedef\s+uintptr_t\s+vm_offset_t\b", arm_types),
            "type.aliases")
    require(patch[13].count("-\tflush_dcache((vm_offset_t) (pp << PAGE_SHIFT), PAGE_SIZE, TRUE);") == 2
            and patch[13].count("+\tflush_dcache((vm_offset_t) ptoa(pp), PAGE_SIZE, TRUE);") == 2
            and patch[13].count("ppnum_t pp)") == 2, "type.call_sites")
    require("+#define NATIVE_QUIET_MANAGED_PAGE_REPORT 1" in patch[14]
            and "+#if (DEBUG || DEVELOPMENT) && !NATIVE_QUIET_MANAGED_PAGE_REPORT" in patch[14],
            "memory.diagnostic_scope")
    require("+#define SH_OUTER_MEMORY 0x3" in patch[91] and "-#define SH_OUTER_MEMORY 0x2" in patch[91]
            and all(s in patch[91] for s in ("VM_WIMG_WCOMB", "VM_WIMG_IO", "TCR_SH0_INNER",
                                             "TCR_SH1_INNER", "FlushPoC_DcacheRegion(")),
            "memory.shareability")
    use_counts = {n: sum("SH_OUTER_MEMORY" in line for line in rows(texts[n]))
                  for n in (PMAP, "osfmk/arm/pmap/pmap_data.c", VM_INIT)}
    require(all(use_counts.values()), "memory.normal_alias")
    require("+} arm_vm_excluded_range_t;" in patch[122] and
            "arm_vm_excluded_range_t) arm_vm_outside_table" in patch[146] and
            "vm_page_pages = vm_pages_count - vm_page_excluded_pages;" in patch[122] and
            "vm_page_create_canonical(pn);" in patch[146] and
            "\nvm_page_create_canonical(ppnum_t phys_page)\n" in texts[RESIDENT], "memory.page_accounting")
    require("boot_payload_memory, CTLTYPE_STRING" in patch[132]
            and "ml_static_mfree_pages" in patch[132] and "ml_static_mfree_prepare(" in patch[133],
            "memory.payload_counters")
    props = {122: ["darwinboot-memory-excluded"],
             146: ["darwinboot-memory-outside", "darwinboot-memory-outside-kept"]}
    for slot, names in props.items():
        for name in names:
            require('SecureDTGetProperty(chosen, "' + name + '"' in patch[slot], "memory.dt_key")
    return {"lp64_required": True, "ppnum_bits": 32, "assumed_pointer_bits": 64,
            "width_cases": [page_width(4096), page_width(16384)], "active_page_bytes": None,
            "managed_page_change": "development_logging_guard_only",
            "shared_attribute_references_in_three_files": use_counts,
            "peripheral_coherency_verified": False, "accounting": {
                **accounting_contract(texts, patch),
                "excluded_count": "vm.pages_excluded", "payload_report": "kern.boot_payload_memory",
                "outside_uses_existing_canonical_creation": True, "outside_uses_exclusion_type": True,
                "property_consumers": {str(k): v for k, v in props.items()}, "live_properties_verified": False}}


def variants(seed, sequence):
    output = []
    for omit in (tuple(slot for slot in sequence if slot not in FOCUS), (67,), (122,), (132,), (133,), (139,), (142,)):
        checks, failed = project(seed, sequence, omit)
        conflicts = []
        for slot, check in checks.items():
            for ev in check["events"]:
                if ev["state"] in ("missing", "ambiguous", "overlapping_actual_ranges"):
                    conflicts.append({"slot": slot, "after_rollback": check["diagnostic_after_rollback"], **ev})
        output.append({"omitted": list(omit), "rejected_slots": failed,
                       "context_failures_only": conflicts})
    return output


def summary(checks, slots):
    events = [e for slot in slots for e in checks[slot]["events"]]
    return {"examined": len(events), "unique": sum(e["state"] == "unique" for e in events),
            "repeated_at_dual_anchor": sum(e["state"] == "repeated_at_dual_anchor" for e in events),
            "unresolved": sum(e["state"] not in ACCEPTED for e in events),
            "header_delta_errors": sum(bool(e["header_delta_error"]) for e in events),
            "exact_context_shifted": sum(bool(e.get("shift_from_header", 0)) for e in events),
            "consistent_slots": [i for i in slots if checks[i]["consistent"]]}


def audit(sources=False):
    report = {"schema": 1, "status": "synthetic", "source_checked": False, "profile": ks.FINAL,
              "native_target": "blocked", "bootable": False, "full_series_verified": False,
              "generated_patches": 0, "device_accessed": False, "device_verified": False,
              "kernel_built": False, "bank_authorizations": [], "usable_gib": None,
              "blocked": ["unexamined_series_entries", "missing_build_and_abi",
                          "no_live_memory_handoff", "no_device_validation"]}
    if not sources:
        sample = "--- a/example\n+++ b/example\n@@ -3 +3 @@\n-a\n+b\n"
        seed = {"example": tokens("a\nc\na\n")}
        check = compare(seed, sections(sample, ("example",)))[1]
        require(check["consistent"] and check["events"][0]["state"] == "repeated_at_dual_anchor",
                "offline.anchor")
        report["synthetic_anchor"] = check
        report["synthetic_width_cases"] = [page_width(p) for p in (4096, 16384)]
        report["blocked"].append("sources_not_checked")
        return report

    texts, records = source_files()
    require(digest(encode(records).encode("utf8")) ==
            "94ffba0c082ba7d024b6eac54724332fe4daf35a6928751f68ae26237bf0dc02", "xnu.inventory")
    sequence, notes, selected, plan = ordered_inputs()
    seed = {name: tokens(texts[name]) for name in FILES}
    checks, failed = project(seed, sequence)
    report.update(status="source-findings" if failed else "source-subset-consistent", source_checked=True,
                  series=plan, strict_subset_consistent=not failed, rejected_slots=failed, inputs=records,
                  focus=summary(checks, FOCUS), scoped=summary(checks, sequence), target_files=list(FILES),
                  source_revisions={s: rev for s, rev in (ks.XNU, ks.osdelta.PINS["candidate"],
                                                         ks.osdelta.PINS["soc"])},
                  entries=[{**notes[i], **checks[i]} for i in sequence],
                  omission_checks=variants(seed, sequence), contracts=contracts(texts, selected))
    if failed:
        report["blocked"].append("selected_hunk_conflict")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="Inspect verified local Git inputs only")
    parser.add_argument("--require-clean", action="store_true", help="Fail on any inconsistent selected hunk")
    parser.add_argument("--require-target", action="store_true", help="Always blocked by design")
    args = parser.parse_args(argv)
    name = "sources" if args.sources else "offline"
    try:
        result = audit(args.sources)
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, KeyError, IndexError, ImportError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch(r"[a-zA-Z0-9_.]+", str(exc)) else "invalid_input"
        result = {"status": "invalid", "source_checked": False, "bootable": False, "native_target": "blocked",
                  "blocked": [reason]}
    note = (f"# 内存补丁顺序核对\n\n本次状态为 {result['status']}。未生成补丁或设备包，未验证实机容量。"
            f"详见[核对说明](../../docs/kernel-memory.md)与[逐段记录]({name}.json)。\n")
    publish(OUTPUT, name, result, note)
    print(name, result["status"], "native target blocked", result["blocked"])
    return 2 if (args.require_target or result["status"] == "invalid" or
                 (args.require_clean and not result.get("strict_subset_consistent"))) else 0


if __name__ == "__main__":
    raise SystemExit(main())
