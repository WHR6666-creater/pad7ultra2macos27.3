"""Differential replay of normalized UFS records. Build only our own C file."""
import ctypes as c
from copy import deepcopy
import os
import random
import subprocess

if __package__:
    from . import ufs_handoff as uf
    from . import ufs_handoff_demo as demo
    from . import handoff_record_demo as receipts
else:
    import ufs_handoff as uf
    import ufs_handoff_demo as demo
    import handoff_record_demo as receipts

ROOT = uf.mu.ROOT
BUILD = ROOT/"build/ufs-handoff"
A, U, B, P = c.c_uint64, c.c_uint32, c.c_uint8, c.POINTER


def fields(s, typ):
    return [(k, typ) for k in s.split()]


class Pair(c.Structure):
    _fields_ = fields("begin end", A)


class Session(c.Structure):
    _fields_ = (fields("epoch media handoff_ns lease_ns release_ns takeover_ns slice_first slice_end "
                       "first_read requested_blocks lease_start lease_end", A)
                + fields("page address_bits translation lun mode queues depth qid sq_first cq_first", U)
                + [("capacity16", B*32)])


class Event(c.Structure):
    _fields_ = (fields("epoch media prepared_ns submitted_ns completed_ns checked_ns "
                       "lba data_bus request_token completion_token", A)
                + fields("index op direction lun tag qid sq_slot cq_slot blocks requested_bytes "
                         "received_bytes finished guards_match", U)
                + [("completion", B*20), ("response", B*32)])


class Summary(c.Structure):
    _fields_ = fields("capacity_bytes read_bytes protected_bytes", A)+fields("read_count map_pages", U)


def compile_local():
    BUILD.mkdir(exist_ok=True, parents=True)
    (BUILD/"compile.cmd").write_text(r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /O2 /W4 /WX /LD ..\..\drivers\storage\JinghuUfsHandoff.c /link /OUT:receipt.dll /EXPORT:jh_ufs_handoff_check
exit /b %ERRORLEVEL%
""", "ascii")
    env = dict(os.environ, TEMP=str(BUILD), TMP=str(BUILD))
    for key in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(key, None)
    subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], cwd=BUILD, env=env,
                   check=True, timeout=90)
    fn = c.CDLL(str(BUILD/"receipt.dll")).jh_ufs_handoff_check
    fn.argtypes = [P(Session), *([P(Pair), U]*4), P(Event), U, P(Summary)]
    fn.restype = U
    return fn


def convert(cls, data):
    return cls(*[t.from_buffer_copy(data[key]) if issubclass(t, c.Array) else data[key]
                 for key, t in cls._fields_])


def exercise(fn, case, accepted):
    try:
        model = uf.compare(case)
    except ValueError as err:
        uf.need(not accepted, "E_REFUSED_MODEL")
        model = str(err)
    else:
        uf.need(accepted, "E_ACCEPTED_MODEL")
    args = [c.byref(convert(Session, case["session"]))]
    for label in ("eligible", "denied", "protected", "pages"):
        seq = case[label]
        args.extend([(Pair*len(seq))(*(Pair(*r) for r in seq)), len(seq)])
    events = [convert(Event, r) for r in case["events"]]
    result = Summary(77, 77, 77, 77, 77)
    code = fn(*args, (Event*len(events))(*events), len(events), c.byref(result))
    values = {k: getattr(result, k) for k, _ in result._fields_}
    if accepted:
        uf.need(code == 0 and model == values, "E_UFS_C_COMPARISON")
    else:
        uf.need(code != 0 and not any(values.values()), "E_UFS_C_PARTIAL_RESULT")
    return code


def negative(norm):
    s = norm["session"]
    for key, value in (
        ("epoch", 0), ("media", 0), ("takeover_ns", s["release_ns"]), ("release_ns", s["lease_ns"]),
        ("mode", 0), ("queues", 17), ("qid", 16), ("depth", 0), ("sq_first", 99), ("cq_first", 99),
        ("slice_first", 0), ("slice_first", 1), ("slice_end", 65536), ("first_read", 4096),
        ("requested_blocks", uf.m.MAX), ("requested_blocks", 38), ("requested_blocks", 36),
        ("page", 8192), ("address_bits", 48), ("translation", 1), ("lease_end", uf.m.MAX),
        ("lease_start", s["lease_start"]+4096), ("lun", 4),
        ("capacity16", bytes(32)), ("capacity16", b"\xff"*8+s["capacity16"][8:]),
        ("capacity16", s["capacity16"][:8]+(512).to_bytes(4, "big")+bytes(20)),
        ("capacity16", s["capacity16"][:12]+b"\x01"+bytes(19))):
        case = deepcopy(norm)
        case["session"][key] = value
        yield case
    for key, value in (
        ("direction", 0), ("op", 0), ("index", 99), ("epoch", 0), ("media", 0),
        ("completion_token", 12), ("request_token", 0), ("completed_ns", 1),
        ("checked_ns", s["release_ns"]), ("finished", 0), ("guards_match", 0),
        ("lba", 1), ("blocks", 17), ("received_bytes", 0), ("requested_bytes", 4),
        ("data_bus", uf.m.MAX), ("qid", 8), ("sq_slot", 13), ("cq_slot", 13),
        ("lun", 2), ("tag", 0)):
        case = deepcopy(norm)
        case["events"][1][key] = value
        yield case
    # A single recorded field disagreement must not leave an accepted prefix.
    for index in (0, 3):
        for key in ("response", "completion"):
            for i in range(len(norm["events"][index][key])):
                case = deepcopy(norm)
                data = bytearray(case["events"][index][key])
                data[i] ^= 1
                case["events"][index][key] = bytes(data)
                yield case
    for i in (0, 1, len(norm["pages"])-1):
        for j in (0, 1):
            case = deepcopy(norm)
            row = list(case["pages"][i])
            row[j] += s["page"]
            case["pages"][i] = tuple(row)
            yield case
    for pos in (s["lease_start"], s["lease_start"]+s["page"], s["lease_end"]-1):
        case = deepcopy(norm)
        case["denied"] = uf.m.merge([*norm["denied"], (pos, pos+1)])
        yield case


def run():
    fn = compile_local()
    rng = random.Random(805124)
    contexts = {}
    accepted, rejected = 0, 0
    for page in uf.m.PAGES:
        for partial in (True, False):
            packet = receipts.bundle(page=page, handoff_only=partial, early=partial)
            contexts[page, partial] = uf.context(*packet, kind="synthetic", handoff_only=partial)
    for mode in uf.MODE:
        for i in range(64):
            ctx = contexts[rng.choice(uf.m.PAGES), bool(i & 1)]
            count = 64 if not i else rng.randint(1, 16)
            case = demo.sample(ctx, mode=mode, bank=rng.choice(("Bank0", "Bank1")),
                               translation=rng.choice(tuple(uf.TRANSLATION)),
                               chunks=[rng.randint(1, 16) for _ in range(count)])
            exercise(fn, uf.normalize(ctx, case), True)
            accepted += 1
        ctx = contexts[16384, False]
        baseline = uf.normalize(ctx, demo.sample(ctx, mode=mode))
        for case in negative(baseline):
            exercise(fn, case, False)
            rejected += 1
    paths = ["drivers/storage/JinghuUfsHandoff."+ext for ext in ("c", "h")]
    return dict(**uf.SAFE, kind="synthetic", status="host-only", accepted=accepted,
                rejected=rejected, seed=805124, compiler="MSVC C11 x64 /W4 /WX",
                source_sha256={f: uf.rec.digest((ROOT/f).read_bytes()) for f in paths})


if __name__ == "__main__":
    blocked = dict(**uf.SAFE, status="blocked", reasons=["E_UFS_INCOMPLETE"])
    uf.rec.publish(uf.OUT, "native", blocked, uf.render(blocked))
    result = run()
    uf.rec.publish(uf.OUT, "native", result, uf.render(result))
    print("Project-only UFS check:", result["accepted"], "accepted,", result["rejected"], "rejected")
