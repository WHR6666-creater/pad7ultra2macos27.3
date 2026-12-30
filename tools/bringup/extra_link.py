"""Extra O80 archive and second-link checks. Run only inside kernel_build.py."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

LOCAL = Path("/local")
BOARD = Path("/o80")
ROOT = Path("/work/26C62")
ADDITION = "jinghu-extra/libO80Checks.a"
EXPORTS = {"O80Transfer": ("o80_transfer_layout", "o80_transfer_replay", "o80_profile_replay"),
           "O80Capacity": ("o80_capacity_review",),
           "O80Demand": ("o80_review_demand",),
           "O80Idle": ("o80_batch_wakes", "o80_idle_hint"),
           "O80Blit": ("o80_copy_frame",),
           "O80PAuth": ("o80_pa_batch", "o80_pa_selftest")}


def compile_extra(stage):
    import link
    from stage import command, result
    from target import require, digest, TARGET
    from macho import audit_object
    env = link.configure(stage)
    folder = Path("build/jinghu-extra")
    folder.mkdir(exist_ok=False)
    inc = result(os.environ["CROSS_CLANG"], "-print-resource-dir") + "/include"
    flags = ["xcrun", "clang", "-target", TARGET, "-mkernel", "-ffreestanding",
             "-mgeneral-regs-only", "-fno-common", "-fno-omit-frame-pointer", "-O2",
             "-Wall", "-Wextra", "-Werror", "-std=c11", "-nostdinc", "-isystem", inc,
             "-I/drivers/handoff", "-DXNU_TARGET_OS_OSX", "-DXNU_ARM64_16K_PAGES=1",
             "-DXNU_NATIVE_PAN=1", "-fptrauth-function-pointer-type-discrimination", "-c"]
    files, objects = {}, []
    for name, exports in sorted(EXPORTS.items()):
        for suffix in (".c", ".h"):
            files[name + suffix] = digest(BOARD / (name + suffix))
        output = folder / (name + ".o")
        command(*flags, BOARD / (name + ".c"), "-o", output)
        audit_object(output.read_bytes())
        found = result("llvm-nm", "--defined-only", "--extern-only", "--just-symbol-name", output)
        require(sorted(found.splitlines()) == sorted("_" + x for x in exports),
                "unexpected bridge export set")
        objects.append(output)
    command("xcrun", "ar", "rcs", Path("build") / ADDITION, *objects)
    (folder / "inputs.json").write_text(json.dumps(files, sort_keys=True, indent=2) + "\n")
    # Retain every baseline archive and add the board objects as an independent library.
    link.ARCHIVES = link.ARCHIVES + (ADDITION,)
    link.make_kernel(env, stage, "link")


def inspect(stage):
    import audit
    from target import require, digest
    from macho import audit_kernel
    root = stage / "tree"
    out = stage / "extended.json"
    out.write_text('{"result":"incomplete"}\n')
    audit.SUPPORT += ("build/" + ADDITION,)
    audit.COUNTS += (len(EXPORTS),)
    result = audit.audit(stage)
    mapping = (stage / "link.map").read_text(errors="surrogateescape")
    table = audit.parse_map(mapping)
    api = (Path("/board") / "exports.txt").read_text().splitlines()
    extra = sorted(s for group in EXPORTS.values() for s in group)
    image = (root / audit.OBJ / audit.KERNEL).read_bytes()
    full = audit_kernel(image, api + extra)
    require(full["sha256"] == result["kernel"]["sha256"] and full["api_symbols"] == len(api) + len(extra) == 56,
            "extension not in the audited link")
    names = {}
    for match in re.finditer(r"^0x(\w+)\s+0x(\w+)\s+\[\s*(\d+)\]\s+_(o80_\w+)$", mapping, re.M):
        require(match[4] not in names and int(match[2], 16), "ambiguous extension map")
        names[match[4]] = table[int(match[3])]
    require(set(names) == set(extra), "extension symbols missing")
    for unit, exports in EXPORTS.items():
        for name in exports:
            require(names[name].endswith(ADDITION + "(" + unit + ".o)"), "wrong object origin")
    audit.verify_map(image, root / audit.OBJ, mapping, table, api + extra)
    files = json.loads((root / "build/jinghu-extra/inputs.json").read_bytes())
    require(files == {name + e: digest(BOARD / (name + e)) for name in EXPORTS for e in (".c", ".h")},
            "board code changed since compilation")
    summary = {k: result[k] for k in (
        "result", "board", "example", "os_profile", "xnu_source", "darwin", "triple", "patched_tree",
        "patch_count", "prepared_tree", "page_shift", "target_define", "link_map_sha256",
        "source_commits", "kernel_objects", "extra_objects", "llvm_undefined", "bootable",
        "prelinked", "target_executed", "device_accessed", "device_verified", "real_memory_bytes",
        "userspace_abi_verified", "compiler_sha256", "bootstrap_sha256", "libraries", "rejection_tests")}
    summary.update(kernel=full, additional_exports=extra, board_modules=24+len(EXPORTS), registered_drivers_verified=False,
                   extension_files=files, baseline_api=len(api), extension_symbols_in_link_map=len(names),
                   scripts={name: digest(Path("/checks") / name) for name in ("kernel_build.py", "extra_link.py")})
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("verified", full["sha256"], len(api) + len(extra), "APIs")


if __name__ == "__main__":
    if not (LOCAL / "stage.py").is_file() or not (ROOT / "tree").is_dir():
        raise SystemExit("run through kernel_build.py")
    sys.path.insert(0, str(LOCAL))
    if sys.argv[1:] == ["link"]:
        compile_extra(ROOT)
    elif sys.argv[1:] == ["audit"]:
        inspect(ROOT)
    else:
        raise SystemExit("unknown step")
