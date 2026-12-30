"""Review redacted O80 sleep events against the same run's energy intervals.

This is a host-only evidence checker. It does not read any clocks, sensors,
device logs or power settings, and never requests a sleep or wake transition.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import energy_audit as energy
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import energy_audit as energy
    from os_records import digest, parse_json, publish, read_bytes


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = {k: energy.CONTRACT[k] for k in ("schema_version", "target", "clock", "protection_policy")}
STATES = {"screen_off": "仅熄屏", "shallow": "浅睡", "deep_sleep": "完整深睡驻留"}
EVENT_STATES = {"dark_active": "screen_off", "shallow_enter": "shallow", "deep_enter": "deep_sleep"}
SOURCES = ("power_key", "lid", "rtc", "bluetooth", "wifi", "keyboard_cover", "other", "unknown")
# Each parent observation must precede its functional check. No order between
# independent components is assumed.
PROBES = {
    "panel_on": "面板", "visible_frame": "可见新帧", "wifi_link": "Wi-Fi 链路",
    "wifi_transfer": "Wi-Fi 传输", "bluetooth_link": "蓝牙链路",
    "bt_key": "蓝牙键盘输入", "bt_motion": "蓝牙鼠标移动",
    "cover_key": "键盘盖输入", "clock_after": "连续时钟",
}
PARENTS = {
    "visible_frame": "panel_on", "wifi_transfer": "wifi_link",
    "bt_key": "bluetooth_link", "bt_motion": "bluetooth_link",
}
FLAGS = {"wifi_link": "wifi", "wifi_transfer": "wifi", "bluetooth_link": "bluetooth",
         "bt_key": "bluetooth", "bt_motion": "bluetooth", "cover_key": "keyboard_cover"}
SOURCE_FIELDS = ("capture_id", "at_utc", "log_sha256", "firmware_sha256")
MAX_COUNTER = (1 << 63) - 1


def check(ok, reason):
    if not ok:
        raise ValueError("sleep." + reason)


def fields(obj, expected, reason):
    check(type(obj) is dict and obj.keys() == set(expected), reason)


def count(x):
    return type(x) is int and 0 <= x <= MAX_COUNTER


def energy_run_digest(row):
    data = json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return digest(data.encode("utf-8"))


def check_events(row):
    events = row["events"]
    check(type(events) is list and 4 <= len(events) <= 6 + len(PROBES), "event_count")
    seen = set()
    last = -1
    for event in events:
        fields(event, {"capture_id", "t_ms", "event", "value"}, "event_fields")
        check(event["capture_id"] == row["capture_id"], "mixed_capture")
        name, t = event["event"], event["t_ms"]
        check(type(name) is str and name not in seen, "duplicate_event")
        check(count(t) and last <= t and (last >= 0 or t == 0), "event_time")
        seen.add(name)
        last = t
    check(events[0]["event"] == "baseline" and events[1]["event"] == "panel_off"
          and events[1]["value"] is None, "opening")
    base = events[0]["value"]
    fields(base, {"clock_ms", *PROBES.keys() - {"clock_after"}}, "baseline")
    check(count(base["clock_ms"]) and all(type(base[k]) is bool for k in base if k != "clock_ms"),
          "baseline")
    check(base["panel_on"] and base["visible_frame"], "baseline_display")
    check(all(not base[k] or base[parent] for k, parent in PARENTS.items()), "baseline_dependency")
    has_request = events[2]["event"] == "suspend_request"
    if has_request:
        check(events[2]["value"] is None, "request")
    start = 3 if has_request else 2
    check(start + 1 < len(events), "missing_wake")
    entry, wake = events[start:start+2]
    state = EVENT_STATES.get(entry["event"])
    check(state is not None and (state != "screen_off") == has_request, "entry")
    check(wake["event"] == "wake_signal" and wake["t_ms"] > entry["t_ms"], "missing_wake")
    # Only a return from actual suspend needs resume acknowledgement. A trace
    # ending at the wake signal is a valid record of an unconfirmed return.
    rest = events[start + 2:]
    if has_request:
        if rest:
            check(rest[0]["event"] == "resume_ack" and rest[0]["value"] is None, "resume_order")
            resume = rest[0]["t_ms"] - wake["t_ms"]
            rest = rest[1:]
        else:
            resume = None
    else:
        resume = None
    return base, state, entry, wake, resume, rest


def check_interval(state, entry, wake, trace):
    begin, finish = entry["value"], wake["value"]
    keys = {"shallow_ms", "deep_ms", "charge_permille"}
    fields(begin, keys, "entry_counters")
    fields(finish, keys | {"source"}, "wake_counters")
    check(finish["source"] in SOURCES, "wake_source")
    for point in (begin, finish):
        check(all(count(point[k]) for k in keys) and point["charge_permille"] <= 1000, "counter")
    span = wake["t_ms"] - entry["t_ms"]
    check(span == trace["duration_ms"], "energy_duration")
    check([begin["charge_permille"], finish["charge_permille"]] == trace["initial_final_charge_permille"],
          "charge_mismatch")
    check(trace["channels"]["battery_discharge"] is not None, "missing_battery")
    d_shallow, d_deep = (finish[k] - begin[k] for k in ("shallow_ms", "deep_ms"))
    expected = {"screen_off": (0, 0), "shallow": (span, 0), "deep_sleep": (0, span)}
    check((d_shallow, d_deep) == expected[state], "residency")
    # The energy schema's screen_off covers every dark interval with zero
    # deep residency. Only the event/counter pair distinguishes shallow sleep.
    label = "deep_sleep" if state == "deep_sleep" else "screen_off"
    check(trace["workload"] == label and trace["sleep_residency_ms"] == d_deep, "energy_state")
    return {"state": state, "start_ms": entry["t_ms"], "end_ms": wake["t_ms"],
            "duration_ms": span, "shallow_ms": d_shallow, "deep_ms": d_deep,
            "initial_final_charge_permille": trace["initial_final_charge_permille"],
            "wake_source": finish["source"], "battery_only_mean_w": trace["battery_only_mean_w"]}


def check_return(base, rest, wake, conditions):
    for name, flag in FLAGS.items():
        check(not base[name] or conditions[flag], "energy_peripheral")
    results = {k: "missing" if k == "clock_after" or base[k] else "no_baseline" for k in PROBES}
    offsets = {}
    error = None
    for event in rest:
        name, value = event["event"], event["value"]
        check(name in PROBES, "unexpected_event")
        check(results[name] != "no_baseline", "new_peripheral")
        if name in PARENTS:
            check(results[PARENTS[name]] == "observed", "dependency")
        if name == "clock_after":
            check(count(value), "clock_type")
            # Offset in the independent continuous clock vs the elapsed event
            # timeline, both normalized to integer ms. Never repair a jump.
            error = (value - base["clock_ms"]) - event["t_ms"]
            ok = error == 0
        else:
            check(type(value) is bool, "probe_value")
            ok = value
        results[name] = "observed" if ok else "failed"
        offsets[name] = event["t_ms"] - wake["t_ms"]
    return {"recovery": results, "probe_offset_from_wake_ms": offsets, "clock_error_ms": error}


def review_run(row, energy_row, trace):
    check(all(row[k] == energy_row[k] for k in SOURCE_FIELDS), "source_mismatch")
    check(row["energy_run_sha256"] == energy_run_digest(energy_row), "energy_digest")
    base, state, entry, wake, resume, rest = check_events(row)
    result = check_interval(state, entry, wake, trace)
    result.update(check_return(base, rest, wake, trace["conditions"]))
    result["capture_id"] = row["capture_id"]
    result["energy_run_sha256"] = row["energy_run_sha256"]
    result["resume_ack_delay_ms"] = resume
    result["all_probes_observed"] = all(v == "observed" for v in result["recovery"].values())
    result["full_deep_cycle_record"] = (state == "deep_sleep" and resume is not None and
                                         result["wake_source"] != "unknown" and result["all_probes_observed"])
    return result


def blank_result():
    return {
        "schema_version": 1, "target": dict(energy.TARGET), "status": "blocked",
        "device_verified": False, "verified_deep_residency_ms": None,
        "verified_wake_delay_ms": None, "verified_recovery": dict.fromkeys(PROBES),
    }


def review(doc, power):
    checked = energy.review(power)
    fields(doc, {*CONTRACT, "kind", "runs"}, "document")
    check(all(doc[k] == v and type(doc[k]) is type(v) for k, v in CONTRACT.items() if k != "target")
          and energy.is_supported(doc["target"]) and doc["target"] == checked["target"], "contract")
    check(doc["kind"] == checked["kind"], "energy_kind")
    check(type(doc["runs"]) is list and (not doc["runs"]) == (doc["kind"] == "template"), "runs")
    energy_rows = {r["capture_id"]: r for r in power["runs"]}
    traces = {r["capture_id"]: r for r in checked["trace_summaries"]
              if r["workload"] in ("screen_off", "deep_sleep")}
    seen, sources, runs = set(), set(), []
    for row in doc["runs"]:
        fields(row, {*SOURCE_FIELDS, "energy_run_sha256", "events"}, "run_fields")
        tag = row["capture_id"]
        check(type(tag) is str and tag in traces, "missing_energy_run")
        check(tag not in seen, "duplicate_capture")
        seen.add(tag)
        result = review_run(row, energy_rows[tag], traces[tag])
        if doc["kind"] == "observation":
            source = (row["at_utc"], row["log_sha256"], row["firmware_sha256"])
            check(source not in sources, "duplicate_source")
            sources.add(source)
        runs.append(result)
    check(seen == traces.keys(), "unmatched_energy")
    runs.sort(key=lambda r: r["capture_id"])
    counts = {state: sum(r["state"] == state for r in runs) for state in STATES}
    complete = sum(r["full_deep_cycle_record"] for r in runs)
    reasons = ["manual_evidence_review" if doc["kind"] == "observation" else "no_device_evidence"]
    if complete < 2:
        reasons.append("repeated_full_cycles_missing")
    if any(not r["all_probes_observed"] for r in runs):
        reasons.append("incomplete_recovery_evidence")
    return {**blank_result(), "target": dict(checked["target"]), "record_valid": True, "kind": doc["kind"], "blocked": reasons,
            "state_counts": counts, "full_deep_cycle_records": complete,
            "trace_summaries": runs}


def render(result):
    lines = ["# O80 休眠与唤醒记录", ""]
    if not result["record_valid"]:
        return "\n".join(lines + ["输入无效，先前统计已失效。请查看同目录 JSON 的错误分类。", ""])
    labels = {"template": "空白记录，未取得实机日志", "synthetic": "仅为合成回归，所有事件及数值均为测试数据",
              "observation": "待人工复核的脱敏记录"}
    lines += ["**" + labels[result["kind"]] + "。**", "",
              f"目标为 jinghu {energy.sku_label(result['target'])}、原生 macOS 27.3 / 26C62。实机深睡时长、唤醒延迟及各项恢复结果均未知。",
              "", "## 实机恢复验收", "", "| 检查项 | 实机结论 |", "|---|---|"]
    lines += [f"| {label} | 未知 |" for label in PROBES.values()]
    if result["trace_summaries"]:
        lines += ["", "## 同轮对照", "",
                  "| 记录 | 状态 | 区间 ms | 浅睡 ms | 深睡 ms | 唤醒源 | 恢复应答延迟 ms | 时钟偏差 ms |",
                  "|---|---|---:|---:|---:|---|---:|---:|"]
        for row in result["trace_summaries"]:
            delay = row["resume_ack_delay_ms"]
            err = row["clock_error_ms"]
            if delay is None:
                delay = "无需" if row["state"] == "screen_off" else "未记录"
            lines.append(f'| {row["capture_id"]} | {STATES[row["state"]]} | {row["duration_ms"]} | '
                         f'{row["shallow_ms"]} | {row["deep_ms"]} | {row["wake_source"]} | {delay} | '
                         f'{err if err is not None else "未知"} |')
        lines += ["", "## 唤醒后分项观察", "",
                  "| 记录 | " + " | ".join(PROBES.values()) + " |", "|---|" + "---|" * len(PROBES)]
        values = {"observed": "有记录", "missing": "缺失", "no_baseline": "无基线", "failed": "异常"}
        for row in result["trace_summaries"]:
            cells = [values[row["recovery"][k]] for k in PROBES]
            lines.append("| " + row["capture_id"] + " | " + " | ".join(cells) + " |")
        lines += ["", f'深睡且各项恢复证据齐全的记录有 {result["full_deep_cycle_records"]} 条。'
                  "计数仅描述输入内容，仍需确认不同轮次及所有证据的真实性。"]
    lines += ["", "只有熄屏或低放电功率时，无法判定深睡。完整深睡要求独立驻留计数覆盖同一功耗记录的全时段。"
              "唤醒信号、系统恢复应答、可见新帧、无线链路及外设功能分别核对。", ""]
    return "\n".join(lines)


def run_file(path, energy_path, out):
    try:
        raw, paired = read_bytes(path), read_bytes(energy_path)
        result = review(parse_json(raw), parse_json(paired))
        result.update(input_sha256=digest(raw), energy_sha256=digest(paired))
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        msg = str(exc)
        if not re.fullmatch(r"(sleep|energy|json|input)\.[a-z_]+", msg):
            msg = "sleep.unreadable"
        result = {**blank_result(), "record_valid": False, "blocked": [msg]}
    publish(out, "summary", result, render(result))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path)
    ap.add_argument("--energy", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    private = args.input is not None or args.energy is not None
    out = args.out or ROOT / "reports" / ("private/sleep" if private else "sleep")
    result = run_file(args.input or ROOT/"fixtures/sleep/blank.json",
                      args.energy or ROOT/"fixtures/energy/blank.json", out)
    print("sleep", result.get("kind", "invalid"), "runs", len(result.get("trace_summaries", [])),
          "device_verified", result["device_verified"])
    return 0 if result["record_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
