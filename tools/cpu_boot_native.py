"""Host cross-check of attached C metadata validators against independent Python calculations."""
import argparse
import ast
import ctypes
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/cpu-boot"
FILES = ("drivers/handoff/JinghuPlatform.c", "drivers/handoff/JinghuCpuBoot.c")
TARGETS = ("arm64-apple-darwin", "arm64e-apple-darwin")


def paths():
    vs = Path(os.environ["ProgramFiles"]) / "Microsoft Visual Studio/2022/Community/VC/Tools"
    sdk = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10"
    return vs, sdk


def environment():
    BUILD.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD), TMPDIR=str(BUILD))
    for name in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(name, None)
    return env


def compile_model():
    env = environment()
    if os.name == "nt":
        vs, sdk = paths()
        vc = max(p for p in (vs / "MSVC").iterdir() if (p / "bin/Hostx64/x64/cl.exe").is_file())
        version = max(p.name for p in (sdk / "Include").iterdir() if (p / "ucrt").is_dir())
        binary = vc / "bin/Hostx64/x64"
        env["PATH"] = str(binary) + os.pathsep + env["PATH"]
        env["INCLUDE"] = os.pathsep.join(str(p) for p in
            [vc / "include", *(sdk / "Include" / version / key for key in ("ucrt", "shared", "um"))])
        env["LIB"] = os.pathsep.join(str(p) for p in
            [vc / "lib/x64", *(sdk / "Lib" / version / key / "x64" for key in ("ucrt", "um"))])
        output = BUILD / "cpu_boot.dll"
        command = [str(binary / "cl.exe"), "/nologo", "/std:c11", "/W4", "/WX", "/O2", "/LD", "/MT",
                   *[str(ROOT / src) for src in FILES], "/link", "/OUT:cpu_boot.dll",
                   "/EXPORT:jh_cpu_affinity", "/EXPORT:jh_cpu_counter_to_mach", "/EXPORT:jh_cpu_delay_to_counter",
                   "/EXPORT:jh_cpu_boot_check", "/INCREMENTAL:NO"]
    else:
        output = BUILD / "cpu_boot.so"
        command = ["cc", "-std=c11", "-Wall", "-Wextra", "-Wconversion", "-Werror", "-O2",
                   "-fPIC", "-shared", *[str(ROOT / src) for src in FILES], "-o", str(output)]
    subprocess.run(command, check=True, cwd=BUILD, env=env, timeout=90)
    return output


def analyze():
    env = environment()
    tree = ast.parse((ROOT / "tools/input_analyze.py").read_text(encoding="utf8"))
    settings = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("SHIM", "CHECKS")}
    headers = BUILD / "headers"
    headers.mkdir(exist_ok=True)
    (headers / "stddef.h").write_text("typedef __SIZE_TYPE__ size_t;\n", encoding="ascii")
    (headers / "stdint.h").write_text(settings["SHIM"], encoding="ascii")
    exe = shutil.which("clang-tidy")
    if not exe and os.name == "nt":
        exe = str(paths()[0] / "Llvm/x64/bin/clang-tidy.exe")
    if not exe:
        raise RuntimeError("clang-tidy unavailable")
    for target in TARGETS:
        subprocess.run([exe, "--quiet", "--config={}", "--checks=" + settings["CHECKS"],
                        "--warnings-as-errors=*", *FILES, "--", "-std=c11", "-target", target,
                        "-ffreestanding", "-nostdinc", "-I" + str(headers), "-Wall", "-Wextra",
                        "-Wconversion", "-Werror"], check=True, cwd=ROOT, env=env, timeout=90)
    return list(TARGETS)

if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import cpu_boot as cpu
from tools.os_records import digest, publish, read_bytes

U, V, Ptr = ctypes.c_uint32, ctypes.c_uint64, ctypes.POINTER


class Sample(ctypes.Structure):
    _fields_ = [(k, V) for k in ("affinity", "before", "after")] + [
        (k, U) for k in ("frequency", "intid", "ipi")]


class Profile(ctypes.Structure):
    _fields_ = [("mpidr", V * 10)] + [(k, V) for k in ("gicd", "gicd_size", "gicr", "gicr_size", "stride")] + [
        ("virtual_ppi", U)]


class Row(ctypes.Structure):
    _fields_ = [("sample", Sample)] + [(k, U) for k in ("cpu_index", "cluster", "gicr_slot",
        "gicr_affinity", "gicr_last", "online", "secondary_step", "failure", "timer_seen")]


class Clock(ctypes.Structure):
    _fields_ = [(k, U) for k in ("boot_cpu", "counter_hz", "mach_hz", "scaled")] + [("timer_ppi", U * 4)]


class Route(ctypes.Structure):
    _fields_ = [("cpu_mask", U), ("gicr_mask", U), ("slot_by_cpu", U * 10), ("cpu_by_slot", U * 10)]


def bind(lib):
    for name, args in {
        "jh_cpu_boot_check": [Ptr(Profile), Ptr(Profile), Ptr(Clock), Ptr(Row), ctypes.c_size_t, Ptr(Route)],
        "jh_cpu_affinity": [V, Ptr(U)],
        "jh_cpu_counter_to_mach": [V, U, Ptr(V)],
        "jh_cpu_delay_to_counter": [U, U, Ptr(U), Ptr(U)],
    }.items():
        fn = getattr(lib, name)
        fn.argtypes = args
        fn.restype = ctypes.c_int
    return lib


def observe(lib, ref, meta, expected, corrupt=None):
    gic = ref["gic"]
    profile = Profile((V * 10)(*ref["mpidr"]), *gic["distributor"], *gic["redistributors"],
                      gic["stride"], ref["ppi"][2])
    observed = Profile.from_buffer_copy(profile)
    if corrupt is not None:
        setattr(observed, corrupt, getattr(observed, corrupt) + 1)
    clock = Clock(meta["boot_cpu"], cpu.RAW, meta["mach_hz"], meta["scaled"], (U * 4)(*ref["ppi"]))
    items = [Row(Sample(s["mpidr"], s["tick0"], s["tick1"], s["cntfrq"], s["timer_irq"], s["ipi_ack"]),
                 *(s[k] for k, _ in Row._fields_[1:])) for s in meta["samples"]]
    samples = (Row * len(items))(*items)
    outputs = Route()
    ctypes.memset(ctypes.byref(outputs), 0x7f, ctypes.sizeof(outputs))
    before = bytes(samples)
    result = lib.jh_cpu_boot_check(profile, observed, clock, samples, len(items), outputs)
    cpu.require(result == int(expected) and bytes(samples) == before, "native_acceptance")
    if not expected:
        cpu.require(not any(bytes(outputs)), "stale_routing")
    if corrupt is not None:
        return
    try:
        checked = cpu.check_samples(ref, meta)
    except ValueError:
        cpu.require(not expected, "python_false_negative")
    else:
        cpu.require(expected and outputs.cpu_mask == outputs.gicr_mask == 1023
                    and list(outputs.slot_by_cpu) == checked["gicr_slot_by_cpu"]
                    and list(outputs.cpu_by_slot) == checked["cpu_by_gicr_slot"], "native_routing")


def suite(lib):
    rng = random.Random(802662)
    ref = cpu.facts()
    base = cpu.make_synthetic(ref, cpu.synthetic_blob())
    positives = negatives = 0
    for i in range(128):
        meta = deepcopy(base)
        meta["boot_cpu"] = rng.randrange(10)
        meta["scaled"] = bool(i % 2)
        meta["mach_hz"] = cpu.MACH if meta["scaled"] else cpu.RAW
        rng.shuffle(meta["samples"])
        slots = rng.sample(range(10), 10)
        for row, slot in zip(meta["samples"], slots):
            row.update(gicr_slot=slot, gicr_last=slot == 9,
                       secondary_step=0 if row["cpu_index"] == meta["boot_cpu"] else 7)
        observe(lib, ref, meta, True)
        positives += 1
        selected = meta["samples"][i % 10]
        for field, wrong in (("gicr_slot", 10), ("gicr_affinity", selected["gicr_affinity"] ^ 1),
                             ("gicr_last", not selected["gicr_last"]), ("failure", 1), ("secondary_step", 5),
                             ("cntfrq", cpu.MACH), ("mpidr", 2**32), ("timer_irq", 11), ("ipi_ack", False),
                             ("timer_seen", False), ("online", False), ("tick1", selected["tick0"]),
                             ("cpu_index", 10), ("cluster", 4)):
            old = selected[field]
            selected[field] = wrong
            observe(lib, ref, meta, False)
            selected[field] = old
            negatives += 1
    for field in ("gicd", "gicd_size", "gicr", "gicr_size", "stride", "virtual_ppi"):
        observe(lib, ref, base, False, field)
        negatives += 1
    for bad in ({"boot_cpu": 10}, {"mach_hz": cpu.RAW}, {"samples": base["samples"][:-1]}):
        observe(lib, ref, dict(base, **bad), False)
        negatives += 1
    counter_cases = delay_cases = 0
    for scaled in (False, True):
        for i in [0, 1, 4, 5, 7, 8, 9, 2**63 - 1, 2**64 - 1] + [rng.getrandbits(64) for _ in range(4096)]:
            out = V()
            cpu.require(lib.jh_cpu_counter_to_mach(i, scaled, out) and
                        out.value == cpu.counter_to_mach(i, scaled), "counter_disagreement")
            counter_cases += 1
        for i in [0, 1, 4, 5, 6, 1342177279, 1342177280, 2**31 - 1] + [rng.getrandbits(31) for _ in range(4096)]:
            first, split = U(), U()
            cpu.require(lib.jh_cpu_delay_to_counter(i, scaled, first, split) and
                        (first.value, split.value) == cpu.delay_to_counter(i, scaled), "delay_disagreement")
            delay_cases += 1
    value = U(99)
    for raw in (0, 0xff00ffffff, 0x1200345678, 0x0900):
        cpu.require(lib.jh_cpu_affinity(raw, value) and value.value == cpu.packed_affinity(raw), "affinity")
    for invalid in (1 << 24, 1 << 40, 2**64 - 1):
        cpu.require(not lib.jh_cpu_affinity(invalid, value) and value.value == 0, "affinity_mask")
    first, split = U(99), U(99)
    cpu.require(not lib.jh_cpu_delay_to_counter(1 << 31, 1, first, split) and
                first.value == split.value == 0, "delay_invalid")
    return {"valid_traces": positives, "invalid_traces": negatives, "counter_cases": counter_cases,
            "delay_cases": delay_cases, "affinity_cases": 7, "invalid_delay_cases": 1, "seed": 802662,
            "mismatches": 0, "register_accesses": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args()
    name = "native-analysis" if args.analyze else "native"
    data = {"status": "incomplete", "kind": "synthetic", "device_verified": False}
    publish(cpu.OUT, name, data, "# CPU 主机测试\n\n本轮尚未完成。\n")
    result = suite(bind(ctypes.CDLL(str(compile_model()))))
    targets = analyze() if args.analyze else []
    sources = [*FILES, "drivers/handoff/JinghuCpuBoot.h", "drivers/handoff/JinghuPlatform.h",
               "tools/cpu_boot.py", "tools/cpu_boot_native.py", "fixtures/cpu-boot/source.json"]
    data.update(status="host-verified", apple_analysis_only=targets,
                sources={p: digest(read_bytes(ROOT / p)) for p in sources}, **result)
    publish(cpu.OUT, name, data, "# CPU 主机测试\n\n离线 CPU 路由与时钟换算已通过。"
            "没有读写设备。详见 [复核说明](../../docs/cpu-boot.md)。\n")
    print(result, "static targets", targets)


if __name__ == "__main__":
    main()
