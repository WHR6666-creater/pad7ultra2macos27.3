"""Host-only O80 charging compatibility matrix and saved-trace review.
This program never opens an interface, activates a profile or transmits a message.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import argparse
from pathlib import Path
import re
import sys

if __package__:
    from . import pps_audit as p
    from .os_records import parse_json, read_bytes, digest, publish
else:
    import pps_audit as p
    from os_records import parse_json, read_bytes, digest, publish

FIXTURES = p.DEFAULT.parent
PROFILE = FIXTURES / "pd-pps-points.json"
LABELS = {"pd_fixed": "固定 PD", "pps": "PPS"}
MV = tuple(p.FIXED)
NAMES = ("fixed-5v", "fixed-60", "fixed-65", "pps-60", "pps")
IDENTITY = dict(
    schema=1,
    kind="synthetic",
    board="O80",
    sku="12+512",
    build="26C62",
    model=p.MODEL,
    port="USB-C",
    controller="read_only",
)


def need(v, reason):
    if not v:
        raise ValueError("charge." + reason)


def load_matrix():
    return parse_json(read_bytes(PROFILE))


def offers(words):
    need(
        type(words) is list
        and 1 <= len(words) <= 7
        and all(type(s) is str and re.fullmatch(r"0x[0-9a-fA-F]{8}", s) for s in words),
        "caps",
    )
    entries = [p.decode(int(w, 16)) for w in words]
    need(entries[0] and entries[0][:3] == (1, 5000, 5000), "first")
    p.verify_public_offers(entries)
    return entries


def match(point, words, cable, marker, pdp=65000):
    need(
        type(point) is dict and set(point) == {"protocol", "mv", "ma", "position", "request_word"},
        "fields",
    )
    mode, mv, ma, idx, value = (
        point[key] for key in ("protocol", "mv", "ma", "position", "request_word")
    )
    source = offers(words)
    need(
        mode in LABELS
        and p.integer(idx, 1, len(source))
        and p.integer(mv, 3300, 21000)
        and p.integer(ma, 1, 5000)
        and type(marker) is bool,
        "values",
    )
    if mode == "pd_fixed":
        declared = p.fixed_trace(value, source[idx - 1], cable, marker, pdp)
    else:
        declared = p.decode_saved_request(value)
        need(p.compare(int(words[idx - 1], 16), cable, int(marker), pdp, mv, ma) == 0, "pps")
    need(declared == (idx, mv, ma), "point")
    return mv * ma // 1000


def matrix(d):
    keys = {"source_words", "reduced_words", "profiles"}
    need(
        type(d) is dict
        and set(d) == set(IDENTITY) | keys
        and p.exact({k: d[k] for k in IDENTITY}, IDENTITY),
        "identity",
    )
    for name, limit in (("source_words", 3250), ("reduced_words", 3000)):
        raw = offers(d[name])
        need(
            raw
            == [(1, v, v, min(a, limit), 0) for v, a in p.FIXED.items()]
            + [(2, p.FACTS["min_mv"], p.FACTS["max_mv"], limit, 0)],
            "reference_profiles",
        )
    need(type(d["profiles"]) is list and len(d["profiles"]) == 18, "profile_count")
    actual = set()
    rows = []
    for point in d["profiles"]:
        power = match(point, d["source_words"], 5000, True)
        ident = (point["protocol"], point["mv"], point["ma"])
        need(ident not in actual, "duplicate")
        actual.add(ident)
        reduced = True
        try:
            match(point, d["reduced_words"], 3000, False, 60000)
        except ValueError:
            reduced = False
        need(reduced == (point["ma"] <= 3000), "cable_difference")
        rows.append(
            dict(
                protocol=ident[0],
                mv=ident[1],
                ma=ident[2],
                contract_mw=power,
                test_3a=reduced,
                test_5a=True,
                static_shared_5v=ident == ("pd_fixed", 5000, 2000),
                verified_on_board=None,
                measured_input_mw=None,
            )
        )
    expected = {(k, v, 3000) for k in LABELS for v in MV} | {("pps", v, 3250) for v in MV}
    expected |= {("pd_fixed", 20000, 3250), ("pd_fixed", 5000, 2000), ("pps", 5000, 2000)}
    need(actual == expected, "coverage")
    rows.sort(key=lambda row: (row["mv"], row["protocol"], row["ma"]))
    return rows


def summarize(records):
    """Consistency screening, never a device-verification decision.
    Repetitions must refer to the same firmware and distinct source logs.
    No record is silently discarded and data from unrelated runs is not joined.
    """
    need(type(records) is list and len(records) <= 256, "record_count")
    seen = set()
    log_ids = set()
    sets = defaultdict(list)
    contexts = set()
    traces = []
    for entry in records:
        result = p.review(entry)
        r = result["record"]
        need(r is not None and r["capture_id"] not in seen, "duplicate_or_template")
        seen.add(r["capture_id"])
        source = entry["trace"]
        contexts.add((entry["kind"], source["firmware_sha256"]))
        need(len(contexts) == 1, "mixed_evidence")
        if entry["kind"] == "observation":
            need(source["log_sha256"] not in log_ids, "duplicate_log")
            log_ids.add(source["log_sha256"])
        valid = (
            r["sop_checked"]
            and r["contract_consistent"]
            and r["usb_all_intervals_positive"]
            and r["positive_net_charge"]
        )
        if valid:
            sets[r["protocol"]].append(r)
        traces.append(
            {
                "capture_id": r["capture_id"],
                "protocol": r["protocol"],
                "observed_mv": r["observed_mv"],
                "observed_ma": r["observed_ma"],
                "point_class": r["point_class"],
                "duration_ms": r["duration_ms"],
                "reported_limit_mw": r["reported_limit_mw"],
                "mean_usb_w": r["mean_usb_w"],
                "net_battery_uj": r["net_battery_uj"],
                "consistent_net_charge": valid,
                "sop_checked": r["sop_checked"],
                "conflicts": r["measurement_conflicts"],
            }
        )
    hist = {}
    for k in LABELS:
        items = sets[k]
        hist[k] = dict(
            records=sum(t["protocol"] == k for t in traces),
            positive=len(items),
            repeated_positive=len(items) >= 2,
            nominal_65w=sum(t["point_class"] == "65W" for t in items),
            nominal_60w=sum(t["point_class"] == "60W" for t in items),
            repeated_65w=sum(t["point_class"] == "65W" for t in items) >= 2,
            measured_continuous_65w=None,
        )
    kind = next(iter(contexts))[0] if contexts else "template"
    return dict(
        kind=kind,
        scope="record review only",
        sample_traces=traces,
        at_least_one_repeated_positive_trace=any(v["repeated_positive"] for v in hist.values()),
        at_least_one_repeated_65w_point=any(v["repeated_65w"] for v in hist.values()),
        protocols=hist,
        device_verified=False,
        board_compatible=None,
        verified_protocol=None,
        measured_65w=None,
        verified_60w=None,
        protection_policy="oem_unchanged",
        status="blocked",
        blocked=[
            "manual_evidence_review" if kind == "observation" else "no_real_records",
            "o80_charging_policy_unverified",
        ],
    )


def synthetic_records():
    return [parse_json(read_bytes(FIXTURES / ("synthetic-" + n + ".json"))) for n in NAMES]


def report():
    rows = matrix(load_matrix())
    return dict(
        kind="host-matrix",
        device_verified=False,
        target=p.energy.TARGET,
        adapter=p.MODEL,
        source=p.REFERENCE,
        accepted_protocols=list(LABELS),
        minimum_compatible_protocols=1,
        host_profiles=rows,
        profile_counts=dict(Counter(x["protocol"] for x in rows)),
        marked_5a_points=sum(x["test_5a"] for x in rows),
        three_amp_points=sum(x["test_3a"] for x in rows),
        synthetic=summarize(synthetic_records()),
        device=summarize([]),
        verified_minimum=None,
        twelve_volt_fixed_ma=p.FIXED[12000],
        twelve_volt_pps_ma=p.FACTS["max_ma"],
        twelve_volt_five_amp_supported_by_pd_pps=False,
        hardware_control=False,
        fixture_sha256=digest(read_bytes(PROFILE)),
    )


def describe(r):
    lines = [
        "# O80 与华为 HW-200500C02 充电兼容表",
        "",
        "**主机已验证档位识别，实机兼容性未知。** 验收目标是 USB-C 固定 PD 或 PPS 至少一种可稳定充电。65 W 档与实际输入另验。",
        "",
        "| 电压 | 固定 PD 来源上限 | PPS 同电压抽测上限 | O80 资料交集 |",
        "|---:|---:|---:|---|",
    ]
    for v in MV:
        summary = []
        for mode in LABELS:
            limits = [x for x in r["host_profiles"] if x["protocol"] == mode and x["mv"] == v]
            row = max(limits, key=lambda x: x["ma"])
            summary.append(f'{row["ma"]/1000:g} A · {row["contract_mw"]/1000:g} W')
        board = "固定 PD 2 A · 10 W 静态交集" if v == 5000 else "无接收端档位证明"
        lines.append(f"| {v/1000:g} V | {summary[0]} | {summary[1]} | {board} |")
    lines.extend(
        [
            "",
            f"[充电器端实测档位]({p.REFERENCE})与[板级依据](evidence.md)分开核对。PPS 为可调电压，表中的数值仅为测试点乘积，"
            "不构成持续供电承诺。12 V × 5 A 超出本机型这两种协议的公布范围。60 W 仅核对 20 V × 3 A，"
            "未把 UFCS、USB-A 或厂商私有协议混入。",
            "",
            f'5 A 标记下的 {r["marked_5a_points"]} 个合成点均能识别，3 A 线材模型保留 {r["three_amp_points"]} 个点。'
            "这组样本包含同一电压的不同电流。5 V 的静态交集也尚未实测，单有 USB 供电不能证明 PD 协议成立。",
            "",
            "## 最低验收条件",
            "",
            "同一协议有独立、同固件的重复记录，原始报文字段和供电就绪记录相符，每次 USB 各段均有输入且电池净充入为正，再进行人工复核。"
            "协议档位、平均输入、电池净变化、温控和记录时长分别保留。不同协议各一条不能合并成重复验证。",
            "",
            "暂无 O80 26C62 目标板记录。稳定兼容、达到 65 W 的协商、实际持续 65 W 均未验证。"
            "协议证据只读，不改变充电器、电池、温控、硬件保护或固件。",
            "",
            "[逐项 JSON](compatibility.json) · [PD 与 PPS 核对条件](pps.md) · [记录说明](../../docs/charge.md)",
            "",
        ]
    )
    return "\n".join(lines)


def run(paths, folder):
    name = "records" if paths else "compatibility"
    publish(
        folder,
        name,
        dict(status="blocked", device_verified=False, reason="incomplete"),
        "# 充电记录核对中\n",
    )
    try:
        if paths:
            need(len(paths) <= 256, "record_count")
            result = summarize([parse_json(read_bytes(x)) for x in paths])
            md = (
                f'# 充电记录核对\n\n来源 {result["kind"]}。共 {len(paths)} 条，'
                "仅核对记录内的一致性。不能自动确认实机兼容或实际功率。详见同目录 JSON。\n"
            )
        else:
            result = report()
            md = describe(result)
        publish(folder, name, result, md)
        print("charge", result.get("profile_counts", result.get("kind")), "device blocked")
        return 0
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        RecursionError,
        OverflowError,
    ) as exc:
        reason = (
            str(exc)
            if re.fullmatch(r"(?:pps|charge|energy|json)\.[a-z0-9_+]+", str(exc))
            else "record.invalid"
        )
        publish(
            folder,
            name,
            dict(status="blocked", device_verified=False, reason=reason),
            "# 充电记录未通过\n",
        )
        print(reason, file=sys.stderr)
        return 2


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", nargs="+", type=Path)
    args = ap.parse_args()
    raise SystemExit(run(args.input, p.ROOT / "reports/private/power" if args.input else p.REPORT))
