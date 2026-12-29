"""Reproducible Apple ARM64 board object build, with no linker, image or device I/O."""

from __future__ import annotations
import os, re, struct, subprocess, sys, tempfile, tomllib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import zig_portable as zig, rehearsal_sources as rs
    from .os_records import digest, publish
else:
    import zig_portable as zig, rehearsal_sources as rs
    from os_records import digest, publish

ROOT = zig.ROOT
BUILD = ROOT / "build/arm-board"
REPORT = ROOT / "reports/arm-board"
ABI = ROOT / "tests/native/arm_boot_layout.c"
PROFILE = ("arm64", "arm64e", "arm64e-profile")
TRIPLES = {
    "arm64": "arm64-apple-macos27.3",
    "arm64e": "arm64e-apple-macos27.3",
    "arm64e-profile": "arm64e-apple-ios27.0",
}
TARGET_PATH = "profiles/os/macos-27.3-26C62/profile.toml"
TARGET_DIGEST = "d4a0e22076ff315028c8e7be3862dc46b152e8ff60782f93f4ae5b405aaed1a0"
ALIGNMENTS = [1152, 8, 0, 2, 8, 16, 24, 32, 40, 88, 96, 104, 108, 1136, 1144, 8, 36, 16, 1024]
KEYS = "size align revision version virtual physical window top video machine tree_va tree_length command flags actual node_size property_size range_size command_bytes".split()
ARCH_ID = {"arm64": 0, "arm64e": 0x80000002, "arm64e-profile": 0x80000002}
TARGET_VERSION = (27 << 16) | (3 << 8)
MACROS = [
    "__builtin_xnu_type_signature",
    "__builtin_xnu_type_summary",
    "__builtin_xnu_types_compatible",
]


def need(cond, why):
    if not cond:
        raise ValueError("arm." + why)


def report_path(path):
    return path.resolve().relative_to(ROOT).as_posix()


def parse_object(b, arch, *, with_abi=False, data_only=False):
    """Read only generated MH_OBJECTs. Validate architecture and symbol bounds."""
    need(arch in ARCH_ID and type(b) is bytes and 32 <= len(b) <= 8 * 1024 * 1024, "object_size")
    magic, cpu, sub, fmt, ncmd, nbytes, flags, res = struct.unpack_from("<8I", b)
    need(
        (magic, cpu, fmt, res) == (0xFEEDFACF, 0x0100000C, 1, 0) and sub == ARCH_ID[arch],
        "mach_header",
    )
    need(1 <= ncmd <= 64 and 8 * ncmd <= nbytes <= len(b) - 32, "commands")
    cursor = 32
    sym = None
    target = None
    sections = []
    for _ in range(ncmd):
        need(cursor + 8 <= 32 + nbytes, "command_start")
        tag, length = struct.unpack_from("<II", b, cursor)
        need(8 <= length <= 32 + nbytes - cursor and length % 8 == 0, "command_size")
        if tag == 0x19:
            need(length >= 72, "segment")
            count = struct.unpack_from("<I", b, cursor + 64)[0]
            need(length == 72 + 80 * count and count <= 128, "sections")
            for i in range(count):
                a = cursor + 72 + 80 * i
                nm, seg, va, size, off, align, rel, nrel, attrs, *_ = struct.unpack_from(
                    "<16s16sQQ8I", b, a
                )
                name = nm.rstrip(b"\0").decode("ascii")
                need(
                    align <= 31 and (not nrel or (rel >= 32 + nbytes and rel + 8 * nrel <= len(b))),
                    "relocations",
                )
                need(
                    name not in ("__text", "__const") or (attrs & 0xFF) not in (1, 12, 18),
                    "zerofill_code",
                )
                if (attrs & 0xFF) not in (1, 12, 18) and size:
                    need(off >= 32 + nbytes and off + size <= len(b), "section_data")
                sections.append((name, va, size, off))
        if tag == 0x32:
            need(target is None and length >= 24, "version")
            platform, minimum, sdk, ntools = struct.unpack_from("<4I", b, cursor + 8)
            apple_profile = arch == "arm64e-profile"
            need(
                platform == (2 if apple_profile else 1)
                and minimum == ((27 << 16) if apple_profile else TARGET_VERSION)
                and sdk == 0
                and length == 24 + 8 * ntools,
                "deployment",
            )
            target = {
                "min_os": "27.0" if apple_profile else "27.3",
                "platform": platform,
                "sdk_field": sdk,
            }
        if tag == 2:
            need(length == 24 and sym is None, "symtab")
            sym = struct.unpack_from("<4I", b, cursor + 8)
        cursor += length
    need(cursor == 32 + nbytes and sym and target is not None and sections, "incomplete_header")
    off, n, tab, sz = sym
    need(0 < n <= 65536 and off >= cursor and off + n * 16 <= tab and tab + sz <= len(b), "symbols")
    names = set()
    imports = set()
    abi = None
    for i in range(n):
        sid, kind, sec, desc, val = struct.unpack_from("<IBBHQ", b, off + 16 * i)
        need(sid < sz, "symbol_index")
        end = b.find(b"\0", tab + sid, tab + sz)
        need(end != -1, "string_table")
        name = b[tab + sid : end].decode("ascii")
        if (kind & 0xE0) or not kind & 1:
            continue
        need(bool(name) and (kind & 14) in (0, 14), "external_symbol")
        if (kind & 14) == 0:
            need(not sec and not val and name not in imports, "undefined_symbol")
            imports.add(name)
        elif (kind & 14) == 14:
            need(1 <= sec <= len(sections) and name not in names, "defined_symbol")
            section, addr, length, where = sections[sec - 1]
            need(addr <= val < addr + length, "definition_extent")
            names.add(name)
            if name == "_jh_abi_evidence":
                need(section == "__const" and val - addr + 4 * len(KEYS) <= length, "layout_data")
                values = struct.unpack_from("<" + "I" * len(KEYS), b, where + val - addr)
                need(list(values) == ALIGNMENTS, "layout_mismatch")
                abi = dict(zip(KEYS, values))
    need(names and (abi is not None) == with_abi, "missing_symbols")
    executable = sum(size for sec, _, size, _ in sections if sec == "__text")
    if data_only:
        need(
            not with_abi
            and not executable
            and any(sec == "__const" and size for sec, _, size, _ in sections),
            "expected_data",
        )
    else:
        need(with_abi or executable > 0, "no_text")
    return dict(
        arch=arch,
        subtype=hex(sub),
        deployment=target,
        defined=sorted(names),
        imports=sorted(imports),
        text_bytes=executable,
        abi=abi,
        sha256=digest(b),
        bytes=len(b),
    )


def verify_archive(buf, expected, symbols=None):
    need(buf.startswith(b"!<arch>\n"), "archive_magic")
    seen = set()
    toc = None
    offsets = {}
    pos = 8
    while pos < len(buf):
        member_offset = pos
        h = buf[pos : pos + 60]
        need(len(h) == 60 and h[58:] == b"\x60\n", "member")
        name = h[:16].strip()
        need(
            name.startswith(b"#1/") and name[3:].isdigit() and h[48:58].strip().isdigit(),
            "darwin_archive_header",
        )
        n = int(name[3:])
        size = int(h[48:58])
        pos += 60
        need(0 < n <= size and pos + size <= len(buf), "archive_bounds")
        key = buf[pos : pos + n].rstrip(b"\0").decode("ascii")
        payload = buf[pos + n : pos + size]
        if key.startswith("__.SYMDEF"):
            need(
                toc is None and key in ("__.SYMDEF", "__.SYMDEF SORTED") and len(payload) >= 8,
                "toc",
            )
            toc = payload
        else:
            need(key not in seen and key in expected, "unexpected_member")
            obj = expected[key]
            need(
                payload[: len(obj)] == obj
                and len(payload) - len(obj) < 8
                and not payload[len(obj) :].strip(b"\n\0"),
                "archive_payload",
            )
            seen.add(key)
            offsets[member_offset] = key
        pos += size + (size % 2)
    need(pos == len(buf) and toc and seen == set(expected), "archive_complete")
    # Decode the Darwin ranlib index. A byte-identical .o is insufficient if
    # its public symbols point to a different archive member.
    table_len = struct.unpack_from("<I", toc)[0]
    need(table_len > 0 and table_len % 8 == 0 and table_len + 8 <= len(toc), "toc_count")
    str_len = struct.unpack_from("<I", toc, table_len + 4)[0]
    base = table_len + 8
    need(
        0 < str_len <= len(toc) - base
        and len(toc) - base - str_len < 8
        and not any(toc[base + str_len :]),
        "toc_strings",
    )
    strings = toc[base : base + str_len]
    resolved = {}
    for idx, member in struct.iter_unpack("<II", toc[4 : table_len + 4]):
        need(
            member in offsets and idx < len(strings) and (not idx or strings[idx - 1] == 0),
            "toc_entry",
        )
        end = strings.find(b"\0", idx)
        need(end > idx, "toc_symbol")
        symbol = strings[idx:end].decode("ascii")
        need(symbol not in resolved, "toc_duplicate")
        resolved[symbol] = offsets[member]
    if symbols is not None:
        need(resolved == symbols, "toc_owner")
    return len(seen)


def invoke(args, folder, data=None):
    proc = subprocess.run(
        [str(zig.PROGRAM), *args],
        cwd=folder,
        env=zig.environment(),
        capture_output=True,
        input=data,
        timeout=80,
    )
    if proc.returncode:
        message = (
            proc.stderr.decode("utf8", "replace")
            .replace(str(ROOT), "<project>")
            .replace(str(Path.home()), "<home>")
        )
        print(message[:1650], file=sys.stderr)
        raise ValueError("arm.compiler_exit")
    return proc.stdout


def setup():
    zig.verify()
    zig.unpack()
    BUILD.mkdir(parents=True, exist_ok=True)
    source = {s: rs.inventory(s) for s in (rs.XNU, "UniXNU/DarwinBoot")}
    xnu = rs.snapshot(source[rs.XNU])
    darwin = rs.snapshot(source["UniXNU/DarwinBoot"])
    kernel = (xnu / "osfmk/kern/kalloc.h").read_text("utf8")
    need(all(k in kernel for k in MACROS), "kernel_builtins_source")
    headers = BUILD / "include"
    written = {
        "string.h": "#include <stddef.h>\nint memcmp(const void*,const void*,size_t);\nvoid *memset(void*,int,size_t);\nvoid *memcpy(void*,const void*,size_t);\n",
        "Base.h": "#include <stdint.h>\n#include <stddef.h>\ntypedef uint16_t UINT16;\ntypedef uint32_t UINT32;\ntypedef uint64_t UINT64;\ntypedef char CHAR8;\n#define OFFSET_OF(T,F) offsetof(T,F)\n#define STATIC_ASSERT _Static_assert\n",
        "mach/mach_types.h": "#include <stdint.h>\ntypedef int boolean_t;\n",
        "mach/vm_types.h": "#include <stdint.h>\ntypedef uintptr_t vm_offset_t;\ntypedef uintptr_t vm_size_t;\n",
        "sys/cdefs.h": "#define __BEGIN_DECLS\n#define __END_DECLS\n",
        "sys/appleapiopts.h": "#define __APPLE_API_PRIVATE 1\n",
    }
    for name, s in written.items():
        path = headers / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(s.encode("ascii"))
    return (
        [headers, zig.PROGRAM.parent / "lib/include"],
        [darwin / "DarwinBootPkg/Driver", xnu / "pexpert"],
        written,
    )


def consumer(defs):
    """Every exported C symbol must be addressable in one ordinary C++ translation unit."""
    paths = sorted((ROOT / "drivers").rglob("*.h"))
    names = sorted(s[1:] for s in defs)
    need(all(re.fullmatch("jh[a-z0-9_]+", s) for s in names), "symbol_name")
    lines = ['#include "' + report_path(h) + '"' for h in paths]
    lines += ["__attribute__((used)) static auto *const use_" + s + " = &" + s + ";" for s in names]
    lines += ['extern "C" unsigned jh_consumer_count(void) { return ' + str(len(names)) + "U; }"]
    return ("\n".join(lines) + "\n").encode("ascii")


def verify_profile():
    base = rs.base(rs.FORK)
    path = rs.snapshot(base) / TARGET_PATH
    need(digest(path.read_bytes()) == base["files"][TARGET_PATH] == TARGET_DIGEST, "profile_digest")
    spec = tomllib.loads(path.read_text("utf8"))
    config = spec["os"]
    need(
        config["arch"] == "arm64e"
        and config["name"] == "macos-27.3-26C62"
        and config["target"] == "macosx"
        and config["ios_version"] == "27.0"
        and config["xnu_revision"] == rs.base(rs.XNU)["resolved_sha"]
        and spec["ipsw"]["version"] == "27.3"
        and spec["ipsw"]["build"] == "26C62",
        "profile_target",
    )
    build_file = "scripts/build-xnu-4k-baseline.sh"
    locked = rs.inventory(rs.FORK)
    command = (rs.snapshot(locked) / build_file).read_text("utf8")
    need(
        "macosx) XNU_TARGET_DEFINE=-DXNU_TARGET_OS_OSX" in command
        and "-miphoneos-version-min=$IOS_VERSION $XNU_TARGET_DEFINE" in command,
        "profile_flags",
    )
    return dict(
        os="macOS 27.3",
        build="26C62",
        candidate=base["resolved_sha"],
        source_sha256=TARGET_DIGEST,
        script_sha256=locked["files"][build_file],
        target_os=config["target"],
        deployment=config["ios_version"],
        xnu_revision=config["xnu_revision"],
        xnu_version=config["xnu_version"],
        sdk_available=False,
    )


def flags_for(arch):
    need(arch in PROFILE, "arch")
    return ["-target", TRIPLES[arch]] + (
        ["-DXNU_TARGET_OS_OSX=1"] if arch == "arm64e-profile" else []
    )


def build_arch(arch, sources, system, headers, *, destination=BUILD):
    target = TRIPLES[arch]
    args = [
        "clang",
        *flags_for(arch),
        "-ffreestanding",
        "-nostdinc",
        "-fno-builtin",
        "-mgeneral-regs-only",
        "-mno-red-zone",
        "-fno-common",
        "-Wall",
        "-Wextra",
        "-Wconversion",
        "-Werror",
        "-g0",
        "-O2",
        "-std=c11",
    ]
    for inc in system:
        args += ["-isystem", str(inc)]
    features = "\n".join(k + " __has_builtin(" + k + ")" for k in MACROS)
    available = invoke(args + ["-E", "-P", "-x", "c", "-"], ROOT, features.encode("ascii")).decode(
        "ascii"
    )
    builtins = {
        k: bool(int(single)) for k, single in re.findall(r"(__builtin_xnu_\w+) ([01])", available)
    }
    need(set(builtins) == set(MACROS), "preprocessor")
    need(destination.resolve().is_relative_to((ROOT / "build").resolve()), "build_directory")
    out = destination / arch
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="temp-", dir=out) as work:
        folder = Path(work)

        def compile_one(path):
            obj = folder / (path.stem + ".o")
            invoke(args + ["-c", report_path(path), "-o", str(obj)], ROOT)
            code = obj.read_bytes()
            result = parse_object(code, arch)
            result.update(source=report_path(path), source_sha256=digest(path.read_bytes()))
            return (obj.name, result)

        with ThreadPoolExecutor(max_workers=3) as ex:
            records = dict(ex.map(compile_one, sources))
        need(len(records) == len(sources), "duplicate_object")
        flags = []
        for inc in headers:
            flags += ["-isystem", str(inc)]
        for inc in ("mach/mach_types.h", "mach/vm_types.h"):
            flags += ["-include", inc]
        proof = folder / "layout-test.o"
        invoke(args + flags + ["-c", report_path(ABI), "-o", str(proof)], ROOT)
        layout = parse_object(proof.read_bytes(), arch, with_abi=True)
        defs = [s for row in records.values() for s in row["defined"]]
        need(len(set(defs)) == len(defs), "multiple_definitions")
        imports = set(s for row in records.values() for s in row["imports"]) - set(defs)
        need(
            all(
                x.startswith("_jh_") or x in {"_jhmb_step", "_jhmb_finish", "_jhmb_alias_contract"}
                for x in defs
            ),
            "unexpected_export",
        )
        need(
            imports
            <= {
                "_memset",
                "_memmove",
                "_memcpy",
                "_bzero",
                "_memcmp",
                "___stack_chk_fail",
                "___stack_chk_guard",
            },
            "undeclared_platform_dependency:" + str(sorted(imports)),
        )
        cpp = [v for v in args if v != "-std=c11"] + [
            "-std=c++17",
            "-fno-rtti",
            "-fno-exceptions",
            "-x",
            "c++",
        ]
        user = consumer(defs)
        consumer_obj = folder / "board-consumer.o"
        invoke(cpp + ["-c", "-", "-o", str(consumer_obj)], ROOT, user)
        consumer_info = parse_object(consumer_obj.read_bytes(), arch)
        need(set(consumer_info["imports"]) == set(defs), "consumer_imports")
        check_power = folder / "power-consumer.o"
        invoke(cpp + ["-c", "tests/native/power_consumer.cpp", "-o", str(check_power)], ROOT)
        power_info = parse_object(check_power.read_bytes(), arch)
        need(len(set(power_info["imports"]) & set(defs)) == 6, "power_abi_imports")
        artifact = "libJinghuBoard.a"
        invoke(["ar", "--format=darwin", "rcsD", artifact, *sorted(records)], folder)
        raw = (folder / artifact).read_bytes()
        n = verify_archive(
            raw,
            {key: (folder / key).read_bytes() for key in records},
            {s: k for k, v in records.items() for s in v["defined"]},
        )
        for f in [*records, artifact, proof.name, consumer_obj.name, check_power.name]:
            os.replace(folder / f, out / f)
    return dict(
        arch=arch,
        target=target,
        objects=records,
        definitions=len(defs),
        external=sorted(imports),
        boot_layout=layout,
        consumer_source_sha256=digest(user),
        cpp_consumer=consumer_info,
        power_consumer=power_info,
        member_count=n,
        archive_sha256=digest(raw),
        archive=report_path(out / artifact),
        xnu_builtins=builtins,
        missing_xnu_builtins=[k for k, v in builtins.items() if not v],
    )


def build():
    profile = verify_profile()
    system, headers, written = setup()
    sources = sorted(p for p in (ROOT / "drivers").rglob("*.c") if p.is_file())
    need(
        sources and all(p.resolve().is_relative_to(ROOT / "drivers") for p in sources),
        "source_path",
    )
    version = invoke(["clang", "--version"], ROOT).decode("utf8").splitlines()[0]
    rows = [build_arch(a, sources, system, headers) for a in PROFILE]
    need(
        all(rows[0]["boot_layout"]["abi"] == row["boot_layout"]["abi"] for row in rows),
        "layout_difference",
    )
    need(
        all(
            rows[0]["objects"][k]["defined"] == row["objects"][k]["defined"]
            for row in rows
            for k in rows[0]["objects"]
        ),
        "export_difference",
    )
    return dict(
        status="host-verified",
        scope="board objects and public header layout, no kernel linkage",
        profile=profile,
        device_verified=False,
        bootable=False,
        linked_xnu=False,
        compiled_full_kernel=False,
        compiler=dict(
            source=zig.URI,
            archive_sha256=zig.SHA,
            zig=zig.VERSION,
            clang=version,
            file_sha256=digest(zig.PROGRAM.read_bytes()),
            signature_verified=True,
        ),
        public_type_adapters={k: digest(v.encode("ascii")) for k, v in written.items()},
        layout_test_sha256=digest(ABI.read_bytes()),
        power_test_sha256=digest((ROOT / "tests/native/power_consumer.cpp").read_bytes()),
        headers={
            report_path(p): digest(p.read_bytes()) for p in sorted((ROOT / "drivers").rglob("*.h"))
        },
        sdk=None,
        targets=rows,
    )


def render(r):
    rows = [
        "# Apple ARM 板级交叉编译",
        "",
        f'已用 [官方 Zig {zig.VERSION}](https://ziglang.org/download/) 中的 {r["compiler"]["clang"]} 实际生成 Mach-O 可重定位目标文件与 Darwin 静态库。用[官方清单](https://ziglang.org/download/index.json)的 SHA-256 和签名复核。编译器仅在工程 build 下使用，未安装。',
        "",
        "| 目标 | C 对象 | 导出定义 | 待平台提供 |",
        "|---|---:|---:|---|",
    ]
    for t in r["targets"]:
        rows.append(
            f'| {t["target"]} | {t["member_count"]} | {t["definitions"]} | {", ".join(t["external"]) or "无"} |'
        )
    rows += [
        "",
        "复算每个文件的 Mach-O 类型、CPU 子类型、目标版本、段边界和符号表。逐成员核对静态库和 Darwin 符号索引归属，C++ 调用端引用每个 C 接口并另测充电结构布局。目标系统版本字段是编译参数，不能证明具备 26C62 系统。",
        "",
        "使用锁定的 DarwinBoot BootArgs.h、XNU ARM64 boot.h 及设备树声明独立编译布局断言。提供临时基础类型、不引入完整 SDK。"
        "三个编译目标的交接结构均为 1152 字节、8 字节对齐。13 组字段的宽度与偏移以及视频和树结构已核对。探针对象与驱动库分开。",
        "",
        "另以 26C62 候选配置的 ARM64e 内核平台参数做隔离对照。它使用 iOS 27.0 部署平台并定义 XNU_TARGET_OS_OSX，目标用户空间仍为 macOS 27.3。没有获取 iOS 或 macOS 系统。",
        "",
        "## 尚未满足的构建条件",
        "",
        "公开的 XNU kalloc.h 涉及的内建函数中，本编译器缺少 "
        + ", ".join(r["targets"][1]["missing_xnu_builtins"])
        + "。"
        "参见 [UniXNU 构建要求](https://unixnu.com/guide/requirements) 与 [macOS 适配说明](https://unixnu.com/porting/macos)。"
        "尚无完整内核、目标 SDK、硬件资源、驱动链接、可启动文件或平板执行结果。这些对象未在平板上运行。部分整数函数另有[主机指令回放](../arm-replay/summary.md)。",
        "",
        "[每个对象的校验值与符号](build.json) · [布局探针](../../tests/native/arm_boot_layout.c)",
        "",
    ]
    return "\n".join(rows)


def main():
    publish(
        REPORT,
        "build",
        dict(status="incomplete", device_verified=False, bootable=False),
        "# 交叉编译尚未通过\n",
    )
    try:
        r = build()
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as e:
        print(type(e).__name__, str(e)[:450], file=sys.stderr)
        return 2
    publish(REPORT, "build", r, render(r))
    for t in r["targets"]:
        print(t["target"], t["member_count"], t["definitions"], t["external"], t["archive_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
