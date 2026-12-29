"""Pure, synthetic-only controls for HOST_VM_INFO64 interpretation. No Mach, files or clock reads."""
from __future__ import annotations

MIB, GIB = 1 << 20, 1 << 30
PAGES = (4096, 16384)
U32, U64 = (1 << 32) - 1, (1 << 64) - 1
# Boundaries are for the Mach info flavor, not the historic struct comment revision numbers.
GROUPS = (
    ("free_count", "active_count", "inactive_count", "wire_count", "zero_fill_count", "reactivations",
     "pageins", "pageouts", "faults", "cow_faults", "lookups", "hits", "purges", "purgeable_count",
     "speculative_count"),
    ("decompressions", "compressions", "swapins", "swapouts", "compressor_page_count",
     "throttled_count", "external_page_count", "internal_page_count", "total_uncompressed_pages_in_compressor"),
    ("swapped_count",),
    ("total_tag_storage_pages", "nontag_pageable_tag_storage_pages", "nontag_wired_tag_storage_pages",
     "free_tag_storage_pages", "tag_storing_tag_storage_pages", "total_tagged_pages", "resident_tagged_pages",
     "compressed_tagged_pages", "tagged_compressions", "tagged_decompressions", "compressed_tag_storage_bytes"),
)
NATURAL = frozenset((*GROUPS[0][:4], *GROUPS[0][-2:], *GROUPS[1][4:8]))
LIFETIME = (*GROUPS[0][4:13], *GROUPS[1][:4], "tagged_compressions", "tagged_decompressions")
FIELDS = tuple(field for rev in GROUPS for field in rev)
# These fields are overlapping views. Listing their sizes does not authorize a sum.
PAGE_VIEWS = (*GROUPS[0][:4], *GROUPS[0][-2:], *GROUPS[1][4:], "swapped_count", *GROUPS[3][:8])
COUNTS = tuple(sum(1 if k in NATURAL else 2 for group in GROUPS[:rev+1] for k in group)
               for rev in range(len(GROUPS)))


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def unsigned(n, high=U64):
    need(type(n) is int and 0 <= n <= high, "value.range")
    return n


def size(pages, page_bytes):
    need(type(page_bytes) is int and page_bytes in PAGES, "value.page_unit")
    return unsigned(unsigned(pages) * page_bytes)


def coverage(requested_words, returned_words):
    """Interpret reported counts only. No request is made and no buffer is allocated."""
    requested, returned = unsigned(requested_words, U32), unsigned(returned_words, U32)
    need(returned in COUNTS and requested >= COUNTS[0], "abi.revision")
    need(returned == max(n for n in COUNTS if n <= requested), "abi.output")
    rev = COUNTS.index(returned)
    included = tuple(k for group in GROUPS[:rev+1] for k in group)
    return {"revision": rev, "returned_words": returned, "returned_bytes": 4 * returned,
            "oversized_request": requested > COUNTS[-1], "included": list(included),
            "not_returned": list(FIELDS[len(included):])}


def freshness(origin, read_ns, sample_ns):
    """An observed call time, repeated data or a numerical change cannot establish cache provenance."""
    unsigned(read_ns)
    need(origin in ("fresh-instrumented", "cached-instrumented", "unverified"), "time.origin")
    if sample_ns is not None:
        need(unsigned(sample_ns) <= read_ns, "time.future")
    if origin == "unverified":
        return {"state": "unknown", "age_ns": None}
    need(sample_ns is not None, "time.no_sample")
    return {"state": "fresh" if origin == "fresh-instrumented" else "cached",
            "age_ns": read_ns - sample_ns}


def interpret(record):
    require_keys = {"kind", "flavor", "boot", "page_bytes", "requested_words", "returned_words",
                    "sample_ns", "read_ns", "origin", "fields"}
    need(isinstance(record, dict) and set(record) == require_keys and record["kind"] == "synthetic"
         and record["flavor"] == "HOST_VM_INFO64" and type(record["boot"]) is str
         and record["boot"].startswith("demo-"), "sample.scope")
    unit = record["page_bytes"]
    size(0, unit)
    abi = coverage(record["requested_words"], record["returned_words"])
    info = record["fields"]
    need(isinstance(info, dict) and set(info) == set(abi["included"]), "sample.fields")
    for name, value in info.items():
        unsigned(value, U32 if name in NATURAL else U64)
    need(info["speculative_count"] <= info["free_count"], "sample.incoherent_free_subset")
    when = freshness(record["origin"], record["read_ns"], record["sample_ns"])
    # A missing field stays None. Lifetime counts and the byte-valued field are never scaled as pages.
    views = {k: size(info[k], unit) if k in info else None for k in PAGE_VIEWS}
    return {"page_bytes": unit, "revision": abi["revision"], "returned_words": abi["returned_words"],
            "oversized_request": abi["oversized_request"], "freshness": when,
            "overlapping_views_bytes": views,
            "free_excluding_speculative_bytes": views["free_count"] - views["speculative_count"],
            "cumulative_counts": {k: info.get(k) for k in LIFETIME},
            "compressed_tag_storage_bytes": info.get("compressed_tag_storage_bytes"),
            "managed_bytes_from_host_fields": None, "available_to_apps_bytes": None,
            "stable_capacity_bytes": None, "verified_on_hardware": False}


def differences(before, after):
    """Conservative same-boot deltas. Even accepted results are just differences of observations."""
    a, b = interpret(before), interpret(after)
    def unknown(reason):
        return {"eligible": False, "reason": reason, "free_count_delta_bytes": None,
                "compression_event_delta": None}
    if any(s["freshness"]["state"] != "fresh" for s in (a, b)):
        return unknown("freshness_unproven")
    if any(s["oversized_request"] for s in (a, b)):
        return unknown("outside_known_request_size")
    if before["boot"] != after["boot"]:
        return unknown("different_boot")
    if (a["revision"], a["page_bytes"]) != (b["revision"], b["page_bytes"]):
        return unknown("coverage_or_unit_change")
    if before["sample_ns"] >= after["sample_ns"] or before["read_ns"] >= after["read_ns"]:
        return unknown("non_increasing_time")
    if any(a["cumulative_counts"][k] is not None and b["cumulative_counts"][k] < a["cumulative_counts"][k]
           for k in LIFETIME):
        return unknown("counter_reset_or_incoherent")
    left, right = [row["cumulative_counts"]["compressions"] for row in (a, b)]
    return {"eligible": True, "reason": "two_synthetic_observations",
            "free_count_delta_bytes": b["overlapping_views_bytes"]["free_count"] -
                                      a["overlapping_views_bytes"]["free_count"],
            "compression_event_delta": right - left if left is not None else None}


def example(page_bytes, rev=3):
    need(type(rev) is int and 0 <= rev < len(COUNTS), "example.revision")
    size(0, page_bytes)
    # Fabricated disjoint top-level buckets for this example only. Other counters can overlap them.
    mib = {"free_count": 1280, "active_count": 4096, "inactive_count": 2048, "wire_count": 2048,
           "speculative_count": 512, "purgeable_count": 384, "throttled_count": 128,
           "compressor_page_count": 512, "external_page_count": 2816, "internal_page_count": 3840,
           "total_uncompressed_pages_in_compressor": 1536}
    words = COUNTS[rev]
    info = {k: mib.get(k, 0) * MIB // page_bytes for k in coverage(words, words)["included"]}
    if rev >= 1:
        info["compressions"] = 5000000
        info["decompressions"] = 3200000
    return {"kind": "synthetic", "flavor": "HOST_VM_INFO64", "boot": "demo-01",
            "page_bytes": page_bytes, "requested_words": words, "returned_words": words,
            "origin": "fresh-instrumented", "sample_ns": 10_000_000_000,
            "read_ns": 10_000_001_000, "fields": info}


def demonstration(page_bytes):
    first = example(page_bytes)
    first_values = interpret(first)
    views = first_values["overlapping_views_bytes"]
    known = 9984 * MIB
    total = sum(views[k] for k in ("free_count", "active_count", "inactive_count",
                                   "wire_count", "compressor_page_count"))
    # In this constructed partition, speculative pages are in both free and external views.
    # This identity is deliberately not imposed on arbitrary observations.
    need(total == known and views["external_page_count"] + views["internal_page_count"] ==
         views["active_count"] + views["inactive_count"] + views["speculative_count"], "example.buckets")
    bad = total + views["speculative_count"]
    need(total < 10 * GIB < bad, "example.counterexample")
    cached = dict(first, read_ns=10_400_001_000, origin="cached-instrumented")
    no_origin = dict(cached, origin="unverified", sample_ns=None)
    later_fields = first["fields"].copy()
    shift = 256 * MIB // page_bytes
    later_fields["free_count"] -= shift
    later_fields["active_count"] += shift
    later_fields["internal_page_count"] += shift
    later_fields["compressions"] += 300
    latest = dict(first, read_ns=11_200_001_000, sample_ns=11_200_000_000, fields=later_fields)
    return {"kind": "synthetic", "page_bytes": page_bytes, "first": first_values,
            "known_disjoint_example_bytes": known,
            "invalid_sum_counting_speculative_twice_bytes": bad,
            "invalid_sum_would_cross_10_gib": True,
            "cache_age": interpret(cached)["freshness"],
            "cached_pair": differences(first, cached), "unknown_pair": differences(first, no_origin),
            "fresh_pair": differences(first, latest), "observed_stable_capacity_bytes": None}
