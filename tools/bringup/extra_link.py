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
           "O80Startup": ("o80_console_probe",),
           "O80Panel": ("o80_panel_variant", "o80_panel_step", "o80_frame_at_scan"),
           "O80Light": ("o80_millilux", "o80_light_step"),
           "O80Color": ("o80_convert_row",),
           "O80Speakers": ("o80_speaker_path", "o80_speaker_cycle"),
           "O80Dual": ("o80_gpt_review", "o80_storage_budget", "o80_boot_choice", "o80_boot_key"),
           "O80Quiet": ("o80_quiesce_step",),
           "O80PAuth": ("o80_pa_batch", "o80_pa_selftest")}


def xnu_observer(argv, output):
    """Use the exact private definitions and header roots from this XNU build.

    Never execute a command line supplied by the compilation database.
    Only include options, feature definitions and the selected meta header
    are imported from this specific translation unit.
    """
    import link
    from stage import command
    from target import require
    cwd = link.OUT.resolve() / "osfmk/DEVELOPMENT"
    obj = json.loads((cwd / "startup.o.json").read_text().strip().rstrip(","))
    require(Path(obj["directory"]) == cwd and
            Path(obj["file"]) == Path(".cache/xnu-work/osfmk/kern/startup.c").resolve(),
            "wrong XNU startup compile record")
    args = obj["arguments"]
    opts = []
    for i, key in enumerate(args):
        if key not in ("-I", "-D", "-U", "-include"):
            continue
        value = args[i + 1]
        require(value and not value.startswith(("-", "@")) and "\n" not in value and
                (key != "-I" or (cwd/value).resolve().is_relative_to(ROOT/"tree")) and
                (key != "-include" or value == "meta_features.h"), "unexpected XNU compile option")
        opts.extend((key, value))
    require({"XNU_KERNEL_PRIVATE", "KERNEL", "XNU_ARM64_16K_PAGES=1", "XNU_NATIVE_PAN=1",
             "XNU_TARGET_OS_OSX", "meta_features.h"}.issubset(opts), "XNU startup compile features")
    # Clang's kernel dialect supports typeof in the public STARTUP macro.
    flags = [s for s in argv if not s.startswith(("-DXNU_", "-I/drivers"))]
    command(*flags, "-std=gnu11", "-DO80_XNU_STARTUP=1", "-ffreestanding",
            "-fno-strict-aliasing", "-fno-builtin", "-Wno-unused-parameter",
            *opts, BOARD / "O80Startup.c", "-o", output.resolve(), cwd=cwd)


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
        if name == "O80Startup":
            xnu_observer(flags, output)
        else:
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


def observer_proof(image, root, mapping, table):
    """Match the compiler's STARTUP entry and the O80 callback to one object."""
    import struct
    from stage import result
    from target import require
    import macho
    obj = root / "build/jinghu-extra/O80Startup.o"
    rel = result("llvm-objdump", "--macho", "--reloc", obj)
    block = rel.split("Relocation information (__BOOTDATA,__init_entry_set)")
    require(len(block) == 2 and
            len(re.findall(r"^00000008\b.*\b_jinghu_observe_console$", block[1], re.M)) == 1 and
            all(re.search(r"\bBR26\s+False\s+_" + name + "$", block[0], re.M)
                for name in ("PE_current_console", "SecureDTGetProperty", "SecureDTLookupEntry",
                             "o80_console_probe", "kprintf")), "observer relocation mismatch")
    matches = re.findall(
        r"^0x(\w+)\s+0x(\w+)\s+\[\s*(\d+)\]\s+"
        r"(___startup_EARLY_BOOT_entry_jinghu_observe_console_\d+)$", mapping, re.M)
    require(len(matches) == 1, "missing or duplicate STARTUP entry")
    address, size, idx, label = matches[0]
    addr = int(address, 16)
    cmds = macho.commands(image, macho.MH_EXECUTE)
    sections = macho.parse_segments(image, cmds)[1]
    init = sections["__BOOTDATA", "__init_entry_set"]
    symbols, _ = macho.symbol_table(image, cmds, {label.encode(), b"_jinghu_observe_console"})
    require(table[int(idx)].endswith(ADDITION + "(O80Startup.o)") and int(size, 16) == 24 and
            init[0] <= addr and addr+24 <= init[1] and (addr-init[0]) % 24 == 0 and
            symbols[label.encode()][:2] == (addr, init[3]) and
            symbols[b"_jinghu_observe_console"][1] == sections["__TEXT_EXEC", "__text"][3],
            "invalid EARLY_BOOT entry")
    sub, rank, ptr, arg = struct.unpack_from("<IIQQ", image, init[2] + addr-init[0])
    require(sub == 18 and rank == 0x7fffffff and ptr != 0 and not arg, "observer record")
    return dict(section="__BOOTDATA,__init_entry_set", phase="EARLY_BOOT", callback="jinghu_observe_console",
                entry_bytes=24, entries=1, object="O80Startup.o", writes_to_hardware=False)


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
    require(full["sha256"] == result["kernel"]["sha256"] and full["api_symbols"] == len(api) + len(extra) == 70,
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
    summary.update(startup=observer_proof(image, root, mapping, table), kernel=full, additional_exports=extra, board_modules=24+len(EXPORTS), registered_drivers_verified=False,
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
