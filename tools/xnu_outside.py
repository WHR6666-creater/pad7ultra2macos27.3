"""Reconcile the ARM physical aperture with actual page counts, never with a probe."""

if __package__:
    from . import boot_view as bv
else:
    import boot_view as bv
w, m, need = bv.w, bv.m, bv.check
U32 = (1 << 32) - 1
FIELDS = (
    "source",
    "enabled",
    "dram_base",
    "dram_bytes",
    "kept",
    "adopted_pages",
    "refused_pages",
    "reported_increment_bytes",
    "report_limit_mib",
)


def ranges(items, nmax, page, reason):
    need(type(items) is list and len(items) <= nmax, reason)
    end = 0
    for item in items:
        need(type(item) is tuple and len(item) == 2, reason)
        a, b = item
        need(end <= bv.uint(a, reason) < bv.uint(b, reason) and a % page == b % page == 0, reason)
        end = b


def parse(doc):
    need(
        type(doc) is dict
        and set(doc) == set(FIELDS)
        and doc["source"] == "xnu-outside-accounting"
        and type(doc["enabled"]) is bool,
        "E_LOW_SOURCE",
    )
    base = bv.uint(doc["dram_base"], "E_DRAM")
    size = bv.uint(doc["dram_bytes"], "E_DRAM")
    need(size and base + size <= m.MAX, "E_DRAM")
    need(type(doc["kept"]) is list and len(doc["kept"]) <= 64, "E_LOW_KEPT")
    kept = []
    for v in doc["kept"]:
        need(type(v) is dict and set(v) == {"start", "size"}, "E_LOW_KEPT")
        a = bv.uint(v["start"], "E_LOW_KEPT")
        length = bv.uint(v["size"], "E_LOW_KEPT")
        kept.append((a, a + length))
    ranges(kept, 64, 1, "E_LOW_KEPT")
    for key in ("adopted_pages", "refused_pages"):
        need(bv.uint(doc[key], "E_LOW_COUNT") <= U32, "E_LOW_COUNT")
    bv.uint(doc["reported_increment_bytes"], "E_LOW_REPORT")
    limit = doc["report_limit_mib"]
    need(limit is None or bv.uint(limit, "E_LOW_LIMIT") <= U32, "E_LOW_LIMIT")
    return (base, base + size), kept


def model(page, pa, dram, enabled, wire, kept):
    """Compute whole-page below-base eligibility. Fail on table truncation, no DMA grant."""
    need(
        type(enabled) is bool
        and type(page) is int
        and page in m.PAGES
        and 0 < bv.uint(pa, "E_LOW_BASE")
        and pa % page == 0,
        "E_LOW_BASE",
    )
    lo, hi = dram
    need(bv.uint(lo, "E_DRAM") < bv.uint(hi, "E_DRAM") and lo <= pa <= hi, "E_DRAM")
    ranges(wire, 64, page, "E_LOW_WIRE")
    ranges(kept, 64, 1, "E_LOW_KEPT")
    inside = [(a, b) for a, b in wire if lo <= a < b <= pa and b <= hi]
    # Preserve each distinct source run for the 64-slot limit, even if adjacent.
    total = []
    if enabled:
        for entry in inside:
            total.extend(m.align(m.subtract([entry], kept), page))
    need(len(total) <= 64, "E_LOW_CAPACITY")
    audit = w.outside(inside if enabled else [], pa, dram, page, kept=kept)
    need(
        not audit["rejected"]
        and m.total(total) == audit["eligible"]
        and m.merge(total) == [m.interval(x) for x in audit["ranges"]],
        "E_LOW_CROSSCHECK",
    )
    raw = m.total(wire)
    in_bounds = m.total(inside)
    return (
        dict(
            raw_bytes=raw,
            ignored_bytes=raw - in_bounds,
            held_or_disabled_bytes=in_bounds - m.total(total),
            eligible_bytes=m.total(total),
            aperture_bytes=audit["span"],
        ),
        total,
    )


def account(page, pa, wire, managed, doc):
    dram, kept = parse(doc)
    result, runs = model(page, pa, dram, doc["enabled"], wire, kept)
    ranges(managed, 8192, page, "E_LOW_MANAGED")
    need(not m.subtract(managed, runs), "E_LOW_OUTSIDE")
    n = m.total(managed)
    refused = doc["refused_pages"] * page
    need(
        n == doc["adopted_pages"] * page and n + refused == result["eligible_bytes"], "E_LOW_COUNT"
    )
    cap = doc["report_limit_mib"]
    shown = n if cap is None else min(n, cap * w.M)
    need(shown == doc["reported_increment_bytes"], "E_LOW_REPORT")
    return (
        dict(**result, adopted_bytes=n, refused_bytes=refused, reported_increment_bytes=shown),
        runs,
    )
