"""Separate, offline O80 EFI table route. Synthetic buffers only. No HOB or device publishing."""

import struct, uuid
from copy import deepcopy

if __package__:
    from . import hob_review as h
else:
    import hob_review as h
m, need, ROOT = h.m, h.need, h.ROOT
OUT = ROOT / "reports/table-route"
GUID = uuid.UUID("b1b621d5-f19c-41a5-830b-d9152c69aae0").bytes_le
DESC = struct.Struct("<I4xQQQQ")
PAIR = struct.Struct("<16sQ")
TIMES = ("table_ns", "lookup_ns", "final_ns")
STAGE = (
    "epoch",
    "time_ns",
    "tables",
    "descriptors",
    "table_count",
    "table_bytes",
    "map_bytes",
    "stride",
    "version",
    "stage",
)
SAFE = dict(
    **h.SAFE, selected_for_boot=False, firmware_changed=False, physical_memory_accessed=False
)


def validate(case, maps):
    result = h._review_buffers(case, requires_entry=False)
    e = case["evidence"]
    lo, hi = e["copy_start"], e["copy_start"] + e["copy_size"]
    need(type(maps) is list and len(maps) == 3, "E_STAGES")
    for i, source in enumerate(maps):
        h.xa.fields(source, STAGE, "E_STAGE_FIELDS")
        for k in STAGE:
            if k not in ("tables", "descriptors"):
                h.xa.number(source[k], "E_FIELD")
        need(
            (source["stage"], source["epoch"], source["time_ns"])
            == (i + 1, e["epoch"], e[TIMES[i]]),
            "E_STAGE_ORDER",
        )
        data = source["tables"]
        count = source["table_count"]
        need(
            type(data) is bytes
            and 0 < count <= 1024
            and len(data) == source["table_bytes"] == count * PAIR.size,
            "E_SIZE",
        )
        entries = list(PAIR.iter_unpack(data))
        need(
            [a for guid, a in entries if guid == GUID] == [lo]
            and all(not (lo <= a < hi) for guid, a in entries if guid != GUID),
            "E_BINDING",
        )
        buf = source["descriptors"]
        step = source["stride"]
        need(
            type(buf) is bytes
            and source["version"] == 1
            and len(buf) == source["map_bytes"]
            and 0 < len(buf) <= 8 * 1024 * 1024
            and 40 <= step <= 4096
            and not step % 8
            and not len(buf) % step
            and len(buf) // step <= 8192,
            "E_MAP",
        )
        allowed = []
        prev = 0
        for offset in range(0, len(buf), step):
            typ, a, va, pages, attr = DESC.unpack_from(buf, offset)
            end = a + pages * 4096
            need(prev <= a < end <= h.MAX and not a % 4096 and va == 0, "E_EXTENT")
            prev = end
            if typ == 9 and attr == 8:
                allowed.append((a, end))
        need(not m.subtract([(lo, hi)], allowed), "E_DTB_LIFETIME")
    return result


def desc(typ, a, n, *, attr=8, va=0, step=48):
    return DESC.pack(typ, a, va, n, attr) + bytes(step - DESC.size)


def example(length=513, width=2, *, step=48, pages=1, typ=9):
    """Model three time samples and an explicitly observed empty EntryArg inventory."""
    case = h.minimal(length, width)
    e = case["evidence"]
    e.update(entry_count=0, entry_value_bytes=0, entry_x0=0)
    if pages > 1:
        enc = h.mu.u64 if width == 2 else h.mu.u32
        tree = h.mu.build_dtb(
            {
                "/": {
                    "#address-cells": h.mu.u32(width),
                    "jinghu,synthetic": b"",
                    "test-only": bytes((pages - 1) * 4096),
                },
                "/chosen": {h.START: enc(e["observed_start"]), h.END: enc(e["observed_end"])},
            },
            [],
        )
        for role in ("origin", "copy", "live"):
            case[role] = memoryview(tree).tobytes()
        e.update(copy_size=pages * 4096, origin_size=pages * 4096)
    lo = e["copy_start"]
    maps = []
    for i, time in enumerate(TIMES):
        chunk = desc(typ, lo, pages, step=step)
        if pages > 1 and i == 1:
            chunk = desc(typ, lo, 1, step=step) + desc(typ, lo + 4096, pages - 1, step=step)
        raw = desc(0, 0, 2, step=step) + chunk + desc(7, lo + (pages + 1) * 4096, 4, step=step)
        table = [PAIR.pack(bytes([j]) * 16, 0x100000 + j * 4096) for j in (1, 2)]
        table.insert(i, PAIR.pack(GUID, lo))
        maps.append(
            dict(
                epoch=e["epoch"],
                time_ns=e[time],
                tables=b"".join(table),
                descriptors=raw,
                table_count=3,
                table_bytes=72,
                map_bytes=len(raw),
                stride=step,
                version=1,
                stage=i + 1,
            )
        )
    return case, maps


def replace_table(row, data):
    row.update(tables=data, table_count=len(data) // 24, table_bytes=len(data))


def replace_map(row, data):
    row.update(descriptors=data, map_bytes=len(data))


def positives():
    for step in (40, 48, 64, 128, 4096):
        for width in (1, 2):
            for n in (1, 511, 512, 513, 16384, 16403):
                for pages in (1, 2, 5):
                    yield example(n, width, step=step, pages=pages)


def negatives():
    for k, x in [
        ("entry_count", 1),
        ("entry_x0", 4096),
        ("entry_value_bytes", 8),
        ("hob_epoch", 0),
        ("fresh_origin", 0),
        ("table_count", 2),
        ("lookup_ns", 200),
        ("table_ns", 252),
        ("copy_size", 17),
        ("live_copy", 8),
        ("mailbox_excluded", 0),
        ("owner_size", 513),
        ("padding_confirmed", 0),
        ("observed_end", 0),
    ]:
        case, maps = example()
        case["evidence"][k] = x
        yield case, maps
    for kind in ("copy", "origin", "live"):
        case, maps = example()
        case[kind] = case[kind][:-1] + bytes([case[kind][-1] ^ 1])
        yield case, maps
    for i in range(3):
        case, maps = example(pages=3)
        lo = case["evidence"]["copy_start"]
        source = maps[i]
        for k, v in (
            ("stage", 4),
            ("epoch", 0),
            ("time_ns", 0),
            ("table_bytes", 71),
            ("table_count", 0),
            ("table_count", 1025),
            ("map_bytes", 1),
            ("stride", 0),
            ("stride", 41),
            ("stride", 4104),
            ("version", 2),
            ("version", 0),
        ):
            altered = deepcopy(maps)
            altered[i][k] = v
            yield case, altered
        for b in range(24 * 8):
            altered = deepcopy(maps)
            raw = bytearray(source["tables"])
            raw[24 * i + b // 8] ^= 1 << (b % 8)
            altered[i]["tables"] = bytes(raw)
            yield case, altered
        for raw in (
            PAIR.pack(bytes(16), lo),
            PAIR.pack(GUID, lo) * 2,
            PAIR.pack(GUID, lo) + PAIR.pack(bytes(16), lo + 8),
        ):
            altered = deepcopy(maps)
            replace_table(altered[i], raw)
            yield case, altered
        fields = [desc(k, lo, 3) for k in range(17) if k != 9]
        fields.extend(desc(9, lo, 3, attr=v) for v in (0, 1, 2, 4, 9, 0x8000000000000008, 0x10008))
        fields.extend(
            [
                desc(9, lo, 0),
                desc(9, lo, 2),
                desc(9, lo + 1, 3),
                desc(9, lo, 3, va=4096),
                desc(9, lo, 1) + desc(9, lo + 8192, 1),
                desc(9, lo, 2) + desc(9, lo + 4096, 2),
                desc(9, lo, 3) * 2,
                desc(9, lo, 3) + desc(9, h.MAX - 4095, 1),
                desc(9, lo, 3) + desc(9, 0, 1),
                desc(9, lo, h.MAX),
            ]
        )
        for raw in fields:
            altered = deepcopy(maps)
            replace_map(altered[i], raw)
            yield case, altered
    case, maps = example()
    for other in ([], maps[:2], maps[::-1], maps + [maps[-1]]):
        yield case, other


def summary():
    ok = bad = 0
    for sample, views in positives():
        validate(sample, views)
        ok += 1
    for sample, views in negatives():
        try:
            validate(sample, views)
        except ValueError:
            bad += 1
        else:
            raise ValueError("E_FALSE_POSITIVE")
    # A source-shaped negative is never promoted to a real capture.
    try:
        validate(*example(typ=4))
    except ValueError as exc:
        need(str(exc) == "E_DTB_LIFETIME", "E_TYPE")
    else:
        raise ValueError("E_TYPE_ACCEPTED")
    return dict(
        **SAFE,
        status="synthetic-only",
        accepted=ok,
        rejected=bad,
        current_public_provider_type=4,
        required_type=9,
        type4_control="rejected",
    )


if __name__ == "__main__":
    h.rec.publish(OUT, "offline", dict(**SAFE, status="incomplete"), "# 核查待完成\n")
    result = summary()
    h.rec.publish(
        OUT,
        "offline",
        result,
        "# 合成设备树配置表回放\n\n"
        f'合格格式 {result["accepted"]} 组，预期拒绝 {result["rejected"]} 组。'
        "当前公开提供端所用类型对应的合成反例另行拒绝。未生成 HOB 或执行设备操作。"
        "参见[判断条件与边界](../../docs/table-route.md)。\n",
    )
    print(result)
