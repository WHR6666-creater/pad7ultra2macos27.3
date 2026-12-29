"""Native x64 host replay of the isolated board modules using MSVC and Zig Clang."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import tempfile

from .. import arm_objects as arm
from .restore import require
from .sources import HERE, PROJECT

INCLUDE = [PROJECT / "boards/jinghu/bringup", PROJECT / "drivers/handoff"]
SOURCES = ([INCLUDE[0] / name for name in ("O80PAuth.c", "O80Transfer.c")] +
           [INCLUDE[1] / name for name in ("JinghuBoot.c", "JinghuMemory.c", "JinghuSpan.c")] +
           [PROJECT / "drivers/display/JinghuGop.c"])
EXPORT = ("o80_pa_batch", "o80_pa_selftest", "o80_transfer_layout", "o80_transfer_replay")


def build(temp):
    for vendor in ("clang", "msvc"):
        (temp / vendor).mkdir()
    (temp / "extra.def").write_text("EXPORTS\n" + "\n".join(EXPORT) + "\n", "ascii")
    includes = "".join('/I"' + os.path.relpath(p, temp) + '"\n' for p in INCLUDE)
    (temp / "include.rsp").write_text(includes, "ascii")
    (temp / "driver.rsp").write_text(includes + "".join(
        '"' + os.path.relpath(p, temp) + '"\n' for p in SOURCES), "ascii")

    def compile_one(src):
        arm.invoke(["clang", "-target", "x86_64-pc-windows-msvc", "-std=c11", "-O2",
                    "-ffreestanding", "-fno-builtin", "-nostdinc", "-Wall", "-Wextra", "-Werror",
                    "-isystem", str(arm.zig.PROGRAM.parent / "lib/include"),
                    *["-I" + str(x) for x in INCLUDE], "-c", str(src),
                    "-o", str(temp / "clang" / (src.stem + ".obj"))], PROJECT)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(compile_one, SOURCES))
    sub = subprocess.run(["cmd.exe", "/d", "/c", str(HERE / "build.cmd")],
                         capture_output=True, cwd=temp, timeout=120, env=arm.zig.environment())
    if sub.returncode:
        detail = (sub.stdout + sub.stderr).decode("utf8", "replace")[-1550:]
        raise ValueError(detail.replace(str(PROJECT), "<project>"))
    require(sub.stdout.count(b"PASS transfer:") == sub.stdout.count(b"PASS pauth") == 2,
            "both tests must run on both builds")


def replay():
    require(os.name == "nt", "this replay uses MSVC")
    arm.zig.verify()
    arm.zig.unpack()
    build_dir = PROJECT / "build/bringup"
    require(build_dir.resolve() == build_dir, "linked build directory")
    build_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build_dir, prefix="wcheck-") as temp:
        build(Path(temp))
        for name in ("msvc", "clang"):
            path = Path(temp) / name / "check.dll"
            require(path.is_file() and path.resolve() == path, "linked or missing native library")
            print("PASS", name, "x64 native transfer and CPU harnesses")
    return 0


if __name__ == "__main__":
    raise SystemExit(replay())
