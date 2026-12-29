"""O80 offline replay of a redacted display and input timeline.

No OS event injection, GUI initialization, GPU work, device commands or MMIO.
Only the supplied observations are correlated. Nothing is promoted to a
device-verified result, regardless of trace quality.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import energy_audit as energy, gop, gop_handoff, input_replay as touch
    from .desk_replay_input import replay_inputs, correlate
    from .desk_replay_scan import DAY, fields, integer, panels, display_epoch, require, vector
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import energy_audit as energy
    import gop
    import gop_handoff
    import input_replay as touch
    from desk_replay_input import replay_inputs, correlate
    from desk_replay_scan import DAY, fields, integer, panels, display_epoch, require, vector
    from os_records import digest, parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures/desk-replay"
REPORT = ROOT / "reports/desk-replay"
CONTRACT = {"schema_version": 1, "clock": "elapsed_including_suspend_ns", "target": energy.TARGET}
CAPTURE_FIELDS = {"capture_id", "at_utc", "log_sha256", "firmware_sha256", "handoff",
                  "boot", "panel_build_id", "sensor", "input_format", "cover_format",
                  "tuning", "epochs"}
SEG_FIELDS = {"capture_id", "epoch", "transition", "suspension_ns", "begin_ns", "end_ns",
              "mode_hz", "rotation", "touch_rotation", "desktop_px", "application",
              "scan_source", "compositor", "scans", "te", "presents", "touch", "cover", "receipts"}
GATES = {
    "gop_visible": "GOP 亮屏", "windowserver": "WindowServer 桌面", "oled_native": "OLED 原生分辨率",
    "gpu_composition": "G925 硬件合成", "scan_60": "物理扫描 60 Hz", "scan_120": "物理扫描 120 Hz",
    "unique_120": "每秒 120 个不同提交上屏", "touch": "GT7997F 触控", "cover": "WN8030 键盘盖",
    "resume": "唤醒后恢复", "app_input": "应用接收输入",
}


def validate_handoff(capture, kind, mirror):
    payload = capture["handoff"]
    fields(payload, {"gop", "memory"}, "handoff")
    video = payload["gop"]
    fields(video, {"board", "build", "device", "kind", "mode", "capture_id", "firmware"}, "gop")
    expected = "synthetic" if kind == "synthetic" else "capture"
    require(video["kind"] == expected and video["device"] == "jinghu" and video["build"] == "26C62"
            and video["board"] == "O80" and video["capture_id"] == capture["capture_id"], "handoff_identity")
    fw = "synthetic-desk" if kind == "synthetic" else capture["firmware_sha256"]
    require(video["firmware"] == fw, "firmware")
    mode = video["mode"]
    layout = gop.inspect(video)
    require((mode["width"], mode["height"]) == (touch.WIDTH, touch.HEIGHT)
            and layout["logical_format"] == "BGRX8", "landscape_gop")
    if mirror:
        mirror.gop(mode, layout["layout"])
    mem = payload["memory"]
    if mem is not None:
        require(type(mem) is dict and mem.get("installed_bytes") == 12 << 30, "memory_sku")
        require(all(mem.get(k) == video[k] for k in
                    ("kind", "capture_id", "firmware", "device", "board", "build")), "memory_identity")
        layout = gop_handoff.check(payload)
    boot = capture["boot"]
    fields(boot, {"gop_visible_ns", "exit_boot_services_ns", "windowserver_ready_ns"}, "boot_fields")
    visible, exit_bs, ws = (boot[k] for k in ("gop_visible_ns", "exit_boot_services_ns", "windowserver_ready_ns"))
    require(integer(exit_bs, 1, DAY) and (visible is None or integer(visible, 0, exit_bs - 1))
            and (ws is None or integer(ws, exit_bs + 1, DAY)), "boot_order")
    return {"format": layout["logical_format"], "layout": layout["layout"],
            "memory_crosscheck": "consistent" if mem is not None else "not_provided",
            "page_sizes": layout.get("page_sizes_checked"), "map_authorized": False,
            "gop_visibility_recorded": visible is not None, "windowserver_recorded": ws is not None}


def series_digest(seg, key):
    # Bind the declared producer stream to its run and epoch; this is an
    # integrity check, not proof of origin or real hardware.
    core = {k: seg[k] for k in ("capture_id", "epoch", "begin_ns", "end_ns")}
    core[key] = seg[key]
    return digest(json.dumps(core, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8"))


def transition(seg, previous, number, cap, kind):
    observed = kind == "observation"
    fields(seg, SEG_FIELDS | ({"series_sha256"} if observed else set()), "epoch_fields")
    if observed:
        streams = ("scans", "te", "presents", "touch", "cover", "receipts")
        fields(seg["series_sha256"], streams, "series_manifest")
        require(all(series_digest(seg, k) == seg["series_sha256"][k] for k in streams),
                "series_digest")
    require(seg["capture_id"] == cap["capture_id"] and integer(seg["epoch"]) and seg["epoch"] == number,
            "epoch_identity")
    angle = seg["rotation"]
    require(integer(angle) and angle in gop.ROTATIONS and integer(seg["touch_rotation"])
            and seg["touch_rotation"] == angle, "touch_rotation")
    start, end = seg["begin_ns"], seg["end_ns"]
    ws = cap["boot"]["windowserver_ready_ns"]
    after = ws if ws is not None else cap["boot"]["exit_boot_services_ns"] + 1
    require(integer(start, after, DAY) and integer(end, start + 1, DAY), "epoch_span")
    if ws is None:
        require(not (seg["presents"] or seg["receipts"]), "desktop_missing")
    cause, pause = seg["transition"], seg["suspension_ns"]
    if previous is None:
        require(cause == "start" and pause is None and
                angle == cap["handoff"]["gop"]["mode"]["rotation"], "first_epoch")
    else:
        last = previous["end_ns"]
        require(start > last, "overlap")
        if cause == "resume":
            require(vector(pause, 2) and integer(pause[0], last, start - 1)
                    and integer(pause[1], pause[0] + 1, start), "suspend_order")
        else:
            require(pause is None, "unexpected_suspend")
            rotated = angle != previous["rotation"]
            switched = previous["mode_hz"] != seg["mode_hz"]
            require((cause == "rotate" and rotated and not switched) or
                    (cause == "mode_switch" and switched and not rotated), "epoch_transition")


def base():
    return {"schema_version": 1, "status": "blocked", "device_verified": False,
            "verified": dict.fromkeys(GATES), "target": dict(energy.TARGET),
            "map_authorized": False, "darwin_hid_live": False}


def review(doc, mirror=None):
    fields(doc, {*CONTRACT, "kind", "capture"}, "schema")
    require(all(doc[k] == v and type(doc[k]) is type(v) for k, v in CONTRACT.items())
            and all(type(doc["target"][k]) is type(v) for k, v in energy.TARGET.items()), "contract")
    kind, cap = doc["kind"], doc["capture"]
    require(kind in ("template", "synthetic", "observation") and
            (kind == "template") == (cap is None), "kind")
    result = {**base(), "kind": kind, "record_valid": True, "epochs": [], "handoff": None,
              "blocked": ["manual_review" if kind == "observation" else "no_device_evidence"]}
    if cap is None:
        return result
    require(mirror is None or kind == "synthetic", "mirror_synthetic_only")
    fields(cap, CAPTURE_FIELDS, "capture_fields")
    energy.check_source(cap, kind)
    require(cap["sensor"] == "GT7997F" and cap["input_format"] == "residual-u16-51x76-v1", "sensor")
    expected = "wn8030-rx68-subset-v1" if kind == "synthetic" else "wn8030-redacted-test-v1"
    require(cap["cover_format"] == expected, "cover_format")
    fields(cap["tuning"], {"threshold", "min_area", "max_area", "max_jump_px"}, "tuning")
    touch.Tuning(rotation=0, **cap["tuning"])
    result["handoff"] = validate_handoff(cap, kind, mirror)
    matrix = panels()
    panel_id = cap["panel_build_id"]
    require(panel_id is None or (integer(panel_id, 0, 255)
            and f"0x{panel_id:02X}" in matrix["selection"]), "panel_id")
    epochs = cap["epochs"]
    require(type(epochs) is list and len(epochs) <= 64 and (not epochs or panel_id is not None), "epochs")
    previous = None
    for number, seg in enumerate(epochs, 1):
        transition(seg, previous, number, cap, kind)
        display, submitted, scanned = display_epoch(seg, matrix, panel_id)
        if mirror:
            mirror.scan(seg, display)
        inputs, pending, cutoffs = replay_inputs(seg, cap["tuning"], kind, mirror)
        application = correlate(seg, pending, submitted, scanned, cutoffs)
        result["epochs"].append({"epoch": number, "transition": seg["transition"],
                                 "display": display, "input": inputs, "application": application})
        previous = seg
    return result


def fmt(value, unit=1):
    return "未知" if value is None else f"{value/unit:g}"


def rate(series):
    return fmt(series["rate_millihz"], 1000) if series else "未知"


def render(result):
    lines = ["# O80 桌面与输入重放", ""]
    if not result["record_valid"]:
        return "\n".join(lines + ["记录未通过校验，旧结果失效。请查阅同目录 JSON 的错误类别。", ""])
    labels = {"template": "空白记录，没有实机证据", "synthetic": "全部为合成数据，仅检查程序行为",
              "observation": "脱敏观测记录，待独立复核"}
    lines += ["**" + labels[result["kind"]] + "。**", "",
              "目标为 jinghu 12 GB + 512 GB，原生 macOS 27.3 / 26C62。", "",
              "| 验收项 | 实机结论 |", "|---|---|"]
    lines += [f"| {label} | 未知 |" for label in GATES.values()]
    if result["handoff"]:
        b = result["handoff"]
        visible = "已提供" if b["gop_visibility_recorded"] else "缺失"
        ws = "已提供" if b["windowserver_recorded"] else "缺失"
        mem = "已对照保留区" if b["page_sizes"] else "未提供内存记录"
        lines += ["", f'记录中的 GOP 为 {b["format"]}，{mem}。亮屏时间{visible}，WindowServer 时间{ws}。']
    if result["epochs"]:
        lines += ["", "## 分段时序", "",
                  "| 段 | 切换 | 模式 Hz | TE Hz | 扫描记录 Hz | 不同提交帧每秒 | 触控报告 Hz | 重复画面 | 未扫描提交 | 扫描序号缺口 | GPU 完成关联 |",
                  "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        names = {"start": "启动", "rotate": "旋转", "mode_switch": "切换刷新率", "resume": "唤醒"}
        for r in result["epochs"]:
            d, i = r["display"], r["input"]
            c = d["scan"] or {}
            lines.append(f'| {r["epoch"]} | {names[r["transition"]]} | {d["mode_hz"]} | {rate(d["te"])} | '
                         f'{rate(d["scan"])} | {fmt(d["presentation_millihz"], 1000)} | {rate(i["touch_reports"])} | '
                         f'{fmt(c.get("repeated_frames") if d["tagged_scanned"] else None)} | {fmt(d["skipped_presentations"])} | '
                         f'{fmt(c.get("missing"))} | {d["matched_gpu_completions"]}/{d["tagged_scanned"]} |')
        lines += ["", "扫描记录频率按实际收到的记录计算。缺序、周期异常或与其他来源时刻完全重复时，保留不同提交速率和丢帧数量为未知。"
                  "面板 TE 和触控报告都不能替代物理扫描证据。", "", "## 输入与应用", "",
                  "| 段 | 方向 | 逻辑桌面 | 事件 | 主动释放 | 应用回执 | 坐标不符 | 最大单轴差 px | 回执中位 ms | 关联扫描中位 ms |",
                  "|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
        for r in result["epochs"]:
            a, i = r["application"], r["input"]
            w, h = i["desktop_px"]
            ack = (a["input_to_receipt_ns"] or {}).get("median")
            linked = (a["input_to_first_linked_scan_ns"] or {}).get("median")
            lines.append(f'| {r["epoch"]} | {i["rotation"]}° | {w}×{h} | {i["logical_events"]} | '
                         f'{sum(i["forced_releases"].values())} | {a["application"]} {a["receipts"]} | '
                         f'{a["coordinate_differences"]}/{a["compared_points"]} | {fmt(a["max_axis_error_px"])} | '
                         f'{fmt(ack, 1e6)} | {fmt(linked, 1e6)} |')
    lines += ["", "GOP 参数、亮屏、桌面、GPU 合成、物理刷新与应用输入分别验收。"
              "时间关联无法证明操作已生效或画面已经到达用户眼睛。", ""]
    return "\n".join(lines)


def run_file(path, out):
    try:
        raw = read_bytes(path)
        result = review(parse_json(raw))
        result["input_sha256"] = digest(raw)
    except (ValueError, TypeError, RecursionError, OSError, OverflowError, KeyError, IndexError) as exc:
        why = str(exc)
        if not re.fullmatch(r"(?:desk\.|json\.|input\.|energy\.)?[a-zA-Z_0-9]{1,60}", why):
            why = "desk.input_error"
        result = {**base(), "record_valid": False, "blocked": [why]}
    publish(out, "summary", result, render(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    path = args.input or FIX / "blank.json"
    dest = args.out or (ROOT / "reports/private/desk-replay" if args.input else REPORT)
    if path.resolve() in ((dest / "summary.json").resolve(), (dest / "summary.md").resolve()):
        parser.error("separate input and report required")
    result = run_file(path, dest)
    print("desktop", result.get("kind", "invalid"), "epochs", len(result.get("epochs", [])),
          "device_verified", result["device_verified"])
    return 0 if result["record_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
