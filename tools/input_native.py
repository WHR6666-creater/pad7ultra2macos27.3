"""Build local C sources and compare with Python on deterministic, synthetic host data."""
import ctypes as ct
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import subprocess

if __package__:
    from . import gop, input_demo, input_raw, input_replay, input_pogo_native
else:
    import gop
    import input_demo
    import input_raw
    import input_replay
    import input_pogo_native

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/input"
REPORT = ROOT / "reports/input/native.json"
SEED = 0x79970
SOURCES = ["drivers/display/JinghuGop.c", "drivers/input/JinghuThp.c",
           "drivers/input/JinghuRaw.c", "drivers/input/JinghuHid.c",
           "drivers/input/JinghuPogo.c"]
U64, U32, U16, U8, I16, I32 = (ct.c_uint64, ct.c_uint32, ct.c_uint16, ct.c_uint8,
                                ct.c_int16, ct.c_int32)
P = ct.POINTER
CELLS = input_raw.CELLS
Matrix = U16 * CELLS


def fields(names, ctype=U32):
    return [(n, ctype) for n in names.split()]


class Mode(ct.Structure):
    _fields_ = fields("base size", U64) + fields("width height pixels_per_line format rotation")


class Layout(ct.Structure):
    _fields_ = fields("pitch_bytes required_bytes end_exclusive", U64) + fields(
        "logical_width logical_height")


class Tuning(ct.Structure):
    _fields_ = fields("rotation threshold min_area max_area max_jump_px")


class Contact(ct.Structure):
    _fields_ = fields("id x y area")


class Event(ct.Structure):
    _fields_ = [("contact", Contact), ("phase", U32)]


class Batch(ct.Structure):
    _fields_ = fields("sequence", U64) + fields("width height active count") + [("events", Event * 20)]


class Tracker(ct.Structure):
    _fields_ = [("sequence", U64), ("tuning", Tuning), ("count", U32), ("previous", Contact * 10)]


class Scratch(ct.Structure):
    _fields_ = [("queue", Matrix), ("marked", U8 * CELLS)]


class Point(ct.Structure):
    _fields_ = fields("id phase touching x_absolute y_absolute")


class Report(ct.Structure):
    _fields_ = fields("sequence", U64) + fields("active count") + [("points", Point * 20)]


class Raw(ct.Structure):
    _fields_ = fields("source sequence matrix_offset") + [("cells", I16 * CELLS)]


class FilterScratch(ct.Structure):
    _fields_ = [("delta", I32 * CELLS)]


def build():
    BUILD.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.run(["cmd.exe", "/d", "/c", "tools\\input_build.cmd"],
                       cwd=ROOT, check=True, timeout=90)
        path = BUILD / "jinghu-io.dll"
    else:
        path = BUILD / "jinghu-io.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                        "-fPIC", "-shared", *(str(ROOT / src) for src in SOURCES),
                        "-o", str(path)], cwd=BUILD, check=True, timeout=90)
    dll = ct.CDLL(str(path))
    dll.jh_gop_validate.argtypes = (P(Mode), P(Layout))
    dll.jh_thp_init.argtypes = (P(Tracker), P(Tuning))
    dll.jh_thp_frame.argtypes = (P(Tracker), P(Scratch), U64, P(U16), U32, P(Batch))
    dll.jh_hid_encode.argtypes = (P(Batch), P(Report))
    dll.jh_raw_decode.argtypes = (U32, P(U8), U32, P(Raw))
    dll.jh_raw_filter.argtypes = (P(Raw), P(I16), U32, P(FilterScratch), P(U16), U32)
    return dll


def verify(flag, label):
    if not flag:
        raise AssertionError(label)


def gop_cases(lib, rng):
    base = json.loads((ROOT / "fixtures/input/gop-synthetic.json").read_text(encoding="utf-8"))["mode"]
    cases = [base, {**base, "base": gop.MAX64 - 3},
             {**base, "height": gop.MAX32, "pixels_per_line": gop.MAX32}]
    for _ in range(500):
        m = base.copy()
        m.update(width=rng.choice([0, 3200, 2136, 800]),
                 pixels_per_line=rng.choice([2136, 3200, 3240, 4096, gop.MAX32]),
                 format=rng.choice([0, 1, 1, 2, 3]), rotation=rng.choice([0, 90, 180, 270, 320]),
                 height=rng.choice([2136, 3200, gop.MAX32]), size=rng.choice([30000000, 2**62]))
        cases.append(m)
    accepted = 0
    for case in cases:
        mode, layout = Mode(**case), Layout()
        status = lib.jh_gop_validate(mode, layout)
        try:
            expected = gop.validate(case)
        except ValueError:
            verify(status != 0 and not any(bytes(layout)), "invalid GOP accepted")
        else:
            verify(status == 0 and all(getattr(layout, k) == v for k, v in expected.items()),
                   "GOP layout drift")
            accepted += 1
    return {"cases": len(cases), "accepted": accepted, "rejected": len(cases) - accepted}


def as_matrix(samples):
    data = Matrix()
    for row, col, v in samples:
        data[row * 76 + col] = v
    return data


def thp_cases(lib, rng):
    scratch, output, report = Scratch(), Batch(), Report()
    tested = 0
    for angle in (0, 90, 180, 270):
        tuning = input_replay.Tuning(angle, 100, 1, CELLS, 400)
        oracle = input_replay.Tracker(tuning)
        tracker = Tracker()
        verify(lib.jh_thp_init(tracker, Tuning(**vars(tuning))) == 0, "init")
        tests = [[], [[0, 0, 100], [50, 75, 300]],
                 [[r, c, 65535] for r in range(51) for c in range(76)],
                 [[0, 2*c, 125] for c in range(10)],
                 [[50, 2*c, 125] for c in range(10)]]
        for _ in range(256):
            sparse = {}
            for _ in range(rng.randrange(11)):
                r, c = rng.randrange(51), rng.randrange(76)
                for dy, dx in ((0, 0), (0, 1), (1, 0)):
                    sparse[min(50, r + dy), min(75, c + dx)] = rng.randrange(1, 65536)
            tests.append([[r, c, v] for (r, c), v in sparse.items()])
        for seq, samples in enumerate(tests, 1):
            expected = oracle.frame(seq, samples)
            matrix = as_matrix(samples)
            status = lib.jh_thp_frame(tracker, scratch, seq, matrix, CELLS, output)
            verify(status == 0 and lib.jh_hid_encode(output, report) == 1, "frame rejected")
            verify(report.count == output.count == len(expected["events"]) and
                   report.active == output.active == expected["active"] and
                   report.sequence == output.sequence == seq and
                   (output.width, output.height) == oracle.dimensions, "batch header")
            for i, exp in enumerate(expected["events"]):
                native, point = output.events[i], report.points[i]
                obs = {key: getattr(native.contact, key) for key, _ in Contact._fields_}
                obs.update(phase=input_replay.PHASES[native.phase], touching=bool(point.touching),
                           x_absolute=point.x_absolute, y_absolute=point.y_absolute)
                verify(point.id == native.contact.id and point.phase == native.phase and obs == exp,
                       f"ID, phase or coordinate drift ({angle=}, {seq=})")
            tested += 1
        before = bytes(tracker)
        too_many = as_matrix([[0, i*2, 222] for i in range(11)])
        for n, length in ((seq, CELLS), (seq + 1, CELLS - 1), (seq + 1, CELLS)):
            status = lib.jh_thp_frame(tracker, scratch, n, too_many, length, output)
            verify(status and bytes(tracker) == before and not output.count, "non-atomic rejection")
        invalid = Batch(sequence=1, width=3200, height=2136, active=2, count=2)
        for i in range(2):
            invalid.events[i] = Event(Contact(1, 100, 20, 4), 1)
        verify(not lib.jh_hid_encode(invalid, report) and not report.count, "duplicate HID ID")
    return {"compared_frames": tested, "bad_frames_rejected": 12, "duplicate_id_rejected": 4}


def raw_cases(lib, rng):
    base = input_demo.resting()
    cal = (I16 * CELLS)(*base)
    raw, scratch, out = Raw(), FilterScratch(), Matrix()
    valid = invalid = 0
    for code, source in enumerate((input_raw.LINUX, input_raw.WOA), 1):
        for step in range(80):
            matrix = [bg + rng.randrange(-30, 31) for bg in base]
            for _ in range(20):
                matrix[rng.randrange(CELLS)] -= rng.randrange(20, 800)
            data = input_demo.pack_frame(source, step, matrix, lead=2 * rng.randrange(2, 200))
            seq, off, decoded = input_raw.decode_raw(data, source)
            native = (U8 * len(data)).from_buffer_copy(data)
            verify(not lib.jh_raw_decode(code, native, len(data), raw), "raw rejection")
            verify(raw.matrix_offset == off and tuple(raw.cells) == decoded and
                   raw.sequence == (gop.MAX32 if seq is None else seq), "raw disagreement")
            flip = bool(step % 2)
            samples = input_raw.residuals(decoded, base, flip)
            verify(not lib.jh_raw_filter(raw, cal, CELLS, scratch, out, flip), "filter rejected")
            verify(bytes(out) == bytes(as_matrix(samples)), "residual mismatch")
            valid += 1
            for length in (0, 15, len(data) - 1, len(data)):
                if length == len(data):
                    native[off] = native[off + 1] = 0
                verify(lib.jh_raw_decode(code, native, length, raw) != 0 and not raw.source,
                       "invalid raw accepted")
                invalid += 1
    return {"accepted": valid, "rejected": invalid}


def main():
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text('{"status":"blocked","reason":"build_or_test_incomplete"}\n', encoding="utf-8")
    lib = build()
    rng = random.Random(SEED)
    sources = sorted(SOURCES + [src[:-2] + ".h" for src in SOURCES])
    audit = {"status": "host-verified", "kind": "synthetic", "device_verified": False,
             "seed": SEED, "gop": gop_cases(lib, rng), "thp": thp_cases(lib, rng),
             "raw": raw_cases(lib, rng), "pogo": input_pogo_native.cases(lib, rng),
             "source_sha256": {src: sha256((ROOT / src).read_bytes()).hexdigest() for src in sources}}
    REPORT.write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(audit["status"], audit["gop"], audit["thp"], audit["raw"], audit["pogo"])


if __name__ == "__main__":
    main()
