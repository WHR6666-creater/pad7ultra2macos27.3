"""Artificial detached metadata only. No UPIU request, PRDT, CDB or media data."""
import struct

if __package__:
    from . import ufs_handoff as uf
    from . import handoff_record_demo as demo
else:
    import ufs_handoff as uf
    import handoff_record_demo as demo

rec, mu, m = uf.rec, uf.mu, uf.m


def sample(ctx, *, mode="legacy", bank="Bank1", translation="translated", chunks=(16, 16, 5)):
    pg = ctx["identity"]["page_size"]
    length = 3*pg+65536
    region = next((a, b) for a, b in m.subtract(ctx["slots"][bank], ctx["denied"]) if b-a > length)
    start = region[0]+pg
    bus = start+pg if translation == "direct" else 256*mu.M
    width = 32 if bank == "Bank0" or translation != "direct" else 64
    pages = [dict(physical=start+(i+1)*pg, bus=bus+i*pg) for i in range(1+65536//pg)]
    ids = dict(epoch=93, media=42, lun=1)
    queue = dict(**ids, mode=mode, queues=16 if mode == "mcq" else 1,
                 depth=64 if mode == "mcq" else 32, qid=3 if mode == "mcq" else 0,
                 sq_first=63 if mode == "mcq" else 2, cq_first=62 if mode == "mcq" else 2,
                 serial=True, idle_before=True, idle_after=True)
    cap = struct.pack(">QI20x", 65535, 4096)
    selected = dict(**ids, source="explicit-normal-readonly-slice", slice_first=128, slice_end=4096,
                    first_read=135, requested_blocks=sum(chunks), capacity_sha256=rec.digest(cap),
                    protected_lba=[dict(begin=0, end=64), dict(begin=4096, end=65536)])
    dma = dict(**ids, bank=bank, page=pg, address_bits=width, translation=translation,
               source="observed-page-map", lease_start=start, lease_end=start+length,
               lease_ns=3010, release_ns=3990, exclusive=True, pages=pages)
    rows = []
    delta = 0
    for i, blocks in enumerate((0, *chunks)):
        # Compact status fields from *completed* operations only.
        fields = (128, 128, 1, 256)
        completion = (struct.pack("<Q4HI", bus | queue["qid"], *fields, 0)
                      if mode == "mcq" else struct.pack("<IQ4H", 0, bus, *fields))
        progress = i if mode == "mcq" else 0
        now = 3020+8*i
        tag = i+1
        response = bytes((0x21, 0, ids["lun"], tag))+bytes(28)
        guard = rec.digest(f"synthetic-guard-pair-{i}".encode())
        recorded = blocks*4096 if i else 32
        rows.append(dict(**ids, prepared_ns=now, submitted_ns=now+1, completed_ns=now+2,
                         checked_ns=now+3, lba=selected["first_read"]+delta if i else 0,
                         data_bus=bus+pg, request_token=1000+i, completion_token=1000+i,
                         index=i+1, tag=tag, qid=queue["qid"],
                         sq_slot=(queue["sq_first"]+progress) % queue["depth"],
                         cq_slot=(queue["cq_first"]+progress) % queue["depth"],
                         operation="read-10" if i else "read-capacity-16",
                         direction="from-device", blocks=blocks, requested_bytes=recorded,
                         received_bytes=recorded, finished=True, cache_synchronized=True,
                         guard_before_sha256=guard, guard_after_sha256=guard,
                         completion_hex=completion.hex(), response_hex=response.hex()))
        delta += blocks
    return dict(schema=uf.SCHEMA, identity=ctx["identity"], source="detached-ufs-log",
                record_sha256=ctx["manifest_sha256"], handoff_sha256=ctx["handoff_sha256"],
                capacity16_hex=cap.hex(), queue=queue, slice=selected, dma=dma, events=rows)


def bundle(*, page=16384, early=False, handoff_only=False, **kwargs):
    packet = demo.bundle(page=page, early=early, handoff_only=handoff_only)
    ctx = uf.context(*packet, kind="synthetic", handoff_only=handoff_only)
    data = demo.serialize(sample(ctx, **kwargs))
    return (*packet, data, rec.digest(data))


def report():
    checks = {}
    for pg in m.PAGES:
        for partial in (True, False):
            for bank in ("Bank0", "Bank1"):
                for mode in ("legacy", "mcq"):
                    for strategy in ("direct", "translated"):
                        record = bundle(page=pg, handoff_only=partial, bank=bank, mode=mode,
                                        translation=strategy, early=mode=="mcq")
                        result = uf.evaluate(*record, kind="synthetic", handoff_only=partial)
                        uf.need(result["status"] == "synthetic-only", "E_UFS_EXAMPLE")
                        key = "-".join((str(pg), "handoff" if partial else "full", bank, mode, strategy))
                        checks[key] = result["counts"]
    return dict(**uf.SAFE, status="synthetic-only", kind="synthetic", checks=checks,
                example_count=len(checks), detached_only=True)
