"""Read only. Compare an already decoded SPR USB PD trace with a 65 W target.
No capability request, charging operation, device interface, or setting is provided.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

if __package__:
    from . import energy_audit as energy
    from .os_records import parse_json, digest, read_bytes, publish
else:
    import energy_audit as energy
    from os_records import parse_json, digest, read_bytes, publish

ROOT = Path(__file__).resolve().parents[1]
MODEL = "HW-200500C02"
USB_PD = "https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019_0.pdf#page=36"
REFERENCE = "https://www.chongdiantou.com/archives/352093.html"
TYPE_C = "https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019_0.pdf#page=37"
TARGET = dict(
    model=MODEL,
    port="USB-C",
    protocol="pd_fixed_or_pps",
    nominal_mv=20000,
    nominal_ma=3250,
    nominal_mw=65000,
)
FACTS = dict(
    source=REFERENCE,
    min_mv=3400,
    max_mv=21000,
    max_ma=3250,
    fixed_20v_ma=3250,
    ufcs_20v_ma=5000,
    raw_source_word=None,
    pps_power_limited=None,
    source_pdp_mw=None,
)
DEFAULT = ROOT / "fixtures/power/hw-200500c02.json"
REPORT = ROOT / "reports/power"
NOT_PPS, POINT, CABLE_UNKNOWN, CABLE_LIMIT, MARKER_MISSING, PDP_UNKNOWN, PDP_LIMIT = (
    1,
    2,
    4,
    8,
    16,
    32,
    64,
)
REASONS = {
    NOT_PPS: "not_pps",
    POINT: "outside_same_apdo",
    CABLE_UNKNOWN: "cable_unknown",
    CABLE_LIMIT: "cable_current",
    MARKER_MISSING: "no_verified_5a_marker",
    PDP_UNKNOWN: "power_limited_no_pdp",
    PDP_LIMIT: "exceeds_source_pdp",
}
TRACE_FIELDS = {
    "adapter_model",
    "port",
    "at_utc",
    "energy_sha256",
    "request_word",
    "capture_id",
    "source_words",
    "selected_index_1based",
    "cable_ma",
    "marker_5a",
    "pdp_mw",
    "observed_mv",
    "observed_ma",
    "event_sequence",
    "stable_contract_entire_run",
    "log_sha256",
    "firmware_sha256",
}


def check(value, reason):
    if not value:
        raise ValueError("pps." + reason)


def integer(v, a, b):
    return type(v) is int and a <= v <= b


def exact(data, schema):
    return (
        type(data) is dict
        and data.keys() == schema.keys()
        and all(type(data[k]) is type(v) and data[k] == v for k, v in schema.items())
    )


def decode(w):
    """Return kind, minimum and maximum mV, maximum mA and PPS limited bit.
    Only ordinary SPR fixed and PPS entries are in scope. Exclude proprietary
    extensions above 5 A and other APDO subtypes, even with similar fields.
    """
    check(integer(w, 0, 0xFFFFFFFF), "word")
    if w >> 30 == 0:
        v = ((w >> 10) & 1023) * 50
        a = (w & 1023) * 10
        check(5000 <= v <= 20000 and 0 < a <= 5000, "fixed")
        return 1, v, v, a, 0
    if w >> 28 != 12:
        return None
    check((w >> 25) & 3 == 0 and not w & (1 << 16) and not w & (1 << 7), "reserved")
    low, high = ((w >> 8) & 255) * 100, ((w >> 17) & 255) * 100
    a = (w & 127) * 50
    check(3300 <= low <= high <= 21000 and 0 < a <= 5000, "apdo")
    return 2, low, high, a, (w >> 27) & 1


def compare(w, cable, marker, pdp, mv, ma):
    """Consistency of one already observed point, independent of source label."""
    p = decode(w)
    check(type(cable) is int and cable in (0, 3000, 5000), "cable")
    check(integer(marker, 0, 1) and (not marker or cable == 5000), "marker")
    check(integer(pdp, 0, 240000), "pdp")
    check(
        integer(mv, 3300, 21000) and not mv % 20 and integer(ma, 50, 5000) and not ma % 50, "point"
    )
    if p is None or p[0] != 2:
        return NOT_PPS
    reason = 0
    if not p[1] <= mv <= p[2] or ma > p[3]:
        reason |= POINT
    if cable == 0:
        reason |= CABLE_UNKNOWN
    elif ma > cable:
        reason |= CABLE_LIMIT
    if ma > 3000 and not marker:
        reason |= MARKER_MISSING
    if p[4] and not pdp:
        reason |= PDP_UNKNOWN
    if pdp and mv * ma > pdp * 1000:
        reason |= PDP_LIMIT
    return reason


def public_limits(f):
    check(exact(f, FACTS), "wrong_reference")
    return {
        "model": MODEL,
        "source": REFERENCE,
        "type_c": TYPE_C,
        "at_20v_3a_mw": 20000 * min(3000, f["max_ma"]) // 1000,
        "at_20v_marked_5a_mw": 20000 * f["max_ma"] // 1000,
        "rectangle_ceiling_mw": f["max_mv"] * f["max_ma"] // 1000,
        "meets_100w_pps": False,
        "fixed_reference_max_ma": {str(k): v for k, v in FIXED.items()},
        "has_fixed_65w": FIXED[20000] >= 3250,
        "has_fixed_60w": FIXED[20000] >= 3000,
        "matches_65w_pps_coordinates": (
            f["min_mv"] <= TARGET["nominal_mv"] <= f["max_mv"]
            and f["max_ma"] >= TARGET["nominal_ma"]
        ),
        "power_limited_bit": None,
        "pdp_mw": None,
        "evidence": "published_decoder_summary",
        "board_compatible": None,
        "cable_5a_verified": None,
        "negotiated_mw": None,
        "usb_input_mw": None,
        "battery_mw": None,
    }


def energy_digest(doc):
    encoded = json.dumps(
        doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return digest(encoded.encode("ascii"))


def decode_saved_request(value):
    """Read one existing SPR PPS request only. No sender or encoder.
    Supported dialect: USB PD 3.0, no EPR, no capability mismatch.
    """
    check(type(value) is str and re.fullmatch(r"0x[0-9a-fA-F]{8}", value), "request_word")
    w = int(value, 16)
    check(not (w & 0x8C700180), "request_flags")
    i = (w >> 28) & 7
    mv = ((w >> 9) & 2047) * 20
    ma = (w & 127) * 50
    check(i > 0 and 3300 <= mv <= 21000 and 0 < ma <= 5000, "request_values")
    return i, mv, ma


FIXED = {5000: 3000, 9000: 3000, 12000: 3000, 15000: 3000, 20000: FACTS["fixed_20v_ma"]}


def fixed_trace(word, offer, cable, marker, pdp):
    """Compare a saved standard fixed RDO with the exact selected source PDO.
    GiveBack and Capability Mismatch records require separate interpretation.
    Returns the operating point only; the maximum field must also be in range.
    """
    check(type(word) is str and re.fullmatch(r"0x[0-9a-fA-F]{8}", word), "request_word")
    raw = int(word, 16)
    check(not raw & 0x8C700000, "request_flags")
    check(offer and offer[0] == 1, "not_fixed")
    idx = (raw >> 28) & 7
    op = ((raw >> 10) & 1023) * 10
    maximum = (raw & 1023) * 10
    check(
        integer(cable, 0, 5000)
        and cable in (3000, 5000)
        and type(marker) is bool
        and (not marker or cable == 5000),
        "cable",
    )
    check(integer(pdp, 0, 240000), "pdp")
    check(idx >= 1 and 0 < op <= maximum <= min(offer[3], cable), "fixed_current")
    check(maximum <= 3000 or marker, "no_verified_5a_marker")
    check(not pdp or maximum * offer[1] <= 1000 * pdp, "exceeds_source_pdp")
    return idx, offer[1], op


def verify_public_offers(offers):
    fixed = FIXED
    last = 0
    for idx, off in enumerate(offers):
        check(off is not None, "unidentified_supply")
        kind, lo, hi, current, limited = off
        if kind == 1:
            check(last < lo and lo in fixed and current <= fixed[lo], "unexpected_fixed_profile")
            last = lo
        else:
            check(
                idx == len(offers) - 1
                and lo >= FACTS["min_mv"]
                and hi <= FACTS["max_mv"]
                and current <= FACTS["max_ma"],
                "different_source_envelope",
            )
    # Fixed-only Source_Capabilities are valid on the basic PD path.


def assess_trace(t, raw, measured, energy_hash):
    check(type(t) is dict and set(t) in (TRACE_FIELDS, TRACE_FIELDS | {"sop_hex"}), "trace_fields")
    check(
        all(t[k] == raw[k] for k in ("capture_id", "at_utc", "log_sha256", "firmware_sha256")),
        "mixed_record",
    )
    check((t["adapter_model"], t["port"]) == (MODEL, "USB-C"), "trace_adapter")
    check(t["energy_sha256"] == energy_hash, "energy_binding")
    check(
        raw["adapter"] == "huawei_100_c" and raw["protocol"] in ("pd_fixed", "pps"),
        "adapter_or_protocol",
    )
    check(t["stable_contract_entire_run"] is True, "renegotiated_or_reset")
    events = t["event_sequence"]
    check(
        type(events) is dict and set(events) == {"source_caps", "request", "accept", "ps_rdy"},
        "events",
    )
    seq = [events[k] for k in ("source_caps", "request", "accept", "ps_rdy")]
    check(
        all(integer(x, 0, (1 << 63) - 1) for x in seq) and all(a < b for a, b in zip(seq, seq[1:])),
        "event_order",
    )
    raw_words = t["source_words"]
    check(
        type(raw_words) is list
        and 1 <= len(raw_words) <= 7
        and all(type(s) is str and re.fullmatch(r"0x[0-9a-fA-F]{8}", s) for s in raw_words),
        "caps",
    )
    words = [int(s, 16) for s in raw_words]
    offers = [decode(w) for w in words]
    check(offers[0] and offers[0][:3] == (1, 5000, 5000), "first_pdo")
    verify_public_offers(offers)
    idx = t["selected_index_1based"]
    check(integer(idx, 1, len(words)), "index")
    mv, ma = t["observed_mv"], t["observed_ma"]
    check(integer(mv, 3300, 21000) and integer(ma, 1, 5000), "declared_values")
    check(type(t["marker_5a"]) is bool, "marker_type")
    if raw["protocol"] == "pps":
        point = decode_saved_request(t["request_word"])
        val = compare(words[idx - 1], t["cable_ma"], int(t["marker_5a"]), t["pdp_mw"], mv, ma)
        check(not val, "+".join(v for k, v in REASONS.items() if val & k))
    else:
        point = fixed_trace(
            t["request_word"], offers[idx - 1], t["cable_ma"], t["marker_5a"], t["pdp_mw"]
        )
    check(point == (idx, mv, ma), "request_mismatch")
    check(raw["negotiated_limit_mW"] == mv * ma // 1000, "contract_power_mismatch")
    decoded = None
    if "sop_hex" in t:
        if __package__:
            from . import pd_capture
        else:
            import pd_capture
        decoded = pd_capture.compare_trace(t, raw["protocol"])
    channels = measured["channels"]
    check(
        all(channels[k] is not None for k in ("usb_input", "battery_charge", "battery_discharge")),
        "measurement_missing",
    )
    # Conservatively flag mismatches for review. Averaging windows, other power
    # paths and meter uncertainty are unknown. Never back-fill a missing reading.
    warnings = []
    if any(r["usb_input_mW"] > mv * ma // 1000 for r in raw["intervals"]):
        warnings.append("usb_above_contract")
    if any(r["battery_mW"] > r["usb_input_mW"] for r in raw["intervals"]):
        warnings.append("battery_in_above_usb")
    net_uj = channels["battery_charge"]["energy_uj"] - channels["battery_discharge"]["energy_uj"]
    on_bus = all(r["usb_input_mW"] > 0 for r in raw["intervals"])
    point_class = {(20000, 3250): "65W", (20000, 3000): "60W", (5000, 2000): "5V_2A"}.get(
        (mv, ma), "lower_or_other"
    )
    return {
        "point_class": point_class,
        "capture_id": t["capture_id"],
        "protocol": raw["protocol"],
        "net_battery_uj": net_uj,
        "usb_all_intervals_positive": on_bus,
        "positive_net_charge": net_uj > 0,
        "observed_mv": mv,
        "observed_ma": ma,
        "reported_limit_mw": mv * ma // 1000,
        "request_fields_match": True,
        "energy_sha256": energy_hash,
        "sop_checked": decoded is not None,
        "sop_sha256": decoded["trace_sha256"] if decoded else None,
        "sop_retries": decoded["duplicates"] if decoded else None,
        "measurement_conflicts": warnings,
        "measurement_consistent": not warnings,
        "matches_target_point": mv == TARGET["nominal_mv"] and ma == TARGET["nominal_ma"],
        "contract_consistent": not warnings,
        "duration_ms": measured["duration_ms"],
        "mean_usb_w": channels["usb_input"]["mean_w"],
        "mean_battery_in_w": channels["battery_charge"]["mean_w"],
        "mean_battery_out_w": channels["battery_discharge"]["mean_w"],
        "review_usb_above_contract": "usb_above_contract" in warnings,
        "verified_input_at_65w": None,
    }


def review(d):
    check(
        type(d) is dict
        and set(d) == {"schema", "kind", "goal", "publication", "trace", "energy"}
        and integer(d["schema"], 1, 1),
        "schema",
    )
    check(exact(d["goal"], TARGET), "goal")
    source = public_limits(d["publication"])
    check(d["kind"] in ("template", "synthetic", "observation"), "kind")
    accounting = energy.review(d["energy"])
    check(accounting["kind"] == d["kind"], "mixed_kind")
    record = None
    if d["kind"] == "template":
        check(d["trace"] is None, "template_trace")
    else:
        check(len(accounting["trace_summaries"]) == 1, "one_stable_contract")
        record = assess_trace(
            d["trace"],
            d["energy"]["runs"][0],
            accounting["trace_summaries"][0],
            energy_digest(d["energy"]),
        )
    blocked = [
        "manual_review" if d["kind"] == "observation" else "no_o80_26C62_observations",
        "o80_sink_policy_unverified",
    ]
    if record:
        blocked.extend(record["measurement_conflicts"])
        if not record["sop_checked"]:
            blocked.append("normalized_packets_missing")
    return dict(
        schema=1,
        kind=d["kind"],
        target=energy.TARGET,
        goal=TARGET,
        public_source=source,
        record=record,
        status="blocked",
        device_verified=False,
        verified_65w_pps=None,
        verified_65w_pd=None,
        verified_compatible_protocol=None,
        protection_policy="oem_unchanged",
        blocked=blocked,
    )


def markdown(d):
    rows = [
        "# 华为 HW-200500C02 与 O80 的固定 PD 和 PPS 目标",
        "",
        "兼容性验收要求 USB-C 固定 PD 和 PPS 至少有一种可以稳定充电。另核验任一种的 20 V × 3.25 A 档位及实测输入。保留原厂温控、电气保护与自动降档。",
        "",
        "| 层级 | 当前证据 |",
        "|---|---|",
        f"| [充电器端协议实测]({REFERENCE}) | PPS 覆盖 3.4–21 V，最高 3.25 A。目标坐标在公开档位内，100 W PPS 超过其范围 |",
        "| 协议区分 | 固定 PD 也提供 20 V × 3.25 A。UFCS 20 V × 5 A 与 PPS 分开记录 |",
        f"| [USB-C 线材]({TYPE_C}) | 3 A 线在 20 V 下最多 60 W。超过 3 A 需有 5 A 电子标记证据。本机线材未知 |",
        f"| [60 W 备选与 5 V 边界]({USB_PD}) | 核对正常协商的 20 V × 3 A。12 V 下固定 PD 最高 3 A，PPS 最高 3.25 A，均不计入 12 V × 5 A。固定 5 V 档充电器端最多 3 A，O80 静态接收项为 2 A |",
        "| 充电器峰值 | 21 V × 3.25 A 仅给出 68.25 W 的矩形数学上界，未确认限功率位和 PDP |",
        "| O80 / 26C62 | 接收策略、协商、持续 USB 输入和电池端充入瓦数均待验证 |",
        "| 其他组合 | 华为 USB-A 与小米原装 120 W 独立记录，均无实测 |",
        "",
        "不发送请求或控制充电。核对已导出记录时，校验全部源能力与选中档位、保存的 Request 原始字段、时间顺序及同一记录的能耗摘要，不能把协商上限代入测量值。",
        "",
    ]
    if d["record"]:
        a = d["record"]
        rows.extend(
            [
                "## "
                + ("合成回归，数据不代表平板" if d["kind"] == "synthetic" else "待人工核验的记录"),
                "",
                f'{a["protocol"]} 记录的工作点为 {a["reported_limit_mw"]/1000:g} W，同段 USB 平均输入 {a["mean_usb_w"]:g} W，'
                f'电池端平均充入 {a["mean_battery_in_w"]:g} W、放出 {a["mean_battery_out_w"]:g} W。',
                "",
            ]
        )
        if "battery_in_above_usb" in a["measurement_conflicts"]:
            rows += ["存在区间电池端充入功率高于 USB 输入。登记冲突，不认定测量一致。", ""]
        if a["review_usb_above_contract"]:
            rows += ["存在区间输入高于所记协商值，需复核时间同步、仪表和重新协商记录。", ""]
    return "\n".join(rows)


def run(path, out):
    try:
        data = read_bytes(path)
        doc = review(parse_json(data))
        doc["input_sha256"] = digest(data)
        publish(out, "pps", doc, markdown(doc))
        print(doc["kind"], "PD fixed / PPS evidence read; device blocked")
        return 0
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        IndexError,
        RecursionError,
        OverflowError,
    ) as exc:
        code = (
            str(exc)
            if isinstance(exc, ValueError) and str(exc).startswith(("pps.", "energy.", "json."))
            else "record.invalid"
        )
        publish(
            out,
            "pps",
            dict(
                error=code,
                status="blocked",
                device_verified=False,
                verified_65w_pps=None,
                verified_65w_pd=None,
                verified_compatible_protocol=None,
            ),
            "# 记录未通过校验\n\n" + code + "\n",
        )
        print(code, file=sys.stderr)
        return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    destination = args.out or (
        REPORT if args.input.resolve() == DEFAULT.resolve() else ROOT / "reports/private/power"
    )
    raise SystemExit(run(args.input, destination))
