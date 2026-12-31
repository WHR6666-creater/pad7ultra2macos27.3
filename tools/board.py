"""Machine-readable source ledger, local device constraints and build refusal tests."""

import argparse, json, tomllib, hashlib, re
from pathlib import Path

if __package__:
    from .source_memory import source, ROOT
    from .jinghu_memory import need
    from . import variants
else:
    from source_memory import source, ROOT
    from jinghu_memory import need
    import variants

BOARD = ROOT / "boards/jinghu"
SOURCES = {
    "main": "UniXNU/UniXNU",
    "violin": "liang1228/UniXNU-violin",
    "mu": "ayyy7128/Mu-XringO1",
    "linux": "ayyy7128/jinghu-linux",
    "win": "ayyy7128/O1-WoA-Drivers",
    "mi": "MiCode/Xiaomi_Kernel_OpenSource",
    "db": "UniXNU/DarwinBoot",
    "common": "liang1228/UniXNU-xring-o1-common",
    "gpu": "liang1228/NativeMaliMetal",
    "xnu": "apple-oss-distributions/xnu",
}


def load(p):
    return json.loads(p.read_text("utf8"))


# Keep the 33 baseline entries immutable in scope. Supplemental rows reference
# their own source locks and never supply board addresses or hardware defaults.
SUPPLEMENT = [
    (
        "d205",
        "Silicon/Xring/O1Pkg/Include/O1DynamicRam.h",
        "O1ParseRamFromFdt (",
        "动态 Bank1",
        "O1",
        "改接口后复用",
        "按同一棵树和连续上限核对。不能把检测到的总容量当成许可",
        "原树、缓存新鲜度及最终 EFI",
    ),
    (
        "d205",
        "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c",
        "AllocatePages (AllocateAnyPages, EfiBootServicesData",
        "配置表副本",
        "O80 社区 UEFI",
        "需另写",
        "副本申请类型 4。标准设备树表核对要求类型 9",
        "实际底树、安装时序与副本归属",
    ),
    (
        "main",
        "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c",
        "GetFirstGuidHob (&mEntryArgHobGuid)",
        "只读启动介质",
        "通用消费者",
        "需另写",
        "依赖入口参数 HOB。缺失时返回成功也未必完成发布",
        "HOB 生产者、真实设备发布状态",
    ),
    (
        "parent",
        "Silicon/Silicium/SiliciumPkg/Sec/Sec.c",
        "HobConstructor (",
        "固件底树",
        "Mu-Silicium 对照",
        "仅借鉴方法",
        "比对内存初始化、HOB 和平台库顺序",
        "未确认与 O80 成品底树相同",
    ),
    (
        "core",
        "MdePkg/Include/Guid/Fdt.h",
        "FDT_TABLE_GUID",
        "EFI 数据类型",
        "Mu_Basecore 对照",
        "可以直接引用",
        "用主机与 ARM64 头文件断言核对结构和表标识",
        "固件绑定版本和运行时内存种类",
    ),
    (
        "release",
        "profiles/os/macos-27.3-26C62/profile.toml",
        '"build" = "26C62"',
        "正式版选择器",
        "26C62 社区候选",
        "仅借鉴方法",
        "分开核对系统构建号和内核部署平台",
        "匹配的工具链、ABI 和授权材料",
    ),
    (
        "apple",
        "pexpert/pexpert/arm64/boot.h",
        "memSizeActual",
        "内核引导参数",
        "XNU 公开基线",
        "可以直接引用",
        "核对交接字段及头部宽度",
        "实际 26C62 内核和同次运行记录",
    ),
    (
        "smmu",
        "ArmSmmu4KLive.h",
        "ArmSmmu4KTablePages",
        "DMA 子页",
        "ArmSmmu4K 对照",
        "仅借鉴方法",
        "4 KiB 设备子页和 16 KiB 系统页分开核对",
        "实际设备流与页表世代",
    ),
    (
        "perf",
        "drivers/XringPerf/XringMaliCsfPerf120V26b.cpp",
        "if (selector == 25u)",
        "G925 另一实现",
        "Xring O1 共用库",
        "改接口后复用",
        "Perf v2.6b 有 25 和 26 号处理分支",
        "实际选择、用户层和设备端 ABI",
    ),
]


def supplements():
    base = ROOT / "reports"
    context = load(base / "uefi-units/sources.json")
    locks = {k: context[k] for k in ("parent", "core")}
    for key, path in {
        "d205": "refresh-20261229/ayyy7128--Mu-XringO1--d2056215c99d",
        "main": "refresh-20261229/UniXNU--UniXNU--71222d64edd2",
        "release": "refresh-20261229/myendless1--UniXNU--bc32834191fd",
        "smmu": "tip-20261229/UniXNU--ArmSmmu4K",
        "apple": "rehearsal/apple-oss-distributions--xnu",
        "perf": "rehearsal/liang1228--UniXNU-xring-o1-common",
    }.items():
        locks[key] = load(base / (path + ".json"))
    out = []
    for key, file, symbol, area, target, category, decision, blocked in SUPPLEMENT:
        row = locks[key]
        body = source(row, file)
        matches = [n for n, line in enumerate(body.splitlines(), 1) if symbol in line]
        need(matches, "E_SUPPLEMENT_" + key)
        out.append(
            dict(
                upstream=key,
                area=area,
                repository=row["slug"],
                commit=row["resolved_sha"],
                file=file,
                line=matches[0],
                symbol=symbol,
                sha256=row["files"][file],
                target=target,
                category=category,
                decision=decision,
                blocked=blocked,
                evidence="source-inspected",
                device_verified=False,
            )
        )
    return out


def inventory():
    rows = load(ROOT / "repo-lock.json") + load(ROOT / "reports/p1-lock.json")
    by = {k: next(x for x in rows if x["slug"] == v) for k, v in SOURCES.items()}
    for ver in ("15", "17"):
        by["one" + ver] = next(
            r
            for r in rows
            if r["slug"] == "yzddmr6/onepluspad-2pro-macos"
            and r["expected_ref"] == "refs/tags/v0." + ver + ".0"
        )
    items = load(BOARD / "evidence.json")
    for item in items:
        r = by[item["upstream"]]
        filename = item["file"]
        content = source(r, filename)
        number = next(
            (n for n, s in enumerate(content.splitlines(), 1) if item["symbol"] in s), None
        )
        need(number is not None, "missing symbol " + filename + " " + item["symbol"])
        item.update(
            repository=r["slug"],
            commit=r["resolved_sha"],
            line=number,
            sha256=r["files"][filename],
            evidence="upstream-report" if filename == "README.md" else "source-inspected",
            device_verified=False,
        )
    record = dict(
        schema_version=1,
        kind="board-draft",
        product="Xiaomi Pad 7 Ultra",
        codename="jinghu",
        board="O80",
        soc="XRING O1",
        ram_sku_gb=variants.PRIMARY[0],
        storage_sku_gb=variants.PRIMARY[1],
        retail_profiles=variants.profile_list(),
        execution="native XNU",
        os="27.3",
        build="26C62",
        device_verified=False,
        bootable=False,
        resources={
            "mmio_verified": None,
            "live_clock_hz": None,
            "irq_affinity": None,
            "ufs_lun": None,
            "ufs_partition_bounds": None,
            "gop": None,
            "abi_26C62": None,
        },
        blocked=[
            "O80 live FDT and final EFI map",
            "UFS/DMA state",
            "MMIO, interrupts, clocks",
            "26C62 user space and ABI evidence",
            "native toolchain and hardware tests",
        ],
        items=items,
        supplemental=supplements(),
    )
    return record


def validate(record):
    need(
        record["kind"] == "board-draft"
        and not record["bootable"]
        and not record["device_verified"],
        "E_DRAFT",
    )
    need(
        record["board"] == "O80"
        and record["build"] == "26C62"
        and variants.supported(record["ram_sku_gb"], record["storage_sku_gb"])
        and (record["ram_sku_gb"], record["storage_sku_gb"]) == variants.PRIMARY
        and json.dumps(record.get("retail_profiles"), sort_keys=True) ==
            json.dumps(variants.profile_list(), sort_keys=True)
        and record["codename"] == "jinghu",
        "E_TARGET",
    )
    need(
        record["blocked"]
        and record["resources"]["mmio_verified"] is None
        and all(v is None for v in record["resources"].values()),
        "E_RESOURCE",
    )
    need(len(record.get("supplemental", [])) == len(SUPPLEMENT), "E_SUPPLEMENT")
    stable = json.dumps(record["supplemental"], sort_keys=True, separators=(",", ":")).encode()
    need(
        hashlib.sha256(stable).hexdigest()
        == "5305159b92e8c8764514340e37267fc7f2069c91ad8baf02325d59c507cb1cb9",
        "E_BOARD_PIN",
    )
    for row, definition in zip(record["supplemental"], SUPPLEMENT):
        need(
            tuple(
                row[k]
                for k in (
                    "upstream",
                    "file",
                    "symbol",
                    "area",
                    "target",
                    "category",
                    "decision",
                    "blocked",
                )
            )
            == definition
            and row["evidence"] == "source-inspected"
            and re.fullmatch(r"[a-f0-9]{64}", row["sha256"]),
            "E_SUPPLEMENT_FIELDS",
        )
    for r in record["items"] + record["supplemental"]:
        need(
            r["blocked"]
            and not r["device_verified"]
            and re.fullmatch(r"[0-9a-f]{40}", r["commit"])
            and r["line"] > 0
            and r["symbol"]
            and r["target"]
            and r["repository"],
            "E_EVIDENCE",
        )
    need(
        {r["category"] for r in record["items"]}
        == set("可以直接引用 改接口后复用 仅借鉴方法 需另写 未知".split()),
        "E_CATEGORY",
    )
    cfg = tomllib.loads((BOARD / "board.toml").read_text("utf8"))
    need(
        cfg["schema_version"] == 2
        and cfg["board"]["name"] == "jinghu"
        and cfg["board"]["example"] is True,
        "E_TEMPLATE",
    )
    need(
        not (set(cfg) & {"payload", "bootimg", "firmware", "userdata", "os_overrides"}),
        "E_ACTIVE_CONFIG",
    )
    dts = (BOARD / "dts/jinghu.dts").read_text("utf8")
    need(
        "XiaoMi,Franklin1-o80-pad" in dts
        and not re.search(r"\b(reg|interrupts|clocks|gpios)\s*=|memory@|#include", dts),
        "E_UNPROVEN_RESOURCE",
    )
    return True


def render(record):
    rows = [
        "# O80 板级差异与复用边界",
        "",
        "**设备构建 blocked**。主配置为 16 GB + 1 TB O80，回归配置为 12 GB + 512 GB O80、原生 macOS 27.3 / 26C62。表中链接定位到实际读取的提交和行号。仅源码和作者记录，无本机实测。",
        "",
        "## 同板补充核对",
        "",
        "[增量锁](../tools/bringup/o80.lock.json)保留 9 个 P0 与 2 个关联分支的本次观察，不修改最初 [repo-lock](../repo-lock.json) 和已验证的构建输入。另取 [Boot 140](https://github.com/ayyy7128/UniXNU-jinghu/tree/f9be44617367833b23cf505d06498d66ef479158) 的源码对照。其系统是 26C5035r，本文目标仍为 26C62。",
        "",
        "| 同板证据 | 采用范围 | 仍需核实 |",
        "|---|---|---|",
        "| [根兼容字符串](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/dts/jinghu.dts#L14-L33) | 只读识别 O80，完整匹配每个字符串 | 真实 16 GB 版的内存范围和固件交接 |",
        "| [显示控制](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/drivers/JinghuDisplay/JinghuDisplayPerf.cpp#L176-L222) | 双侧确认和保留亮度，原厂 P1/P2/P3 限值优先 | 目标机面板版本、实际扫描率和切换耗电 |",
        "| [八功放校准顺序](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/drivers/JinghuAudio/JinghuAudio.cpp#L904-L949) | 对照 WoA 和 MiCode，独立实现 PCM 分槽并逐颗要求保护 | 硬件校准、音频服务、杜比渲染和授权 |",
        "| [参考分区配置](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/board.toml) | 不复用起止位置，另设[澎湃保留 256 GB 的双系统核验](../docs/dual-boot.md) | 所有权、恢复路径、真实容量与合法启动条件 |",
        "",
        "## 原始证据",
        "",
        "可以直接引用仅指事实和声明。现有原型为独立实现，部分上游只在主机对照程序中编译。判断不用文件数或百分比。",
        "",
        "| 模块 | 分类 | 依据及机型 | 结论 | 仍待核实 |",
        "|---|---|---|---|---|",
    ]
    for index, r in enumerate(record["items"] + record["supplemental"]):
        if index == len(record["items"]):
            rows += [
                "",
                "## 补充核对的九项来源",
                "",
                "| 模块 | 分类 | 依据及机型 | 结论 | 仍待核实 |",
                "|---|---|---|---|---|",
            ]
        link = f'https://github.com/{r["repository"]}/blob/{r["commit"]}/{r["file"]}#L{r["line"]}'
        rows.append(
            f'| {r["area"]} | {r["category"]} | [{r["repository"].split("/")[1]} · {r["commit"][:8]} · L{r["line"]}]({link}) {r["target"]} | {r["decision"]} | {r["blocked"]} |'
        )
    rows += [
        "",
        "## 12 月 29 日增量证据",
        "",
        "首表保留 12 月 27 日的锁。新分支与额外选读路径见 [逐项来源](refresh-20261229/index.md)。"
        "新版 Mu 在运行时调整 Bank1，Bank2 仍无准许区。主线登记的第三方 O80 工程仍指向测试版。",
        "",
        "[动态交接](../docs/dynamic.md) · [动态池占用](memory/dynamic/pools/summary.md) · [26C62 独立解析](../docs/release-dry.md)",
        "",
        "[温控和充电](power/evidence.md) · [PD 与 PPS 五档](power/compatibility.md) · [音频拓扑](audio/topology.json) · [休眠与唤醒](sleep/summary.md)",
        "",
        "[固件入口](../docs/entry-source.md) · [双入口及类型差异](../docs/table-route.md) · [最新分支核对](tip-20261229/summary.md) · [G925 两条路线](../docs/mali-bridge.md)",
        "",
        "[内存与表容量](memory/budget/sources.md) · [三套板级编译](arm-board/build.md) · [UEFI 对照编译](uefi-units/summary.md) · [XNU 局部编译](xnu-units/summary.md)",
        "",
        "## 第二次交接核对",
        "",
        "[O80 固件菜单](https://github.com/ayyy7128/Mu-XringO1/commit/286b21be2f79b110718b13fa9cd2d434d8576a6b)"
        "为 jinghu 添加可选的 UniXNU 和 DarwinBoot。随后一个提交更新启动槽信息的来源。"
        "主机复核 [应用与加载器接口](bringup/route.json)，未确认零售固件已有该路径。"
        "配套 KernelSU 功能用于 Android 内同步，尚无证据说明菜单需要 Root。",
        "",
        "[扩展内核](bringup/kernel.json)链接 37 个本板模块。[Windows 驱动的供电方向检查](bringup/direction.json)"
        "只对照反向供电判断，不使用别的机型的充电参数。详见[独立复核](../docs/bringup.md)。",
        "",
        "## 16 GB 与系统负载",
        "",
        "[双规格核对](../docs/efficiency.md)根据同一次的三段内存、保留区、固件上限和 EFI 表计算候选页。"
        "容量标签不赋予内存所有权。原 12 GB 引导入口保持原有上限。",
        "",
        "[O1 处理器声明](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi)"
        "中的四组 CPU、空闲时序与频点已在主机核对。控制器、温控、唤醒及功耗未在实机验证。",
        "",
        "## 配置保护",
        "",
        "主线 gitlink 与 components.toml 对 ArmCpu、ArmDTPlatform、GopFramebuffer、DarwinBoot 的提交记录均不同。使用父树 gitlink，保留冲突见 [schema.json](schema.json)。O1 SoC 层来自 violin 的 feeds，内部引用的小米上游为另一分支，不能覆盖 dijun-v-oss 的 O80 资料。",
        "",
        "[机器可读草案](../boards/jinghu/board.draft.json) 含仓库、完整 SHA、文件、符号、行号、证据级别及待核实条件。地址信息仅用于脱机静态交叉检查，未填入可启动配置。",
        "",
        "实机功能另见[验收记录](acceptance/acceptance.md)。主机测试不提升实机等级。",
    ]
    return "\n".join(rows) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--ram-gb", type=int, choices=[r for r, _ in variants.PAIRS],
                    default=variants.PRIMARY[0], help="select the matching inspection profile")
    ap.add_argument(
        "--require-boot", action="store_true", help="check only, never emits boot configuration"
    )
    args = ap.parse_args()
    target = BOARD / "board.draft.json"
    record = load(target) if args.offline else inventory()
    validate(record)
    chosen = next(x for x in record["retail_profiles"] if x["ram_sku_gb"] == args.ram_gb)
    print("O80 inspection", chosen["role"], chosen["ram_sku_gb"], chosen["storage_sku_gb"])
    if args.require_boot:
        print("blocked:", ", ".join(record["blocked"]))
        return 2
    if not args.offline:
        target.write_text(
            json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n", "utf8"
        )
        (ROOT / "reports/board-delta.md").write_text(render(record), "utf8")
    print(
        "board evidence:",
        len(record["items"]),
        "baseline,",
        len(record["supplemental"]),
        "supplemental, boot blocked",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
