"""Compile only local bookkeeping C and compare its host event outcomes with Python."""
import argparse
import ast
import ctypes
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/mali-bridge"
FILES = ("drivers/graphics/JinghuMaliBridge.c", "tests/native/mali_bridge_replay.c")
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
        output = BUILD / "bridge.dll"
        command = [str(binary / "cl.exe"), "/nologo", "/std:c11", "/W4", "/WX", "/O2", "/LD", "/MT",
                   *[str(ROOT / src) for src in FILES], "/link", "/OUT:bridge.dll",
                   "/EXPORT:jhmb_event_size", "/EXPORT:jhmb_replay", "/EXPORT:jhmb_alias_contract", "/INCREMENTAL:NO"]
    else:
        output = BUILD / "bridge.so"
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

if __package__:
    from . import mali_bridge as bridge
    from .os_records import digest, publish, read_bytes
else:
    import mali_bridge as bridge
    from os_records import digest, publish, read_bytes


class Event(ctypes.Structure):
    _fields_ = [(key, ctypes.c_uint32 if i < 12 else ctypes.c_uint64)
                for i, key in enumerate(bridge.COLUMNS)]


def bind(binary):
    library = ctypes.CDLL(str(binary))
    library.jhmb_event_size.argtypes = []
    library.jhmb_event_size.restype = ctypes.c_uint32
    bridge.need(library.jhmb_event_size() == ctypes.sizeof(Event), "event_layout")
    fn = library.jhmb_replay
    fn.restype = ctypes.c_int
    fn.argtypes = [ctypes.POINTER(Event), ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
    classifier = library.jhmb_alias_contract
    classifier.argtypes = [ctypes.c_uint32] * 7
    classifier.restype = ctypes.c_int
    return fn, classifier


def compare(fn, events):
    reference = bridge.simulate(events)
    args = (Event * len(events))(*(Event(**vars(e)) for e in events))
    before = bytes(args)
    output = (ctypes.c_uint32 * len(bridge.METRICS))()
    code = fn(args, len(args), output, len(output))
    bridge.need(before == bytes(args), "input_mutated")
    bridge.need(0 <= code < len(bridge.REASONS), "rejection_changed_state")
    native = {"reason": bridge.REASONS[code], "metrics": dict(zip(bridge.METRICS, output))}
    if native != reference:
        raise ValueError(f"model_mismatch: {reference} {native}")
    return native["reason"]


def scenario(resource_count, frames, rng):
    """Generate independent valid timelines, including retired failures and withheld presentation."""
    rows = [dict(op="query", abi=2, count=rng.randint(2, 4)), dict(op="group", count=2), dict(op="heap")]
    sizes = {i: 4096 * rng.randint(1, 256) for i in range(1, resource_count + 1)}
    for r, length in sizes.items():
        rows.extend([dict(op="import", resource=r, length=length), dict(op="map", resource=r)])
    for command in range(1, frames + 1):
        subset = rng.sample(list(sizes), rng.randint(1, resource_count))
        for r in subset:
            rows.append(dict(op="sync", resource=r, offset=0, length=rng.choice([0, sizes[r]]), flags=0))
        request = bool(rng.randrange(2))
        if request:
            rows.append(dict(op="request", command=command))
        rows.append(bridge.scanout_plan(writes_scanout=True, command=command, aliases=subset))
        failed = False
        for queue in range(2):
            rows.append(dict(op="submit", command=command, queue=queue, flags=1))
            outcome = rng.choice([1, 1, 1, 2, 3])
            rows.append(dict(op="result", command=command, queue=queue, status=outcome, fence=command * 2))
            if outcome == 2:
                outcome = rng.choice([1, 3])
                rows.append(dict(op="wait", command=command, queue=queue, status=outcome,
                                 fence=command * 2 + rng.randrange(2)))
            if outcome == 3:
                failed = True
                break
        if not failed:
            for r in subset:
                rows.append(dict(op="sync", resource=r, offset=0, length=sizes[r], flags=1))
        rows.append(dict(op="end", command=command, status=5 if failed else 4))
        if request and not failed:
            rows.extend([dict(op="present", command=command), dict(op="display_ack", command=command)])
        else:
            rows.append(dict(op="drop", command=command))
    for r in reversed(list(sizes)):
        rows.extend([dict(op="unmap", resource=r), dict(op="free", resource=r)])
    rows.extend([dict(op="heap_close"), dict(op="group_close")])
    return bridge.parse_trace({**bridge.BASE, "events": rows})


def check_batches(classifier):
    checked = 0
    for variant in (0, 1, 2, 3):
        for selector in (22, 23, 24, 25, 26, 27):
            for n in (0, 1, 2, 8, 9, 31, 32, 33, 63, 64, 65, 2**32 - 1):
                size = 8 * (n + (2 if selector == 23 else 1)) & 0xffffffff
                for length in (size, size + 1, 0):
                    for roles in ((n, 0, 0), (0, n, 0), (0, 0, n), (n, 1, 0),
                                  (1, max(n - 1, 0), 0), (0xffffffff, 2, 0)):
                        args = (variant, selector, n, length, *roles)
                        expected = bridge.alias_contract(*args)
                        code = classifier(*args)
                        bridge.need(0 <= code < len(bridge.REASONS) and bridge.REASONS[code] == expected,
                                    "batch_mismatch")
                        checked += 1
    return checked


def suite(fn, classifier):
    from types import SimpleNamespace
    rng = random.Random(260062)
    histogram = dict.fromkeys(bridge.REASONS, 0)

    def record(events):
        reason = compare(fn, events)
        histogram[reason] += 1
        return reason

    example = bridge.parse_trace(bridge.load())
    bridge.need(record(example) == "ok", "nominal")
    for n in range(len(example)):
        bridge.need(record(example[:n]) == "incomplete", "accepted_prefix")
    for op in ("written", "dirty"):
        event = bridge.normalize({"op": op, "aliases": [1], "count": 1})
        bridge.need(record(example[:10] + [event] + example[10:]) == "unsupported", "extension")
    # Mutate single fields, including byte counts, high bits, stale commands and unsupported selectors.
    for i, event in enumerate(example):
        for field in bridge.COLUMNS:
            limit = 2**64 - 1 if field in bridge.COLUMNS[12:] else 2**32 - 1
            for value in (0, 1, limit):
                if getattr(event, field) == value:
                    continue
                replacement = SimpleNamespace(**{**vars(event), field: value})
                record(example[:i] + [replacement] + example[i + 1:])
    for _ in range(128):
        batch = scenario(rng.randint(1, 8), rng.randint(1, 10), rng)
        bridge.need(record(batch) == "ok", "generated_positive")
        at = rng.randrange(len(batch))
        record(batch[:at] + batch[at + 1:])
        record(batch[:at] + [batch[at]] + batch[at:])
        record(batch[:at] + list(reversed(batch[at:])))
    bridge.need(all(histogram.values()), "uncovered_return_code")
    return {"batch_classifications": check_batches(classifier),
            "comparisons": sum(histogram.values()), "outcomes": histogram, "seed": 260062,
            "generated_valid_timelines": 128, "reference_mismatches": 0,
            "atomic_rejection_checks": True, "input_mutations": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args()
    name = "native-analysis" if args.analyze else "native"
    data = {"status": "incomplete", "device_verified": False, "hardware_transactions": 0}
    publish(bridge.REPORT, name, data, "# G925 主机回放\n\n本轮尚未完成。\n")
    result = suite(*bind(compile_model()))
    targets = analyze() if args.analyze else []
    inputs = [*FILES, "drivers/graphics/JinghuMaliBridge.h", "tools/mali_bridge.py",
              "tools/mali_bridge_native.py", "fixtures/mali-bridge/dual-queue.json"]
    data.update(status="host-verified", kind="synthetic", apple_analysis_only=targets,
                files={p: digest(read_bytes(ROOT / p)) for p in inputs},
                metal_available=None, physical_display_confirmations=None, **result)
    message = (f"# G925 主机回放\n\n已核对 {result['comparisons']} 条合成轨迹，"
               f"另核对 {result['batch_classifications']} 组别名分类，C 与 Python 一致。未访问设备。详见 [接口说明](../../docs/mali-bridge.md)。\n")
    publish(bridge.REPORT, name, data, message)
    print("host-verified", result, "static targets", targets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
