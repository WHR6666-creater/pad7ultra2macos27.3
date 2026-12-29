"""Host C vs Python replay of the same synthetic desktop timeline. No device calls."""
from collections import Counter
import ctypes as ct
import os
from pathlib import Path
import random
import shutil
import subprocess

if __package__:
    from . import desk_replay as desk, desk_replay_scan as timing
    from . import input_native as abi, input_pogo_native as pogo, input_analyze
    from .os_records import parse_json, read_bytes, publish, digest
else:
    import desk_replay as desk
    import desk_replay_scan as timing
    import input_native as abi
    import input_pogo_native as pogo
    import input_analyze
    from os_records import parse_json, read_bytes, publish, digest

ROOT = desk.ROOT
BUILD = ROOT / "build/desk-replay"
SOURCE = ("drivers/display/JinghuGop.c", "drivers/display/JinghuScan.c",
          "drivers/input/JinghuThp.c", "drivers/input/JinghuHid.c", "drivers/input/JinghuPogo.c")
TARGETS = ("arm64-apple-darwin", "arm64e-apple-darwin")
SEED = 0x08012060
U64, U32, U8, P = abi.U64, abi.U32, abi.U8, ct.POINTER


class Sample(ct.Structure):
    _fields_ = [("t_ns", U64), ("serial", U32), ("frame", U32)]


class Stats(ct.Structure):
    _fields_ = (abi.fields("elapsed_ns rate_millihz longest_interval_ns", U64)
                + abi.fields("samples duplicates missing repeated_frames off_period cadence_match"))


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def env():
    return dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD), TMPDIR=str(BUILD))


def compile_host():
    BUILD.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        command = r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /O2 /W4 /WX /LD ..\..\drivers\display\JinghuGop.c ..\..\drivers\display\JinghuScan.c ..\..\drivers\input\JinghuThp.c ..\..\drivers\input\JinghuHid.c ..\..\drivers\input\JinghuPogo.c /link /OUT:desk.dll /EXPORT:jh_scan_series /EXPORT:jh_gop_validate /EXPORT:jh_thp_init /EXPORT:jh_thp_frame /EXPORT:jh_hid_encode /EXPORT:jh_pogo_frame /EXPORT:jh_pogo_drop
exit /b %ERRORLEVEL%
"""
        (BUILD / "compile.cmd").write_text(command, "ascii")
        run = ["cmd.exe", "/d", "/c", "compile.cmd"]
        path = BUILD / "desk.dll"
    else:
        path = BUILD / "desk.so"
        run = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-fPIC", "-shared",
               *(str(ROOT/s) for s in SOURCE), "-o", str(path)]
    subprocess.run(run, check=True, cwd=BUILD, env=env(), timeout=90)
    dll = ct.CDLL(str(path))
    dll.jh_scan_series.argtypes = (P(Sample), U32, U32, P(Stats))
    dll.jh_gop_validate.argtypes = (P(abi.Mode), P(abi.Layout))
    dll.jh_thp_init.argtypes = (P(abi.Tracker), P(abi.Tuning))
    dll.jh_thp_frame.argtypes = (P(abi.Tracker), P(abi.Scratch), U64, P(abi.U16), U32, P(abi.Batch))
    dll.jh_hid_encode.argtypes = (P(abi.Batch), P(abi.Report))
    dll.jh_pogo_frame.argtypes = (P(pogo.Native), U32, P(U8), U32)
    dll.jh_pogo_drop.argtypes = (P(pogo.Native),)
    dll.jh_pogo_drop.restype = None
    return dll


def static_checks():
    binary = shutil.which("clang-tidy")
    if not binary and os.name == "nt":
        binary = str(Path(os.environ["ProgramFiles"]) /
                     "Microsoft Visual Studio/2022/Community/VC/Tools/Llvm/x64/bin/clang-tidy.exe")
    if not binary:
        raise FileNotFoundError("clang-tidy unavailable")
    headers = BUILD / "headers"
    headers.mkdir(exist_ok=True, parents=True)
    (headers / "stdint.h").write_text(input_analyze.SHIM, "ascii")
    (headers / "stddef.h").write_text("typedef __SIZE_TYPE__ size_t;\n#define NULL ((void*)0)\n", "ascii")
    for target in TARGETS:
        subprocess.run([binary, "--quiet", "--config={}", "--checks=" + input_analyze.CHECKS,
                        "--warnings-as-errors=*", *SOURCE, "--", "-std=c11", "-target", target,
                        "-ffreestanding", "-nostdinc", "-Ibuild/desk-replay/headers",
                        "-Wall", "-Wextra", "-Wconversion", "-Werror"],
                       cwd=ROOT, env=env(), timeout=90, check=True)


def compare_series(dll, rows, hz):
    samples = (Sample*len(rows))(*(Sample(t, n, pid) for n, t, pid in rows))
    original = bytes(samples)
    stats = Stats()
    ct.memset(ct.byref(stats), 0x7f, ct.sizeof(stats))
    rc = dll.jh_scan_series(samples, len(rows), hz, stats)
    check(bytes(samples) == original, "input mutated")
    got = {name: getattr(stats, name) for name, _ in Stats._fields_}
    try:
        expected = timing.cadence(rows, hz)
    except ValueError:
        check(rc == -1 and not any(got.values()), "invalid series leaked results")
        return "rejected"
    if expected["rate_millihz"] is None:
        expected["rate_millihz"] = 0
    check(rc == 0 and got == expected, "series mismatch")
    return "matched"


class Mirror:
    def __init__(self, dll):
        self.dll, self.counts = dll, Counter()

    def gop(self, mode, layout):
        actual = abi.Layout()
        check(self.dll.jh_gop_validate(abi.Mode(**mode), actual) == 0 and
              all(getattr(actual, name) == value for name, value in layout.items()), "GOP mismatch")
        self.counts["gop"] += 1

    def scan(self, seg, display):
        for stream, hz in ((seg["scans"], seg["mode_hz"]),
                           ([[n, t, 0] for n, t in seg["te"]], display["expected_te_hz"]),
                           ([[n, t, 0] for n, t, _ in seg["touch"]], 0)):
            if stream:
                check(compare_series(self.dll, stream, hz) == "matched", "event cadence")
                self.counts["series"] += 1

    def start(self, config):
        self.pogo = pogo.Native()
        self.reset_touch(config)

    def reset_touch(self, config):
        self.tracker, self.scratch = abi.Tracker(), abi.Scratch()
        check(self.dll.jh_thp_init(self.tracker, abi.Tuning(**vars(config))) == 0, "touch init")
        self.counts["touch_init"] += 1

    def touch(self, n, samples, expected):
        output, hid = abi.Batch(), abi.Report()
        check(self.dll.jh_thp_frame(self.tracker, self.scratch, n, abi.as_matrix(samples),
                                    abi.CELLS, output) == 0 and self.dll.jh_hid_encode(output, hid) == 1,
              "touch rejected")
        check(output.sequence == hid.sequence == n and output.active == hid.active == expected["active"]
              and output.count == hid.count == len(expected["events"])
              and (output.width, output.height) == (expected["width"], expected["height"]), "HID header")
        for i, event in enumerate(expected["events"]):
            row, point = output.events[i], hid.points[i]
            contact = {name: getattr(row.contact, name) for name, _ in abi.Contact._fields_}
            contact.update(phase=desk.touch.PHASES[row.phase], touching=bool(point.touching),
                           x_absolute=point.x_absolute, y_absolute=point.y_absolute)
            check(point.id == row.contact.id and point.phase == row.phase and contact == event, "HID point")
        self.counts["touch_batches"] += 1
        self.counts["hid_events"] += hid.count

    def cover(self, action, data, expected):
        if action == "rx_open":
            raw = (U8 * len(data)).from_buffer_copy(data)
            check(self.dll.jh_pogo_frame(self.pogo, 1, raw, len(data)) in (0, 2), "cover packet")
        else:
            self.dll.jh_pogo_drop(self.pogo)
        check(self.pogo.snapshot() == expected, "cover state")
        self.counts["cover_steps"] += 1


def extra_series(dll):
    totals = Counter()
    check(dll.jh_scan_series(None, 1, 60, Stats()) == -1 and
          dll.jh_scan_series(None, 1, 60, None) == -1, "null arguments")
    rows = [[i, i, i+1] for i in range(8193)]
    for values, hz in ((rows, 60), (rows[:-1], 60), ([], 120), ([[0,0,0]], 59),
                       ([[0,0,0],[timing.MAX32,timing.DAY,0]], 120),
                       ([[0,0,0],[1,timing.DAY+1,0]], 60),
                       ([[1,timing.MAX64-1,1],[2,timing.MAX64,2]], 120)):
        totals[compare_series(dll, values, hz)] += 1
    rng = random.Random(SEED)
    for _ in range(1200):
        hz = rng.choice((60,90,120))
        samples = [[i, 1_000_000_000*i//hz, i//2+1] for i in range(hz+1)]
        idx, mode = rng.randrange(1, hz), rng.randrange(8)
        if mode == 1:
            samples.insert(idx, samples[idx][:])
        elif mode == 2:
            samples.pop(idx)
        elif mode == 3:
            samples[idx][1] = samples[idx-1][1]
        elif mode == 4:
            samples[idx][2] = 0
        elif mode == 5:
            samples[idx][1] += 2_000_000
        elif mode == 6:
            samples[idx][0] -= 1
        elif mode == 7:
            hz = 0
        totals[compare_series(dll, samples, hz)] += 1
    return dict(totals)


def main():
    out = desk.REPORT
    publish(out, "native", {"status": "blocked", "device_verified": False}, "# 原生对照尚未完成\n")
    dll = compile_host()
    mirror = Mirror(dll)
    blob = read_bytes(desk.FIX / "synthetic.json")
    result = desk.review(parse_json(blob), mirror)
    check(not result["device_verified"] and result == desk.review(parse_json(blob)), "altered trace")
    checks = extra_series(dll)
    static_checks()
    files = (*SOURCE, *(s[:-2] + ".h" for s in SOURCE))
    report = {"status": "host-verified", "kind": "synthetic", "device_verified": False,
              "fixture_sha256": digest(blob), "counts": dict(mirror.counts),
              "extra_series": checks, "null_input_cases": 2, "seed": SEED,
              "targets_static_only": list(TARGETS), "apple_sdk": None, "linked_for_apple": False,
              "sources": {s: digest((ROOT/s).read_bytes()) for s in files}}
    lines = ["# 桌面合成序列的主机 C 对照", "",
             "仅编译项目自有模块。主机 C 与 Python 对照同一份合成记录。", "",
             "| 项目 | 数量 |", "|---|---:|"]
    lines += [f"| {key} | {total} |" for key, total in mirror.counts.items()]
    lines += ["", f'额外时序对照 {sum(checks.values())} 组，含 {checks["rejected"]} 组预期拒绝。'
              "另有 2 组空指针检查。", "",
              "arm64 与 arm64e 两个 Apple 目标仅用 clang-tidy 静态分析，未使用 SDK、链接 XNU 或访问设备。", ""]
    publish(out, "native", report, "\n".join(lines))
    print("Synthetic C replay", dict(mirror.counts), checks, "analyzed", TARGETS)


if __name__ == "__main__":
    main()
