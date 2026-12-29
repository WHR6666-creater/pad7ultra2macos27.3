"""Single Windows host build, or run(lib) on the existing x64 board matrix. No firmware I/O."""
from __future__ import annotations

import ctypes as ct
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/"build/hob-review"
U, Q, B, P = ct.c_uint32, ct.c_uint64, ct.c_uint8, ct.POINTER


class Evidence(ct.Structure):
    _fields_ = [(k, Q) for k in (
        "epoch origin_epoch hob_epoch table_epoch copy_epoch live_epoch owner_epoch "
        "origin_start origin_size handoff_x0 entry_x0 copy_start copy_size table_copy live_copy "
        "owner_start owner_size observed_start observed_end prepi_ns table_ns lookup_ns final_ns "
        "entry_count entry_value_bytes table_count fresh_origin chosen_plain mailbox_excluded "
        "padding_bytes padding_confirmed").split()]


class Span(ct.Structure):
    _fields_ = [("start", Q), ("size", Q)]


class Result(ct.Structure):
    _fields_ = [(k, Q) for k in
                "fdt_bytes source_bytes rounded_bytes padding_bytes sector_count last_sector".split()]


def compile_host():
    BUILD.mkdir(exist_ok=True, parents=True)
    (BUILD/"compile.cmd").write_text(r"""@echo off
setlocal
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /O2 /W4 /WX /MT /LD ..\..\drivers\handoff\JinghuHob.c /link /INCREMENTAL:NO /OUT:hob.dll /EXPORT:jh_hob_review
exit /b %ERRORLEVEL%
""", "ascii")
    env = dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD))
    for key in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(key, None)
    subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], cwd=BUILD, env=env,
                   stdout=sys.stderr, check=True, timeout=90)
    return ct.CDLL(str(BUILD/"hob.dll"))


def bind(lib):
    fn = lib.jh_hob_review
    fn.argtypes = [P(Evidence), P(B), U, P(B), U, P(B), U, P(Span), U, P(Result)]
    fn.restype = ct.c_int
    return fn


if __package__:
    from . import hob_review as h
else:
    import hob_review as h


def exercise(fn, sample, good):
    try:
        expected = h.review(sample)
    except ValueError:
        expected = None
    h.need((expected is not None) == good, "E_HOB_FIXTURE")
    e = Evidence(**sample["evidence"])
    trees = [(B*len(sample[k])).from_buffer_copy(sample[k]) for k in ("origin", "copy", "live")]
    cuts = (Span*len(sample["denied"]))(*(Span(*pair) for pair in sample["denied"]))
    out = Result(*([0xA5A5]*6))
    before = [bytes(o) for o in [e, *trees, cuts]]
    args = [value for tree in trees for value in (tree, len(tree))]
    status = fn(e, *args, cuts, len(cuts), ct.byref(out))
    h.need(before == [bytes(o) for o in [e, *trees, cuts]], "E_HOB_MUTATION")
    if expected is None:
        h.need(status != 0 and not any(bytes(out)), "E_HOB_REJECTION")
    else:
        h.need(status == 0 and expected == {k: getattr(out, k) for k, _ in Result._fields_},
               "E_HOB_COMPARISON")


def negatives():
    for key, value in (
        ("epoch", 0), *((key, 38) for key in h.KEYS[1:7]),
        ("entry_count", 0), ("entry_count", 2), ("entry_value_bytes", 7), ("entry_value_bytes", 16),
        ("table_count", 0), ("table_count", 2), ("fresh_origin", 0), ("chosen_plain", 0),
        ("mailbox_excluded", 0), ("lookup_ns", 100), ("lookup_ns", 300), ("table_ns", 99),
        ("handoff_x0", 0), ("entry_x0", 8*h.mu.M), ("origin_size", 8), ("copy_size", 8192),
        ("copy_start", h.MAX-4095), ("live_copy", 3*h.mu.M), ("table_copy", 3*h.mu.M),
        ("observed_start", 1), ("observed_end", 1), ("owner_start", 1), ("owner_size", h.MAX),
        ("padding_bytes", 0), ("padding_confirmed", 0), ("padding_confirmed", 2),
    ):
        sample = h.minimal()
        sample["evidence"][key] = value
        yield sample
    for key in ("origin", "copy", "live"):
        for cut in (0, 1, 39, 40, 223):
            sample = h.minimal()
            sample[key] = sample[key][:cut]
            yield sample
        sample = h.minimal()
        sample[key] = sample[key][:-1]+b"\xff"
        yield sample
    for deny in ([], [(1, 0)], [(h.MAX, 1)], [(4, 5), (2, 1)], [(0, 8), (7, 2)],
                 [(16*h.mu.M+1023, 1)], [(i, 1) for i in range(8193)]):
        yield dict(h.minimal(), denied=deny)
    yield h.minimal(0)
    yield h.minimal(1, start=h.MAX-1)
    for off in (0, 4, 12, 24, 36):
        sample = h.minimal()
        tree = sample["live"]
        changed = tree[:off]+bytes(4)+tree[off+4:]
        yield dict(sample, origin=changed, copy=changed, live=changed)
    for width in (1, 2):
        short = h.minimal(width=width)
        changed = short["live"].replace(b"linux,initrd-end", b"linux,noinit-end")
        yield dict(short, origin=changed, copy=changed, live=changed)


def run(lib):
    """Public board-matrix adapter. Its counters contain integers only."""
    fn = bind(lib)
    h.need([ct.sizeof(c) for c in (Evidence, Span, Result)] == [248, 16, 48]
           and [key for key, _ in Evidence._fields_] == h.KEYS, "E_HOB_ABI")
    ok = failed = 0
    for width in (1, 2):
        for residue in range(512):
            sample = h.minimal(512+residue, width, offset=(residue*37+1) % 512)
            exercise(fn, sample, True)
            ok += 1
            if residue:
                sample["evidence"]["owner_size"] -= 1
                exercise(fn, sample, False)
                failed += 1
    for sample in negatives():
        exercise(fn, sample, False)
        failed += 1
    out = Result(*([1]*6))
    h.need(fn(None, None, 0, None, 0, None, 0, None, 0, ct.byref(out)) != 0 and not any(bytes(out))
           and fn(None, None, 0, None, 0, None, 0, None, 0, None) != 0, "E_HOB_NULL")
    return dict(accepted=ok, rejected=failed, null_controls=2, differences=0,
                total_calls=ok+failed+2)


def main(argv=None):
    import argparse
    argparse.ArgumentParser(description=__doc__).parse_args(argv)

    def suite():
        lib = compile_host()
        checks = run(lib)
        fn = bind(lib)
        count = 0
        for _, packet in h.variants():
            exercise(fn, h.normalize(*packet, kind="synthetic"), True)
            count += 1
        return dict(**h.SAFE, status="synthetic-only", comparisons=checks,
                    receipt_cases=count, compiled_upstream=False, executed_target_code=False)

    return h.publish("native", suite)


if __name__ == "__main__":
    raise SystemExit(main())
