"""Cross-check each link input, ld64 map, board exports, compiler trace and XNU image."""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

from macho import audit_kernel, audit_object, check, commands, MH_EXECUTE, symbol_table
from pins import load_pins
from evidence import NEGATIVE, identities

BOARD = Path("/board")
OBJ = Path("build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837")
KERNEL = "mach.development.bcm2837.unstripped"
SUPPORT = (".cache/fakeroot/usr/local/lib/kernel/libcc_kext.a",
           ".cache/fakeroot/usr/local/lib/kernel/libfirehose_kernel.a",
           "build/armdt-platform/libArmDTPlatform.a", "build/armcpu/libArmCpu.a",
           "build/libpthread-kernel/libpthread_kernel.a", "build/jinghu-board/libJinghuBoard.a")
COUNTS = (6, 1, 1, 1, 4, 24)
EXTRAS = ("lastkerneldataconst.o", "lastkernelconstructor.o", "nonlto.o", "version.o")
MEMORY = ("_arm_vm_excluded_range", "_arm_vm_excluded_bytes", "_arm_vm_outside_range",
          "_vm_outside_first_index", "_arm_vm_outside_base", "_arm_vm_outside_end")
OTHER = ("__start", "_pmap_sign_user_ptr", "_pmap_auth_user_ptr", "_cs_validate_page",
         "_source_pthread_status", "_vm_pageout", "_vm_compressor_init")
EXPECTED = {"XNU_TARGET_OS_OSX", "XNU_ARM64_16K_PAGES=1", "XNU_NATIVE_PAN=1"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(*args):
    return subprocess.check_output(args, text=True, errors="surrogateescape")


def load(path):
    return json.loads(path.read_text().strip().rstrip(","))


def compile_records(obj):
    files = [Path(line) for line in (obj / "link.filelist").read_text().splitlines()]
    check(len(files) == len(set(files)) == 1088, "XNU object list changed")
    languages = collections.Counter()
    for file in files:
        check(file.resolve() == file and file.is_relative_to(obj), "foreign object")
        audit_object(file.read_bytes())
        record = load(file.with_name(file.name + ".json"))
        args = record["arguments"]
        language = args[1]
        check(language in ("-xc", "-xc++", "-xassembler-with-cpp"), f"language {language}")
        languages[language[2:]] += 1
        defines = {value for flag, value in zip(args, args[1:]) if flag == "-D"}
        check(EXPECTED <= defines and not ({"XNU_TARGET_OS_IOS", "XNU_SOURCE_CORECRYPTO14=1"}
                                          & defines), f"inconsistent target {file.name}")
        check("-fptrauth-function-pointer-type-discrimination" in args and
              "--target=arm64e-apple-ios27.0" in args, "missing arm64e ABI")
        check(not any(s.startswith(("/usr/include", "-I/usr/include")) for s in args),
              "host header path in target")
        if file.name == "start.o":
            check("XNU_NATIVE_ARCH_TIMER=1" in defines, "timer input")
    constants = (obj / "osfmk/DEVELOPMENT/assym.s").read_text()
    for name in ("PGSHIFT", "PGSHIFT_NUM"):
        check(re.findall(rf"^#define\s+{name}\s+(\d+)\s*$", constants, re.M) == ["14"],
              "expected 16 KiB page constant")
    for name in EXTRAS:
        audit_object((obj / name).read_bytes())
    return files, dict(languages)


def parse_map(mapping):
    body = mapping.splitlines()
    check(body[1:3] == ["# Arch: arm64e", "# Object files:"], "map target")
    objects = {}
    for line in body[3:body.index("# Sections:")]:
        m = re.fullmatch(r"\[\s*(\d+)\]\s+(.+)", line)
        check(m and int(m[1]) not in objects, "malformed map object")
        objects[int(m[1])] = m[2]
    check(set(objects) == set(range(len(objects))), "noncontinuous map")
    check(objects[0] == "linker synthesized" and objects[1].endswith("/symbolsets.plist"),
          "unexpected synthesized inputs")
    return objects


def members(root, table, files):
    check({Path(table[i]) for i in range(2, 2 + len(files))} == set(files), "filelist vs link map")
    after = 2 + len(files)
    check(tuple(table[i] for i in range(after, after + 4)) == EXTRAS, "extra kernel objects")
    used = list(table.values())[after + 4:]
    selected = []
    archives = {}
    for source, count in zip(SUPPORT, COUNTS):
        archive = root / source
        names = text("llvm-ar", "t", archive).splitlines()
        check(len(names) == len(set(names)) == count, "member count " + archive.name)
        for name in names:
            check(re.fullmatch(r"[\w.-]+\.o", name), "member name")
            data = subprocess.check_output(["llvm-ar", "p", archive, name])
            audit_object(data)
            selected.append(f"{archive}({name})")
        archives[archive.name] = {"members": count, "sha256": sha(archive)}
    check(sorted(used) == sorted(selected), "archive contents differ from linked members")
    return archives


def verify_map(data, obj, mapping, table, api):
    wanted = {"_" + s for s in api} | set(MEMORY + OTHER)
    symtab, _ = symbol_table(data, commands(data, MH_EXECUTE), {s.encode("ascii") for s in wanted})
    pattern = re.compile(r"^(0x\w+)\s+(0x\w+)\s+\[\s*(\d+)\]\s+(\S+)$", re.M)
    board_objects = set()
    seen = set()
    for match in pattern.finditer(mapping):
        name = match[4]
        if name not in wanted:
            continue
        check(name not in seen and int(match[1], 16) == symtab[name.encode("ascii")][0],
              "map address mismatch: " + name)
        seen.add(name)
        origin = table[int(match[3])]
        if name.startswith("_jh"):
            check("/libJinghuBoard.a(" in origin and int(match[2], 16) > 0,
                  "board export not supplied by the board")
            board_objects.add(origin)
        if name == "_source_pthread_status":
            check(origin.endswith("/libpthread_kernel.a(source_pthread_bootstrap.o)"), "pthread origin")
    check(seen == wanted and len(board_objects) == 24, "missing map symbols")
    image = obj / KERNEL
    check(not text("llvm-nm", "-u", image).strip(), "llvm-nm undefineds")
    header = text("llvm-objdump", "--macho", "--private-headers", image)
    pc = re.findall(r"\bpc (0x[0-9A-Fa-f]+)", header)
    check(len(pc) == 1 and int(pc[0], 16) == symtab[b"__start"][0], "LLVM entry mismatch")
    check("LC_UNIXTHREAD" in header and "__thread_starts" in header, "LLVM image kind")


def negative_controls(data, api):
    """Modify only byte arrays in memory. No changed image is written."""
    thread, = [p for tag, p, _ in commands(data, MH_EXECUTE) if tag == 5]
    edits = (("file-type", 12, "<I", 1), ("cpu-subtype", 8, "<I", 0),
             ("undefined-flag", 24, "<I", 0), ("truncated", None, None, None),
             ("thread-pc", thread + 272, "<Q", 0), ("wrong-export", None, None, None))
    rejected = []
    for name, offset, fmt, new in edits:
        changed = bytearray(data) if offset is not None else data
        if offset is not None:
            struct.pack_into(fmt, changed, offset, new)
        if name == "truncated":
            changed = data[:512]
        try:
            audit_kernel(changed, api if name != "wrong-export" else api + ["jh_not_in_this_kernel"])
        except ValueError:
            rejected.append(name)
    check(rejected == NEGATIVE, "a negative control was accepted")
    return rejected


def read_tests(stage):
    logs = stage.parent / "logs"
    check("negative control passed" in (logs / "compiler-check.log").read_text(), "compiler probe")
    iig = json.loads((logs / "iig.log").read_text().splitlines()[-1])
    replay = json.loads((logs / "matrix.log").read_text().splitlines()[-1])
    check(iig["reference_matches"] == 213 and iig["target_contract"] == "checked", "interface results")
    check(replay["called"] == 46 and replay["mismatches"] == 0, "Linux matrix")
    return iig, replay


def audit(stage):
    root = stage / "tree"
    obj = root / OBJ
    data = (obj / KERNEL).read_bytes()
    api = (BOARD / "exports.txt").read_text().splitlines()
    check(len(set(api)) == len(api) == 46, "board API")
    report = audit_kernel(data, api)
    check(b"Darwin Kernel Version 25.5.0:" in data and b"UniXNU-jinghu/26C62-host" in data,
          "kernel version or host label")
    check(report["sdk_field"] == 27 << 16, "linker deployment metadata")
    bootstrap = (stage / "bootstrap.macho").read_bytes()
    first = audit_kernel(bootstrap)
    check(report["sha256"] != first["sha256"] and b"_jh_dynamic_validate\x00" not in bootstrap,
          "stale image")
    check(data == (obj / (KERNEL + ".noctf")).read_bytes(), "unexpected final binary change")
    files, languages = compile_records(obj)
    mapping = (stage / "link.map").read_text(errors="surrogateescape")
    table = parse_map(mapping)
    archives = members(root, table, files)
    verify_map(data, obj, mapping, table, api)
    board_source = {str(p.relative_to("/drivers")): sha(p) for p in Path("/drivers").glob("*/*")
                    if p.suffix in (".c", ".h")}
    check(len(board_source) == 48 and board_source == load(root / "build/jinghu-board/source.json"),
          "driver inputs changed")
    tree = root / ".cache/xnu-work"
    git_tree = (stage / "linux.tree").read_text().strip()
    check(text("git", "-C", tree, "write-tree").strip() == git_tree, "tree changed")
    subprocess.run(["git", "-C", tree, "diff-files", "--quiet"], check=True)
    patches = load(stage / "inputs.json")
    check(patches["patch_tree"] == "91600fb34371b8b7648327698bae9dd6c099b181", "patch identity")
    check(len(patches["patches"]) == 65, "series changed")
    check(git_tree == "7fcc8847977f82c1544c902df73962f0e37d61b5", "unreviewed source tree")
    iig, replay = read_tests(stage)
    return {
        "interfaces": iig, "host_replay": replay, "rejection_tests": negative_controls(data, api),
        "build_inputs": identities(Path(__file__).resolve().parent, BOARD),
        "schema": 1, "result": "host-linked", "board": "jinghu", "example": True,
        "os_profile": "macos-27.3-26C62", "xnu_source": "12377.121.6", "darwin": "25.5.0",
        "target_define": "XNU_TARGET_OS_OSX", "page_shift": 14, "triple": "arm64e-apple-ios27.0",
        "patch_count": 65, "patched_tree": patches["patch_tree"], "prepared_tree": git_tree,
        "source_commits": {name: pair[1] for name, pair in load_pins().items()},
        "board_sources": board_source, "kernel": report, "bootstrap_sha256": first["sha256"],
        "kernel_objects": len(files), "languages": languages, "extra_objects": len(EXTRAS),
        "libraries": archives, "memory_symbols": list(MEMORY), "board_symbols_in_link_map": len(api),
        "compiler_sha256": sha(Path("/opt/unixnu-linux/llvm/bin/clang")),
        "link_map_sha256": sha(stage / "link.map"), "llvm_undefined": 0,
        "prelinked": False, "target_executed": False, "bootable": False, "device_accessed": False,
        "device_verified": False, "userspace_abi_verified": False, "real_memory_bytes": None,
    }


if __name__ == "__main__":
    path = Path(sys.argv[1])
    out = path / "audit.json"
    out.write_text('{"result":"incomplete"}\n')
    result = audit(path)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result["kernel"])
    print(result["languages"])
