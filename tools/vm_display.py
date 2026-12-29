"""Source audit and synthetic interpretation only. Never reads hardware, the host VM or a user file."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools.os_records import digest, parse_json, publish, read_bytes
from tools.vm_display_model import (COUNTS, FIELDS, GIB, LIFETIME, MIB, PAGES, PAGE_VIEWS,
                                    coverage, demonstration, need, size, unsigned)

OUT = ROOT / "reports/vm-display"
DEMO = ROOT / "reports/handoff-record/demo.json"
LABELS = {f"{pg}-{phase}-{scope}" for pg in PAGES for phase in ("early", "late")
          for scope in ("full", "handoff")}


def bank_total(values):
    need(set(values) == {"Bank0", "Bank1", "Bank2"} and values["Bank2"] == 0, "demo.banks")
    return unsigned(sum(unsigned(value) for value in values.values()))


def demo_case(label, case):
    need(label in LABELS and isinstance(case, dict), "demo.case")
    size_text, phase, scope = label.split("-")
    unit = int(size_text)
    candidate = unsigned(case["candidate_bytes"])
    banks = case["bank_bytes"]
    need(candidate == bank_total(banks) == unsigned(case["page_totals"][size_text])
         and candidate % unit == 0, "demo.candidate")
    result = {"case": label, "page_bytes": unit, "phase": phase, "candidate_bytes": candidate,
              "managed_pages": None, "managed_bytes": None, "free_pages": None, "free_bytes": None}
    if scope == "handoff":
        need("accounting" not in case, "demo.handoff_scope")
        return result
    accounting = case["accounting"]
    free, managed = unsigned(accounting["free_pages"]), unsigned(accounting["managed_pages"])
    need(free <= managed and free + unsigned(accounting["nonfree_pages"]) == managed, "demo.free")
    owned = size(managed, unit)
    need(owned <= candidate and owned == unsigned(accounting["managed_bytes"])
         and unsigned(accounting["candidate_minus_managed_bytes"]) == candidate - owned
         and unsigned(accounting["free_bytes"]) == size(free, unit), "demo.units")
    by_bank = accounting["managed_by_bank"]
    need(bank_total(by_bank) == owned and all(by_bank[key] <= banks[key] for key in by_bank), "demo.owned")
    result.update(managed_pages=managed, managed_bytes=owned, free_pages=free, free_bytes=size(free, unit))
    return result


def review_demo(doc):
    need(doc["kind"] == "synthetic" and doc["status"] == "synthetic-only" and doc["device_verified"] is False
         and doc["boot_authorized"] is False and doc["provenance_proven"] is False
         and unsigned(doc["authorized_increment_bytes"]) == 0
         and all(doc[key] is None for key in ("runtime_free_bytes", "xnu_owned_bytes", "handoff_candidate_bytes")),
         "demo.scope")
    need(set(doc["cases"]) == LABELS, "demo.coverage")
    rows = [demo_case(name, doc["cases"][name]) for name in sorted(LABELS)]
    full = [row for row in rows if row["managed_bytes"] is not None]
    # Existing fixture specifies independent 1 GiB + 64 MiB managed, 128 MiB free.
    need(all((row["managed_bytes"], row["free_bytes"]) == (GIB + 64*MIB, 128*MIB) for row in full),
         "demo.known_example")
    for phase in ("early", "late"):
        for page in PAGES:
            pair = [r for r in rows if r["phase"] == phase and r["page_bytes"] == page]
            need(len(pair) == 2 and pair[0]["candidate_bytes"] == pair[1]["candidate_bytes"], "demo.pair")
    return {"state": "checked_synthetic_only", "examples": rows,
            "host_vm_info64_semantics_established": False, "host_cache_provenance": "unknown",
            "actual_free_bytes": None, "actual_managed_bytes": None}


def audit(sources=False):
    need(len(FIELDS) == len(set(FIELDS)) and len(FIELDS) == len(PAGE_VIEWS + LIFETIME) + 1 and
         set(FIELDS) == set(PAGE_VIEWS + LIFETIME + ("compressed_tag_storage_bytes",)), "abi.partition")
    cases = [demonstration(pg) for pg in PAGES]
    need(cases[0]["first"]["overlapping_views_bytes"] == cases[1]["first"]["overlapping_views_bytes"],
         "sample.page_consistency")
    report = {"status": "synthetic", "source_checked": False, "device_accessed": False,
              "device_verified": False, "live_statistics_collected": False, "vm_settings_modified": False,
              "patches_applied": 0, "capacity_verified": False, "runtime_free_bytes": None,
              "managed_device_bytes": None, "stable_usable_device_bytes": None,
              "authorized_increment_bytes": 0, "bank_authorizations": [], "boot_authorized": False,
              "reference_10_gib_bytes": 10 * GIB, "reference_10_decimal_gb_bytes": 10 * 10**9,
              "reference_10_gib_pages": {str(n): 10 * GIB // n for n in PAGES},
              "word_coverage_examples": [coverage(n, n) for n in COUNTS], "counterexamples": cases,
              "blocked": ["no_target_measurements", "no_runtime_page_size",
                          "no_managed_page_ownership", "no_sustained_workload_evidence"]}
    if sources:
        from tools.vm_display_sources import audit_sources
        report["sources"] = audit_sources()
        if DEMO.is_file():
            need(DEMO.resolve() == DEMO.absolute(), "demo.path")
            raw = read_bytes(DEMO)
            report["existing_example"] = {**review_demo(parse_json(raw)), "sha256": digest(raw)}
        else:
            report["existing_example"] = {"state": "not_present"}
        report.update(status="source-reviewed", source_checked=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="Check local pinned declarations and the existing synthetic report")
    parser.add_argument("--require-target", action="store_true", help="Always fail closed on device acceptance")
    args = parser.parse_args(argv)
    name = "sources" if args.sources else "offline"
    try:
        result = audit(args.sources)
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError, RuntimeError, ImportError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch("[a-zA-Z0-9_.]+", str(exc)) else "invalid_input"
        result = {"status": "invalid", "source_checked": False, "blocked": [reason],
                  "capacity_verified": False, "boot_authorized": False, "runtime_free_bytes": None}
    note = (f"# 虚拟内存统计判读\n\n本次为 {result['status']}。未采集实机数据，无法从合成页数承诺稳定容量。"
            f"参见[统计口径](../../docs/vm-display.md)与[计算记录]({name}.json)。\n")
    publish(OUT, name, result, note)
    print(name, result["status"], "device capacity unknown", result["blocked"])
    return 2 if result["status"] == "invalid" or args.require_target else 0


if __name__ == "__main__":
    raise SystemExit(main())
