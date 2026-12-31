"""Native x64 host replay of the isolated board modules using MSVC and Zig Clang."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import subprocess
import tempfile
import sys

from .. import arm_objects as arm
from .restore import require
from .sources import HERE, PROJECT

INCLUDE = [PROJECT / "boards/jinghu/bringup", PROJECT / "drivers/handoff"]
UNITS = ("O80PAuth", "O80Transfer", "O80Capacity", "O80Idle", "O80Blit", "O80Demand",
         "O80Startup", "O80Panel", "O80Light", "O80Color", "O80Speakers", "O80Dual", "O80Quiet")
SOURCES = ([INCLUDE[0] / (name + ".c") for name in UNITS] +
           [INCLUDE[1] / name for name in ("JinghuBoot.c", "JinghuMemory.c", "JinghuSpan.c")] +
           [PROJECT / "drivers/display/JinghuGop.c"])
EXPORT = ("o80_pa_batch", "o80_pa_selftest", "o80_transfer_layout", "o80_transfer_replay",
          "o80_capacity_review", "o80_profile_replay", "o80_idle_hint", "o80_batch_wakes",
          "o80_copy_frame", "o80_review_demand", "host_policy_sizes", "host_experience_sizes",
          "o80_console_probe", "o80_panel_variant", "o80_panel_step", "o80_frame_at_scan",
          "o80_millilux", "o80_light_step", "o80_convert_row", "o80_speaker_path",
          "o80_speaker_cycle", "o80_gpt_review", "o80_storage_budget", "o80_boot_choice",
          "o80_boot_key", "o80_quiesce_step")


def build(temp):
    for vendor in ("clang", "msvc"):
        (temp / vendor).mkdir()
    (temp / "extra.def").write_text("EXPORTS\n" + "\n".join(EXPORT) + "\n", "ascii")
    includes = "".join('/I"' + os.path.relpath(p, temp) + '"\n' for p in INCLUDE)
    (temp / "include.rsp").write_text(includes, "ascii")
    units = SOURCES + [PROJECT / "tests/native/o80_sizes.c"]
    (temp / "driver.rsp").write_text(includes + "".join(
        '"' + os.path.relpath(p, temp) + '"\n' for p in units), "ascii")

    def compile_one(src):
        arm.invoke(["clang", "-target", "x86_64-pc-windows-msvc", "-std=c11", "-O2",
                    "-ffreestanding", "-fno-builtin", "-nostdinc", "-Wall", "-Wextra", "-Werror",
                    "-isystem", str(arm.zig.PROGRAM.parent / "lib/include"),
                    *["-I" + str(x) for x in INCLUDE], "-c", str(src),
                    "-o", str(temp / "clang" / (src.stem + ".obj"))], PROJECT)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(compile_one, units))
    sub = subprocess.run(["cmd.exe", "/d", "/c", str(HERE / "build.cmd")],
                         capture_output=True, cwd=temp, timeout=120, env=arm.zig.environment())
    if sub.returncode or sub.stdout.count(b"PASS ") != 10:
        detail = (sub.stdout + sub.stderr).decode("utf8", "replace")[-1550:]
        raise ValueError(detail.replace(str(PROJECT), "<project>"))
    require(sub.stdout.count(b"PASS transfer:") == sub.stdout.count(b"PASS pauth") ==
            sub.stdout.count(b"PASS energy:") == sub.stdout.count(b"PASS dual:") ==
            sub.stdout.count(b"PASS media:") == 2,
            "all five tests must run on both builds")


def replay():
    require(os.name == "nt", "this replay uses MSVC")
    arm.zig.verify()
    arm.zig.unpack()
    build_dir = PROJECT / "build/bringup"
    require(build_dir.resolve() == build_dir, "linked build directory")
    build_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build_dir, prefix="wcheck-") as temp:
        build(Path(temp))
        results = []
        for name in ("msvc", "clang"):
            path = Path(temp) / name / "check.dll"
            require(path.is_file() and path.resolve() == path, "linked or missing native library")
            # A short-lived process releases the DLL before the temporary tree is removed.
            program = ("import ctypes,json,sys; from tools.bringup import efficiency as e, experience as x; "
                       "lib=ctypes.CDLL(sys.argv[1]); print(json.dumps([e.results(lib),x.results(lib)],sort_keys=True))")
            test = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", program, str(path)],
                                  cwd=PROJECT, text=True, capture_output=True, timeout=160)
            require(test.returncode == 0, "native work comparison: " + test.stderr[-900:])
            results.append(json.loads(test.stdout))
            print("PASS", name, "dual SKU, timers, OLED, audio and mirrored GPT")
        require(results[0] == results[1], "Windows compilers disagree")
        return results[0]


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compare", action="store_true", help="require the recorded Linux result")
    options = ap.parse_args()
    result = replay()
    if options.compare:
        evidence = json.loads((PROJECT/"reports/bringup/matrix.json").read_bytes())
        require(result == [evidence["native"]["efficiency"], evidence["native"]["experience"]], "Windows and Linux outcomes disagree")
        print("PASS cross-platform comparison")
