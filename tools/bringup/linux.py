"""Offline ARM compatibility matrix. Only run via the isolated namespace in host.py."""
from __future__ import annotations

from collections import Counter
import ctypes as c
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import sys

from . import darwin, sources, replay, restore, sku_matrix, efficiency, experience
from .restore import require
from .windows import INCLUDE, SOURCES, UNITS
from ..xnu_host.macho import audit_object

TESTS = sources.PROJECT / "tests/native"
CC = darwin.CC
INC = ["-I"+str(p) for p in INCLUDE]
WARN = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-O2"]
PA = ["-march=armv8.3-a+pauth", "-fptrauth-calls", "-fptrauth-returns",
      "-fptrauth-auth-traps", "-fptrauth-function-pointer-type-discrimination"]
EXT = Path("/extra/kernel.macho")
MANDATORY = {"pacia", "pacibsp", "blraa", "retab"}


def invoke(*cmd, capture=False, expected=0, env=None):
    ret = subprocess.run(list(map(str, cmd)), stdout=subprocess.PIPE, env=env,
                         text=True, timeout=120)
    require(ret.returncode == expected, "unexpected status from " + Path(cmd[0]).name +
            f": {ret.returncode} != {expected}")
    return ret.stdout if capture else None


def code_counts(path):
    """Count instruction classes in our own products. No addresses, opcodes or data dumped."""
    cmd = ["llvm-objdump", "-d", "--no-show-raw-insn", "--no-leading-addr",
           "--mattr=+pauth", str(path)]
    result = Counter()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as child:
        for line in child.stdout:
            words = line.lstrip().split(None, 1)
            if words and re.fullmatch(r"(?:pac|aut|blra|bra)[a-z0-9]+|reta[ab]", words[0]):
                result[words[0]] += 1
        require(child.wait(timeout=90) == 0, "LLVM listing failed")
    require(MANDATORY.issubset(result), "missing authenticated control flow")
    return dict(sorted(result.items()))


def macros(shape):
    return ["-DO80_" + name + "=" + hex(value) + "ULL"
            for name, value in zip(("KERNEL_BASE", "KERNEL_END", "KERNEL_ENTRY", "TEXT_START",
                                    "TEXT_END"), shape)]


def native(work, geom, oracle, cc):
    """No hardware boot. Enable UBSan on both x86-64 builds and keep its aborts."""
    stem = work / cc
    flags = [cc, *INC, *WARN, "-fsanitize=undefined", "-fno-sanitize-recover=all"]
    runtime = ["-fno-sanitize-link-runtime", "-lubsan"] if cc == "clang" else []
    rows = []
    for name in ("pauth", "transfer", "energy", "media", "dual"):
        out = stem.with_suffix("." + name)
        invoke(*flags, *macros(geom), *SOURCES, TESTS / ("o80_" + name + ".c"),
               *runtime, "-o", out)
        require(("PASS " + name) in invoke(out, capture=True), "test main did not complete")
        rows.append(name)
    target = stem.with_suffix(".so")
    invoke(*flags, "-fPIC", "-shared", *SOURCES, TESTS / "o80_sizes.c", *runtime, "-o", target)
    lib = c.CDLL(str(target))
    return dict(tests=rows, undefined_behavior_checks=True, replay=replay.compare(lib, oracle, geom),
                experience=experience.results(lib), efficiency=efficiency.results(lib),
                profiles=sku_matrix.compare(lib, oracle, geom))


def arm(work, geom):
    base = [*INC, *WARN, "-ffreestanding", "-fno-builtin", "-mgeneral-regs-only"]
    linux = [CC, "-target", "aarch64-linux-pauthtest", *base, *PA]
    apple = [CC, "-target", "arm64e-apple-ios27.0", *base, *PA]
    coff = [CC, "-target", "aarch64-pc-windows-msvc", *base]
    arm_objects = []
    for src in [*SOURCES, TESTS/"o80_pauth.c", TESTS/"o80_transfer.c", TESTS/"o80_energy.c",
                TESTS/"o80_media.c", TESTS/"o80_dual.c"]:
        out = work / (src.stem + ".elf.o")
        invoke(*linux, *macros(geom), "-DO80_LINUX_ENTRY=1", "-DO80_TRANSFER_SUITE=1",
               "-c", src, "-o", out)
        arm_objects.append(out)
    # Compile the same board sources to both target object formats. Do not execute them.
    evidence = {}
    for src in SOURCES[:len(UNITS)]:
        obj = work / (src.stem + ".macho.o")
        win = work / (src.stem + ".obj")
        invoke(*apple, "-c", src, "-o", obj)
        invoke(*coff, "-c", src, "-o", win)
        audit_object(obj.read_bytes())
        require(win.read_bytes()[:2] == b"\x64\xaa", "wrong ARM64 COFF machine")
        evidence[src.stem] = dict(apple_sha256=restore.digest(obj.read_bytes()),
                                  coff_machine="ARM64", linux_sha256=restore.digest(
                                      (work/(src.stem+".elf.o")).read_bytes()))
    for kind in ("elf", "macho"):
        target = work / ("O80PAuth."+kind+".o")
        evidence["O80PAuth"][kind+"_ops"] = code_counts(target)
    entry = work / "aux.o"
    exe = work / "test.elf"
    invoke(CC, "-target", "aarch64-linux-gnu", "-c", TESTS/"o80_start.S", "-o", entry)
    invoke("ld.lld", "-static", "--build-id=none", "--no-undefined", "-e", "_start",
           entry, *arm_objects, "-o", exe)
    require(not invoke("llvm-nm", "-u", exe, capture=True).strip(), "unresolved test symbol")
    ops = code_counts(exe)
    require(ops["blraa"] >= 3, "callback and EFI test doubles must use authenticated calls")
    env = dict(os.environ, LD_LIBRARY_PATH="/deps/usr/lib/x86_64-linux-gnu")
    emulator = Path("/deps/usr/bin/qemu-aarch64")
    version = invoke(emulator, "--version", capture=True, env=env).splitlines()[0].split()[2]
    for cpu, status in (("max", 0), ("cortex-a53", 77)):
        invoke(emulator, "-cpu", cpu, exe, expected=status, env=env)
    return dict(assembler_objects=evidence,
                emulator_version=version, test_elf_sha256=restore.digest(exe.read_bytes()),
                target="aarch64-linux-pauthtest", emulated_valid_calls=65536, operations=ops,
                cpu_max_status=0, cpu_a53_refused_before_call=77,
                executed="own-linux-user-mode-test", apple_code_executed=False,
                kernel_executed=False, pac_on_o80_verified=False)


def main():
    require(sys.platform.startswith("linux") and os.getuid() != 0 and not sys.flags.optimize,
            "unprivileged checks with assertions required")
    efficiency.verify_source(Path("/cpu.dtsi"))
    kernel = restore.read_file(EXT, sources.EXTENDED_IMAGE)
    geom = darwin.image_geometry(kernel)
    core = sources.verified("/core", "core")
    files = sources.verified("/src/darwin", "darwin")
    with tempfile.TemporaryDirectory(dir="/tmp") as name:
        work = Path(name)
        results = {}
        results["darwin"] = darwin.exercise_upstream(files, work/"darwin", EXT)
        results["abi"] = darwin.check_abi(work/"darwin")
        results["protocol"] = darwin.check_protocol(core, work)
        oracle = darwin.oracle(files, work)
        values = (darwin.U64 * 3)()
        require(not oracle.geometry(kernel, len(kernel), values) and tuple(values) == geom[:3],
                "parser mismatch")
        results["geometry"] = dict(memory_span=geom[1]-geom[0], entry_offset=geom[2]-geom[0],
                                   real_kernel_metadata=True, file_executed=False)
        runs = {vendor: native(work, geom, oracle, vendor) for vendor in ("gcc", "clang")}
        require(runs["gcc"] == runs["clang"], "native compilers disagree")
        results["native"] = dict(compilers=sorted(runs), **runs["gcc"])
        results["arm"] = arm(work, geom)
        results["linked_kernel_ops"] = code_counts(EXT)
        require(results["linked_kernel_ops"].get("pacga", 0) > 0, "generic instruction missing")
    results.update(kernel_sha256=sources.EXTENDED_IMAGE[1], target_device_executed=False,
                   os_prelinked=False, bootable=False, device_verified=False)
    print(json.dumps(results, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
