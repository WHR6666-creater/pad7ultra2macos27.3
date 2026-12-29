"""Freestanding ARM64/COFF comparison, and separate native host differential tests.
No firmware entry point, executable or image is created for ARM.
"""

from pathlib import Path
import ctypes as c, os, subprocess, sys, tempfile, json
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import coff_arm as coff, uefi_compare as comp
    from . import arm_objects as arm, uefi_sources as src, mu_dynamic_native as mu
    from . import source_memory as sm, os_records as rec
else:
    import coff_arm as coff, uefi_compare as comp
    import arm_objects as arm, uefi_sources as src, mu_dynamic_native as mu
    import source_memory as sm, os_records as rec
ROOT = arm.ROOT
NATIVE = ROOT / "tests/native"
BUILD = ROOT / "build/uefi-units"
OUT = src.OUT
ABI = [
    8,
    1,
    40,
    8,
    16,
    24,
    32,
    36,
    12,
    32,
    40,
    8,
    16,
    24,
    32,
    32,
    24,
    1,
    1,
    2,
    3,
    4,
    7,
    4096,
    1152,
    40,
    96,
    1144,
]
FIELDS = (
    "uintn boolean descriptor physical virtual pages attributes info pixel stride mode "
    "info_ptr info_size fb_base fb_size protocol mode_ptr bgrx code data boot_code boot_data "
    "ram page_bytes args video tree actual"
).split()
D = "UniXNU/DarwinBoot"
DB = "e27fa7b0708023282b7bc9850e2b913efe96b51c"
PINS = ["c5dee36fa8637bc6b558168fc0609f5ae8750547", "8ba1bacd308cd8c9f370867ffa0f331450a854c4"]
TAG = ["erhai-015", "erhai-017"]
LOCAL = {
    "fdt_policy": NATIVE / "uefi_fdt_policy.c",
    "video": NATIVE / "uefi_video.c",
    "window": NATIVE / "boot_oracle.c",
    "o1": NATIVE / "mu_dynamic_oracle.c",
    "gop": ROOT / "drivers/display/JinghuGop.c",
}
# The O80 objects stay separate from both reference versions and the diagnostic shims.
BOARD = ["JinghuMemory", "JinghuDynamic", "JinghuBoot", "JinghuOutside", "JinghuHob", "JinghuSpan"]
LOCAL.update({k: ROOT / "drivers/handoff" / (k + ".c") for k in BOARD})
HOST = ["video", "fdt_policy", "window", "o1", "gop", "host_buffers"]
ARCH = "aarch64-pc-windows-msvc"


def need(cond, why):
    if not cond:
        raise ValueError("uefi." + why)


def inputs(rebuild=True):
    data = src.verify()
    inc = src.u.snapshot(data["core"]) / src.INC
    rows = json.loads((ROOT / "repo-lock.json").read_text("utf8"))
    selected = {(r["slug"], r["resolved_sha"]): r for r in rows}
    darwin = selected[D, DB]
    proof = {}

    def lock(row, f):
        sm.source(row, f)
        path = src.u.snapshot(row) / f
        proof[arm.report_path(path)] = row["files"][f]
        return path

    for n in ("WindowSize.h", "MemoryWindow.h"):
        base = lock(darwin, "DarwinBootPkg/Driver/" + n).parent
    d = arm.rs.inventory(D)
    need(d["resolved_sha"] == DB, "darwin_parent")
    for k in ("BootArgs.h", "BootVideo.h"):
        lock(d, "DarwinBootPkg/Driver/" + k)
    sources = dict(LOCAL, host_buffers=NATIVE / "uefi_local.c")
    for tag, sha in zip(TAG, PINS):
        row = selected[sm.ONE, sha]
        sources[tag] = lock(row, "boot/darwin/ErhaiMemoryFdt.c")
        lock(row, "boot/darwin/ErhaiMemoryFdt.h")
    if rebuild:
        pin = mu.checked_header(mu.sim.policy())
        need(
            rec.digest((mu.BUILD / "MuParserOnly.h").read_bytes()) == pin["subset_sha256"],
            "mu_subset",
        )
    for path in [
        *sources.values(),
        mu.BUILD / "MuParserOnly.h",
        ROOT / "drivers/display/JinghuGop.h",
        *(LOCAL[k].with_suffix(".h") for k in BOARD),
    ]:
        proof[arm.report_path(path)] = rec.digest(path.read_bytes())
    return sources, inc, base, proof


def compile_one(label, path, inc, base, out, arch):
    target = ARCH if arch == "AArch64" else "x86_64-pc-windows-msvc"
    dest = out / (label + ".obj")
    args = [
        "clang",
        "-target",
        target,
        "-ffreestanding",
        "-fno-builtin",
        "-nostdinc",
        "-fno-common",
        "-std=c11",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DJH_MU_ABI=1",
    ]
    if arch == "AArch64":
        args += ["-mgeneral-regs-only", "-mno-red-zone"]
    paths = [inc / arch, inc, arm.zig.PROGRAM.parent / "lib/include", base, mu.BUILD]
    for p in paths:
        args += ["-isystem", str(p)]
    arm.invoke([*args, "-c", arm.report_path(path), "-o", str(dest)], ROOT)
    return dest


SYMBOLS = {
    "fdt_policy": ["jh_uefi_fdt_policy"],
    "video": ["jh_uefi_table_probe", "jh_uefi_video"],
    "window": ["jh_darwin", "jh_darwin_tables"],
    "o1": ["mu_dynamic_oracle"],
    "gop": ["jh_gop_validate"],
    "JinghuSpan": ["jh_span_bound"],
    "JinghuBoot": ["jh_boot_review"],
    "JinghuMemory": ["jh_plan"],
    "JinghuOutside": ["jh_outside_account"],
    "JinghuHob": ["jh_hob_review", "jh_table_review"],
    "JinghuDynamic": ["jh_dynamic_validate"],
    TAG[0]: ["em_build_fd_plan", "em_parse_fdt", "em_subtract_single"],
    TAG[1]: ["em_build_fd_plan", "em_find_i2c_device", "em_parse_fdt", "em_subtract_single"],
}
IMPORTS = {
    "fdt_policy": ["ZeroMem"],
    "video": ["ZeroMem"],
    "window": ["ReadUnaligned64", "WriteUnaligned64", "memset"],
    "JinghuBoot": ["jh_gop_validate"],
    "JinghuOutside": ["memcpy", "memset"],
    TAG[0]: ["__chkstk"],
    TAG[1]: ["__chkstk"],
}
LINK = ROOT / "tools/uefi_host_link.cmd"


def validate(label, b):
    obj = coff.parse(b)
    need(label in SYMBOLS and SYMBOLS[label] == obj["functions"], "symbols")
    need(obj["imports"] == IMPORTS.get(label, []), "imports")
    need(obj["abi"] == (ABI if label == "video" else None), "cross_layout")
    return obj


def build():
    arm.zig.verify()
    arm.zig.unpack()
    sources, inc, base, proof = inputs()
    BUILD.mkdir(parents=True, exist_ok=True)
    target, host = BUILD / "AArch64", BUILD / "X64"
    target.mkdir(exist_ok=True)
    host.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="compare-") as tmp:
        t = Path(tmp)
        for arch in ("first", "again", "x64"):
            (t / arch).mkdir()
        tasks = [(k, sub) for sub in ("first", "again") for k in SYMBOLS] + [
            (k, "x64") for k in HOST
        ]

        def job(task):
            label, sub = task
            return compile_one(
                label, sources[label], inc, base, t / sub, "X64" if sub == "x64" else "AArch64"
            )

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(job, tasks))
        details = {}
        for label in SYMBOLS:
            name = label + ".obj"
            first = validate(label, (t / "first" / name).read_bytes())
            other = validate(label, (t / "again" / name).read_bytes())
            need(
                first["sha256_without_timestamp"] == other["sha256_without_timestamp"],
                "different_rebuild",
            )
            details[label] = first
        cmd = subprocess.run(
            ["cmd.exe", "/d", "/c", str(LINK)],
            cwd=t / "x64",
            env=arm.zig.environment(),
            capture_output=True,
            timeout=75,
        )
        if cmd.returncode:
            print(
                (cmd.stdout + cmd.stderr)
                .decode("utf8", "replace")[-900:]
                .replace(str(ROOT), "<project>")
            )
            raise ValueError("uefi.test_link")
        for name in details:
            os.replace(t / "first" / (name + ".obj"), target / (name + ".obj"))
        for name in [k + ".obj" for k in HOST] + ["compare.dll"]:
            os.replace(t / "x64" / name, host / name)
    harness = host / "compare.dll"
    checks = comp.replay(c.CDLL(str(harness)))
    return dict(
        status="host-verified",
        scope="COFF comparison only",
        target=ARCH,
        objects=details,
        abi=dict(zip(FIELDS, ABI)),
        device_verified=False,
        target_executed=False,
        bootable=False,
        input_sha256=proof,
        reproducible_except_coff_timestamp=len(details),
        x64=checks,
        zig_sha256=arm.zig.SHA,
        firmware_match=None,
        increment_bytes=0,
        host_dll_sha256=rec.digest(harness.read_bytes()),
        link_script_sha256=rec.digest(LINK.read_bytes()),
        header_selection_sha256=rec.digest((OUT / "sources.json").read_bytes()),
        mu=mu.sim.MU,
        parent=src.PARENT_SHA,
        core=src.CORE_SHA,
        darwin=DB,
        oneplus=PINS,
    )


def verify_local():
    result = rec.parse_json(rec.read_bytes(OUT / "summary.json"))
    _, _, _, proof = inputs(False)
    need(
        result["status"] == "host-verified"
        and result["device_verified"] is False
        and result["target_executed"] is False
        and result["bootable"] is False
        and result["input_sha256"] == proof
        and set(result["objects"]) == set(SYMBOLS),
        "report",
    )
    for name, row in result["objects"].items():
        need(
            row == validate(name, (BUILD / "AArch64" / (name + ".obj")).read_bytes()),
            "object_drift",
        )
    need(
        result["abi"] == dict(zip(FIELDS, ABI))
        and result["target"] == ARCH
        and result["header_selection_sha256"] == rec.digest((OUT / "sources.json").read_bytes())
        and result["link_script_sha256"] == rec.digest(LINK.read_bytes())
        and result["host_dll_sha256"] == rec.digest((BUILD / "X64/compare.dll").read_bytes()),
        "abi_or_input_drift",
    )
    return result


def render(result):
    x = result["x64"]
    lines = [
        "# UEFI 交接的 ARM64 对象与主机复算",
        "",
        f"在 Windows 上编译 {len(SYMBOLS)} 个 AArch64 COFF 可重定位对象。每个对象独立编译两次，仅忽略 COFF 头的 4 字节时间戳比较，其余字节逐项一致。原始和归一化两种摘要均保留。未链接或执行 ARM 镜像。",
        "",
        f"[Mu-Silicium](https://github.com/{src.PARENT}/tree/{src.PARENT_SHA}) 的 Mu_Basecore 指针固定到"
        f"[微软基础树](https://github.com/{src.CORE}/tree/{src.CORE_SHA})。"
        f"只选 {len(src.HEADERS)} 份头文件作对照。Mu-XringO1 没有给出配套底树的相同锁定关系，无法据此确认实机固件版本。"
        "对照采用 AArch64 的 ProcessorBind、Uefi.h、GOP 和 BaseLib 公共声明。",
        "",
        "读取 ARM64 目标中的常量表，核对 28 个宽度、偏移和枚举值。EFI_MEMORY_DESCRIPTOR 核心布局为 40 字节，描述符步长仍以实际交接为准。GOP 信息为 36 字节，boot_args 为 1152 字节。另对 HOB 通用头 8 字节、GUID HOB 24 字节、PHIT 56 字节和两项常量做编译期断言。另核对配置表条目 24 字节、指针偏移、内存类型与属性和标准设备树 GUID。",
        "",
        "| 独立对象 | .text 字节 | 定义函数数 | 外部引用 |",
        "|---|---:|---:|---|",
    ]
    for name in SYMBOLS:
        row = result["objects"][name]
        lines.append(
            f'| {name} | {row["text_bytes"]} | {len(row["functions"])} | {", ".join(row["imports"]) or "无"} |'
        )
    lines += [
        "",
        "一加 v0.15.0 与 v0.17.0 仅用作两份单独的解析器参考，不把其地址、硬件或板型带入 O80。"
        "O1 仅包含哈希核对过的动态 RAM 纯解析片段。另编入 DarwinBoot 内存窗口、视频头及 O80 自写内存与 GOP 单元。独立的 fdt_policy 只在自有缓冲区中对照设备树副本的保留类型。"
        "目标仅为可重定位的接口比较，未载入固件。",
        "",
        "## 独立 x64 回放",
        "",
        f"在独立 Windows x64 测试库中使用同提交的 X64 类型头，给三种内存操作提供本地缓冲区实现。"
        f'共复算 {x["video_modes"]} 组 GOP 参数，{x["accepted"]} 组有效、{x["unsupported"]} 组格式不支持、'
        f'{x["invalid"]} 组描述无效。{x["rgbx_only_board"]} 组通用板级校验可接受 RGBX，但 DarwinBoot 要求 BGRX，交接仍应拒绝。'
        f'另核对 {x["mu_trees"]} 棵合成树、{x["window"]["session_maps"]} 张分阶段内存图、'
        f'{x["window"]["random_maps"]} 张随机内存图。意外差异为 0。'
        "主机输入没有真实地址访问、服务调用、设备连接或显示输出。",
        "",
        "[来源锁](sources.json) · [对象与结果](summary.json) · [实现](../../tools/uefi_objects.py) · [交接对照](../../tests/native/uefi_video.c)",
        "",
    ]
    return "\n".join(lines)


def main():
    rec.publish(
        OUT,
        "summary",
        dict(status="incomplete", device_verified=False, bootable=False),
        "# COFF 未完成\n",
    )
    result = build()
    rec.publish(OUT, "summary", result, render(result))
    verify_local()
    print("COFF ARM64", len(result["objects"]), result["x64"])


if __name__ == "__main__":
    main()
