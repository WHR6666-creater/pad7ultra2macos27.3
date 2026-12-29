"""Generate detached, intentionally incomplete test records only in host memory."""

import struct

if __package__:
    from . import boot_session as bs, handoff_record_demo as d
else:
    import boot_session as bs, handoff_record_demo as d
mu, r, m, w, bv, inp = bs.mu, bs.r, bs.m, bs.w, bs.bv, bs.inp
M, G = w.M, w.G
pack = struct.pack
text = d.serialize


def variants():
    for page in m.PAGES:
        for early, auto in ((True, False), (True, True), (False, False)):
            yield f"{page}-" + ("early" if early else "late") + (
                "-auto" if auto else "-config"
            ), dict(page=page, early=early, auto=auto)

        yield f"{page}-partial", dict(page=page, partial=True)


def prop(key, payload):
    return pack("<32sI", key, len(payload)) + payload + bytes((-len(payload)) % 4)


def pairs(items, slots=16):
    assert len(items) <= slots
    return b"".join(pack("<QQ", a, b - a) for a, b in items) + bytes((slots - len(items)) * 16)


def projection(config, floor, ex, ext, *, dram_base=0, dram_bytes=12 * G):
    root = pack("<II", 1, 1) + prop(b"name", b"device-tree\0")
    child = pack("<II", 7, 0) + prop(b"name", b"chosen\0")
    return (
        root
        + child
        + b"".join(
            prop(k, v)
            for k, v in zip(
                bv.FIELDS,
                (
                    pack("<Q", config),
                    pack("<Q", floor),
                    ex,
                    ext,
                    pack("<Q", dram_base),
                    pack("<Q", dram_bytes),
                ),
            )
        )
    )


def bind(record, blobs, side, files):
    anchor = r.digest(record)
    side.update(record_sha256=anchor, files={k: r.digest(v) for k, v in files.items()})
    raw = text(side)
    return record, blobs, anchor, raw, files, r.digest(raw)


def bundle(page=16384, early=False, auto=False, partial=False):
    p = mu.policy()
    raw, blobs, anchor = d.bundle(page=page, early=early)
    ident, _ = inp.manifest(raw, blobs, anchor, "synthetic", False)
    slots, _ = bs.hr.memory.candidates(ident, blobs, mu.HANDOFF.unpack(blobs["odynram1.bin"])[1:])
    xnu, free, trace, meta = (
        r.parse_json(blobs[k + ".json"]) for k in ("xnu", "free", "trace", "snapshot")
    )
    # Use a distinct pair of round IDs for every scenario and restamp all linked stages.
    stamp = f"session-{page}-{early}-{auto}-{partial}".encode()
    ids = dict(boot_id=r.digest(b"boot-" + stamp)[:32], capture_id=r.digest(b"cap-" + stamp)[:32])
    ident.update(ids)
    for row in [meta, meta["dtb"], meta["efi"], *meta["live"], *meta["dynamic"].values()]:
        row.update(ids)
    for row in (xnu, free, trace):
        row["identity"] = ident
    start = slots["Bank1"][0][0]
    cuts = [(start + 2 * G + 4096, start + 2 * G + 8192)] if partial else []
    main = m.subtract(slots["Bank1"], cuts)
    first_end = main[0][1]
    display = next(v for v in meta["live"] if v["owner"] == "display")
    kernel = next(v for v in meta["live"] if v["owner"] == "kernel")
    # Synthetic pre-allocation map contains no anonymous grants over pools.
    areas = [(a, b, t) for a, b, t, _, _ in bs.efi(blobs["efi.bin"], meta["efi"]) if t != 7]
    areas += [(display["start"], display["start"] + display["size"], 0)]
    areas.extend((a, b, 7) for a, b in slots["Bank0"] + main)
    areas.extend((a, b, 0) for a, b in cuts)

    def efi(entries):
        return b"".join(mu.descriptor(typ, a, (b - a) // 4096) for a, b, typ in sorted(entries))

    before = efi(areas)
    config = 2 * G if early else 6 * G
    size = w.auto_size([(a, b) for a, b, t in areas if t in (1, 2, 7)], config) if auto else config
    used = 48 * M
    head = w.round_up(used + max(size // 64, w.BLOCK), bv.GRANULE)
    kernel.update(start=start, size=head)
    areas.remove((start, first_end, 7))
    areas.extend(((start, start + head, 1), (start + head, first_end, 7)))
    blobs["efi.bin"] = efi(areas)
    meta["efi"]["sha256"] = trace["final_efi"]["efi_sha256"] = r.digest(blobs["efi.bin"])
    blobs["snapshot.json"] = text(meta)
    trace["snapshot_sha256"] = r.digest(blobs["snapshot.json"])
    blobs["trace.json"] = text(trace)
    hi = start + 256 * M
    xnu["ranges"][1].update(start=hi, end=hi + G)
    hashes = {k: r.digest(blobs[k]) for k in inp.BASE}
    xnu["handoff_sha256"] = inp.chain(ident, hashes)
    blobs["xnu.json"] = text(xnu)
    free["xnu_sha256"] = hashes["xnu.json"] = r.digest(blobs["xnu.json"])
    blobs["free.json"] = text(free)
    hashes["free.json"] = r.digest(blobs["free.json"])
    record = text(dict(schema=inp.VERSION, identity=ident, files=hashes))
    holes = m.subtract([(start, start + size)], main)
    outbound = m.subtract(slots["Bank0"] + main, [(start, start + size)])
    external = [
        (w.round_up(a, 65536), b // 65536 * 65536)
        for a, b in outbound
        if b // 65536 * 65536 - w.round_up(a, 65536) >= M
    ]
    view = projection(config, p["main"], pairs(holes), pairs(external))
    # Fields are deliberately fictitious. No image, command line or real ADT is generated.
    va = 0xFFFFFE0000000000
    mode = dict(
        base=display["start"],
        size=display["size"],
        width=3200,
        height=2136,
        pixels_per_line=3264,
        format=1,
        rotation=0,
    )
    layout = dict(
        kernel_va=va,
        kernel_end_va=va + 20 * M - 8,
        kernel_pa=start,
        top_pa=start + used,
        tree_length=32768,
        excluded_slots=16,
        outside_slots=16,
        gop=mode,
    )
    a = bytearray(bv.ARG_LEN)
    struct.pack_into("<HHI4Q", a, 0, 2, 2, 0, va, start, size, start + used)
    struct.pack_into("<6Q", a, 40, mode["base"], 1, mode["pixels_per_line"] * 4, 3200, 2136, 32)
    struct.pack_into("<QI", a, 96, va + 20 * M + bv.GRANULE, layout["tree_length"])
    struct.pack_into("<Q", a, 1144, size - m.total(holes))
    probe = b"".join(reversed([before[i : i + 48] for i in range(0, len(before), 48)]))
    files = dict(zip(bs.NAMES, (bytes(a), view, before, probe)))
    # Fabricated accounting counterexamples: lower memory offered but only
    # a 64 MiB slice managed. One case also caps the displayed increment.
    limit = 32 if auto else None
    low = dict(
        source="xnu-outside-accounting",
        enabled=True,
        dram_base=0,
        dram_bytes=12 * G,
        kept=[],
        adopted_pages=64 * M // page,
        refused_pages=(m.total(m.intersect(external, [(0, start)])) - 64 * M) // page,
        reported_increment_bytes=(limit if auto else 64) * M,
        report_limit_mib=limit,
    )
    side = dict(
        schema=bs.SCHEMA,
        identity=ident,
        stage="accepted-efi-map",
        xnu_outside=low,
        selection="automatic" if auto else "config",
        layout=layout,
    )
    return bind(record, blobs, side, files)
