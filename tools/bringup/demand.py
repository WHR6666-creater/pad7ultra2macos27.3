"""Independent O1 shared-clock demand oracle. No DVFS writes or measured battery claims."""
from __future__ import annotations

import ctypes as c
from hashlib import sha256
import json
import random
import re

from . import sources
from .restore import require

u32, u64 = c.c_uint32, c.c_uint64
TABLES = ("little", "middle_low", "middle", "big")
LANES = (2, 2, 4, 2)
LIMIT_HZ = 3_700_000_000


class Demand(c.Structure):
    _fields_ = ([("session", u64), ("sequence", u64)] +
                [(k, u32) for k in ("domain", "variant", "eligible", "seen", "floor", "limit",
                                    "current", "ok", "delay", "penalty", "margin", "urgent")] +
                [("cycles", u32*4), ("due", u32*4)])


class History(c.Structure):
    _fields_ = ([("session", u64), ("sequence", u64)] +
                [(k, u32) for k in ("domain", "variant", "eligible", "floor", "limit",
                                    "current", "candidate", "streak")])


class Advice(c.Structure):
    _fields_ = [("prior", u64), ("best", u64), ("lower", u32), ("finish", u32), ("streak", u32)]


def board_table():
    path = sources.PROJECT/"boards/jinghu/bringup/O80Demand.c"
    raw = path.read_text(encoding="ascii")
    all_rows = []
    for name in TABLES:
        body = raw.split("static const Point "+name+"[] = {", 1)[1].split("};", 1)[0]
        rows = [tuple(map(int, v)) for v in re.findall(r"{(\d+)u, (\d+)u, (\d+)u}", body)]
        require(rows and all(0 < hz <= LIMIT_HZ and 0 < uw and 0 < mask < 16
                             for hz, uw, mask in rows), "point range")
        require([hz for hz, _, _ in rows] == sorted({hz for hz, _, _ in rows}), "point order")
        all_rows.append(rows)
    require(tuple(map(len, all_rows)) == (10, 10, 19, 12), "OPP count")
    return all_rows


def verify_table(source):
    """Reject unreviewed OPP edits. Keep indices stable when excluding the high-end tail."""
    expected = board_table()
    total = 0
    for group, key in enumerate(("l", "mlp", "m", "b")):
        body = source.split(f"{key}_opp_table: opp_table@{group} {{", 1)[1].split("\n    };", 1)[0]
        require("opp-shared;" in body, "expected a shared OPP domain")
        found = []
        for ix, data in re.findall(r"opp-(\d+)\s*{([^}]+)};", body):
            require(int(ix) == len(found), "OPP index changed")
            def value(name):
                xs = re.findall(r"opp-"+name+r"\s*=\s*(?:/bits/\s+64\s+)?<(0x[\da-fA-F]+|\d+)>;", data)
                require(len(xs) == 1, "missing OPP property")
                return int(xs[0], 0)
            found.append((value("hz"), value("microwatt"), value("supported-hw")))
        total += len(found)
        n = len(expected[group])
        require(found[:n] == expected[group] and all(hz > LIMIT_HZ for hz, _, _ in found[n:]),
                "unexplained table difference")
    require(total == 54, "common SoC table count")


def rank(request, rows):
    """Select an eligible domain point by cost, preserving the current point on equal cost."""
    if request.urgent or not any(request.cycles):
        return 0, 0, 0, 0
    options = []
    for idx, (freq, uw, mask) in enumerate(rows):
        if not ((1 << idx) & request.eligible and mask & request.variant and
                request.floor <= freq <= min(request.limit, request.current)):
            continue
        transition = freq != request.current
        delay = request.delay if transition else 0
        busy = [-(cycles * 1_000_000 // -freq) for cycles in request.cycles]
        if any(t and t+delay+request.margin > due for t, due in zip(busy, request.due)):
            continue
        score = max(busy)*uw + (request.penalty * 1000 if transition else 0)
        options.append((score, transition, freq, max(busy)+delay))
    before = [x[0] for x in options if not x[1]]
    if not before:
        return 0, 0, 0, 0
    best, changed, freq, finish = min(options)
    return before[0], best, freq if changed else 0, finish


def sample(domain, bit, rows, rng):
    available = [i for i, (_, _, on) in enumerate(rows) if on & bit]
    selected = rng.choice(available)
    eligible = (rng.getrandbits(len(rows)) | (1 << selected))
    current = rows[selected][0]
    floor = rows[rng.randrange(selected+1)][0]
    top = rows[rng.randrange(selected, len(rows))][0]
    cycles, due = [0]*4, [0]*4
    for lane in range(LANES[domain]):
        if rng.randrange(4) or not lane:
            due[lane] = rng.choice((600, 2000, 8000, 16000, 50000))
            cycles[lane] = rng.randint(1, due[lane] * current * 11 // 10_000_000)
    return Demand(101, 1, domain, bit, eligible, (1 << LANES[domain])-1, floor, top, current, 31,
                  rng.randrange(300), rng.randrange(30000), rng.randrange(400),
                  int(rng.randrange(13) == 0), (u32*4)(*cycles), (u32*4)(*due))


def trials(lib):
    vote = lib.o80_review_demand
    vote.argtypes = [c.POINTER(Demand), c.POINTER(History), c.POINTER(Advice)]
    vote.restype = c.c_int
    rng = random.Random(10162026)
    digest = sha256()
    tables = board_table()
    outcomes = []
    for domain, rows in enumerate(tables):
        lower, abstain, rejected = 0, 0, 0
        for variant in (1, 2, 4, 8):
            for _ in range(256):
                q = sample(domain, variant, rows, rng)
                ref, score, hz, finish = rank(q, rows)
                state, result = History(), Advice()
                for seq in (1, 2, 3, 4):
                    q.sequence = seq
                    require(vote(c.byref(q), c.byref(state), c.byref(result)) == 1, "unexpected veto")
                    expect = hz if seq >= 3 else 0
                    streak = min(seq, 3) if hz else 0
                    require((result.prior, result.best, result.lower, result.finish, result.streak) ==
                            (ref, score, expect, finish, streak), "demand ranking mismatch")
                if hz:
                    require(q.floor <= hz < q.current <= q.limit and score < ref, "invalid reduction")
                    lower += 1
                else:
                    abstain += 1
                digest.update(json.dumps([ref, score, hz, finish]).encode("ascii"))
                q.sequence += 1
                q.ok ^= 1 << rng.randrange(5)
                require(not vote(c.byref(q), c.byref(state), c.byref(result)) and
                        not any(bytes(result)) and not any(bytes(state)), "retained invalid hint")
                rejected += 1
        outcomes.append(dict(group=domain, lower=lower, unchanged=abstain, bad_samples_rejected=rejected))
    return dict(cases=4096, observations_per_case=4, confirmation_samples=3, decisions=outcomes,
                score_trace_sha256=digest.hexdigest(), supported_counts=list(map(len, tables)),
                source_points=54, omitted_above_product_max=3, hardware_votes_issued=0,
                actual_frequency_hz=None, measured_savings=None)
