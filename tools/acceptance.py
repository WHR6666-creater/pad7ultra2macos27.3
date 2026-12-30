"""Validate redacted, offline jinghu acceptance records. Never acts on a device."""
from __future__ import annotations

import argparse
import math
import re
from datetime import datetime
from pathlib import Path

if __package__:
    from .os_records import digest, parse_json, publish, read_bytes
    from . import variants
else:
    from os_records import digest, parse_json, publish, read_bytes
    import variants

# Procedures describe future evidence requirements, not actions taken by this tool.
CASES = {
    "uefi_handoff": "同一轮启动的 LiveFDT、EFI map 与最终交接记录可对应，运行时与保留区未重用",
    "cpu": "核对冷启动与再次进入系统的 CPU 拓扑及在线状态",
    "gic": "独立记录中断分发及各核事件，确认无中断风暴",
    "timer": "核对计时器和单调时钟，测量前后无逆跳",
    "logs": "早期日志可连续关联到 XNU，导出只保留脱敏副本",
    "ufs_read_only": "只核对授权的只读样本摘要，保留无写请求的证据",
    "native_xnu": "O80 直接启动 ARM64 XNU，构建为 macOS 27.3 / 26C62",
    "memory_stability": "比对保留区、接管页与重复冷启动及负载记录，核查无别名、越界或异常复位",
    "memory_10gib": "稳定性成立后，XNU 实际接管量至少 10 GiB，运行期空闲量另记",
    "memory_11gib": "稳定性成立后，XNU 实际接管量至少 11 GiB，运行期空闲量另记",
    "gop": "全屏色块与边缘可见，亮屏稳定，记录像素格式、步幅、物理方向",
    "oled_native": "显示链路确认 OLED 3200×2136，四角与色序正确",
    "windowserver": "WindowServer 进入本机桌面，前后台切换可重复",
    "touch_goodix": "GT7997F 经 HID 输出双触点、边缘、抬起与旋转，核对重复触点",
    "pogo_keyboard": "键盘盖连接、断开、重连与中文输入均有事件",
    "wifi_mt6639": "MT6639 无线连接、传输与重连，记录脱敏丢包统计",
    "bluetooth_keyboard": "蓝牙键盘可重连，连续输入与修饰键释放正确",
    "bluetooth_mouse": "蓝牙鼠标重连后指针、滚轮及按键无卡滞",
    "g925_metal": "G925 提交、完成及呈现证据能对应，单独核对 WindowServer 硬件合成",
    "display_120hz": "稳定显示后用扫描输出或硬件 VSYNC 时间序列核对 120 Hz，排除触摸采样与软件计时",
    "audio": "本地播放、静音及音量恢复无异常，记录实际输出路径",
    "deep_sleep": "区分熄屏与深睡，记录电源状态和睡眠前后电量",
    "wake": "多次唤醒后分别核对画面、输入、网络与时钟恢复",
    "word_zh_input": "Word 中文组合输入、选词、标点与段落编辑无错位",
    "word_save": "本地测试副本保存并重开，核对中文、字体及分页",
    "pdf_zoom": "论文 PDF 连续缩放、翻页与返回原页，检查文字和图像",
    "chatgpt_login": "ChatGPT 桌面版独立核对授权登录及重启后的会话状态",
    "chatgpt_message": "ChatGPT 桌面版单独核对测试消息的发送与接收，不保留内容",
    "codex_cli": "Codex CLI 在隔离示例目录核对本地工作与退出状态",
    "codex_desktop": "Codex 桌面版可打开本地示例工程和任务视图",
    "computer_use": "单独核对跨应用授权、可见操作范围及撤销后的拒绝结果",
    "clash_system_proxy": "Clash Verge Rev 单独核对系统代理生效与恢复记录",
    "clash_tun": "Clash Verge Rev 单独核对 TUN 路由、DNS 和关闭后的恢复记录",
}
TARGET = {
    "board": "O80", "device": "jinghu", "ram_sku_gb": 12, "storage_sku_gb": 512,
    "soc": "XRING O1", "execution": "native XNU", "arch": "arm64",
    "ProductVersion": "27.3", "ProductBuildVersion": "26C62",
}
SUPPORTED_TARGETS = tuple(dict(TARGET, ram_sku_gb=r, storage_sku_gb=s) for r, s in variants.PAIRS)


def is_supported(target):
    return (type(target) is dict and target in SUPPORTED_TARGETS and
            all(type(target[k]) is type(v) for k, v in TARGET.items()))


def sku_label(target):
    return f"{target['ram_sku_gb']} GB + " + ("1 TB" if target['storage_sku_gb'] == 1024 else "512 GB")


# Nameplate values classify the adapter and never supply negotiated or measured power.
ADAPTERS = {
    "xiaomi_120": ("小米原装 120 W", ("unknown", "USB-A", "USB-C")),
    "huawei_100_a": ("华为 100 W 融合口全能充 USB-A", ("USB-A",)),
    "huawei_100_c": ("华为 100 W 融合口全能充 USB-C", ("USB-C",)),
}
UNKNOWN = "unknown"
LABELS = ("adapter_model", "cable", "protocol", "negotiated_mode")
MEASURES = ("input_v", "input_a", "battery_w", "battery_temp_c", "charge_pct")
META = ("at_utc", "log_sha256", "firmware_sha256")
STEPS = ("case", "observed", "repetitions", *META)
POWER = ("adapter", "port", *LABELS, *MEASURES, *META)


def template():
    return {
        "schema_version": 1, "kind": "template", "target": TARGET.copy(),
        "protection_policy": "oem_unchanged", "observations": [],
        "power": [
            {**dict.fromkeys(POWER, UNKNOWN), "adapter": key, "port": ports[0]}
            for key, (_, ports) in ADAPTERS.items()
        ],
    }


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _nonempty_id(value):
    return (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+()/-]{0,47}", value)
            and ".." not in value and "//" not in value)


def _provenance(row, prefix):
    for key in META[1:]:
        value = row[key]
        _require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)
                 and len(set(value)) > 1, prefix + "." + key)
    stamp = row["at_utc"]
    _require(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", stamp),
             prefix + ".at_utc")
    try:
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ValueError(prefix + ".at_utc") from None


def _power(row, kind):
    _require(isinstance(row, dict) and set(row) == set(POWER), "power.fields")
    adapter = row["adapter"]
    _require(isinstance(adapter, str) and adapter in ADAPTERS, "power.adapter")
    _require(row["port"] in ADAPTERS[adapter][1], "power.port")
    if kind == "template":
        _require(all(row[k] == UNKNOWN for k in (*LABELS, *MEASURES, *META)), "template.measured")
    else:
        _provenance(row, "power")
    for key in LABELS:
        _require(_nonempty_id(row[key]), "power." + key)
    for key in MEASURES:
        value = row[key]
        if value == UNKNOWN:
            continue
        _require(type(value) in (int, float) and abs(value) <= 1e308 and math.isfinite(value), "power." + key)
        if key in ("input_v", "input_a"):
            _require(value >= 0, "power." + key)
        elif key == "charge_pct":
            _require(0 <= value <= 100, "power.charge_pct")
    watts = UNKNOWN
    if UNKNOWN not in (row["input_v"], row["input_a"]):
        watts = float(row["input_v"]) * float(row["input_a"])
        _require(math.isfinite(watts), "power.input_w")
        watts = round(watts, 6)
    missing = [key for key in ("port", *LABELS, *MEASURES) if row[key] == UNKNOWN]
    return {
        **row, "input_w": watts, "missing": missing, "level": "planned",
        "blocked": ["no_device_evidence" if kind != "observation" else "manual_log_review_required"],
    }


def validate(doc):
    _require(isinstance(doc, dict) and set(doc) == set(template()), "record.fields")
    _require(type(doc["schema_version"]) is int and doc["schema_version"] == 1, "record.schema")
    kind = doc["kind"]
    _require(kind in ("template", "synthetic", "observation"), "record.kind")
    _require(is_supported(doc["target"]), "record.target")
    _require(doc["protection_policy"] == "oem_unchanged", "record.protection_policy")
    _require(isinstance(doc["observations"], list) and isinstance(doc["power"], list), "record.lists")
    if kind == "template":
        _require(not doc["observations"], "template.observations")
    else:
        _require(doc["observations"] or doc["power"], "record.empty")
    seen, traces = {}, set()
    for obs in doc["observations"]:
        _require(isinstance(obs, dict) and set(obs) == set(STEPS), "observation.fields")
        name = obs["case"]
        _require(isinstance(name, str) and name in CASES, "observation.case")
        _require(obs["observed"] in ("met", "not_met", "inconclusive"), "observation.result")
        _require(type(obs["repetitions"]) is int and obs["repetitions"] > 0, "observation.repetitions")
        _provenance(obs, "observation")
        key = (name, obs["at_utc"], obs["log_sha256"])
        _require(key not in traces, "observation.duplicate")
        traces.add(key)
        seen.setdefault(name, []).append(obs)
    power = [_power(row, kind) for row in doc["power"]]
    if kind == "template":
        _require(sorted(r["adapter"] for r in power) == sorted(ADAPTERS), "template.adapter_set")
    stamps = [(r["adapter"], r["at_utc"]) for r in power]
    _require(len(stamps) == len(set(stamps)), "power.duplicate")
    cases = []
    for name, procedure in CASES.items():
        rows = seen.get(name, [])
        blockers = ["no_device_evidence"] if not rows or kind != "observation" else ["manual_log_review_required"]
        if any(r["observed"] != "met" for r in rows):
            blockers.append("negative_or_inconclusive_record")
        if rows and max(r["repetitions"] for r in rows) < 2:
            blockers.append("repeat_required")
        cases.append({"case": name, "procedure": procedure, "level": "planned",
                      "blocked": blockers, "observations": rows})
    return {
        "schema_version": 1, "kind": kind, "target": doc["target"].copy(), "record_valid": True,
        "status": "blocked", "device_verified": False, "protection_policy": "oem_unchanged",
        "cases": cases, "power": power,
    }


def render(data):
    lines = ["# Jinghu 实机验收与功耗记录", ""]
    if not data["record_valid"]:
        return "\n".join([*lines, "输入无效，本次记录已阻断。", ""])
    lines += [
        f"输入为 {data['kind']}，共 {len(data['cases'])} 项。所有项目均待实机核验。",
        f"目标为 O80 {sku_label(data['target'])} 原生 macOS 27.3 正式版 26C62。下表仅列验收标准，未执行设备、账户或网络操作。", "",
        "| 项目 | 待核内容 | 等级 | 阻断原因 |", "| --- | --- | --- | --- |",
    ]
    for row in data["cases"]:
        lines.append(f"| {row['case']} | {row['procedure']} | {row['level']} | {', '.join(row['blocked'])} |")
    lines += ["", "## 充电观测", "",
              "华为 HW-200500C02 的 USB-C 最低兼容要求为固定 PD、PPS 中至少一种稳定充电。"
              "两种协议的 65 W（20 V × 3.25 A）均可作为快充目标，另核 20 V × 3 A。12 V × 5 A 超出这两种协议的公开档位。充电器端声明、实际协商、USB 读数和电池端分别验收。", "",
              "分别保留厂商标称值、输入端电压与电流乘积、电池端有符号功率。不得以标称值补录实际功率。保留原厂温控与保护。"]
    for adapter, (label, _) in ADAPTERS.items():
        lines += ["", f"### {label}", "",
                  "| UTC | 型号 | 端口 | 线材 | 协议 | 档位 | 输入 V | 输入 A | 输入 W | 电池 W | 电池温度 °C | 电量 % |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for row in data["power"]:
            if row["adapter"] == adapter:
                cols = ("at_utc", "adapter_model", "port", "cable", "protocol", "negotiated_mode",
                        "input_v", "input_a", "input_w", "battery_w", "battery_temp_c", "charge_pct")
                lines.append("| " + " | ".join(str(row[k]) for k in cols) + " |")
    return "\n".join(lines) + "\n"


def run(path, out):
    try:
        raw = read_bytes(path)
        data = validate(parse_json(raw))
        data["input_sha256"] = digest(raw)
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        error = str(exc)
        if not re.fullmatch(r"(?:record|template|observation|power|input|json)\.[a-z_]+", error):
            error = "input.unreadable"
        data = {"status": "blocked", "record_valid": False, "device_verified": False, "blocked": [error]}
    publish(out, "acceptance", data, render(data))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("fixtures/acceptance/template.json"))
    parser.add_argument("--out", type=Path, default=Path("reports/acceptance"))
    args = parser.parse_args()
    result = run(args.input, args.out)
    print("record_valid", result["record_valid"], "device_verified", False, "cases", len(result.get("cases", [])))
    return 0 if result["record_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
