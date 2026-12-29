"""Cross-check managed physical XNU pages and an independent later free count.

This is a file consistency check, never a detector, a boot path, or an estimate
from installed RAM. Inputs are normalized physical byte intervals, not VM
addresses, SMBIOS envelopes or arbitrary system totals.
"""
if __package__:
    from . import jinghu_memory as m
    from . import mu_dynamic as mu
else:
    import jinghu_memory as m
    import mu_dynamic as mu


def fields(record, keys, code):
    m.need(type(record) is dict and set(record) == set(keys), code)


def number(value, code, *, positive=False):
    m.need(type(value) is int and (1 if positive else 0) <= value <= m.MAX, code)
    return value


def same(value, expected, code):
    # Canonical JSON digests distinguish True, 1 and 1.0 including nested data.
    m.need(mu.record_digest(value) == mu.record_digest(expected), code)


def common(document, identity, source, clock_min, code):
    same(document["identity"], identity, code+"_IDENTITY")
    m.need(document["source"] == source, code+"_SOURCE")
    m.need(number(document["monotonic_ns"], code+"_CLOCK") > clock_min, code+"_ORDER")
    page = number(document["page_bytes"], code+"_PAGE")
    m.need(page in m.PAGES and page == identity["page_size"], code+"_PAGE")
    return page


def reconcile(identity, candidates, handoff_digest, efi_time, xnu, xnu_digest, free):
    """Caller supplies the authenticated-by-comparison *file* links, not trust.

    A successful result is arithmetic checked against the submitted intervals.
    It is not independent evidence of firmware provenance or a hardware run.
    """
    fields(xnu, ("identity", "source", "monotonic_ns", "page_bytes", "handoff_sha256",
                 "managed_pages", "managed_bytes", "ranges", "complete"), "E_XNU_FIELDS")
    page = common(xnu, identity, "xnu-managed-physical-pages", efi_time, "E_XNU")
    m.need(xnu["handoff_sha256"] == handoff_digest and xnu["complete"] is True,
           "E_XNU_BINDING")
    m.need(set(candidates) == set(m.BANKS) and not candidates["Bank2"], "E_XNU_POLICY")
    p = mu.policy()
    m.need(identity["installed_bytes"] == 12*mu.G, "E_XNU_INSTALLED")
    for label, bank in zip(m.BANKS, p["banks"]):
        limits = m.align(m.intersect(p["ceiling"], [bank]), page)
        m.need(not m.subtract(candidates[label], limits), "E_XNU_POLICY")
    rows = xnu["ranges"]
    m.need(type(rows) is list and 0 < len(rows) <= 8192, "E_XNU_RANGES")
    by_bank = {bank: [] for bank in m.BANKS}
    previous = 0
    for item in rows:
        fields(item, ("bank", "start", "end"), "E_XNU_RANGE_FIELDS")
        bank = item["bank"]
        m.need(bank in ("Bank0", "Bank1"), "E_XNU_BANK")
        a, b = (number(item[key], "E_XNU_ADDRESS") for key in ("start", "end"))
        m.need(a < b and not ((a | b) % page), "E_XNU_PAGE_EDGE")
        m.need(previous <= a, "E_XNU_ORDER_OR_OVERLAP")
        by_bank[bank].append((a, b))
        previous = b
    for bank, spans in by_bank.items():
        m.need(not m.subtract(spans, candidates[bank]), "E_XNU_OUTSIDE_CANDIDATE")
    counts = {bank: m.total(ranges) for bank, ranges in by_bank.items()}
    managed = sum(counts.values())
    managed_pages = number(xnu["managed_pages"], "E_XNU_PAGES", positive=True)
    m.need(managed <= identity["installed_bytes"] and managed == managed_pages*page ==
           number(xnu["managed_bytes"], "E_XNU_BYTES"), "E_XNU_TOTAL")
    fields(free, ("identity", "source", "monotonic_ns", "page_bytes", "xnu_sha256",
                  "managed_pages", "free_pages", "free_bytes"), "E_FREE_FIELDS")
    common(free, identity, "xnu-free-pages", xnu["monotonic_ns"], "E_FREE")
    m.need(free["xnu_sha256"] == xnu_digest, "E_FREE_BINDING")
    m.need(number(free["managed_pages"], "E_FREE_BASE") == managed_pages, "E_FREE_BASE")
    nfree = number(free["free_pages"], "E_FREE_PAGES")
    m.need(nfree <= managed_pages and nfree*page == number(free["free_bytes"], "E_FREE_BYTES"),
           "E_FREE_TOTAL")
    return dict(managed_bytes=managed, managed_pages=managed_pages, managed_by_bank=counts,
                managed_deficit_bytes=m.deficit(managed), free_pages=nfree, free_bytes=nfree*page,
                nonfree_pages=managed_pages-nfree, free_deficit_bytes=m.deficit(nfree*page))
