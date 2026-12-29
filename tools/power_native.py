"""Host-only verification of the original O80 C trace analyzer. No target I/O."""

import ctypes as ct
import os
from pathlib import Path
import random
import subprocess

if __package__:
    from . import pps_audit as p
    from .os_records import digest
    from .upstream import output
else:
    import pps_audit as p
    from os_records import digest
    from upstream import output

FILES = (
    "drivers/power/JinghuPps.c",
    "drivers/power/JinghuPps.h",
    "drivers/power/JinghuCharge.c",
    "drivers/power/JinghuCharge.h",
    "drivers/power/JinghuPdCapture.c",
    "drivers/power/JinghuPdCapture.h",
)
BUILD = p.ROOT / "build/power"
SEED = 0x08065000
U = ct.c_uint32


class Offer(ct.Structure):
    _fields_ = [(s, U) for s in "kind min_mv max_mv max_ma power_limited".split()]


class Point(ct.Structure):
    _fields_ = [(s, U) for s in "cable_ma marker_5a source_pdp_mw observed_mv observed_ma".split()]


def compile_lib():
    BUILD.mkdir(exist_ok=True, parents=True)
    if os.name == "nt":
        subprocess.run(
            ["cmd.exe", "/d", "/c", r"tools\power_build.cmd"], cwd=p.ROOT, check=True, timeout=90
        )
        path = BUILD / "jinghu-pps.dll"
    else:
        path = BUILD / "jinghu-pps.so"
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Wconversion",
                "-Werror",
                "-fPIC",
                "-shared",
                "-O2",
                str(p.ROOT / FILES[0]),
                str(p.ROOT / FILES[2]),
                str(p.ROOT / FILES[4]),
                "-o",
                str(path),
            ],
            cwd=BUILD,
            check=True,
            timeout=90,
        )
    lib = ct.CDLL(str(path))
    lib.jh_power_decode.argtypes = [U, ct.POINTER(Offer)]
    lib.jh_pps_check.argtypes = [U, ct.POINTER(Point)]
    lib.jh_contract_check.argtypes = [ct.POINTER(U), U, U, U, U, ct.POINTER(Point)]
    lib.jh_fixed5_overlap.argtypes = [U, U, U, U]
    lib.jh_fixed5_overlap.restype = U
    return lib


def samples(rng):
    points = [
        (5000, 1, 65000, 20000, 3250),
        (3000, 0, 0, 20000, 3250),
        (0, 0, 0, 20000, 3250),
        (5000, 1, 0, 21000, 3250),
        (5000, 1, 64000, 20000, 3250),
        (5000, 1, 65000, 19980, 3250),
    ]
    for w in (
        0,
        0xFFFFFFFF,
        0x1912C,
        0x64145,
        0xC1A42241,
        0xC9A42241,
        0xC1A422C1,
        0xD1A42241,
        0xC1A52241,
        0xC1A42200,
        0xC1A42265,
        0xC1A42164,
    ):
        for t in points:
            yield (w, *t)
    for _ in range(2048):
        yield rng.getrandbits(32), *(rng.getrandbits(32) for _ in range(5))
    for _ in range(4096):
        low = rng.randint(33, 200)
        high = rng.randint(low, 210)
        a = rng.randint(1, 100)
        w = 0xC0000000 | (rng.randrange(2) << 27) | (high << 17) | (low << 8) | a
        mv = rng.randint(low * 5, high * 5) * 20
        ma = rng.randint(1, a) * 50
        yield w, 5000, 1, 105000, mv, ma
        yield w, rng.choice([0, 3000, 5000]), 0, rng.choice([0, 15000, 60000, 65000]), 20000, 3250
        yield w ^ (1 << rng.randrange(32)), 5000, 1, 0, mv, ma


def saved_requests(lib):
    """Correlate raw selected entry and RDO traces. Only local, synthetic packets."""
    matches = 0
    rejects = 0
    for name in ("fixed-5v", "fixed-60", "fixed-65", "pps-60", "pps"):
        data = p.parse_json(p.read_bytes(p.DEFAULT.parent / ("synthetic-" + name + ".json")))
        checked = p.review(data)["record"]
        t = data["trace"]
        src = [int(x, 16) for x in t["source_words"]]
        words = (U * len(src))(*src)
        kind = 1 if checked["protocol"] == "pd_fixed" else 2
        point = Point(
            t["cable_ma"], int(t["marker_5a"]), t["pdp_mw"], t["observed_mv"], t["observed_ma"]
        )
        word = int(t["request_word"], 16)
        index = t["selected_index_1based"]
        for variant in [word] + [word ^ (1 << bit) for bit in range(32)]:
            code = lib.jh_contract_check(words, len(src), variant, index, kind, ct.byref(point))
            try:
                v = "0x%08x" % variant
                if kind == 2:
                    got = p.decode_saved_request(v)
                else:
                    got = p.fixed_trace(
                        v,
                        p.decode(src[index - 1]),
                        point.cable_ma,
                        bool(point.marker_5a),
                        point.source_pdp_mw,
                    )
                good = got == (index, t["observed_mv"], t["observed_ma"])
            except ValueError:
                good = False
            if (code == 0) != good:
                raise AssertionError(("rdo", name, variant, code, good))
            if good:
                matches += 1
            else:
                rejects += 1
        for invalid in (
            None,
            Point(5000, 1, 65000, 5000, 12000),
            Point(12000, 1, 65000, 5000, 12000),
        ):
            if not lib.jh_contract_check(
                words,
                len(src),
                word,
                index,
                kind,
                ct.byref(invalid) if invalid is not None else None,
            ):
                raise AssertionError("incorrectly permitted missing data or 12 A")
            rejects += 1
        if not lib.jh_contract_check(words, len(src), word, index, 3 - kind, ct.byref(point)):
            raise AssertionError("fixed/PPS confusion")
        rejects += 1
    if lib.jh_fixed5_overlap(0x1912C, 0x190C8, 5500, 3000) != 2000:
        raise AssertionError("5V baseline")
    for a, b, c, d in [
        (0x64145, 0x190C8, 5500, 3000),
        (0x1912C, 0x190C8, 5500, 12000),
        (0x1912C, 0x190C8, 20000, 3000),
        (0xC1A42241, 0x190C8, 5500, 3000),
    ]:
        if lib.jh_fixed5_overlap(a, b, c, d):
            raise AssertionError("bad intersection")
    return dict(
        synthetic=True,
        matching_request_variants=matches,
        rejected_variants=rejects,
        common_5v_checks=5,
        device_verified=False,
    )


def main():
    output(p.REPORT / "native.json", dict(status="incomplete", device_verified=False))
    lib = compile_lib()
    if __package__:
        from . import charge_native, pd_capture, charge_coverage
    else:
        import charge_native, pd_capture, charge_coverage
    traces = pd_capture.native(lib)
    print("Offline SOP PD comparisons", traces)
    events = charge_native.exercise(lib)
    print("Contract state machine:", events)

    def testpoint(word, *args):
        return lib.jh_pps_check(word, ct.byref(Point(*args)))

    domain = charge_coverage.sweep(testpoint)
    print("PPS synthetic grid", domain["comparisons"])
    rdo_tests = saved_requests(lib)
    print("Saved PD requests:", rdo_tests)
    if lib.jh_power_decode(0, None) != -1 or lib.jh_pps_check(0, None) != -1:
        raise AssertionError("null arguments")
    counts = dict(consistent=0, conflict=0, invalid=0)
    for i, (w, *t) in enumerate(samples(random.Random(SEED))):
        d = Offer(99, 99, 99, 99, 99)
        try:
            ref = p.decode(w)
            exp = int(ref is not None)
        except ValueError:
            ref, exp = None, -1
        rc = lib.jh_power_decode(w, ct.byref(d))
        values = tuple(getattr(d, key) for key, _ in Offer._fields_)
        if rc != exp or values != (ref or (0,) * 5):
            raise AssertionError(("decode", i, hex(w), rc, values, exp, ref))
        try:
            expected = p.compare(w, *t)
        except ValueError:
            expected = -1
        actual = lib.jh_pps_check(w, ct.byref(Point(*t)))
        if expected != actual:
            raise AssertionError(("point", i, hex(w), t, actual, expected))
        counts["consistent" if actual == 0 else "invalid" if actual < 0 else "conflict"] += 1
    if not all(counts.values()):
        raise AssertionError("missing categories")
    output(
        p.REPORT / "native.json",
        dict(
            kind="synthetic",
            seed=SEED,
            counts=counts,
            requests=rdo_tests,
            events=events,
            sop=traces,
            envelope=domain,
            msvc_cpp_consumer=(os.name == "nt"),
            cases=sum(counts.values()),
            null_input_checks=2,
            device_verified=False,
            source_sha256={
                s: digest((p.ROOT / s).read_bytes())
                for s in FILES + ("tests/native/power_consumer.cpp", "tools/power_build.cmd")
            },
        ),
    )
    print("PD SPR parser, host C vs Python:", counts, "and 2 null checks")


if __name__ == "__main__":
    main()
