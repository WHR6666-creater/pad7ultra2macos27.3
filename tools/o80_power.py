"""O80 source evidence only. Narrow text extraction from verified files, not a DT compiler."""

from pathlib import Path
import json
import re
import sys
import subprocess
from decimal import Decimal

if __package__:
    from . import refresh_20261229 as lock
    from . import pps_audit as pd
    from .os_records import publish, digest
    from .source_memory import O80
else:
    import refresh_20261229 as lock
    import pps_audit as pd
    from os_records import publish, digest
    from source_memory import O80

ROOT = lock.ROOT
REPORT = ROOT / "reports/power"
THERMAL_DOC = "https://docs.kernel.org/driver-api/thermal/power_allocator.html"
REVIEW = "https://www.notebookcheck.net/The-best-Android-tablet-isn-t-from-Samsung-Xiaomi-Pad-7-Ultra-review.1043674.0.html"
CABLE = "https://www.chongdiantou.com/archives/357521.html"
# Transcribed comparison values from the cited Android review. Different test
# regimes, not rail data and not input to any charger or governor.
ANDROID = dict(
    source=REVIEW,
    os="Android",
    device="Xiaomi Pad 7 Ultra",
    idle_min_avg_max_mw=[4500, 4800, 5200],
    load_avg_max_mw=[11900, 15700],
    brightness_cd_m2=150,
    idle_at_brightness_mw=5260,
    geekbench55_at_brightness_mw=15400,
    web_minutes_at_brightness=1281,
    video_minutes_at_brightness=1305,
)
SOC = "xring-dts/O1/soc/"


def need(cond, reason):
    if not cond:
        raise ValueError("power." + reason)


def strip_comments(s):
    rx = r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/'
    return re.sub(
        rx, lambda m: m[0] if m[0].startswith('"') else re.sub(r"[^\n]", " ", m[0]), s, flags=re.S
    )


def single(pattern, data):
    matches = list(re.finditer(pattern, data, re.M))
    need(len(matches) == 1, "expected_unique_field")
    return matches[0]


def node(data, name):
    m = single(r"^[ \t]*" + re.escape(name) + r"\s*\{", data)
    depth = 1
    for match in re.finditer(r'"(?:\\.|[^"\\])*"|[{}]', data[m.end() :]):
        depth += int(match[0] == "{") - int(match[0] == "}")
        if not depth:
            return data[m.end() : m.end() + match.start()]
    raise ValueError("power.open_node")


def own(data):
    """Blank all nested nodes before searching for direct properties."""
    chars = list(data)
    depth = 0
    start = None
    for mat in re.finditer(r'"(?:\\.|[^"\\])*"|[{}]', data):
        if mat[0] == "{":
            if depth == 0:
                start = mat.start()
            depth += 1
        elif mat[0] == "}":
            need(depth > 0, "stray_close")
            depth -= 1
            if depth == 0:
                chars[start : mat.end()] = re.sub(r"[^\n]", " ", data[start : mat.end()])
    need(depth == 0, "unclosed_child")
    return "".join(chars)


def prop(data, key):
    return single(r"^[ \t]*" + re.escape(key) + r"\s*=\s*([^;]+);", own(data))[1].strip()


def active_if_present(data):
    if re.search(r"^[ \t]*status\s*=", own(data), re.M):
        need(prop(data, "status") in ('"okay"', '"ok"'), "inactive_node")


def value(data, key):
    s = prop(data, key)
    need(re.fullmatch(r"<\s*(?:[0-9]+|0x[\da-fA-F]+)\s*>", s), "single_unsigned_cell")
    v = int(s[1:-1].strip(), 0)
    need(0 <= v < 2**32, "cell_overflow")
    return v


def enabled(data, name):
    section = node(data, name)
    need(prop(section, "status") == '"okay"', "inactive_node")
    return section


def charge(main, base, over):
    main, base, over = map(strip_comments, (main, base, over))
    pos = [
        single(r'^\s*#include\s+"' + re.escape(f) + '"', main).start()
        for f in ("o80_pad_charger_mca_overlay.dtsi", "o80_pad_charger_overlay.dtsi")
    ]
    need(pos[0] < pos[1], "include_order")
    names = ("mca_protocol_pd_class", "mca_strategy_quick_charge")
    lineage = {}
    for label in names:
        b = node(base, label + ": " + label)
        o = enabled(over, "&" + label)
        need(prop(b, "status") == '"disabled"', "base_enabled")
        need(not re.search(r"^[ \t]*&" + label + r"\s*\{", main, re.M), "later_override")
        lineage[label] = dict(
            disabled_base_max_power=value(b, "max_power"),
            enabled_overlay_max_power=value(o, "max_power"),
        )
    battery = enabled(over, "&strategy_fg")
    cp = enabled(over, "&mca_platform_cp")
    master = enabled(over, "sc8577@65")
    manager = node(over, "xm_subpmic_sc6601a_pd")
    active_if_present(manager)
    need(prop(manager, "compatible") == '"southchip,sc660x"', "unrecognized_pd_controller")
    enabled(over, "&mca_strategy_pd_auth")
    sink = node(manager, "pd-data")
    active_if_present(sink)
    need(
        prop(battery, "model-name") == '"O80_12000mah_120w"'
        and prop(cp, "cp-dir-list") == '"cp_master"'
        and value(cp, "cp-num") == 1
        and prop(master, "compatible") == '"sc8577_master"',
        "board_identity",
    )
    need(value(sink, "pd,sink-pdo-size") == 1, "sink_count")
    word = value(sink, "pd,sink-pdo-data")
    pdo = pd.decode(word)
    need(pdo and pdo[0] == 1, "sink_unexpected")
    return dict(
        label_overrides=lineage,
        battery_name=prop(battery, "model-name").strip('"'),
        design_mah=value(battery, "charge-full-design"),
        adapt_power_raw=value(battery, "adapt_power"),
        cp_num=value(cp, "cp-num"),
        cp_master=prop(master, "compatible").strip('"'),
        pd_controller=prop(manager, "compatible").strip('"'),
        default_sink_pdo=hex(word),
        charging_policy_raw=hex(value(sink, "pd,charging_policy")),
        auth_strategy_enabled=True,
        default_sink_fixed_mv=pdo[1],
        default_sink_fixed_ma=pdo[3],
        pps_taper_fcc_thr_raw=value(
            enabled(over, "&mca_strategy_quick_charge"), "pps_taper_fcc_thr"
        ),
        maximum_third_party_pps_w=None,
        pps_contract_verified=False,
        interpretation="static selected includes, runtime overlays and policy unknown",
    )


def thermal(basic, base, overlay):
    basic, base, overlay = map(strip_comments, (basic, base, overlay))
    single(r'^\s*#include\s+"O1_thermal\.dtsi"', basic)
    need(not re.search(r"\bsustainable-power\s*=", overlay), "power_override")
    output = {}
    for zone, trip in (
        ("soc-thermal", "target: trip-point1"),
        ("shell-thermal", "shell_target: trip-point1"),
    ):
        part = node(base, zone)
        output[zone] = dict(
            sustainable_power_mw=value(part, "sustainable-power"),
            target_mc=value(node(part, trip), "temperature"),
        )
    links = {}
    for zone, ref, devices in (
        ("shell-thermal", "shell_target", ["CPU0", "CPU2", "CPU4", "CPU8"]),
        ("gpu-ss-max", "gpu_trip1", ["gpufreq"]),
        ("cpub-pause", "cpubpause_trip2", ["cpu8_pause", "cpu9_pause"]),
        ("soc-hp", "sochp_trip2", ["cpu8_hotplug", "cpu9_hotplug", "gpu_hotplug"]),
    ):
        section = node(node(overlay, zone), "cooling-maps")
        observed = re.findall(r"\btrip\s*=\s*<&([\w]+)>", section)
        need(observed and set(observed) == {ref}, "cooling_trip")
        refs = [
            n
            for line in re.findall(r"\bcooling-device\s*=\s*<([^;]+)>;", section)
            for n in re.findall(r"&(\w+)", line)
        ]
        need(refs == devices, "cooling_devices")
        match = single(r"^\s*" + re.escape(ref) + r":\s*(\S+)\s*\{", base)
        threshold = value(node(base, ref + ": " + match[1]), "temperature")
        links[zone] = dict(devices=refs, source_trip=ref, trip_mc=threshold)
    return dict(
        estimated_zones=output,
        cooling_maps=links,
        governor_active=None,
        measured_soc_wall_w=None,
        doc=THERMAL_DOC,
    )


def budgets(mah, nominal_mv):
    need(
        type(mah) is int
        and 0 < mah <= 100000
        and type(nominal_mv) is int
        and 2500 <= nominal_mv <= 5000,
        "battery_units",
    )
    wh = Decimal(mah * nominal_mv) / 1000000
    return dict(
        evidence="comparison only, nominal model; no battery measurement",
        nominal_wh=float(wh),
        reported_1s_equivalent_mah=mah,
        reference_1s_mv=nominal_mv,
        full_nominal_mean_w={str(h): float(wh / h) for h in (6, 8, 10, 12)},
        with_10pct_reserve_mean_w={str(h): float(wh * Decimal("0.90") / h) for h in (6, 8, 10, 12)},
        actual_usable_wh=None,
        actual_runtime_h=None,
        actual_mean_w=None,
    )


def compatibility(chg, source):
    """Intersection only. The WoA guard is a reference, not a device state."""
    ma = int(single(r"^#define O1BATT_MAX_SAFE_ICL_MA[ \t]+(\d+)U", source)[1])
    mv = int(single(r"^#define O1BATT_MAX_SAFE_PDO_MV[ \t]+(\d+)U", source)[1])
    need(
        "if (supply_type != 0U) continue;" in source
        and "if (mv < 4500U || mv > O1BATT_MAX_SAFE_PDO_MV) continue;" in source,
        "different_woa_policy",
    )
    need(5000 <= mv <= 5500 and 0 < ma <= 3000, "woa_policy")
    need(chg["default_sink_fixed_mv"] == 5000, "different_o80_sink")
    shared = min(chg["default_sink_fixed_ma"], ma, pd.FIXED[5000])
    return dict(
        woa_fixed_ceiling_mv=mv,
        woa_icl_ceiling_ma=ma,
        woa_ignores_apdo=True,
        woa_allows_20v=False,
        source_at_5v_ma=pd.FIXED[5000],
        static_sink_ma=chg["default_sink_fixed_ma"],
        common_fixed_mv=5000,
        common_ma=shared,
        common_mw=5 * shared,
        can_assert_device_compatibility=False,
        known_65w_receiver=False,
        device_verified=False,
    )


def extract():
    bases = [i for i in json.loads(lock.LOCK.read_text("utf8")) if i["slug"] == lock.MI]
    need(len(bases) == 1, "micode_baseline")
    baseline = bases[0]
    more = {
        s: lock.verify_selection(s, lock.TIPS[s]["sha"]) for s in (lock.MI, lock.WIN, lock.COMMON)
    }
    need(baseline["resolved_sha"] == more[lock.MI]["resolved_sha"], "two_micode_revisions")
    citations = {}

    def source(row, path, key, anchor):
        b = (lock.snapshot(row) / path).read_bytes()
        need(digest(b) == row["files"][path], "source_digest")
        s = b.decode("utf-8-sig")
        i = single(anchor, s).start()
        line = 1 + s[:i].count("\n")
        citations[key] = dict(
            path=path,
            slug=row["slug"],
            sha256=digest(b),
            commit=row["resolved_sha"],
            line=line,
            url=row["url"] + "/blob/" + row["resolved_sha"] + "/" + path + "#L" + str(line),
        )
        return s

    main = source(
        baseline,
        O80 + "o80_pad_overlay.dtso",
        "order",
        r'^#include "o80_pad_charger_mca_overlay\.dtsi"',
    )
    mca = source(
        baseline, O80 + "o80_pad_charger_mca_overlay.dtsi", "base", r"^\s*mca_protocol_pd_class:"
    )
    over = source(baseline, O80 + "o80_pad_charger_overlay.dtsi", "board", r"^&mca_platform_cp \{")
    board_thermal = source(
        baseline, O80 + "o80_pad_thermal_overlay.dtsi", "mapped", r"^[ \t]*shell-thermal \{"
    )
    basic = source(more[lock.MI], SOC + "O1_basic.dts", "include", r'^#include "O1_thermal\.dtsi"')
    thermal_base = source(
        more[lock.MI], SOC + "O1_thermal.dtsi", "thermal", r"^[ \t]*soc-thermal \{"
    )
    batt = source(
        more[lock.WIN], "drivers/battery/o1batt_core.h", "battery", r"^#define O1BATT_NOMINAL_1S_MV"
    )
    source(more[lock.WIN], "drivers/battery/o1batt_core.h", "win_pd", r"^/\* Safe PDO selector:")
    other = source(
        more[lock.COMMON],
        "drivers/XringPower/XringChargePumpCore.h",
        "violin",
        r"^#define XRING_CP_STAGE2_DIV4_MAX_IBUS_MA",
    )
    st = charge(main, mca, over)
    v1, v2 = [
        int(single(r"^#define O1BATT_NOMINAL_" + s + r"S_MV[ \t]+(\d+)U", batt)[1])
        for s in ("1", "2")
    ]
    need(v2 == 2 * v1 and st["design_mah"] == 12000, "capacity_basis")
    need("Dual-SC8585" in other and "O81A" in other, "reference_only")
    compared = dict(
        board="O81A",
        charge_pump="Dual-SC8585",
        stage2_div4_ma=int(single(r"^#define XRING_CP_STAGE2_DIV4_MAX_IBUS_MA\s+(\d+)u", other)[1]),
        copy_allowed=False,
    )
    return dict(
        device_verified=False,
        kind="static-and-public-comparison",
        source_anchors=citations,
        charge=st,
        compatibility=compatibility(st, batt),
        other_board=compared,
        thermal=thermal(basic, thermal_base, board_thermal),
        budgets=budgets(st["design_mah"], v1),
        android=ANDROID,
        stock_cable_sample=CABLE,
        goal=pd.TARGET,
        blocked=["runtime_device_tree", "effective_policy", "same_boot_power_traces"],
    )


def render(x):
    c = x["charge"]
    z = x["thermal"]["estimated_zones"]
    w = x["budgets"]
    links = {k: v["url"] for k, v in x["source_anchors"].items()}
    common = x["compatibility"]
    pdcls = c["label_overrides"]["mca_protocol_pd_class"]
    qc = c["label_overrides"]["mca_strategy_quick_charge"]
    return "\n".join(
        [
            "# O80 充电与散热依据",
            "",
            "目标为华为 HW-200500C02 的 USB-C 固定 PD 或 PPS 至少一种可用，另核 65 W 和 60 W 档。以下是源码和公开样机资料，未连接目标设备。",
            "",
            "## 充电路径",
            "",
            f'- 按 [O80 引用顺序]({links["order"]})，先加载 [MCA 基础层]({links["base"]})，再应用 [板级配置]({links["board"]})。'
            f'两处同名 max_power 原值分别从禁用的 {pdcls["disabled_base_max_power"]}、{qc["disabled_base_max_power"]} '
            f'改为启用的 {pdcls["enabled_overlay_max_power"]}、{qc["enabled_overlay_max_power"]}。未用跨层原值推定第三方 PPS 上限。',
            f'- O80 声明 {c["cp_num"]} 个主充电泵 {c["cp_master"]} 和 {c["pd_controller"]}。'
            f'静态 sink 表只有 {c["default_sink_fixed_mv"]/1000:g} V、{c["default_sink_fixed_ma"]/1000:g} A 的固定项。'
            f'另有运行时策略 {c["charging_policy_raw"]}、认证策略节点及 PPS 收尾参数。示例注释、硬件保护阈值与出厂标称功率均不证明接受 65 W，也不足以断言固定表就是最大能力。',
            f'- [同板 Windows 接收策略]({links["win_pd"]}) 排除非固定项，电压上限 {common["woa_fixed_ceiling_mv"]/1000:g} V，'
            f'输入电流上限 {common["woa_icl_ceiling_ma"]/1000:g} A。[华为端]({pd.REFERENCE})固定 5 V 可供 {common["source_at_5v_ma"]/1000:g} A。'
            f'与小米静态接收项共同覆盖 5 V、{common["common_ma"]/1000:g} A，即 {common["common_mw"]/1000:g} W 的资料交集。'
            "此 Windows 路径不接受 20 V 或 PPS，不能据此确认 macOS 有相同的充电协商或硬件能力。",
            f'- [7S Pro 参考]({links["violin"]}) 的 {x["other_board"]["stage2_div4_ma"]} mA 适用于 O81A 双 SC8585，无法直接移用其充电控制。'
            f"[充电器套装抽测]({CABLE})的随附 C to C 线支持 5 A，用户实际线材仍待核对。"
            "另见 [固定 PD 和 PPS 条件](pps.md)。",
            "",
            "## 持续散热与日常功耗",
            "",
            f'[O1 基础定义]({links["thermal"]}) 的两个热区分别如下。按 [Linux 功率分配器说明]({THERMAL_DOC})，'
            "sustainable-power 是控制目标温度下的估计值。温区模型不同，不能相加，不能直接用作芯片硬上限。",
            "",
            "| 热区 | 源码估计 W | 对应目标温度 °C |",
            "|---|---:|---:|",
            *[
                f'| {name} | {v["sustainable_power_mw"]/1000:g} | {v["target_mc"]/1000:g} |'
                for name, v in z.items()
            ],
            "",
            f'[O80 覆盖]({links["mapped"]})关联 CPU 频率、核心暂停、热插拔与 GPU 降频。'
            "以上未证明量产系统加载了相同策略，也不能推断 macOS 功耗墙。",
            "",
            f"[Notebookcheck 同机型 Android 评测]({REVIEW})的整机测试中，空闲平均 4.8 W，负载平均 11.9 W、最高 15.7 W。"
            "另组 150 cd/m² 的 Wi-Fi 浏览为 21 小时 21 分，视频为 21 小时 45 分。各测试条件和供电口径不同，不能相互代换或作为 26C62 预测。",
            "",
            "## 办公续航需要的整机预算",
            "",
            f'[电量计参考换算]({links["battery"]})中，{w["reported_1s_equivalent_mah"]:,} mAh 单节等效 × {w["reference_1s_mv"]/1000:g} V 与 {w["reported_1s_equivalent_mah"]/2:,.0f} mAh 串联电池组 × {w["reference_1s_mv"]/500:g} V 同为 {w["nominal_wh"]:g} Wh。'
            "只作假设容量，用于反推平均放电预算。实际可用能量、损耗、老化及系统耗电均未测得。",
            "",
            "| 期望续航 | 全标称容量 W | 假设预留 10% 后 W |",
            "|---|---:|---:|",
            *[
                f'| {h} 小时 | {v:.3f} | {w["with_10pct_reserve_mean_w"][h]:.3f} |'
                for h, v in w["full_nominal_mean_w"].items()
            ],
            "",
            "预算只用于评价后续记录，不会写入温控器、充电器或系统。见 [功耗实测空表](../energy/summary.md)。",
            "",
        ]
    )


if __name__ == "__main__":
    publish(
        REPORT,
        "evidence",
        dict(status="incomplete", device_verified=False),
        "# 电源资料仍未完成核对\n",
    )
    try:
        item = extract()
        publish(REPORT, "evidence", item, render(item))
        print(
            "O80",
            item["charge"]["cp_master"],
            item["thermal"]["estimated_zones"],
            "reference Wh",
            item["budgets"]["nominal_wh"],
        )
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as e:
        publish(
            REPORT,
            "evidence",
            dict(status="blocked", device_verified=False),
            "# 电源源码交叉核对未通过\n",
        )
        print(type(e).__name__, str(e)[:110], file=sys.stderr)
        raise SystemExit(2)
