"""Independent host build of a single freestanding C file. The records are synthetic."""
from __future__ import annotations

from collections import Counter
import ctypes as ct
import os
from pathlib import Path
import random
import subprocess
import sys

if __package__:
    from . import xnu_outside as xo
else:
    import xnu_outside as xo

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/"build/outside-native"
M, G, MAX, U32 = xo.w.M, xo.w.G, xo.m.MAX, xo.U32
need = xo.need
U, Q, P = ct.c_uint32, ct.c_uint64, ct.POINTER
METRICS = ("raw_bytes", "ignored_bytes", "held_or_disabled_bytes", "eligible_bytes",
           "aperture_bytes", "adopted_bytes", "refused_bytes", "reported_increment_bytes")


class Span(ct.Structure):
    _fields_ = [("start", Q), ("size", Q)]


class Record(ct.Structure):
    _fields_ = [(k, Q) for k in ("page_size", "kernel_pa", "dram_base", "dram_bytes", "enabled",
                                 "adopted_pages", "refused_pages", "reported_increment_bytes",
                                 "has_report_limit", "report_limit_mib")]


class Summary(ct.Structure):
    _fields_ = [(k, Q) for k in METRICS]+[("run_count", Q), ("runs", Span*64)]


def bind(lib):
    fn = lib.jh_outside_account
    fn.argtypes = [P(Record), P(Span), U, P(Span), U, P(Span), U, P(Summary)]
    fn.restype = ct.c_int
    return fn


def compile_local():
    """MSVC compiles only our isolated object. No dependency on a board build or cached binaries."""
    BUILD.mkdir(exist_ok=True, parents=True)
    (BUILD/"compile.cmd").write_text(r"""@echo off
setlocal
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /O2 /W4 /WX /MT /LD ..\..\drivers\handoff\JinghuOutside.c /link /INCREMENTAL:NO /OUT:outside.dll /EXPORT:jh_outside_account
exit /b %ERRORLEVEL%
""", "ascii")
    env = dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD))
    for key in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(key, None)
    subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], cwd=BUILD, env=env,
                   stdout=sys.stderr, check=True, timeout=90)
    return bind(ct.CDLL(str(BUILD/"outside.dll")))


def case(page, wire=(), managed=(), eligible=0, *, pa=4*G, dram=(0, 12*G),
         enabled=True, kept=(), limit=None, **change):
    n = sum(b-a for a, b in managed)
    doc = dict(source="xnu-outside-accounting", enabled=enabled, dram_base=dram[0],
               dram_bytes=dram[1]-dram[0], kept=[{"start": a, "size": b-a} for a, b in kept],
               adopted_pages=n//page if page else 0,
               refused_pages=max(0, eligible-n)//page if page else 0,
               reported_increment_bytes=n if limit is None else min(n, limit*M), report_limit_mib=limit)
    doc.update(change)
    return page, pa, list(wire), list(managed), doc


def vector(values):
    values = list(values)
    need(all(0 <= a <= MAX and 0 <= size <= MAX for a, size in values), "span_not_representable")
    return (Span*len(values))(*(Span(a, size) for a, size in values))


def normalize(inputs):
    page, pa, wire, managed, doc = inputs
    # This is a bounded adapter for generated records, not a JSON intake or evidence validator.
    need(set(doc) == set(xo.FIELDS) and doc["source"] == "xnu-outside-accounting", "schema")
    limit = doc["report_limit_mib"]
    values = (page, pa, doc["dram_base"], doc["dram_bytes"], int(doc["enabled"]),
              doc["adopted_pages"], doc["refused_pages"], doc["reported_increment_bytes"],
              int(limit is not None), limit if limit is not None else 0)
    need(all(type(n) is int and 0 <= n <= MAX for n in values), "record_not_representable")
    r = Record(*values)
    arrays = (vector((a, b-a) for a, b in wire),
              vector((row["start"], row["size"]) for row in doc["kept"]),
              vector((a, b-a) for a, b in managed))
    return (r, *(part for array in arrays for part in (array, len(array))))


def reference(inputs):
    try:
        return xo.account(*inputs)
    except ValueError:
        return None


def exercise_one(fn, name, inputs, accept):
    expected = reference(inputs)
    need((expected is not None) == accept, "model disagrees with fixture "+name)
    args = normalize(inputs)
    frozen = [bytes(a) for a in (args[0], *args[1::2])]
    result = Summary()
    ct.memset(ct.byref(result), 0xA5, ct.sizeof(result))
    code = fn(*args, ct.byref(result))
    need(frozen == [bytes(a) for a in (args[0], *args[1::2])], "modified input "+name)
    if expected is None:
        need(code != 0 and not any(bytes(result)), "rejection or reset mismatch "+name)
    else:
        totals, slots = expected
        need(code == 0 and result.run_count == len(slots), "slot count mismatch "+name)
        actual = {k: getattr(result, k) for k in METRICS}
        ranges = [(s.start, s.start+s.size) for s in result.runs[:result.run_count]]
        need(totals == actual and slots == ranges, "accounting mismatch "+name)
        need(not any(s.start or s.size for s in result.runs[result.run_count:]), "unused slot "+name)
    return code


def fixed(p):
    small = [(0, 8*p)]
    one = [(0, p)]
    high = [(32*G, 33*G)]
    slots = [(i*p, (i+1)*p) for i in range(64)]
    fragments = [(i*p+1, i*p+2) for i in range(1, 128, 2)]
    many = [(i*p, (i+1)*p) for i in range(8193)]
    upper = MAX-p+1
    yield "empty", case(p), True
    yield "high-only", case(p, high), True
    yield "mixed", case(p, [(0, 4*M), *high], [(0, 2*M)], 4*M, limit=1), True
    yield "disabled", case(p, [*small, *high], enabled=False), True
    yield "straddles", case(p, [(0, 4*p), (4*G-p, 4*G+p)], dram=(1, 12*G)), True
    yield "lower-equality", case(p, small, dram=(4*G, 12*G)), True
    yield "upper-equality", case(p, small, one, 8*p, dram=(0, 4*G)), True
    yield "byte-hold", case(p, small, one, 6*p, kept=[(2*p-1, 2*p+1)]), True
    yield "retained-full", case(p, small, kept=[(1, 8*p-1)]), True
    yield "slots-64-joined", case(p, slots, [(0, 64*p)], 64*p), True
    yield "slots-64-split", case(p, [(0, 127*p)], eligible=64*p, kept=fragments[:-1]), True
    yield "slots-64-held", case(p, small, eligible=4*p, kept=fragments), True
    yield "slots-65-wire", case(p, [*slots, (64*p, 65*p)], eligible=65*p), False
    yield "slots-65-held", case(p, small, kept=[*fragments, (130*p, 131*p)]), False
    yield "slots-65-split", case(p, [(0, 129*p)], eligible=65*p, kept=fragments), False
    yield "slots-preserved", case(p, [*slots[:-1], (63*p, 66*p)], eligible=65*p,
                                  kept=[(64*p+1, 64*p+2)]), False
    yield "many-managed", case(p, [(0, 8192*p)], many[:-1], 8192*p), True
    yield "too-many-managed", case(p, [(0, 8193*p)], many, 8193*p), False
    yield "aperture-4g", case(p, [(0, 4*G)], one, 4*G), True
    yield "aperture-wide", case(p, [*one, (4*G, 4*G+p)], eligible=2*p, pa=8*G), False
    yield "aperture-over-pa", case(p, one, eligible=p, pa=p), False
    yield "aperture-round-wrap", case(p, [(upper-p, upper)], eligible=p, pa=upper, dram=(0, MAX)), False
    yield "dram-overflow", case(p, dram=(G, MAX+1)), False
    yield "dram-empty", case(p, dram=(G, G)), False
    yield "dram-too-low", case(p, dram=(0, G)), False
    yield "dram-too-high", case(p, dram=(5*G, 12*G)), False
    yield "base-zero", case(p, pa=0), False
    yield "base-misaligned", case(p, pa=4*G+1), False
    yield "page-8k", case(8192), False
    yield "off-page-wire", case(p, [(0, p+1)]), False
    yield "off-page-managed", case(p, small, [(1, 1+p)], 8*p), False
    yield "zero-size", case(p, [(p, p)]), False
    yield "unsorted", case(p, [(p, 2*p), (0, p)], eligible=2*p), False
    yield "overlap", case(p, [*small, (7*p, 9*p)], eligible=9*p), False
    yield "held-overlap", case(p, small, kept=[(0, 3), (1, 4)]), False
    yield "wire-wrap", case(p, [(upper, MAX+1)]), False
    yield "held-wrap", case(p, small, kept=[(MAX, MAX+1)]), False
    yield "managed-wrap", case(p, small, [(upper, MAX+1)], 8*p), False
    yield "managed-cross-hole", case(p, small, [(p, 3*p)], 7*p, kept=[(2*p, 2*p+1)]), False
    yield "managed-ignored", case(p, [*small, *high], high, 8*p), False
    yield "managed-disabled", case(p, small, one, enabled=False), False
    yield "managed-overlap", case(p, small, [*one, *one], 8*p), False
    yield "cap-zero", case(p, small, one, 8*p, limit=0), True
    yield "cap-max", case(p, small, one, 8*p, limit=U32), True
    yield "cap-range", case(p, small, one, 8*p, limit=U32+1), False
    yield "cap-conflict", case(p, small, one, 8*p, limit=0, reported_increment_bytes=p), False
    yield "report-conflict", case(p, small, one, 8*p, reported_increment_bytes=0), False
    yield "adopted-conflict", case(p, small, one, 8*p, adopted_pages=0), False
    yield "refused-conflict", case(p, small, one, 8*p, refused_pages=6), False
    yield "adopted-range", case(p, adopted_pages=U32+1), False
    yield "refused-range", case(p, refused_pages=U32+1), False
    yield "invalid-flag", case(p, enabled=2), False


def pack_pages(pages, page):
    result = []
    for a in pages:
        if result and a == result[-1][1]:
            result[-1] = (result[-1][0], a+page)
        else:
            result.append((a, a+page))
    return result


def page_trials(p, count=256):
    """Independent page enumeration. No interval subtraction or XNU model in this generator."""
    rng = random.Random(0x08026C62+p)
    pa = 96*M
    twig = {4096: 2*M, 16384: 32*M}[p]
    for trial in range(count):
        wire, kept = [], []
        lo = 32*M+rng.randrange(p)
        cursor = 32*M-8*p
        for _ in range(16):
            a = cursor + rng.randrange(3)*p
            cursor = a + rng.randint(1, 16)*p
            wire.append((a, cursor))
        if trial % 2:
            wire.extend([(pa-p, pa+p), (pa+2*p, pa+3*p)])
        else:
            wire.append((32*G, 33*G))
        cursor = 32*M-4*p
        for _ in range(16):
            a = cursor+rng.randrange(13*p)
            cursor = a+rng.randint(1, 4*p)
            kept.append((a, cursor))
        enabled = trial % 11 != 0
        runs, pages = [], []
        raw = ignored = 0
        for start, end in wire:
            raw += end-start
            if start < lo or end > pa:
                ignored += end-start
                continue
            good = [a for a in range(start, end, p)
                    if enabled and all(a+p <= b or a >= c for b, c in kept)]
            runs.extend(pack_pages(good, p))
            pages.extend(good)
        chosen = [a for a in pages if rng.randrange(3)]
        adopted = len(chosen)*p
        eligible = len(pages)*p
        cap = rng.choice([None, 0, 1, 32, U32])
        inputs = case(p, wire, pack_pages(chosen, p), eligible, pa=pa, dram=(lo, 12*G),
                      enabled=enabled, kept=kept, limit=cap)
        aperture = (pages[-1]//twig - pages[0]//twig + 1)*twig if pages else 0
        totals = dict(raw_bytes=raw, ignored_bytes=ignored, held_or_disabled_bytes=raw-ignored-eligible,
                      eligible_bytes=eligible, aperture_bytes=aperture, adopted_bytes=adopted,
                      refused_bytes=eligible-adopted,
                      reported_increment_bytes=adopted if cap is None else min(adopted, cap*M))
        yield str(p)+"-pages-"+str(trial), inputs, (totals, runs)


def boot_cases():
    if __package__:
        from . import boot_session as bs, boot_session_demo as demo
    else:
        import boot_session as bs, boot_session_demo as demo
    for name, opts in demo.variants():
        bundle = bs.derive(*demo.bundle(**opts), kind="synthetic")
        result = bs.compare(bundle)
        _, _, obs, _ = bundle["inputs"]
        pa = obs["kernel_pa"]
        external = bs.bv.review(*bundle["inputs"])[2]
        low = bs.m.intersect(bundle["xnu"], [(0, pa)])
        inputs = obs["page_size"], pa, external, low, bundle["outside"]
        yield name, inputs, result["outside_accounting"]


def invalid_pointers_and_flags(fn):
    # Only null or pointers to local ctypes instances, including the output.
    record = Record(4096, 4*G, 0, 12*G, 1, 0, 0, 0, 0, 0)
    no_arrays = [None, 0, None, 0, None, 0]
    need(fn(None, *no_arrays, None) != 0, "null_output")
    count = 1
    for key in ("null_record", "wire", "held", "managed", "flag", "hidden_cap"):
        r = Record.from_buffer_copy(record)
        args = list(no_arrays)
        if key == "null_record":
            r = None
        elif key == "flag":
            r.has_report_limit = 2
        elif key == "hidden_cap":
            r.report_limit_mib = 1
        else:
            args[{"wire": 1, "held": 3, "managed": 5}[key]] = 1
        result = Summary()
        ct.memset(ct.byref(result), 0xFF, ct.sizeof(result))
        need(fn(r, *args, ct.byref(result)) != 0 and not any(bytes(result)), "null_or_flag "+key)
        count += 1
    result = Summary()
    ct.memset(ct.byref(result), 0xFF, ct.sizeof(result))
    need(fn(record, *no_arrays, ct.byref(result)) == 0 and not any(bytes(result)), "legal_empty_arrays")
    return count+1


def exercise(fn):
    need([ct.sizeof(s) for s in (Span, Record, Summary)] == [16, 80, 1096] and
         Summary.runs.offset == 72, "layout")
    controls = invalid_pointers_and_flags(fn)
    statuses = Counter()
    groups = Counter()
    boot = {}
    for page in xo.m.PAGES:
        for name, inputs, ok in fixed(page):
            statuses[exercise_one(fn, name, inputs, ok)] += 1
            groups["boundaries"] += 1
        for name, inputs, expected in page_trials(page):
            need(reference(inputs) == expected, "page enumeration "+name)
            statuses[exercise_one(fn, name, inputs, True)] += 1
            wrong = dict(inputs[-1], refused_pages=inputs[-1]["refused_pages"]+1)
            statuses[exercise_one(fn, name+"-counter", (*inputs[:-1], wrong), False)] += 1
            groups["enumerated"] += 1
            groups["counter_controls"] += 1
    for name, inputs, expected in boot_cases():
        need(reference(inputs)[0] == expected, "boot integration "+name)
        statuses[exercise_one(fn, name, inputs, True)] += 1
        groups["boot"] += 1
        boot[name] = expected
    return {"source": "synthetic", "device_verified": False, "bootable": False,
            "actual_device_bytes": None, "authorized_increment_bytes": 0,
            "accepted": statuses[0], "rejected": sum(statuses.values())-statuses[0],
            "statuses": dict(statuses), "groups": dict(groups), "abi_controls": controls,
            "boot": boot, "differences": 0}


def main():
    import json
    print(json.dumps(exercise(compile_local()), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
