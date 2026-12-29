"""Exercise the same C policy code as the arm64e archive on two native Linux builds."""
from __future__ import annotations

import ctypes
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from macho import check

ROOT = Path("/project")
sys.path.insert(0, str(ROOT / "tools"))
import board_matrix


def run(*args):
    subprocess.run(args, check=True)


def build(directory, cc, names):
    files = sorted(Path("/drivers").glob("*/*.c"))
    check(len(files) == 24, "board inputs")
    objects = []
    for src in files:
        obj = directory / (src.stem + ".o")
        run(cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wpedantic", "-fPIC",
            "-fno-common", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-c", src, "-o", obj)
        objects.append(obj)
    lib = directory / "board.so"
    run("gcc", "-shared", "-Wl,-z,defs", "-fsanitize=undefined", *objects, "-o", lib)
    # Exercise a native C++ consumer independently. Sanitizers run only on Linux programs.
    power = directory / "power"
    run("g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
        "-fno-sanitize-recover=all", ROOT / "tests/native/power_consumer.cpp", *objects, "-o", power)
    run(power)
    return board_matrix.exercise(ctypes.CDLL(str(lib)), names)


def main():
    api = Path("/board/exports.txt").read_text().splitlines()
    results = []
    for cc in ("gcc", "clang-18"):
        with tempfile.TemporaryDirectory(prefix=f"o80-{cc}-") as tmp:
            results.append(build(Path(tmp), cc, api))
    check(results[0] == results[1], "host compilers disagree")
    calls = results[0]["calls"]
    check(len(calls) == 46 and set(api) == set(calls) and all(calls.values()), "missing board call")
    encoded = json.dumps(results[0], sort_keys=True).encode("utf8")
    print(json.dumps(dict(compilers=["gcc", "clang-18"], called=len(calls),
                          calls_per_build=sum(calls.values()), mismatches=0, target_execution=False,
                          synthetic=True, result_sha256=hashlib.sha256(encoded).hexdigest())))


if __name__ == "__main__":
    main()
