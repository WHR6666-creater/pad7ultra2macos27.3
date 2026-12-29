"""Read normalized USB PD SOP log bytes only. Never opens a port, sends a
request, writes a register, or treats a meter trace as device verification.
"""

from __future__ import annotations
from pathlib import Path
import argparse
import re
import struct
import sys
import random
import ctypes as ct

if __package__:
    from . import pps_audit as p
    from .os_records import parse_json, read_bytes, publish, digest
else:
    import pps_audit as p
    from os_records import parse_json, read_bytes, publish, digest

SOURCE = p.DEFAULT.parent / "sop-synthetic.json"
FORMAT = "normalized-sop-le-no-crc"
HEADER = dict(schema=1, kind="synthetic", board="O80", model=p.MODEL, port="USB-C", format=FORMAT)
KIND = {1: "pd_fixed", 2: "pps"}
SEED = 0x503080


def need(ok, phrase):
    if not ok:
        raise ValueError("pd." + phrase)


def parse_bytes(data, cable, marker, pdp):
    """One complete exchange only, in capture order, no intervening traffic."""
    need(type(data) is bytes and 0 < len(data) <= 384, "size")
    pos = 0
    prev = None
    events = []
    roles = []
    packets = 0
    while pos < len(data):
        packets += 1
        need(packets <= 12 and len(data) - pos >= 4, "count")
        length, frame, h = struct.unpack_from("<BBH", data, pos)
        need(frame == 0 and 3 <= length <= 31 and pos + 1 + length <= len(data), "sop")
        raw = data[pos : pos + 1 + length]
        pos += length + 1
        n = (h >> 12) & 7
        need(not h & 0x8000 and length == 3 + 4 * n, "header")
        if prev == raw:
            continue
        prev = raw
        objs = struct.unpack_from("<" + "I" * n, raw, 4)
        roles.append((h >> 5) & 1)
        events.append((h & 31, n, (h >> 8) & 1, (h >> 6) & 3, (h >> 9) & 7, objs))
    need(len(events) == 4, "transaction")
    a, b, c, d = events
    need(a[0] == 1 and a[1] and b[:2] == (2, 1) and c[:2] == (3, 0) and d[:2] == (6, 0), "type")
    need(tuple(x[2] for x in events) == (1, 0, 1, 1), "direction")
    # The excerpt excludes swaps. Keep either initial data-role orientation.
    need(roles == [roles[0], 1 - roles[0], roles[0], roles[0]], "data_roles")
    need(len({x[3] for x in events}) == 1 and a[3] in (1, 2), "revision")
    need(c[4] == (a[4] + 1) % 8 and d[4] == (a[4] + 2) % 8, "message_ids")
    word = b[-1][0]
    idx = (word >> 28) & 7
    source = [p.decode(x) for x in a[-1]]
    need(1 <= idx <= len(source) and source[0] and source[0][:3] == (1, 5000, 5000), "index")
    p.verify_public_offers(source)
    need(a[3] == 2 or all(v[0] == 1 for v in source), "pd2_apdo")
    selected = source[idx - 1]
    req = f"0x{word:08x}"
    if selected[0] == 1:
        _, mv, ma = p.fixed_trace(req, selected, cable, marker, pdp)
    else:
        _, mv, ma = p.decode_saved_request(req)
        need(
            type(marker) is bool
            and p.compare(a[-1][idx - 1], cable, int(marker), pdp, mv, ma) == 0,
            "pps_offer",
        )
    return dict(
        protocol=KIND[selected[0]],
        mv=mv,
        ma=ma,
        nominal_mw=mv * ma // 1000,
        source_words=a[-1],
        request_word=word,
        position=idx,
        duplicates=packets - 4,
        unique_events=4,
        trace_sha256=digest(data),
    )


def from_hex(s, cable, marker, pdp):
    need(type(s) is str and 0 < len(s) <= 768 and re.fullmatch("(?:[0-9a-fA-F]{2})+", s), "hex")
    return parse_bytes(bytes.fromhex(s), cable, marker, pdp)


def compare_trace(t, protocol):
    result = from_hex(t["sop_hex"], t["cable_ma"], t["marker_5a"], t["pdp_mw"])
    need(
        result["protocol"] == protocol
        and result["mv"] == t["observed_mv"]
        and result["ma"] == t["observed_ma"]
        and result["request_word"] == int(t["request_word"], 16)
        and result["source_words"] == tuple(int(x, 16) for x in t["source_words"])
        and result["position"] == t["selected_index_1based"],
        "saved_trace_disagreement",
    )
    return result


def inspect(doc):
    need(
        type(doc) is dict
        and set(doc) == set(HEADER) | {"cases"}
        and p.exact({k: doc[k] for k in HEADER}, HEADER),
        "metadata",
    )
    need(type(doc["cases"]) is list and len(doc["cases"]) == 18, "matrix")
    ids = set()
    points = set()
    examples = []
    for row in doc["cases"]:
        need(
            type(row) is dict
            and set(row)
            == {"id", "protocol", "mv", "ma", "pdp_mw", "marker_5a", "cable_ma", "trace_hex"},
            "record",
        )
        need(
            type(row["id"]) is str
            and re.fullmatch("sim-[0-9]{3}", row["id"])
            and row["id"] not in ids,
            "id",
        )
        r = from_hex(row["trace_hex"], row["cable_ma"], row["marker_5a"], row["pdp_mw"])
        need(
            all(type(row[k]) is type(r[k]) and row[k] == r[k] for k in ("mv", "ma", "protocol")),
            "declaration",
        )
        ids.add(row["id"])
        points.add((r["protocol"], r["mv"], r["ma"]))
        examples.append({k: v for k, v in r.items() if k not in ("source_words", "request_word")})
    table = parse_json(read_bytes(SOURCE.parent / "pd-pps-points.json"))
    need(
        points == {(x["protocol"], x["mv"], x["ma"]) for x in table["profiles"]}
        and len(points) == 18,
        "coverage",
    )
    return dict(
        kind="synthetic",
        exchanges=examples,
        format=FORMAT,
        device_verified=False,
        physical_input_w=None,
        battery_w=None,
        active_contract=None,
        packets_transmitted=0,
    )


class Evidence(ct.Structure):
    _fields_ = [
        (name, ct.c_uint32) for name in "kind mv ma nominal_mw unique_events duplicates".split()
    ]


def native(lib):
    """Only test synthetic, nontransport data on both independent parsers."""
    u = ct.c_uint32
    byte = ct.c_uint8
    check = lib.jh_pd_capture
    check.argtypes = [ct.POINTER(byte), u, u, u, u, ct.POINTER(Evidence)]
    rng = random.Random(SEED)
    counts = dict(named=0, accepted=0, rejected=0, comparisons=0)

    def run(blob, cable=5000, marker=True, pdp=65000):
        try:
            a = parse_bytes(blob, cable, marker, pdp)
        except ValueError:
            a = None
        out = Evidence(1, 2, 3, 4, 5, 6)
        rc = check(
            (byte * len(blob)).from_buffer_copy(blob),
            len(blob),
            cable,
            int(marker),
            pdp,
            ct.byref(out),
        )
        expect = (
            (
                1 if a["protocol"] == "pd_fixed" else 2,
                *(a[k] for k in ("mv", "ma", "nominal_mw", "unique_events", "duplicates")),
            )
            if a
            else (0,) * 6
        )
        got = tuple(getattr(out, k) for k, _ in Evidence._fields_)
        need((rc == 0) == bool(a) and got == expect, "native_mismatch")
        counts["accepted" if a else "rejected"] += 1
        counts["comparisons"] += 1
        return bool(a)

    obj = parse_json(read_bytes(SOURCE))
    inspect(obj)
    for row in obj["cases"]:
        b = bytes.fromhex(row["trace_hex"])
        need(run(b), "named")
        counts["named"] += 1
        need(run(b, 3000, False, 60000) == (row["ma"] <= 3000), "cable")
        for i in range(len(b)):
            need(not run(b[:i]), "truncated")
        for i in range(128):
            test = bytearray(b)
            test[rng.randrange(len(test))] ^= 1 << rng.randrange(8)
            run(bytes(test))
        for lo, hi in [(0, 28), (28, 36), (36, 40), (40, 44)]:
            need(run(b[:hi] + b[lo:]), "duplicate")
        need(not run(b + b), "multiple_transactions")
        need(not run(b + b[-4:] * 9), "too_many_repeats")
    out = Evidence(1, 2, 3, 4, 5, 6)
    need(
        check(None, 0, 0, 0, 0, ct.byref(out))
        and not any(bytes(out))
        and check(None, 0, 0, 0, 0, None),
        "null",
    )
    counts.update(null_checks=2, seed=SEED)
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--input", type=Path, help="one private, pre-exported PD/energy record with trace.sop_hex"
    )
    args = ap.parse_args()
    output = p.ROOT / "reports/private/power" if args.input else p.REPORT
    publish(
        output, "sop", dict(status="blocked", device_verified=False), "# 协议记录尚未完成检查\n"
    )
    try:
        if args.input:
            doc = parse_json(read_bytes(args.input))
            report = p.review(doc)
            need(report.get("record") and report["record"].get("sop_checked"), "no_capture")
            md = "# 已核对保存的报文\n\n仅核对输入一致性，结果保留为待人工核查。没有访问硬件。\n"
        else:
            report = inspect(parse_json(read_bytes(SOURCE)))
            report["input_sha256"] = digest(read_bytes(SOURCE))
            md = (
                "# 固定 PD 与 PPS 字节级重放\n\n18 组均为合成报文。复核来源能力、单个请求、接受与供电就绪的先后关系。只读解析，无充电控制。"
                "真实输入功率、电池端和目标设备协商均未知。\n"
            )
        publish(output, "sop", report, md)
        print("Saved SOP trace verified", report["kind"])
        return 0
    except (ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as e:
        print("invalid input", type(e).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
