"""Build the same board via MSVC and official Zig Clang. Never run target objects."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json, os, re, subprocess, tempfile, ctypes

if __package__:
    from . import arm_objects as arm, os_records as r
else:
    import arm_objects as arm, os_records as r
ROOT = arm.ROOT
BUILD = ROOT / "build/host-board"
REPORT = ROOT / "reports/host-board"
SCRIPT = ROOT / "tools/host_board_build.cmd"
VENDORS = ("msvc", "clang")
need = arm.need


def verify_artifacts():
    """Verify hashes, both Mach-O targets, layout probes, ranlib and C++ API."""
    report = r.parse_json(r.read_bytes(arm.REPORT / "build.json"))
    need(
        report["status"] == "host-verified" and report["device_verified"] is False, "object_report"
    )
    sources = {p.stem + ".o": p for p in sorted((ROOT / "drivers").rglob("*.c"))}
    headers = {
        arm.report_path(p): r.digest(p.read_bytes())
        for p in sorted((ROOT / "drivers").rglob("*.h"))
    }
    need(
        headers == report["headers"]
        and r.digest(arm.ABI.read_bytes()) == report["layout_test_sha256"]
        and r.digest((ROOT / "tests/native/power_consumer.cpp").read_bytes())
        == report["power_test_sha256"],
        "header_drift",
    )
    need([t["arch"] for t in report["targets"]] == list(arm.PROFILE), "target_set")
    api = None
    for row in report["targets"]:
        arch = row["arch"]
        out = arm.BUILD / arch
        need(
            set(row["objects"]) == set(sources) and row["member_count"] == len(sources),
            "source_list",
        )
        members = {}
        symbols = {}
        for key, path in sources.items():
            rel = arm.report_path(path)
            need(
                bool(re.fullmatch(r"drivers/[A-Za-z0-9_/]+/Jinghu[A-Za-z0-9]+\.c", rel)),
                "driver_path",
            )
            b = (out / key).read_bytes()
            member = arm.parse_object(b, arch)
            member.update(source=rel, source_sha256=r.digest(path.read_bytes()))
            need(member == row["objects"][key], "driver_drift")
            members[key] = b
            for s in member["defined"]:
                need(re.fullmatch(r"_jh[a-z0-9_]+", s) and s not in symbols, "api_drift")
                symbols[s] = key
        path = out / "libJinghuBoard.a"
        buf = path.read_bytes()
        need(
            arm.report_path(path) == row["archive"] and r.digest(buf) == row["archive_sha256"],
            "archive_digest",
        )
        arm.verify_archive(buf, members, symbols)
        for file, name in (
            ("layout-test.o", "boot_layout"),
            ("board-consumer.o", "cpp_consumer"),
            ("power-consumer.o", "power_consumer"),
        ):
            need(
                arm.parse_object((out / file).read_bytes(), arch, with_abi=name == "boot_layout")
                == row[name],
                "probe_drift",
            )
        need(
            set(row["cpp_consumer"]["imports"]) == set(symbols)
            and row["consumer_source_sha256"] == r.digest(arm.consumer(symbols)),
            "client_drift",
        )
        need(api is None or api == symbols, "client_mismatch")
        api = symbols
    return sources, sorted(k[1:] for k in api)


def build():
    sources, names = verify_artifacts()
    arm.zig.verify()
    arm.zig.unpack()
    BUILD.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="dual-") as t:
        temp = Path(t)
        for vendor in VENDORS:
            (temp / vendor).mkdir()
        (temp / "jinghu.def").write_text("EXPORTS\n" + "\n".join(names) + "\n", "ascii")
        (temp / "sources.rsp").write_text(
            "\n".join('"' + os.path.relpath(p, temp) + '"' for p in sources.values()), "ascii"
        )
        flags = [
            "clang",
            "-target",
            "x86_64-pc-windows-msvc",
            "-std=c11",
            "-ffreestanding",
            "-nostdinc",
            "-fno-builtin",
            "-isystem",
            str(arm.BUILD / "include"),
            "-isystem",
            str(arm.zig.PROGRAM.parent / "lib/include"),
            "-Wall",
            "-Wextra",
            "-Wconversion",
            "-Werror",
            "-O2",
            "-c",
        ]

        def compile_one(src):
            arm.invoke(
                flags + [arm.report_path(src), "-o", str(temp / "clang" / (src.stem + ".obj"))],
                ROOT,
            )

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(compile_one, sources.values()))
        p = subprocess.run(
            ["cmd.exe", "/d", "/c", str(SCRIPT)],
            cwd=temp,
            env=arm.zig.environment(),
            capture_output=True,
            timeout=75,
        )
        if p.returncode:
            print(
                (p.stdout + p.stderr)
                .decode("utf8", "replace")[-2500:]
                .replace(str(ROOT), "<project>")
            )
            raise ValueError("host.link")
        for vendor in VENDORS:
            need(len(list((temp / vendor).glob("Jinghu*.obj"))) == len(sources), "host_count")
            os.replace(temp / vendor / "board.dll", BUILD / (vendor + ".dll"))
    files = {}
    for vendor in VENDORS:
        path = BUILD / (vendor + ".dll")
        lib = ctypes.CDLL(str(path))
        for name in names:
            need(getattr(lib, name, None) is not None, "host_api")
        files[vendor] = r.digest(path.read_bytes())
    return dict(
        status="host-verified",
        target_execution=False,
        device_verified=False,
        bootable=False,
        arm_build_sha256=r.digest((arm.REPORT / "build.json").read_bytes()),
        drivers=len(sources),
        exports=names,
        dll_sha256=files,
        cpp_power_runs=len(files),
    )


def libraries():
    report = r.parse_json(r.read_bytes(REPORT / "summary.json"))
    need(
        report["status"] == "host-verified"
        and r.digest((arm.REPORT / "build.json").read_bytes()) == report["arm_build_sha256"],
        "host_report",
    )
    files = [BUILD / (key + ".dll") for key in VENDORS]
    for key, path in zip(VENDORS, files):
        need(
            path.resolve().is_relative_to(BUILD.resolve())
            and r.digest(path.read_bytes()) == report["dll_sha256"][key],
            "host_dll",
        )
    return [ctypes.CDLL(str(x)) for x in files]


if __name__ == "__main__":
    r.publish(
        REPORT, "summary", dict(status="incomplete", device_verified=False), "# 主机构建未完成\n"
    )
    data = build()
    r.publish(
        REPORT,
        "summary",
        data,
        "# 双编译器板级主机联调\n\n"
        f"分别用 MSVC 和官方 Zig 内的 Clang 在本地生成 x64 测试库。每个库包含 {data['drivers']} 个驱动对象，"
        f"各核对 {len(data['exports'])} 个接口。两次 C++ 充电调用端测试均通过。\n\n"
        "重复校验 Apple 两个架构的对象、静态库和符号索引。仅运行 Windows 主机代码。"
        "没有操作平板或运行内核。\n\n[校验记录](summary.json) · [Apple 交叉编译](../arm-board/build.md)\n",
    )
    print(
        data["drivers"],
        "drivers,",
        len(data["exports"]),
        "exports,",
        data["cpp_power_runs"],
        "C++ runs",
    )
