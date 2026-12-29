"""MSVC comparison of project-owned PCM statistics. Does not load audio drivers."""
from copy import deepcopy
import ctypes as c
from hashlib import sha256
import os
import random
import subprocess

if __package__:
    from . import o80_audio as audio
else:
    import o80_audio as audio

BUILD = audio.ROOT/"build/audio"
U, I, V = c.c_uint32, c.c_int64, c.c_uint64
B = c.c_uint8


class Config(c.Structure):
    _fields_ = [(key, U) for key in ("format", "rate", "channels", "position", "period_frames",
                                     "ring_periods", "periods")]


class Event(c.Structure):
    _fields_ = [("op", U), ("frame", U), ("ns", V), ("value", U)]


class Result(c.Structure):
    _fields_ = [("frames", U), ("muted_periods", U), ("final_q15", U), ("period_q15", U*64),
                ("peak", U*2), ("first_frame", U*2), ("nonzero", U*2), ("signed_sum", I*2),
                ("weighted_sum", I*2), ("absolute_sum", V*2)]


def compile_host():
    BUILD.mkdir(exist_ok=True, parents=True)
    cmd = BUILD/"compile.cmd"
    cmd.write_text(r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /O2 /W4 /WX /LD ..\..\drivers\audio\JinghuPCM.c /link /OUT:pcm.dll /EXPORT:jh_pcm_replay
exit /b %ERRORLEVEL%
""", "ascii")
    subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], check=True, cwd=BUILD, timeout=90,
                   env=dict(os.environ, TMP=str(BUILD), TEMP=str(BUILD)))
    fn = c.CDLL(str(BUILD/"pcm.dll")).jh_pcm_replay
    fn.argtypes = [c.POINTER(Config), c.POINTER(B), c.c_size_t, c.POINTER(Event),
                   c.c_size_t, c.POINTER(Result)]
    fn.restype = c.c_int
    return fn


def compare(fn, plan, pcm, valid):
    py = audio.replay(plan, pcm)
    audio.require((py["status"] == "host-only") == valid, "python_status")
    g = plan["geometry"]
    cfg = Config(int(g["format"] == "S16LE"), g["rate"], g["channels"],
                 int(g["position"] == "FL,FR"), g["period_frames"], g["ring_periods"], plan["periods"])
    events = [Event(audio.OPS.index(op)+1 if op in audio.OPS else 999, f, ns, val)
              for op, f, ns, val in plan["timeline"]]
    buf = (B*len(pcm)).from_buffer_copy(pcm)
    output = Result()
    c.memset(c.byref(output), 0x7f, c.sizeof(output))
    rc = fn(c.byref(cfg), buf, len(buf), (Event*len(events))(*events), len(events), c.byref(output))
    audio.require(bytes(buf) == pcm, "sample_write")
    if not valid:
        audio.require(rc != 0 and py["stats"] is None and all(
            not any(getattr(output, key)) if isinstance(getattr(output, key), c.Array)
            else getattr(output, key) == 0 for key, _ in Result._fields_), "partial_stats")
        return dict(python=py["reason"], native=rc)
    audio.require(rc == 0, "native_status")
    actual = {}
    for key, _ in Result._fields_:
        val = getattr(output, key)
        if key == "period_q15":
            val = list(val[:plan["periods"]])
        elif key == "first_frame":
            val = [None if v == 0xffffffff else v for v in val]
        elif isinstance(val, c.Array):
            val = list(val)
        actual[key] = val
    audio.require(py["stats"] == actual, "summary_mismatch")
    return actual


def generated(rng, index):
    n = 64 if index == 0 else rng.randint(1, 12)
    records = [["open", 0, 0, 0], ["volume", 0, 0, rng.randrange(32769)], ["start", 0, 0, 0]]
    muted = False
    for p in range(n):
        if rng.randrange(3) == 0:
            records.append(["unmute" if muted else "mute", p*960, p*20_000_000, 0])
            muted = not muted
        if rng.randrange(2) == 0:
            records.append(["volume", p*960, p*20_000_000, rng.choice([32768, 0, 1, rng.randrange(32769)])])
        records.append(["period", p*960, p*20_000_000, 0])
    records.extend([[op, n*960, n*20_000_000, 0] for op in ("stop", "close")])
    plan = dict(audio.load(), periods=n, timeline=records)
    # Independent, signed impulse positions each period. No rendered output.
    blocks = []
    for _ in range(n):
        seq = [dict(channel="FL" if i % 2 == 0 else "FR", frame=i//2,
                    sample=rng.choice([-32768, 32767, 0, rng.randrange(-32768, 32768)]))
               for i in rng.sample(range(1920), rng.randint(0, 18))]
        blocks.append(audio.impulses(dict(plan, periods=1, impulses=seq)))
    return plan, b"".join(blocks)


def refused(plan, pcm):
    for k, v in (("format", "S32LE"), ("rate", 44100), ("channels", 8), ("position", "FR,FL"),
                 ("period_frames", 480), ("ring_periods", 3)):
        yield "wrong_"+k, dict(plan, geometry={**plan["geometry"], k: v}), pcm
    for name, data in (("missing_frame", pcm[:-4]), ("partial_frame", pcm[:-1]),
                       ("unexpected_frame", pcm + b"\0"*4)):
        yield name, plan, data
    for n in range(len(plan["timeline"])):
        yield "prefix_"+str(n), dict(plan, timeline=plan["timeline"][:n]), pcm
    for name, i, j, v in (("clock_gap", 6, 2, 40_000_001), ("repeated_frame", 6, 1, 960),
                          ("gain_outside", 1, 3, 32769), ("double_mute", 6, 0, "mute"),
                          ("unknown_control", 9, 0, "other"), ("non_volume_value", 3, 3, 1)):
        case = deepcopy(plan)
        case["timeline"][i][j] = v
        yield name, case, pcm
    yield "missing_volume", dict(plan, timeline=[plan["timeline"][0], *plan["timeline"][2:]]), pcm


def report():
    fn = compile_host()
    plan = audio.load()
    pcm = audio.impulses(plan)
    base = compare(fn, plan, pcm, True)
    zero = compare(fn, plan, bytes(len(pcm)), True)
    seed, count = 80512, 96
    rng = random.Random(seed)
    for index in range(count):
        case, samples = generated(rng, index)
        compare(fn, case, samples, True)
    errors = {name: compare(fn, case, samples, False) for name, case, samples in refused(plan, pcm)}
    files = ["drivers/audio/JinghuPCM.c", "drivers/audio/JinghuPCM.h", "fixtures/audio/replay.json"]
    return dict(**audio.NEVER, status="host-only", compiler="MSVC C11 x64 /W4 /WX",
                sources={f: sha256((audio.ROOT/f).read_bytes()).hexdigest() for f in files},
                stereo=base, silence=zero, seed=seed, generated_count=count, valid_cases=count+2,
                rejection_count=len(errors), rejections=errors, pcm_bytes_unchanged=True)


if __name__ == "__main__":
    audio.publish("native.json", dict(**audio.NEVER, status="blocked", reason="incomplete"))
    output = report()
    audio.publish("native.json", output)
    print("MSVC PCM:", output["valid_cases"], "valid,", output["rejection_count"], "expected rejections")
