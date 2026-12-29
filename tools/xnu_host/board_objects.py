"""Compile the O80 value-only C modules for this XNU target. No hardware registration."""
from pathlib import Path
import json
import os
import sys

from stage import command, result
from target import BOARD, TARGET, digest, require

OUT = Path("build/jinghu-board")
SOURCES = Path("/drivers")


def compile_board():
    sys.path.insert(0, str(Path("scripts").resolve()))
    from kernel_target import check_object

    inputs = sorted(SOURCES.glob("*/*.c"))
    require(len(inputs) == len({p.stem for p in inputs}) == 24, "driver set changed")
    OUT.mkdir(parents=True, exist_ok=True)
    flags = [
        "xcrun", "clang", "-target", TARGET, "-mkernel", "-ffreestanding", "-mgeneral-regs-only",
        "-fno-common", "-fno-omit-frame-pointer", "-Wall", "-Wextra", "-Werror",
        "-O2", "-std=c11", "-nostdinc", "-isystem", result(os.environ["CROSS_CLANG"],
        "-print-resource-dir") + "/include", "-DXNU_TARGET_OS_OSX", "-DXNU_ARM64_16K_PAGES=1",
        "-DXNU_NATIVE_PAN=1", "-c"
    ]
    objects = []
    for src in inputs:
        obj = OUT / (src.stem + ".o")
        command(*flags, src, "-o", obj)
        check_object(obj.read_bytes(), src.name)
        objects.append(obj)
    archive = OUT / "libJinghuBoard.a"
    require(not archive.exists(), "refusing stale archive")
    command("xcrun", "ar", "rcs", archive, *objects)
    symbols = result("llvm-nm", "--defined-only", "--extern-only", "--just-symbol-name", archive)
    found = sorted(s[1:] for s in symbols.splitlines() if s.startswith("_") and not s.endswith(":"))
    expected = (BOARD / "exports.txt").read_text().splitlines()
    require(len(set(expected)) == len(expected) == 46 and found == expected, "board ABI mismatch")
    manifest = {str(p.relative_to(SOURCES)): digest(p)
                for p in sorted(inputs + list(SOURCES.glob("*/*.h")))}
    (OUT / "source.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    print(f"O80 {TARGET} board archive: {len(objects)} modules and {len(found)} external symbols")
