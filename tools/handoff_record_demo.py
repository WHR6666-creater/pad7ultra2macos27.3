"""Generate a small, non-bootable synthetic record set entirely in RAM."""
if __package__:
    from . import handoff_record_inputs as inp
    from . import ram_pressure as pools
else:
    import handoff_record_inputs as inp
    import ram_pressure as pools

mu, m = inp.mu, inp.m
records = inp.records


def serialize(doc):
    return records.encode(doc).encode("utf8")


def bundle(*, page=16384, early=False, handoff_only=False):
    m.need(type(early) is bool and type(handoff_only) is bool and
           type(page) is int and page in m.PAGES, "E_DEMO")
    p = mu.policy()
    fixed, low, high = pools.inputs()
    locations = pools.place(p, low, high, "middle")
    dtb, _, meta = pools.make(p, fixed, low+high, locations, early)
    # The old synthetic generator always labels this FDT. Keep this marker.
    values = mu.geometry(p, dtb)["values"]
    stamp = f"demo-{page}-{early}-{handoff_only}".encode()
    ident = dict(**inp.TARGET, kind="synthetic", firmware=mu.FIRMWARE, page_size=page,
                 boot_id=records.digest(b"boot-"+stamp)[:32], capture_id=records.digest(stamp)[:32],
                 mu_image_sha256=records.digest(b"synthetic-placeholder-no-firmware"))
    data = inp.records.parse_json(records.read_bytes(mu.ROOT/"reports/memory/source-delta.json"))
    areas = {r["name"]: r for r in data["descriptor_table"]}
    keys = ("kind", "device", "board", "firmware", "capture_id", "boot_id")
    common = {k: ident[k] for k in keys}
    meta.update(**common, source="mu-final-map", page_size=page, live_complete=True)
    owners = {k: meta[k] for k in ("capture_id", "boot_id", "source", "firmware")}
    for row in meta["dynamic"].values():
        row.update(owners)
    meta["live"] = [dict(**owners, owner=owner, start=start, size=size) for owner, start, size in (
        ("loader", p["main"], 16*mu.M),
        ("kernel", p["main"]+16*mu.M, 48*mu.M),
        ("display", areas["Display Reserved"]["start"], 32*mu.M),
        ("firmware", areas["UEFI FD"]["start"], mu.M))]
    meta["dtb"].update(common)
    meta["efi"].update(**common, map_key=31)
    # Detached EFI records. Broad synthetic permission also spans live areas;
    # the independent live and pool exclusions must remove them.
    descriptors = [(meta["dtb"]["start"], 4, 16), (meta["efi"]["start"], 2, 16)]
    for a, b in m.intersect(p["ceiling"], [(0, values[0])]):
        descriptors.append((a, 7, (b-a)//4096))
    efi = b"".join(mu.descriptor(t, a, n) for a, t, n in sorted(descriptors))
    meta["efi"]["sha256"] = records.digest(efi)
    raw = {"live.dtb": dtb, "efi.bin": efi, "snapshot.json": serialize(meta),
           "odynram1.bin": mu.HANDOFF.pack(b"ODYNRAM1", *values)}
    trace = dict(identity=ident, source="mu-execution-log",
                 snapshot_sha256=records.digest(raw["snapshot.json"]),
                 wire_sha256=records.digest(raw["odynram1.bin"]),
                 prepi=dict(monotonic_ns=1000, mu_image_sha256=ident["mu_image_sha256"],
                            dtb_sha256=records.digest(dtb), mode="fresh-fdt", cache_hit=False,
                            default_used=False, parse_ok=True, bank1_end=values[0],
                            total_bytes=values[1], bank1_raw=values[2]),
                 dxe=dict(monotonic_ns=2000, dtb_sha256=records.digest(dtb),
                          copy_start=meta["dtb"]["start"], installed=True),
                 final_efi=dict(monotonic_ns=3000, efi_sha256=records.digest(efi), map_key=31,
                                exit_boot_services="not-recorded" if handoff_only else "success"))
    raw["trace.json"] = serialize(trace)
    hashes = {name: records.digest(blob) for name, blob in raw.items()}
    if not handoff_only:
        # A known strict subset, chosen independently of the accountancy code.
        low_start = p["ceiling"][1][0]
        hi_start = p["main"]+128*mu.M
        spans = [dict(bank="Bank0", start=low_start, end=low_start+64*mu.M),
                 dict(bank="Bank1", start=hi_start, end=hi_start+mu.G)]
        size = mu.G+64*mu.M
        xnu = dict(identity=ident, source="xnu-managed-physical-pages", monotonic_ns=4000,
                   page_bytes=page, handoff_sha256=inp.chain(ident, hashes), complete=True,
                   managed_pages=size//page, managed_bytes=size, ranges=spans)
        raw["xnu.json"] = serialize(xnu)
        hashes["xnu.json"] = records.digest(raw["xnu.json"])
        free = dict(identity=ident, source="xnu-free-pages", monotonic_ns=5000, page_bytes=page,
                    xnu_sha256=hashes["xnu.json"], managed_pages=size//page,
                    free_pages=128*mu.M//page, free_bytes=128*mu.M)
        raw["free.json"] = serialize(free)
        hashes["free.json"] = records.digest(raw["free.json"])
    record = serialize(dict(schema=inp.VERSION, identity=ident, files=hashes))
    return record, raw, records.digest(record)
