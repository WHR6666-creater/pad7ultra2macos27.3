"""Compile and check selected unchanged APSL source units, never a kernel or boot payload."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, os, subprocess, tempfile

if __package__:
    from . import arm_objects as a, host_board as host, os_records as r
else:
    import arm_objects as a, host_board as host, os_records as r

ROOT, BUILD, OUT = a.ROOT, a.ROOT / "build/xnu-units", a.ROOT / "reports/xnu-units"
need = a.need
PIN = "ac9718fb1af618d5ce8678d0dc6e8a58f252216f"
UNITS = {
    "bcopy": ("_bcopy", "_ovbcopy", "_memcpy", "_memmove"),
    "bzero": ("_bzero", "___bzero", "_memset", "_secure_memset"),
    "memcmp_zero": ("_memcmp_zero_ptr_aligned",),
    "WKdmData": ("_hashLookupTable", "_table_2bits", "_table_4bits", "_table_10bits"),
    **{
        f"WKdm{kind.title()}_{kb}k": (f"_WKdm_{kind}_{kb}k",)
        for kind in ("compress", "decompress")
        for kb in (4, 16)
    },
}
WIRE = {name + ".o": sorted(defs) for name, defs in UNITS.items()}
BASE = dict(
    device_verified=False,
    bootable=False,
    linked_kernel=False,
    system_image=False,
    hardware_abi_verified=False,
    ran_arm_code=False,
)
LIBRARY = "libXnuMemorySubset.a"
PRIVATE = ["-DKERNEL_PRIVATE=1", "-DXNU_KERNEL_PRIVATE=1"]


def commands(folder, arch):
    return [
        "clang",
        *a.flags_for(arch),
        "-x",
        "assembler-with-cpp",
        "-ffreestanding",
        "-DKERNEL=1",
        "-nostdinc",
        "-g0",
        "-I",
        str(folder / "osfmk"),
        "-I",
        str(folder / "pexpert"),
        "-isystem",
        str(a.zig.PROGRAM.parent / "lib/include"),
    ]


def check_unit(obj, name, arch):
    need(name in UNITS, "unit_name")
    item = a.parse_object(obj, arch, data_only=name == "WKdmData")
    need(item["defined"] == sorted(UNITS[name]), "unit_exports")
    imports = (
        UNITS["WKdmData"]
        if "Decompress" in name
        else (("_hashLookupTable",) if "Compress" in name else ())
    )
    need(item["imports"] == sorted(imports), "unit_imports")
    return item


def library_check(folder, arch, report, base):
    payload = {}
    members = {}
    need(set(report) == set(WIRE), "unit_list")
    for name in UNITS:
        member = name + ".o"
        data = (folder / member).read_bytes()
        info = check_unit(data, name, arch)
        path = "osfmk/arm64/" + name + ".s"
        info.update(source=path, source_sha256=r.digest((base / path).read_bytes()))
        need(info == report[member], "unit_drift")
        payload[member] = data
        for key in info["defined"]:
            need(key not in members, "symbol_duplication")
            members[key] = member
    buf = (folder / LIBRARY).read_bytes()
    need(a.verify_archive(buf, payload, members) == len(UNITS), "archive")
    return r.digest(buf)


def string_diagnostic(flags, src, where, arch):
    """Keep the unconfigured board failure distinct from a public header comparison."""
    compare = where / "strncmp-public.o"
    path = a.report_path(src / "osfmk/arm64/strncmp.s")
    a.invoke(flags + ["-c", path, "-o", str(compare)], ROOT)
    public = a.parse_object(compare.read_bytes(), arch)
    need(public["defined"] == ["_strncmp"], "string_public_probe")
    proc = subprocess.run(
        [str(a.zig.PROGRAM), *flags, *PRIVATE, "-c", path, "-o", str(where / "unsupported.o")],
        cwd=ROOT,
        capture_output=True,
        env=a.zig.environment(),
        timeout=40,
    )
    err = proc.stderr.decode("utf8", "replace")
    need(
        proc.returncode != 0 and "proc_reg.h" in err and "processor not supported" in err,
        "processor_status",
    )
    return dict(
        public_only=public,
        private_kernel="blocked",
        diagnostic="osfmk/arm64/proc_reg.h: processor not supported",
        included_in_library=False,
    )


def build_for(board, source, pins, *, destination=BUILD):
    arch = board["arch"]
    need(destination.resolve().is_relative_to((ROOT / "build").resolve()), "unit_directory")
    dest = destination / arch
    dest.mkdir(parents=True, exist_ok=True)
    flags = commands(source, arch)
    with tempfile.TemporaryDirectory(dir=dest, prefix="units-") as tmp:
        where = Path(tmp)

        def compile_one(name):
            path = f"osfmk/arm64/{name}.s"
            target = where / (name + ".o")
            a.invoke(
                flags + PRIVATE + ["-c", a.report_path(source / path), "-o", str(target)], ROOT
            )
            info = check_unit(target.read_bytes(), name, arch)
            info.update(source=path, source_sha256=pins[path])
            return target.name, info

        with ThreadPoolExecutor(max_workers=3) as pool:
            members = dict(pool.map(compile_one, UNITS))
        a.invoke(["ar", "--format=darwin", "rcsD", LIBRARY, *sorted(members)], where)
        archive_sha = library_check(where, arch, members, source)
        diagnostic = string_diagnostic(flags, source, where, arch)
        for key in (*members, LIBRARY, "strncmp-public.o"):
            os.replace(where / key, dest / key)
    definitions = {sym: name for name, row in members.items() for sym in row["defined"]}
    need(
        not {x for row in members.values() for x in row["imports"]} - set(definitions), "unprovided"
    )
    supplied = {s: definitions[s] for s in board["external"] if s in definitions}
    rest = sorted(set(board["external"]) - set(definitions))
    need(
        set(supplied) == {"_memcpy", "_bzero"}
        and set(rest) == {"___stack_chk_fail", "___stack_chk_guard"},
        "symbol_contract",
    )
    return dict(
        arch=arch,
        target=board["target"],
        objects=members,
        archive=a.report_path(dest / LIBRARY),
        archive_sha256=archive_sha,
        board_archive_sha256=board["archive_sha256"],
        names_only=supplied,
        external_after_name_matching=rest,
        diagnostics=diagnostic,
    )


def inputs():
    host.verify_artifacts()
    base = a.rs.base(a.rs.XNU)
    row = a.rs.inventory(a.rs.XNU)
    src = a.rs.snapshot(row)
    need(row["resolved_sha"] == base["resolved_sha"] == PIN, "base")
    pins = dict(row["files"])
    path = "osfmk/arm64/proc_reg.h"
    need(r.digest((src / path).read_bytes()) == base["files"][path], "proc_reg")
    pins[path] = base["files"][path]
    need(
        (src / "APPLE_LICENSE")
        .read_text("utf8")
        .startswith("APPLE PUBLIC SOURCE LICENSE\nVersion 2.0"),
        "license_source",
    )
    sg = (src / "libkern/stack_protector.c").read_text("utf8")
    need("__stack_chk_guard" in sg and "__stack_chk_fail(void)" in sg, "stack_symbols")
    board = r.parse_json(r.read_bytes(a.REPORT / "build.json"))
    need(board["profile"]["xnu_revision"] == PIN, "candidate_kernel")
    return src, pins, board


def build():
    src, pins, board = inputs()
    a.zig.verify()
    a.zig.unpack()
    results = [build_for(b, src, pins) for b in board["targets"]]
    return dict(
        **BASE,
        status="host-verified",
        scope="isolated assembly and data units",
        revision=PIN,
        profile=board["profile"],
        license="APSL-2.0",
        sources=pins,
        targets=results,
        compiler=board["compiler"],
        per_target_objects=len(UNITS),
        platform_config=None,
        compiler_defines=["KERNEL=1", "KERNEL_PRIVATE=1", "XNU_KERNEL_PRIVATE=1"],
        board_manifest_sha256=r.digest((a.REPORT / "build.json").read_bytes()),
    )


def verify_local():
    src, pins, board = inputs()
    data = r.parse_json(r.read_bytes(OUT / "summary.json"))
    need(
        data["status"] == "host-verified"
        and data["revision"] == PIN
        and data["sources"] == pins
        and all(data[k] == v for k, v in BASE.items())
        and data["board_manifest_sha256"] == r.digest((a.REPORT / "build.json").read_bytes())
        and [x["arch"] for x in data["targets"]] == list(a.PROFILE),
        "units_report",
    )
    for row, brd in zip(data["targets"], board["targets"]):
        arch = row["arch"]
        folder = BUILD / arch
        need(
            row["archive_sha256"] == library_check(folder, arch, row["objects"], src)
            and row["board_archive_sha256"] == brd["archive_sha256"]
            and row["diagnostics"]["public_only"]
            == a.parse_object((folder / "strncmp-public.o").read_bytes(), arch),
            "units_result",
        )
    return data


def render(data):
    root = "https://github.com/apple-oss-distributions/xnu/blob/" + PIN
    lines = [
        "# XNU 公开源码局部编译",
        "",
        "使用 26C62 候选工程指定的 xnu-12377.121.6 基线。"
        "它需要平台补丁，不能据此认定和目标系统 ABI 相同。"
        "以下只编译公开源码并检查可重定位目标文件、静态库及符号引用。未链接或运行内核。",
        "",
        "| 编译目标 | 未改动的源码单元 | 可对应板级导入的名字 | 尚待内核提供 |",
        "|---|---:|---|---|",
    ]
    for row in data["targets"]:
        lines.append(
            f'| {row["target"]} | {len(row["objects"])} | '
            + ", ".join(sorted(row["names_only"]))
            + " | "
            + ", ".join(row["external_after_name_matching"])
            + " |"
        )
    return "\n".join(
        lines
        + [
            "",
            "每个目标含复制、清零、零值比较、WKdm 的 4 KiB 与 16 KiB 压缩和解压，以及一份只读数据表。"
            "两个页长都是独立的函数，未选择实机页长。逐成员核对归档与索引。符号名相符不代表已完成链接、调用或页压缩测试。",
            "",
            "在未指定处理器的内核私有头模式下，strncmp.s 在 proc_reg.h 明确拒绝该配置。另用公开头模式作单独比较，"
            "不纳入库。保留编译器的栈保护依赖，未提供伪实现。完整构建还需要兼容的板级配置、内核工具链、SDK、生成头和必要材料。",
            "",
            f"[源码与许可]({root}/APPLE_LICENSE) · [XNU 汇编目录](https://github.com/apple-oss-distributions/xnu/tree/{PIN}/osfmk/arm64) · "
            "[对象与依赖](summary.json) · [板级编译](../arm-board/build.md)",
            "",
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--verify-only", action="store_true")
    group.add_argument("--require-kernel", action="store_true")
    opts = parser.parse_args()
    if opts.verify_only or opts.require_kernel:
        data = verify_local()
        return 2 if opts.require_kernel else 0
    r.publish(OUT, "summary", dict(**BASE, status="incomplete"), "# XNU 局部编译未通过\n")
    data = build()
    r.publish(OUT, "summary", data, render(data))
    verify_local()
    for row in data["targets"]:
        print(
            row["target"],
            len(row["objects"]),
            row["names_only"],
            row["external_after_name_matching"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
