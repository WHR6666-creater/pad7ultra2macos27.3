"""Independent replay of the O80 software work reducers. No device calls or power estimates."""
from __future__ import annotations

import ctypes as c
from hashlib import sha256
from itertools import combinations, product
import random
import re

from . import sku_matrix, sources, demand
from .restore import require

u32, u64 = c.c_uint32, c.c_uint64
Pixel = c.POINTER(u32)
CPU_COMMIT = "0b426219a9a24b56c1593ebc84edb8a3f3b897b0"
CPU_PATH = "xring-dts/O1/soc/O1_cpu.dtsi"
CPU_SOURCE = "919a6196a96c4abf6241b5af80bf875a7053048b9b90507d7e64455c69a3e98a"
GROUPS = ("L", "ML", "M", "B")
CPUS = (0, 0, 1, 1, 2, 2, 2, 2, 3, 3)
TIMES = (((210, 390, 3920), (410, 1250, 9630)), ((140, 280, 880), (650, 750, 2100)),
         ((90, 290, 590), (600, 850, 1650)), ((60, 180, 360), (550, 800, 3790)))
SEED = 16102462


def verify_source(path):
    source = sources.load(path, CPU_SOURCE)
    states = re.findall(r"(CPU|CLUSTER)_SLEEP_(L|ML|M|B):\s+(?:cpu|cluster)-sleep-[\w-]+\s*{([^}]+)}", source)
    require(len(states) == 8, "idle table count")
    parsed = {}
    for kind, name, body in states:
        require("local-timer-stop;" in body and (kind, name) not in parsed, "idle properties")
        timings = []
        for key in ("entry-latency-us", "exit-latency-us", "min-residency-us"):
            matches = re.findall(key+r"\s*=\s*<(\d+)>;", body)
            require(len(matches) == 1, "idle latencies")
            timings.append(int(matches[0]))
        parsed[kind, name] = tuple(timings)
    require(tuple(tuple(parsed[k, g] for k in ("CPU", "CLUSTER")) for g in GROUPS) == TIMES,
            "unexpected source timings")
    cores = re.findall(r"CPU(\d+):\s*cpu@[0-9a-f]+\s*{([^}]+)}", source)
    require(len(cores) == 10 and sorted(int(n) for n, _ in cores) == list(range(10)), "cpu labels")
    for cpu, body in cores:
        name = GROUPS[CPUS[int(cpu)]]
        require(f"cpu-idle-states = <&CPU_SLEEP_{name} &CLUSTER_SLEEP_{name}>;" in body,
                "idle topology")
    demand.verify_table(source)
    return CPU_SOURCE


class Wake(c.Structure):
    _fields_ = [("release", u64), ("slack", u32), ("kind", u32)]


class Schedule(c.Structure):
    _fields_ = [("at", u64*64), ("count", u32), ("deferred", u32)]


class IdleRequest(c.Structure):
    _fields_ = [("now", u64), ("deadline", u64)] + [
        (key, u32) for key in ("cpu", "online", "idle", "ready", "budget", "pending")]


class Hint(c.Structure):
    _fields_ = [("wake", u64)] + [(x, u32) for x in ("state", "entry", "exit", "residency", "mask")]


class Rect(c.Structure):
    _fields_ = [(k, u32) for k in "x y w h".split()]


class Frame(c.Structure):
    _fields_ = ([(k, u64) for k in "epoch previous current".split()] +
                [(k, u32) for k in "w h sp dp flags count".split()] + [("rects", c.POINTER(Rect))])


class Surface(c.Structure):
    _fields_ = [("target", Pixel), ("epoch", u64), ("token", u64),
                ("w", u32), ("h", u32), ("pitch", u32)]


class Copy(c.Structure):
    _fields_ = [("pixels", u64), ("kind", u32), ("rows", u32)]


def bind(lib):
    sizes = lib.host_policy_sizes
    sizes.argtypes = [c.POINTER(u64)]
    sizes.restype = None
    types = (sku_matrix.Inventory, sku_matrix.Capacity, Wake, Schedule, IdleRequest, Hint,
             Rect, Frame, Surface, Copy)
    expected = [c.sizeof(t) for t in types] + [sku_matrix.Inventory.handoff.offset, Frame.rects.offset,
                                                Schedule.count.offset, Copy.rows.offset,
                                                c.sizeof(demand.Demand), c.sizeof(demand.History),
                                                c.sizeof(demand.Advice), demand.Demand.cycles.offset]
    seen = (u64*len(expected))()
    sizes(seen)
    require(list(seen) == expected, "policy ABI mismatch")
    lib.o80_batch_wakes.argtypes = [u64, c.POINTER(Wake), u32, c.POINTER(Schedule)]
    lib.o80_idle_hint.argtypes = [c.POINTER(IdleRequest), c.POINTER(Hint)]
    lib.o80_copy_frame.argtypes = [c.POINTER(Surface), c.POINTER(Frame), Pixel, c.c_size_t,
                                   Pixel, c.c_size_t, c.POINTER(Copy)]
    for fn in (lib.o80_batch_wakes, lib.o80_idle_hint, lib.o80_copy_frame):
        fn.restype = c.c_int


def optimum(windows):
    """Independent exact search for small closed-interval sets."""
    require(len(windows) <= 10 and all(a <= b for a, b in windows), "oracle input")
    ends = sorted({b for _, b in windows})
    for count in range(len(ends)+1):
        for subset in combinations(ends, count):
            if all(any(a <= t <= b for t in subset) for a, b in windows):
                return count
    raise ValueError("no schedule")


def batch(lib, requests):
    buf = (Wake*len(requests))(*(Wake(*item) for item in requests))
    out = Schedule()
    require(lib.o80_batch_wakes(0, buf, len(buf), c.byref(out)) == 1, "valid wake rejected")
    actual = list(out.at[:len(buf)])
    require(all(req.release <= when <= req.release+req.slack and
                (req.kind <= 2 or when == req.release) for req, when in zip(buf, actual)),
            "missed deadline")
    distinct = {r.release for r in buf}
    require(out.count == len(set(actual)) <= len(distinct) and
            out.deferred == sum(t != r.release for t, r in zip(actual, buf)), "wake accounting")
    if len(buf) <= 10:
        require(out.count == optimum([(r.release, r.release+r.slack) for r in buf]),
                "suboptimal number of wakes")
    return dict(requests=len(buf), before=len(distinct), after=out.count, deferred=out.deferred,
                worst_delay_us=max([0]+[w-r.release for r, w in zip(buf, actual)]),
                hard_deadline_misses=0)


def timer_trials(lib):
    gen = random.Random(SEED)
    for _ in range(512):
        events = []
        for _ in range(gen.randrange(11)):
            kind = gen.choice((1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9))
            events.append((gen.randrange(28), gen.randrange(13) if kind <= 2 else 0, kind))
        batch(lib, events)
    # Eight invented groups in one second. A different phase relationship may
    # yield no saving at all. Zero-tolerance events are independent of grouping.
    rows = [(125000*i+t, slack, kind) for i in range(8)
            for t, slack, kind in ((1000, 7000, 1), (2000, 5200, 2), (5000, 2500, 1), (6000, 0, 3+i%7))]
    return dict(brute_force_sets=512, aligned=batch(lib, rows),
                strict=batch(lib, [(t, 0, k) for t, _, k in rows]),
                reversed=batch(lib, list(reversed(rows))))


def idle_trials(lib):
    counts = [0]*3
    masks = [sum(1 << i for i, group in enumerate(CPUS) if group == j) for j in range(4)]
    for cpu, group in enumerate(CPUS):
        core, cluster = TIMES[group]
        gaps = (0, sum(core)-1, sum(core), sum(cluster)-1, sum(cluster), 100000)
        budgets = (0, core[1]-1, core[1], cluster[1]-1, cluster[1])
        for gap, budget, flags, whole, pending in product(gaps, budgets, range(32), (0, 1), (0, 1)):
            idle = 1023 if whole else 1 << cpu
            args = IdleRequest(1000, 1000+gap, cpu, 1023, idle, flags, budget, pending)
            out = Hint()
            require(lib.o80_idle_hint(c.byref(args), c.byref(out)) == 1, "idle review")
            expected = 0
            if not pending and (flags & 7) == 7 and budget >= core[1] and gap >= sum(core):
                expected = 1
                if whole and flags == 31 and budget >= cluster[1] and gap >= sum(cluster):
                    expected = 2
            counts[expected] += 1
            require(out.state == expected, "wrong idle depth")
            if expected:
                require(out.mask == (1 << cpu if expected == 1 else masks[group]) and
                        (out.entry, out.exit, out.residency) == TIMES[group][expected-1] and
                        out.wake + out.exit == args.deadline and out.exit <= budget and
                        out.wake >= args.now + out.entry + out.residency, "idle budget")
            else:
                require(not any(bytes(out)), "residual wake request")
    return dict(cases=sum(counts), awake=counts[0], core_hints=counts[1], cluster_hints=counts[2],
                cpu_groups=list(CPUS), timing_us=TIMES, source_sha256=CPU_SOURCE,
                hardware_entered=False)


def exercise_rectangles(lib):
    """Slow per-pixel oracle, independent of the sorted scanline implementation."""
    rng = random.Random(SEED)
    checked = 0
    for _ in range(640):
        w, h = rng.randrange(1, 63), rng.randrange(1, 56)
        sp, dp = w+rng.randrange(8), w+rng.randrange(9)
        source, target = (u32*(sp*h))(), (u32*(dp*h))()
        for i in range(len(source)):
            source[i] = i+1
        for i in range(len(target)):
            target[i] = 0xfeed
        state = Surface(target, 17, 91, w, h, dp)
        count = rng.randrange(1, 33)
        region = (Rect*count)()
        truth = set()
        for i in range(count):
            x, y = rng.randrange(w), rng.randrange(h)
            width, height = rng.randint(1, w-x), rng.randint(1, h-y)
            region[i] = Rect(x, y, width, height)
            truth.update((j, k) for j in range(x, x+width) for k in range(y, y+height))
        frame = Frame(17, 91, 92, w, h, sp, dp, 3, count, region)
        result = Copy()
        require(lib.o80_copy_frame(c.byref(state), c.byref(frame), source, len(source),
                                    target, len(target), c.byref(result)) == 1 and
                result.kind == 2 and result.pixels == len(truth) and
                result.rows == len({y for _, y in truth}) and state.token == 92, "damage accounting")
        expected = [source[y*sp+x] if (x, y) in truth else 0xfeed for y in range(h) for x in range(dp)]
        require(expected == list(target), "copied outside damage or missed pixels")
        checked += dp*h
    return dict(trials=640, pixels_including_padding=checked, differing_pixels=0)


def screen_trials(lib):
    """120 proposed deliveries per trial. Only heap RAM is written, no panel is touched."""
    w, h = 3200, 2136
    pixels = w*h
    source, dest = (u32*pixels)(), (u32*pixels)()
    traces = {}
    for epoch, scene in enumerate(("reading", "typing", "video24", "no_history"), 1):
        state = Surface()
        result = Copy()
        rects = (Rect*2)(Rect(90, 200, 320, 40), Rect(320, 200, 90, 40))
        total, planes = 0, [0, 0, 0]
        token = 0
        for step in range(120):
            previous, n = token, 0
            if step == 0 or (scene == "video24" and step % 5 == 0):
                token += 1
                c.memset(source, token+epoch, pixels*4)
            elif scene == "typing" and step % 10 == 0:
                token += 1
                n = 2
                for y in range(200, 240):
                    c.memset(c.addressof(source)+(w*y+90)*4, token+epoch, 320*4)
            # Missing history has to re-copy even when the pixels happen to match.
            frame = Frame(epoch, previous, token, w, h, w, w, 1 if scene == "no_history" else 3,
                          n, rects if n else None)
            require(lib.o80_copy_frame(c.byref(state), c.byref(frame), source, pixels, dest, pixels,
                                        c.byref(result)) == 1 and 1 <= result.kind <= 3, "copy rejected")
            planes[result.kind-1] += 1
            total += result.pixels*4
            if token != previous:
                require(sha256(source).digest() == sha256(dest).digest(), "frame differs")
            elif scene != "no_history":
                require(result.kind == 1 and not result.pixels, "unchanged frame rewritten")
        require(sha256(source).digest() == sha256(dest).digest(), "final frame differs")
        traces[scene] = dict(events=120, skipped=planes[0], partial=planes[1], full=planes[2],
                             reference_bytes=120*pixels*4, written_bytes=total, stale_frames=0)
    return traces


def results(lib):
    bind(lib)
    return dict(timers=timer_trials(lib), idle=idle_trials(lib), damage=exercise_rectangles(lib),
                demand=demand.trials(lib),
                frames=screen_trials(lib), synthetic=True, measured_watts=None,
                battery_life_hours=None, panel_refresh_changed=False, hardware_writes=0,
                device_verified=False)
