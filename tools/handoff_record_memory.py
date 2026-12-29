"""d205 O80 physical geometry. This does not relabel a capture as synthetic."""
if __package__:
    from . import handoff_record_inputs as inp
    from . import ram_pressure as pools
else:
    import handoff_record_inputs as inp
    import ram_pressure as pools

mu, m, xa, need = inp.mu, inp.m, inp.xa, inp.need
fdt = mu.fdt


def membership(rows, banks, code):
    for a, b in rows:
        need(any(lo <= a < b <= hi for lo, hi in banks), code)


def metadata(ident, meta, p):
    keys = ("kind", "device", "board", "firmware", "capture_id", "boot_id")
    xa.fields(meta, (*keys, "schema_version", "build", "source", "page_size",
                    "installed_bytes", "compatible", "live", "dynamic", "expected_firmware",
                    "dynamic_revision", "bank_by_reg", "dtb", "efi", "live_complete"),
              "E_SNAPSHOT_FIELDS")
    for key in (*keys, "build", "page_size", "installed_bytes"):
        xa.same(meta[key], ident[key], "E_SNAPSHOT_IDENTITY")
    need(meta["expected_firmware"] == ident["firmware"] and
         meta["dynamic_revision"] == ident["mu_revision"] == mu.MU and
         meta["source"] == "mu-final-map", "E_SNAPSHOT_SOURCE")
    expected = "XiaoMi,Franklin1-o80-pad" if ident["kind"] == "capture" else "synthetic,jinghu-o80"
    need(meta["compatible"] == expected, "E_BOARD_ALLOWLIST")
    for alias in ("dtb", "efi"):
        record = meta[alias]
        extra = ("map_key", "descriptor_size", "descriptor_version", "byteorder") if alias == "efi" else ()
        xa.fields(record, (*keys, "start", "sha256", *extra), "E_BLOB_FIELDS")
        for key in keys:
            xa.same(record[key], ident[key], "E_BLOB_IDENTITY")
        xa.number(record["start"], "E_BLOB_ADDRESS", positive=True)
    need(meta["efi"]["byteorder"] == "little", "E_EFI_ORDER")
    xa.number(meta["efi"]["map_key"], "E_MAP_KEY")
    for key in ("descriptor_size", "descriptor_version"):
        xa.number(meta["efi"][key], "E_EFI_FORMAT", positive=True)
    need(meta["live_complete"] is True and type(meta["live"]) is list and
         0 < len(meta["live"]) <= 1024 and type(meta["dynamic"]) is dict and
         len(meta["dynamic"]) <= 1024, "E_LIVE_REQUIRED")
    owners, occupied = set(), []
    for live, rows in ((True, meta["live"]), (False, meta["dynamic"].values())):
        for row in rows:
            shared = ("source", "capture_id", "boot_id", "firmware")
            xa.fields(row, (*shared, "start", "size", *(("owner",) if live else ())), "E_OWNER_FIELDS")
            need(all(row[k] == meta[k] for k in shared), "E_OWNER_BINDING")
            xa.number(row["start"], "E_OWNER_START")
            xa.number(row["size"], "E_OWNER_SIZE", positive=True)
            if live:
                need(row["owner"] in ("kernel", "loader", "display", "firmware", "tee", "dma",
                                      "runtime", "acpi", "initrd"), "E_UNKNOWN_OWNER")
                owners.add(row["owner"])
                occupied.append(m.interval(row))
    need({"kernel", "loader", "display", "firmware"} <= owners, "E_LIVE_INCOMPLETE")
    membership(occupied, p["banks"], "E_LIVE_OUTSIDE")
    need(m.total(occupied) == sum(b-a for a, b in occupied), "E_LIVE_OVERLAP")


def geometry(p, dtb, meta, snapshot):
    nodes, _ = fdt.parse_dtb(dtb)
    root, parent = nodes["/"], nodes["/reserved-memory"]
    sensitive = {"serial-number", "system-id", "mac-address", "local-mac-address",
                 "bluetooth-address", "rng-seed", "kaslr-seed", "bootargs"}
    need(not any(v.strip(b"\0") for n in nodes.values() for k, v in n.props.items()
                 if k in sensitive), "E_DTB_REDACTION")
    need(root.widths() == parent.widths() == (2, 2) and parent.props["ranges"] == b"" and
         parent.props.get("status", b"okay\0") in (b"ok\0", b"okay\0"), "E_DTB_CELLS")
    need([n.path for n in nodes.values() if fdt.is_memory(n)] == ["/memory@0"] and
         nodes["/memory@0"].props.get("device_type") == b"memory\0", "E_DTB_MEMORY")
    banks = tuple(root.tuples(nodes["/memory@0"].props["reg"]))
    mu.inventory(banks)
    need(banks == p["banks"] and meta["bank_by_reg"] == {"/memory@0": list(m.BANKS)}
         and [(r["bank"], m.interval(r)) for r in snapshot["ram"]] == list(zip(m.BANKS, banks)),
         "E_BANK_BINDING")
    fixed, low, high = pools.inputs()
    required = {r["name"]: r for r in low+high}
    held, placed, other, fixed_nodes = [], {}, [], []
    for node in nodes.values():
        if node.parent is not parent:
            continue
        props = node.props
        status = props.get("status", b"okay\0")
        need(status in (b"disabled\0", b"ok\0", b"okay\0") and not node.has_children,
             "E_RESERVED_STATUS")
        if status == b"disabled\0":
            need(node.name not in required, "E_POOL_DISABLED")
            continue
        if "reg" in props:
            ranges = list(parent.tuples(props["reg"]))
            need(0 < len(ranges) <= 8 and not {"size", "alloc-ranges", "alignment"} & props.keys(),
                 "E_RESERVED_REG")
            membership(ranges, banks, "E_RESERVED_BANK")
            held.extend(ranges)
        else:
            # to_snapshot already verifies ownership, size, alignment and uniqueness.
            need(node.path in meta["dynamic"], "E_UNLOCATED_POOL")
            ranges = [m.interval(meta["dynamic"][node.path])]
        if node.name not in required:
            if "reg" in props:
                fixed_nodes.extend(ranges)
            other.extend(ranges)
            continue
        need(node.name not in placed and len(ranges) == 1, "E_POOL_COUNT")
        req = required[node.name]
        a, b = ranges[0]
        lo, hi = req["allocation_window"]
        need(lo <= a < b <= hi and b-a == req["size"] and
             (a % (req["alignment"] or 1)) == 0 and
             ("no-map" in props) == req["no_map"] and ("reusable" in props) == req["reusable"],
             "E_POOL_POLICY")
        if "reg" not in props:
            need(list(parent.tuples(props["alloc-ranges"])) == [(lo, hi)] and
                 (fdt.be(props["alignment"], 2) if "alignment" in props else None)
                 == req["alignment"], "E_POOL_LIMITS")
        placed[node.name] = (a, b)
    need(set(placed) == set(required), "E_MISSING_POOL")
    need(not m.subtract(fixed, fixed_nodes), "E_MISSING_FIXED")
    need(not m.intersect(placed.values(), other) and
         m.total(placed.values()) == sum(b-a for a, b in placed.values()), "E_POOL_CONFLICT")
    need(not m.intersect(placed.values(), [m.interval(r) for r in meta["live"]]),
         "E_POOL_LIVE_CONFLICT")
    # The reviewed parser retains at most 32 enabled reg starts at/above main.
    starts = [a for a, _ in held if a >= p["main"]]
    need(len(starts) <= 32 and not any(a < p["main"] < b for a, b in held),
         "E_RESERVED_MAIN")
    cap = min([banks[1][1]-mu.GUARD, *starts]) & ~4095
    need(cap > p["main"]+256*mu.M, "E_NO_MAIN")
    return (cap, m.total(banks), banks[1][1]-banks[1][0]), len(placed)


def candidates(ident, blobs, observed):
    p = mu.policy()
    meta = inp.records.parse_json(blobs["snapshot.json"])
    metadata(ident, meta, p)
    dtb, efi = blobs["live.dtb"], blobs["efi.bin"]
    snapshot = fdt.to_snapshot(dtb, efi, meta)
    values, count = geometry(p, dtb, meta, snapshot)
    wire = blobs["odynram1.bin"]
    need(len(wire) == mu.HANDOFF.size and
         mu.HANDOFF.unpack(wire) == (b"ODYNRAM1", *values) and observed == values,
         "E_HANDOFF_DISAGREEMENT")
    banks, cap = p["banks"], values[0]
    rows = list(fdt.efi_ranges(efi, meta["efi"]))
    loaded = []
    for key, blob, permitted in (("dtb", dtb, (4,)), ("efi", efi, (2, 4))):
        start = meta[key]["start"]
        end = start+len(blob)
        need((key != "dtb" or not start % 4096) and
             any(lo <= start < end <= hi and typ in permitted and not attr & (1 << 63)
                 for lo, hi, typ, attr, _ in rows), "E_LIVE_COPY")
        loaded.append((start, end))
    membership(loaded, banks, "E_COPY_OUTSIDE")
    need(not m.intersect(loaded, [m.interval(r) for r in meta["live"]]), "E_COPY_OWNER")
    for lo, hi, typ, _, why in rows:
        if m.intersect([(lo, hi)], banks):
            need(typ < len(fdt.EFI_NAMES) and "unknown" not in why, "E_UNKNOWN_EFI")
    allowed = [m.interval(r) for r in snapshot["windows"]]
    membership(allowed, banks, "E_WINDOW_OUTSIDE")
    need(not m.intersect(allowed, [(cap, banks[1][1]), banks[2]]), "E_EFI_DISAGREEMENT")
    for row in snapshot["exclude"]:
        if "unknown" in row["reason"] and m.intersect([m.interval(row)], banks):
            raise ValueError("E_UNRESOLVED_OWNER")
    # Do not pass a d205 capture to the legacy 4dcc-only audit or rewrite its kind.
    raw = m.intersect(allowed, banks)
    exclusions = [m.interval(r) for r in snapshot["exclude"]]
    room = m.subtract(m.intersect(raw, p["ceiling"]), [*exclusions, (cap, banks[1][1]), banks[2]])
    by_page = {}
    for page in m.PAGES:
        per = {k: m.align(m.intersect(room, [bank]), page) for k, bank in zip(m.BANKS, banks)}
        need(not per["Bank2"] and not m.intersect(per["Bank0"]+per["Bank1"], exclusions),
             "E_EXCLUSION_LEAK")
        by_page[page] = per
    chosen = by_page[ident["page_size"]]
    totals = {k: m.total(rows) for k, rows in chosen.items()}
    n = sum(totals.values())
    need(n > 0 and chosen["Bank1"] and n <= m.total(p["ceiling"]), "E_NO_CANDIDATE")
    accounting = dict(declared_bytes=values[1], raw_bank1_bytes=values[2],
                      efi_conventional_intersection_bytes=m.total(raw), located_pool_count=count,
                      bank_bytes=totals, candidate_bytes=n, deficit_bytes=m.deficit(n),
                      page_totals={str(pg): sum(m.total(spans) for spans in val.values())
                                   for pg, val in by_page.items()})
    return chosen, accounting
