"""Offline energy accounting for time-stamped, pre-averaged, redacted O80 intervals.

No sampling, device interface, charging request or power-limit write exists here.
All integral calculations use mW * ms = microjoules (exact integers).
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from datetime import datetime
from pathlib import Path
import re

if __package__:
    from .acceptance import TARGET, ADAPTERS, is_supported, sku_label
    from .os_records import read_bytes, parse_json, publish, digest
else:
    from acceptance import TARGET, ADAPTERS, is_supported, sku_label
    from os_records import read_bytes, parse_json, publish, digest

ROOT = Path(__file__).resolve().parents[1]
WORKLOADS = {
    "desktop_idle": "亮屏空闲", "word": "Word 中文编辑", "pdf": "论文 PDF 阅读与缩放",
    "chatgpt": "ChatGPT 桌面会话", "codex_cli": "Codex CLI 本地任务",
    "codex_desktop": "Codex 桌面任务", "video": "视频播放",
    "screen_off": "熄屏", "deep_sleep": "深睡驻留", "steady_load": "持续负载",
}
CHANNELS = {
    "battery_discharge": "电池放电", "battery_charge": "电池充入",
    "usb_input": "USB 端输入", "soc_rail": "SoC 测量轨",
}
CONTRACT = {
    "schema_version": 1, "target": TARGET, "protection_policy": "oem_unchanged",
    "clock": "elapsed_including_suspend_ms", "power_unit": "interval_mean_mW",
    "battery_positive": "charge",
}
WINDOWS_MS = (60_000, 300_000, 600_000)
# JSON and arithmetic budget only, never board or thermal control limits.
MAX_DURATION_MS = 7 * 86400 * 1000
MAX_RAW = (1 << 31) - 1
RUN_KEYS = {
    "capture_id", "workload", "adapter", "channels", "conditions", "intervals", "soc_scope",
    "sleep_residency_ms", "at_utc", "log_sha256", "firmware_sha256",
    "protocol", "negotiated_limit_mW",
}
CONDITION_KEYS = {
    "brightness_nits", "refresh_millihz", "present_millifps", "picture_level_permille",
    "wifi", "bluetooth", "keyboard_cover", "ambient_mC", "network_mode",
}
INTERVAL_KEYS = {
    "capture_id", "start_ms", "end_ms", "battery_temp_mC", "charge_permille",
    "soc_temp_mC", "limit_reason", "reported_soc_limit_mW",
}


def require(ok, reason):
    if not ok:
        raise ValueError("energy." + reason)


def integer(value, low=0, high=MAX_RAW):
    return type(value) is int and low <= value <= high


def fields(obj, names, reason):
    require(type(obj) is dict and obj.keys() == set(names), reason)


def budget():
    """Pure dimensional identities relative to 1 Wh, never a device prediction."""
    return {
        "kind": "arithmetic_only", "usable_energy_wh": 1,
        "minutes_at_constant_w": {str(w): 60 / w for w in (1, 2, 4, 6, 8)},
        "mean_w_for_target_h": {str(h): round(1 / h, 9) for h in (4, 6, 8, 10, 12)},
    }


def rolling_max(edges, powers, cumulative, width):
    """Max integrated power over every full window of a piecewise constant trace.

    Between adjacent start/end edge crossings the integral is affine. Testing
    all edges and (edge - width) therefore includes an exact maximizer.
    """
    require(integer(width, 1), "window")
    end = edges[-1]
    if width > end:
        return None

    def energy_at(t):
        if t == end:
            return cumulative[-1]
        k = bisect_right(edges, t) - 1
        return cumulative[k] + powers[k] * (t - edges[k])

    best = -1
    first = 0
    for edge in edges:
        for start in (edge, edge - width):
            if 0 <= start <= end - width:
                energy = energy_at(start + width) - energy_at(start)
                if energy > best or (energy == best and start < first):
                    best, first = energy, start
    return {"start_ms": first, "end_ms": first + width,
            "energy_uj": best, "mean_w": round(best / width / 1000, 9)}


def summarize(edges, powers):
    """Validated nonnegative channel, with edges[0] == 0 and adjacent intervals."""
    require(len(edges) == len(powers) + 1 and powers and edges[0] == 0, "series")
    cumulative = [0]
    widest = 0
    for a, b, mw in zip(edges, edges[1:], powers):
        require(integer(a, 0, MAX_DURATION_MS) and integer(b, a + 1, MAX_DURATION_MS) and
                integer(mw), "series")
        widest = max(widest, b - a)
        cumulative.append(cumulative[-1] + (b - a) * mw)
    bins = {}
    for width in WINDOWS_MS:
        # Avoid treating long interval means as sustained power at finer scales.
        reason = ("too_short" if edges[-1] < width else
                  "coarse_bins" if 4 * widest > width else None)
        bins[str(width // 1000)] = {
            "max_window": None if reason else rolling_max(edges, powers, cumulative, width),
            "unavailable": reason,
        }
    peak = powers.index(max(powers))
    return {
        "energy_uj": cumulative[-1], "energy_wh": round(cumulative[-1] / 3_600_000_000, 12),
        "mean_w": round(cumulative[-1] / edges[-1] / 1000, 9),
        "largest_interval_mean_w": powers[peak] / 1000,
        "largest_interval_bounds_ms": edges[peak:peak + 2],
        "instantaneous_peak_w": None, "max_interval_ms": widest, "windows_seconds": bins,
    }


def check_source(row, kind):
    tag = row["capture_id"]
    expected = r"sim-[0-9]{3}" if kind == "synthetic" else r"obs-[0-9]{3}"
    require(isinstance(tag, str) and re.fullmatch(expected, tag), "capture_id")
    if kind == "synthetic":
        require(all(row[k] is None for k in ("at_utc", "log_sha256", "firmware_sha256")),
                "synthetic_metadata")
        return
    for key in ("log_sha256", "firmware_sha256"):
        s = row[key]
        require(isinstance(s, str) and re.fullmatch(r"[0-9a-f]{64}", s) and
                len(set(s)) > 1, "provenance")
    require(row["log_sha256"] != row["firmware_sha256"], "provenance")
    stamp = row["at_utc"]
    require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp),
            "utc")
    try:
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ValueError("energy.utc") from None


def check_conditions(name, cond):
    fields(cond, CONDITION_KEYS, "conditions")
    for flag in ("wifi", "bluetooth", "keyboard_cover"):
        require(type(cond[flag]) is bool, "conditions")
    require(cond["network_mode"] in ("none", "system_proxy", "tun"), "network")
    require(integer(cond["ambient_mC"], -273150), "temperature")
    nits, hz, fps, apl = (cond[k] for k in ("brightness_nits", "refresh_millihz",
                                          "present_millifps", "picture_level_permille"))
    if name in ("screen_off", "deep_sleep"):
        require(all(integer(x, 0, 0) for x in (nits, hz, fps, apl)), "off_display")
    else:
        require(integer(nits, 1) and integer(hz, 1) and integer(fps) and integer(apl, 0, 1000),
                "active_display")


def check_run(row, kind):
    fields(row, RUN_KEYS, "run")
    check_source(row, kind)
    name = row["workload"]
    require(isinstance(name, str) and name in WORKLOADS, "workload")
    check_conditions(name, row["conditions"])
    adapter = row["adapter"]
    require(adapter in ("unplugged", *ADAPTERS), "adapter")
    protocol, negotiated = row["protocol"], row["negotiated_limit_mW"]
    if adapter == "unplugged":
        require(protocol == "none" and negotiated is None, "unplugged_contract")
    else:
        require(protocol in ("unknown", "pd_fixed", "pps", "private", "other"), "protocol")
        require(negotiated is None or (protocol != "unknown" and integer(negotiated, 1)),
                "negotiated_limit")
    channels = row["channels"]
    require(type(channels) is list and channels and
            all(c in ("battery", "usb_input", "soc_rail") for c in channels)
            and len(channels) == len(set(channels)), "channels")
    require(adapter != "unplugged" or "usb_input" not in channels, "usb_disconnected")
    scope = row["soc_scope"]
    require(scope in ("package", "partial", "unknown") if "soc_rail" in channels
            else scope is None, "soc_scope")
    require(type(row["intervals"]) is list and row["intervals"], "intervals")
    keys = INTERVAL_KEYS | {c + "_mW" for c in channels}
    if "battery" in channels:
        keys.add("battery_direction")
    edges = [0]
    data = {k: [] for k in CHANNELS}
    active_ms = {}
    reported_limits = set()
    battery_temps, soc_temps, charge_levels = [], [], []
    for sample in row["intervals"]:
        fields(sample, keys, "sample_fields")
        require(sample["capture_id"] == row["capture_id"], "mixed_capture")
        a, b = sample["start_ms"], sample["end_ms"]
        require(integer(a) and a == edges[-1] and integer(b, a + 1, MAX_DURATION_MS), "time")
        edges.append(b)
        if "battery" in channels:
            mw = sample["battery_mW"]
            require(integer(mw, -MAX_RAW), "battery_power")
            flow = ("charge" if mw > 0 else "discharge" if mw < 0 else "idle")
            require(flow == sample["battery_direction"] and (adapter != "unplugged" or mw <= 0),
                    "battery_direction")
            data["battery_discharge"].append(max(-mw, 0))
            data["battery_charge"].append(max(mw, 0))
        for key in ("usb_input", "soc_rail"):
            if key in channels:
                mw = sample[key + "_mW"]
                require(integer(mw), "rail_power")
                data[key].append(mw)
        if "battery" in channels and "usb_input" in channels:
            require(sample["battery_mW"] <= 0 or sample["usb_input_mW"] > 0, "charge_source")
        charge = sample["charge_permille"]
        require(integer(charge, 0, 1000), "state_of_charge")
        charge_levels.append(charge)
        for key, dst in [("battery_temp_mC", battery_temps), ("soc_temp_mC", soc_temps)]:
            temperature = sample[key]
            require(temperature is None or integer(temperature, -273150), "temperature")
            if temperature is not None:
                dst.append(temperature)
        reason, limit = sample["limit_reason"], sample["reported_soc_limit_mW"]
        require(reason in ("unknown", "none", "thermal", "package_power", "other"), "limit_reason")
        require(limit is None or ("soc_rail" in channels and integer(limit, 1)), "limit_value")
        require(reason != "package_power" or limit is not None, "limit_evidence")
        if limit is not None:
            reported_limits.add(limit)
        active_ms[reason] = active_ms.get(reason, 0) + b - a
    duration = edges[-1]
    residency = row["sleep_residency_ms"]
    require(integer(residency, 0, duration) and
            residency == (duration if name == "deep_sleep" else 0), "sleep_mismatch")
    measured = {key: summarize(edges, p) if p else None for key, p in data.items()}
    battery_only = adapter == "unplugged" and "battery" in channels
    return {
        "capture_id": row["capture_id"], "workload": name, "conditions": row["conditions"],
        "adapter": adapter, "soc_scope": scope, "protocol": protocol, "negotiated_limit_mW": negotiated,
        "interval_count": len(edges) - 1, "duration_ms": duration,
        "sleep_residency_ms": residency, "channels": measured,
        "battery_only_mean_w": measured["battery_discharge"]["mean_w"] if battery_only else None,
        "initial_final_charge_permille": [charge_levels[0], charge_levels[-1]],
        "temperature_ranges_mC": {
            key: ({"range": [min(vals), max(vals)], "samples": len(vals)} if vals else None)
            for key, vals in [("battery", battery_temps), ("soc", soc_temps)]
        },
        "limit_reason_ms": active_ms, "reported_soc_limits_mW": sorted(reported_limits),
        "verified_power_wall_w": None,
    }


def review(doc):
    fields(doc, {*CONTRACT, "kind", "runs"}, "document")
    fields(doc["target"], TARGET, "target")
    require(all(doc[k] == v and type(doc[k]) is type(v) for k, v in CONTRACT.items() if k != "target")
            and is_supported(doc["target"]), "contract")
    kind = doc["kind"]
    require(kind in ("template", "synthetic", "observation"), "kind")
    require(type(doc["runs"]) is list and (not doc["runs"]) == (kind == "template"), "runs")
    seen = set()
    rows = []
    for row in doc["runs"]:
        entry = check_run(row, kind)
        require(entry["capture_id"] not in seen, "duplicate_capture")
        seen.add(entry["capture_id"])
        rows.append(entry)
    rows.sort(key=lambda x: x["capture_id"])
    return {
        "schema_version": 1, "record_valid": True, "kind": kind, "target": dict(doc["target"]),
        "status": "blocked", "device_verified": False, "protection_policy": "oem_unchanged",
        "blocked": ["manual_evidence_review" if kind == "observation" else "no_device_evidence"],
        "verified_power_wall_w": None, "verified_runtime_h": None,
        "verified_daily_w": dict.fromkeys(WORKLOADS), "unit_budget": budget(),
        "trace_summaries": rows,
    }


def fmt(value):
    return "未知" if value is None else f"{value:g}"


def render(report):
    if not report["record_valid"]:
        return "# O80 功耗记录\n\n数据未通过检查，前次统计已失效。\n"
    marks = {"template": "空白记录，暂无实机数据", "observation": "待复核的脱敏记录",
             "synthetic": "合成回归数据，所有数值均为程序测试输入或其计算结果"}
    lines = ["# O80 功耗与续航", "", "**" + marks[report["kind"]] + "。**", "",
             f"目标为 jinghu {sku_label(report['target'])}、原生 macOS 27.3 / 26C62。功耗墙与实机续航均未知。", "",
             "## 待实机复核", "",
             "| 场景 | 拔电平均 W | 最高 300 秒放电均值 W | SoC 持续上限 W |",
             "|---|---:|---:|---:|"]
    lines += [f"| {label} | 未知 | 未知 | 未知 |" for label in WORKLOADS.values()]
    scope_labels = {None: "未记录", "package": "整包", "partial": "部分供电轨", "unknown": "未知"}
    network_labels = {"none": "未启用代理", "system_proxy": "系统代理", "tun": "TUN"}
    protocol_labels = {"unknown": "未知", "pd_fixed": "PD 固定档", "pps": "PPS", "private": "私有", "other": "其他"}
    reasons = {"unknown": "未知", "none": "未触发", "thermal": "温控",
               "package_power": "整包功率", "other": "其他"}
    for run in report["trace_summaries"]:
        c = run["conditions"]
        adapter = "拔电" if run["adapter"] == "unplugged" else ADAPTERS[run["adapter"]][0]
        if run["adapter"] != "unplugged":
            cap = run["negotiated_limit_mW"]
            limit = "未知" if cap is None else f"{cap/1000:g} W"
            adapter += f'，协议为{protocol_labels[run["protocol"]]}，记录的协商上限为{limit}'
        states = "、".join(f'{k} {"开" if c[x] else "关"}' for k, x in
                           (("Wi-Fi", "wifi"), ("蓝牙", "bluetooth")))
        cover = "已连接" if c["keyboard_cover"] else "未连接"
        temps = []
        for key, label in (("battery", "电池"), ("soc", "SoC")):
            record = run["temperature_ranges_mC"][key]
            if record is None:
                temps.append(f"{label}温度未知")
            else:
                lo, hi = record["range"]
                value = f"{lo/1000:g}" if lo == hi else f"{lo/1000:g}–{hi/1000:g}"
                temps.append(f'{label}温度 {value} ℃（{record["samples"]} 个读数）')
        initial, final = run["initial_final_charge_permille"]
        lines += ["", f'## {run["capture_id"]} · {WORKLOADS[run["workload"]]}', "",
                  f'记录长度 {run["duration_ms"]/1000:g} 秒，{run["interval_count"]} 段。'
                  f'亮度 {c["brightness_nits"]} cd/m²，屏幕 {c["refresh_millihz"]/1000:g} Hz，'
                  f'呈现帧率 {c["present_millifps"]/1000:g} fps，{adapter}。', "",
                  f'画面平均亮度水平 {c["picture_level_permille"]/10:g}%，'
                  f'环境 {c["ambient_mC"]/1000:g} ℃，{states}，键盘盖{cover}，'
                  f'{network_labels[c["network_mode"]]}。SoC 测量范围为{scope_labels[run["soc_scope"]]}。', "",
                  "，".join(temps) + f"。首末电量读数为 {initial/10:g}% 和 {final/10:g}%。",
                  "", "| 测量位置 | 能量 Wh | 均值 W | 最高单段均值 W | 最高 60 秒均值 W | 最高 300 秒均值 W | 最高 600 秒均值 W |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for k, title in CHANNELS.items():
            result = run["channels"][k]
            if result is None:
                lines.append("| " + title + " | " + " | ".join(["未记录"] * 6) + " |")
                continue
            vals = [result["energy_wh"], result["mean_w"], result["largest_interval_mean_w"]]
            for width in WINDOWS_MS:
                window = result["windows_seconds"][str(width // 1000)]["max_window"]
                vals.append(window["mean_w"] if window else None)
            lines.append("| " + title + " | " + " | ".join(fmt(x) for x in vals) + " |")
        limits = "、".join(fmt(v/1000) + " W" for v in run["reported_soc_limits_mW"]) or "未知"
        reason_text = "、".join(f"{reasons[k]} {v/1000:g} 秒"
                                for k, v in sorted(run["limit_reason_ms"].items()))
        lines += ["", f'记录声明的 SoC 限额为{limits}。各限频状态的累计时长为{reason_text}。'
                  "这些记录仍需复核，无法据此确定功耗墙。"]
    lines += ["", "## 每 1 Wh 的算术换算", "",
              "只作预算敏感性计算。没有代入本机电池容量、负载或转换效率。", "",
              "| 假设恒定放电 W | 每 1 Wh 可维持分钟 |", "|---:|---:|"]
    lines += [f"| {w} | {minutes:g} |" for w, minutes in report["unit_budget"]["minutes_at_constant_w"].items()]
    lines += ["", "| 目标时长 h | 每 1 Wh 允许的平均功率 W |", "|---:|---:|"]
    lines += [f"| {h} | {w:g} |" for h, w in report["unit_budget"]["mean_w_for_target_h"].items()]
    lines += ["", "若要连续使用 H 小时，可用电量为 E Wh，则这段时间内允许的平均整机放电功率至多为 E/H W。",
              "", "分开统计每路能量。同一电池的放电和充入按方向分列，接电期间的放电不代表仅由电池供电时的日常负载。"
              "区间均值不反映瞬时峰值，滑动均值只表示给定观测时段内的统计量。"
              "时段过短或采样间隔过长时，相应窗口标为未知。", ""]
    return "\n".join(lines)


def run_file(path, out):
    try:
        raw = read_bytes(path)
        report = review(parse_json(raw))
        report["input_sha256"] = digest(raw)
    except (ValueError, OSError, RecursionError, OverflowError) as e:
        msg = str(e)
        if not re.fullmatch(r"(energy|input|json)\.[a-z_]+", msg):
            msg = "energy.unreadable"
        report = {"record_valid": False, "status": "blocked", "blocked": [msg],
                  "device_verified": False, "verified_power_wall_w": None, "verified_runtime_h": None}
    publish(out, "summary", report, render(report))
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, default=ROOT/"fixtures/energy/blank.json")
    ap.add_argument("--out", type=Path, help="Keep private observations under reports/private")
    args = ap.parse_args()
    default = "energy" if args.input.resolve() == (ROOT/"fixtures/energy/blank.json").resolve() else "private/energy"
    report = run_file(args.input, args.out or ROOT/"reports"/default)
    print("energy", report.get("kind", "invalid"), "runs", len(report.get("trace_summaries", [])),
          "device_verified", report["device_verified"])
    return 0 if report["record_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
